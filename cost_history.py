"""Read-only dated price attribution in the same current saved recipe graph."""

from __future__ import annotations

import csv
from fractions import Fraction
import io

from cost_data import (CostError, UNITS, _csv_literal, _decimal_display, _effective_price, _gross,
                       _minor_text, _price_cost, _target_selection, normalize_date,
                       normalize_id, normalize_state)

_BASE_UNITS={'mass':'g','volume':'ml','count':'pc'}
HISTORY_CSV_FIELDS=('rowKind','recipe','fromDate','toDate','currency','yieldQuantity','yieldUnit',
                    'targetQuantity','targetUnit','ingredient','grossQuantity','grossUnit','grossApproximate',
                    'status','fromEffectiveDate','fromPackQuantity','fromPackUnit','fromPackAmount',
                    'toEffectiveDate','toPackQuantity','toPackUnit','toPackAmount','fromCost','toCost','delta',
                    'fromMissingIngredients','toMissingIngredients')


def _ingredient_demand(recipe_by_id,identical_recipe,target_quantity,target_unit):
    """Exact aggregated base-unit demand from a validated reachable recipe DAG."""
    order=[]
    visited=set()

    def visit(ident):
        if ident in visited:
            return
        visited.add(ident)
        for item in recipe_by_id[ident]['items']:
            if item['kind']=='recipe':
                visit(item['refId'])
        order.append(ident)

    visit(identical_recipe)
    requested={identical_recipe:Fraction(target_quantity)*UNITS[target_unit][1]}
    leaves={}
    for ident in reversed(order):
        recipe=recipe_by_id[ident]
        yield_base=Fraction(recipe['yieldQuantity'])*UNITS[recipe['yieldUnit']][1]
        batches=requested[ident]/yield_base
        for item in recipe['items']:
            gross=batches*_gross(item)*UNITS[item['unit']][1]
            destination=leaves if item['kind']=='ingredient' else requested
            ref=item['refId']
            destination[ref]=destination.get(ref,0)+gross
    return leaves


def _gross_attrs(ingredient,gross):
    shown=_decimal_display(gross,6)
    return {'grossQuantity':shown,'grossUnit':_BASE_UNITS[ingredient['dimension']],
            'grossApproximate':Fraction(shown)!=gross}


def build_history(state,recipe_id,from_date,to_date,quantity,unit):
    """Explain price changes for identical current recipe/quantity at two dates.

    Resolve parent demand before shared children, in reverse reachable
    topological order, then normalize leaves into g/ml/pc. Each leaf's two
    costs use the ordinary quote's exact rate and price lookup helpers. Only
    final reports and signed deltas are rounded for display.
    """
    workspace=normalize_state(state)
    identical_recipe=normalize_id(recipe_id)
    earlier,later=normalize_date(from_date),normalize_date(to_date)
    if earlier>=later:
        raise CostError('Начальная дата должна быть строго раньше конечной.')
    ingredient_by_id={item['id']:item for item in workspace['ingredients']}
    recipe_by_id={item['id']:item for item in workspace['recipes']}
    selected=recipe_by_id.get(identical_recipe)
    if selected is None:
        raise CostError('Рецепт не найден.')
    if not isinstance(quantity,str) or not isinstance(unit,str):
        raise CostError('Сравнению цен нужны явные количество и единица цели.')
    target_quantity,target_unit,_=_target_selection(selected,quantity,unit)
    leaves=_ingredient_demand(recipe_by_id,identical_recipe,target_quantity,target_unit)
    from_total,to_total=Fraction(0),Fraction(0)
    from_missing,to_missing,rows=[],[],[]
    for key in sorted(leaves):
        ingredient=ingredient_by_id[key]
        gross=leaves[key]
        old_price,new_price=_effective_price(ingredient,earlier),_effective_price(ingredient,later)
        old_cost,new_cost=_price_cost(gross,old_price),_price_cost(gross,new_price)
        detail={'id':key,'name':ingredient['name']}
        if old_cost is None:
            from_missing.append(detail)
        else:
            from_total+=old_cost
        if new_cost is None:
            to_missing.append(detail)
        else:
            to_total+=new_cost
        if old_price is None:
            status='no_price' if new_price is None else 'new_price'
        else:
            status='unchanged' if old_price==new_price else 'superseded'
        rows.append({**detail,**_gross_attrs(ingredient,gross),'status':status,'fromPrice':old_price,'toPrice':new_price,
                     'fromCost':_minor_text(old_cost),'toCost':_minor_text(new_cost),
                     'delta':_minor_text(None if old_cost is None or new_cost is None else new_cost-old_cost)})
    return {'recipeId':identical_recipe,'recipeName':selected['name'],'currency':workspace['currency'],
            'fromDate':earlier,'toDate':later,'yieldQuantity':selected['yieldQuantity'],'yieldUnit':selected['yieldUnit'],
            'targetQuantity':target_quantity,'targetUnit':target_unit,
            'fromCost':_minor_text(None if from_missing else from_total),'toCost':_minor_text(None if to_missing else to_total),
            'delta':_minor_text(None if from_missing or to_missing else to_total-from_total),
            'fromMissingIngredients':from_missing,'toMissingIngredients':to_missing,'rows':rows}


def export_history_csv(history):
    """Export generated price attribution, not internal IDs or backup data."""
    target=io.StringIO(newline='')
    writer=csv.DictWriter(target,HISTORY_CSV_FIELDS,lineterminator='\r\n')
    writer.writeheader()
    context={'recipe':_csv_literal(history['recipeName']),**{field:history[field] for field in
             ('fromDate','toDate','currency','yieldQuantity','yieldUnit','targetQuantity','targetUnit')}}
    summary={'rowKind':'summary','status':'known' if history['delta'] is not None else 'unknown',
             **{field:history[field] for field in ('fromCost','toCost','delta')}}
    for field in ('fromMissingIngredients','toMissingIngredients'):
        summary[field]=_csv_literal('; '.join(item['name'] for item in history[field]))
    writer.writerow({**context,**summary})
    price_keys=('effectiveDate','packQuantity','packUnit','amount')
    price_names=('EffectiveDate','PackQuantity','PackUnit','PackAmount')
    for row in history['rows']:
        selected={}
        for side in ('from','to'):
            price=row[f'{side}Price'] or {}
            selected.update({side+column:price.get(key) for key,column in zip(price_keys,price_names)})
        writer.writerow({**context,'rowKind':'ingredient','ingredient':_csv_literal(row['name']),
                         **{key:row[key] for key in ('grossQuantity','grossUnit','status','fromCost','toCost','delta')},
                         'grossApproximate':'true' if row['grossApproximate'] else 'false',**selected})
    return '\ufeff'+target.getvalue()
