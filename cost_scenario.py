"""One read-only hypothetical pack price against the same saved recipe and date."""

from __future__ import annotations

from fractions import Fraction

from cost_data import (CostError, _effective_price, _fields, _minor_text, _price_cost, _target_selection,
                       normalize_date, normalize_id, normalize_pack, normalize_state)
from cost_history import _gross_attrs, _ingredient_demand


def build_scenario(state,recipe_id,date,quantity,unit,proposal):
    """Use one explicitly supplied hypothetical pack only for a reached leaf.

    Compare under the same current recipe, target quantity and price date; the
    hypothetical pack has no effective date and never becomes a price record.
    Missing prices remain distinct from zero for all unmodified leaves.
    """
    workspace=normalize_state(state)
    identical_recipe=normalize_id(recipe_id)
    day=normalize_date(date)
    recipes={item['id']:item for item in workspace['recipes']}
    current=recipes.get(identical_recipe)
    if current is None:
        raise CostError('Рецепт не найден.')
    if not isinstance(quantity,str) or not isinstance(unit,str):
        raise CostError('Сценарию цены нужны явные количество и единица цели.')
    target_quantity,target_unit,_=_target_selection(current,quantity,unit)
    _fields(proposal,('ingredientId','packQuantity','packUnit','amount'),
            'Укажите один ингредиент, размер, единицу и цену упаковки.')
    selected=normalize_id(proposal['ingredientId'])
    leaves=_ingredient_demand(recipes,identical_recipe,target_quantity,target_unit)
    if selected not in leaves:
        raise CostError('Выберите ингредиент из текущего состава этого рецепта.')
    ingredients={item['id']:item for item in workspace['ingredients']}
    ingredient=ingredients[selected]
    proposed_price=normalize_pack({key:proposal[key] for key in ('packQuantity','packUnit','amount')},
                                  ingredient['dimension'])
    recorded_price=_effective_price(ingredient,day)
    recorded_contribution=_price_cost(leaves[selected],recorded_price)
    proposed_contribution=_price_cost(leaves[selected],proposed_price)
    unchanged_total=Fraction(0)
    absent=[]
    for key in sorted(leaves):
        if key==selected:
            if recorded_contribution is None:
                absent.append({'id':selected,'name':ingredient['name']})
            continue
        leaf=ingredients[key]
        cost=_price_cost(leaves[key],_effective_price(leaf,day))
        if cost is None:
            absent.append({'id':key,'name':leaf['name']})
        else:
            unchanged_total+=cost
    proposed_missing=[item for item in absent if item['id']!=selected]
    recorded_total=None if absent else unchanged_total+recorded_contribution
    proposed_total=None if proposed_missing else unchanged_total+proposed_contribution
    delta=None if recorded_total is None or proposed_total is None else proposed_total-recorded_total
    return {'recipeId':identical_recipe,'recipeName':current['name'],'currency':workspace['currency'],'date':day,
            'yieldQuantity':current['yieldQuantity'],'yieldUnit':current['yieldUnit'],
            'targetQuantity':target_quantity,'targetUnit':target_unit,
            'ingredient':{'id':selected,'name':ingredient['name'],**_gross_attrs(ingredient,leaves[selected])},
            'recordedPrice':recorded_price,'proposedPrice':proposed_price,
            'recordedContribution':_minor_text(recorded_contribution),
            'proposedContribution':_minor_text(proposed_contribution),
            'recordedTotal':_minor_text(recorded_total),'proposedTotal':_minor_text(proposed_total),
            'delta':_minor_text(delta),'recordedMissingIngredients':absent,
            'proposedMissingIngredients':proposed_missing}
