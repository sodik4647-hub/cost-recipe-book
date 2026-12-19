"""Data creation via the same public JSON entry point the local app uses."""

from operator_probe import call

EARLY = '2026-10-01'
BEFORE = '2026-10-14'
CHANGE = '2026-10-15'
FLOUR = 'Мука'
CREAM = 'Сливки'
COCOA = 'Какао'
BASE = 'Сливочная основа'
TART = 'Мини-тарт'
MISSING = 'Какао-тест'


def by_name(state, collection, name):
    matches = [item for item in state[collection] if item['name'] == name]
    assert len(matches) == 1, (collection, name, matches)
    return matches[0]


def line(kind, reference, quantity, unit, loss='0'):
    return {'kind': kind, 'refId': reference, 'quantity': quantity, 'unit': unit, 'lossPct': loss}


def quotation(revision, recipe, date=BEFORE, quantity='4', unit='serving', **extra):
    return dict(revision=revision, recipeId=recipe, date=date, quantity=quantity, unit=unit, **extra)


def prepare(port):
    state = call(port, '/api/state')

    def save(route, **body):
        nonlocal state
        state = call(port, route, dict(revision=state['revision'], **body))

    for name, dimension in [(FLOUR, 'mass'), (CREAM, 'volume'), (COCOA, 'mass')]:
        save('/api/ingredients', name=name, dimension=dimension)
    flour, cream, cocoa = [by_name(state, 'ingredients', name)['id'] for name in (FLOUR, CREAM, COCOA)]
    # Intentionally enter the flour's later price first; selection must use dates, not insertion order.
    for id_, date, unit, amount in [(flour, CHANGE, 'kg', '150.00'), (flour, EARLY, 'kg', '120.00'),
                                   (cream, EARLY, 'l', '250.00')]:
        save('/api/prices', ingredientId=id_, effectiveDate=date, packQuantity='1', packUnit=unit, amount=amount)
    save('/api/recipes', name=BASE, yieldQuantity='4', yieldUnit='serving',
         items=[line('ingredient', flour, '200', 'g'), line('ingredient', cream, '190', 'ml', '5')])
    base = by_name(state, 'recipes', BASE)['id']
    save('/api/recipes', name=TART, yieldQuantity='1', yieldUnit='serving', items=[line('recipe', base, '0.5', 'serving')])
    save('/api/recipes', name=MISSING, yieldQuantity='1', yieldUnit='serving',
         items=[line('recipe', base, '0.5', 'serving'), line('ingredient', cocoa, '5', 'g')])
    return state
