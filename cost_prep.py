"""Read-only aggregate preparation requirements for selected current recipes."""

from __future__ import annotations

import csv
from fractions import Fraction
import io

from cost_data import (CostError, _csv_literal, _effective_price, _fields, _minor_text, _price_cost,
                       _target_selection, normalize_date, normalize_id, normalize_state)
from cost_history import _gross_attrs, _ingredient_demand

MAX_PREP_RECIPES=8
PREP_CSV_FIELDS=('rowKind','date','currency','recipe','targetQuantity','targetUnit','ingredient',
                 'grossQuantity','grossUnit','grossApproximate','effectiveDate','packQuantity','packUnit',
                 'packAmount','cost','status','missingIngredients')


def build_prep(state,date,recipes):
    """Use a single price date and 1–8 distinct explicit quantity targets.

    Cross-recipe shared ingredients are combined in base units as exact
    Fractions before display. Each available price is the recorded pack at or
    before the given date, not an inventory or procurement instruction.
    """
    workspace=normalize_state(state)
    day=normalize_date(date)
    if not isinstance(recipes,list) or not 1<=len(recipes)<=MAX_PREP_RECIPES:
        raise CostError('Выберите от 1 до 8 разных рецептов для сводки.')
    catalogue={item['id']:item for item in workspace['recipes']}
    ingredient_by_id={item['id']:item for item in workspace['ingredients']}
    targets=[]; ids=set()
    for value in recipes:
        _fields(value,('recipeId','quantity','unit'),'У каждого рецепта должны быть количество и единица цели.')
        ident=normalize_id(value['recipeId'])
        if ident in ids:
            raise CostError('Каждый рецепт выбирается не более одного раза.')
        current=catalogue.get(ident)
        if current is None:
            raise CostError('Рецепт не найден.')
        if not isinstance(value['quantity'],str) or not isinstance(value['unit'],str):
            raise CostError('Сводке нужны явные количество и единица каждой цели.')
        target_quantity,target_unit,_=_target_selection(current,value['quantity'],value['unit'])
        ids.add(ident)
        targets.append((ident,current,target_quantity,target_unit))

    market={}; aggregate={}; prepared_recipes=[]

    def recorded(ident):
        if ident not in market:
            market[ident]=_effective_price(ingredient_by_id[ident],day)
        return market[ident]

    def label(ident):
        return {'id':ident,'name':ingredient_by_id[ident]['name']}

    for ident,current,target_quantity,target_unit in targets:
        requirements=_ingredient_demand(catalogue,ident,target_quantity,target_unit)
        cost=Fraction(0); missing=[]
        for key in sorted(requirements):
            gross=requirements[key]
            aggregate[key]=aggregate.get(key,0)+gross
            contribution=_price_cost(gross,recorded(key))
            if contribution is None:
                missing.append(label(key))
            else:
                cost+=contribution
        prepared_recipes.append({'recipeId':ident,'recipeName':current['name'],'yieldQuantity':current['yieldQuantity'],
                                 'yieldUnit':current['yieldUnit'],'targetQuantity':target_quantity,'targetUnit':target_unit,
                                 'targetCost':_minor_text(None if missing else cost),'missingIngredients':missing})

    total=Fraction(0); missing=[]; prepared_ingredients=[]
    for key in sorted(aggregate):
        gross=aggregate[key]; price=recorded(key); cost=_price_cost(gross,price)
        if cost is None:
            missing.append(label(key))
        else:
            total+=cost
        prepared_ingredients.append({**label(key),**_gross_attrs(ingredient_by_id[key],gross),
                                     'price':price,'cost':_minor_text(cost)})
    return {'date':day,'currency':workspace['currency'],'recipeCount':len(prepared_recipes),
            'ingredientCount':len(prepared_ingredients),'recipes':prepared_recipes,'ingredients':prepared_ingredients,
            'total':_minor_text(None if missing else total),'missingIngredients':missing}


def export_prep_csv(prep):
    """Export only this prep projection; blank amount means unknown, not zero."""
    target=io.StringIO(newline='')
    writer=csv.DictWriter(target,PREP_CSV_FIELDS,lineterminator='\r\n')
    writer.writeheader()
    context={'date':prep['date'],'currency':prep['currency']}

    def money(amount):
        return {'cost':amount,'status':'known' if amount is not None else 'unknown'}

    def missing_names(items):
        return _csv_literal('; '.join(item['name'] for item in items))

    writer.writerow({**context,'rowKind':'summary',**money(prep['total']),
                     'missingIngredients':missing_names(prep['missingIngredients'])})
    for entry in prep['recipes']:
        writer.writerow({**context,'rowKind':'recipe','recipe':_csv_literal(entry['recipeName']),
                         'targetQuantity':entry['targetQuantity'],'targetUnit':entry['targetUnit'],
                         **money(entry['targetCost']),'missingIngredients':missing_names(entry['missingIngredients'])})
    for entry in prep['ingredients']:
        price=entry['price'] or {}
        writer.writerow({**context,'rowKind':'ingredient','ingredient':_csv_literal(entry['name']),
                         'grossQuantity':entry['grossQuantity'],'grossUnit':entry['grossUnit'],
                         'grossApproximate':'true' if entry['grossApproximate'] else 'false',
                         **{key:price.get(key) for key in ('effectiveDate','packQuantity','packUnit')},
                         'packAmount':price.get('amount'),**money(entry['cost'])})
    return '\ufeff'+target.getvalue()
