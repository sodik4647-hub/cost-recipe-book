"""Original exact quantities, dated supplier records and bounded recipe graph."""

from __future__ import annotations

from datetime import date as calendar_day
from fractions import Fraction
import re
import unicodedata

SCHEMA = 1
MAX_REVISION = 9_007_199_254_740_991
MAX_INGREDIENTS, MAX_RECIPES, MAX_ITEMS, MAX_DEPTH = 120,80,20,10
MAX_PRICE_PER_INGREDIENT, MAX_PRICES = 100,4000
MAX_QUANTITY, MAX_AMOUNT = 1_000_000,10_000_000
MIN_YEAR,MAX_YEAR = 2000,2099
CURRENCIES = ('RUB','USD','EUR','GBP')
DIMENSIONS = ('mass','volume','count')
UNITS = {'g':('mass',1),'kg':('mass',1000),'ml':('volume',1),'l':('volume',1000),
         'pc':('count',1),'serving':('serving',1)}
_ID = re.compile(r'[0-9a-f]{32}',re.ASCII)
_DAY = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}',re.ASCII)
_DECIMAL = re.compile(r'[0-9]+(?:[.,][0-9]+)?',re.ASCII)


class CostError(ValueError):
    """Controlled local validation or calculation rejection."""


def _fields(value,keys,message):
    if not isinstance(value,dict) or set(value)!=set(keys):
        raise CostError(message)


def _list(value,limit,message,*,minimum=0):
    if not isinstance(value,list) or not minimum<=len(value)<=limit:
        raise CostError(message)
    return value


def normalize_id(value):
    if not isinstance(value,str) or _ID.fullmatch(value) is None:
        raise CostError('Идентификатор записи некорректен.')
    return value


def normalize_name(value):
    if not isinstance(value,str) or len(value)>480:
        raise CostError('Название: текст до 120 символов.')
    if any(unicodedata.category(char) in {'Cc','Cs'} for char in value):
        raise CostError('Название не должно содержать управляющих символов.')
    value=unicodedata.normalize('NFC',value).strip()
    if len(value)>120 or not any(not ch.isspace() and unicodedata.category(ch)!='Cf' for ch in value):
        raise CostError('Название: от 1 до 120 символов.')
    return value


def normalize_date(value):
    if not isinstance(value,str) or _DAY.fullmatch(value) is None:
        raise CostError('Укажите календарную дату ГГГГ-ММ-ДД.')
    try:
        day=calendar_day.fromisoformat(value)
    except ValueError as exc:
        raise CostError('Такого календарного дня нет.') from exc
    if not MIN_YEAR<=day.year<=MAX_YEAR:
        raise CostError(f'Дата должна быть с {MIN_YEAR} по {MAX_YEAR} год.')
    return day.isoformat()


def normalize_currency(value):
    if not isinstance(value,str) or value not in CURRENCIES:
        raise CostError('Выберите валюту RUB, USD, EUR или GBP.')
    return value


def normalize_unit(value):
    if not isinstance(value,str) or value not in UNITS:
        raise CostError('Выберите допустимую единицу: g, kg, ml, l, pc или serving.')
    return value


def _decimal(value,label,places,limit,*,positive=False,fixed=False):
    if not isinstance(value,str) or len(value)>32 or _DECIMAL.fullmatch(value.strip()) is None:
        raise CostError(f'{label}: введите десятичное число строкой, например 0.5.')
    whole, _,fraction=value.strip().replace(',','.').partition('.')
    if len(fraction)>places:
        raise CostError(f'{label}: не более {places} знаков после точки или запятой.')
    units=int(whole)*10**places+int(fraction.ljust(places,'0'))
    number=Fraction(units,10**places)
    if number>limit or (positive and not number):
        raise CostError(f'{label}: допустимо {"положительное число" if positive else "число от нуля"} до {limit}.')
    a,b=divmod(units,10**places)
    tail=f'{b:0{places}d}'
    tail=tail if fixed else tail.rstrip('0')
    return str(a)+('.'+tail if tail else '')


def normalize_quantity(value):
    return _decimal(value,'Количество',3,MAX_QUANTITY,positive=True)


def normalize_loss(value):
    return _decimal(value,'Потери, %',2,Fraction(9999,100))


def normalize_amount(value):
    return _decimal(value,'Цена упаковки',2,MAX_AMOUNT,fixed=True)


def _pack_unit(value,dimension):
    unit=normalize_unit(value)
    if unit=='serving' or (dimension is not None and UNITS[unit][0]!=dimension):
        raise CostError('Единица упаковки должна соответствовать измерению ингредиента.')
    return unit


def _pack_values(value,unit):
    return {'packQuantity':normalize_quantity(value['packQuantity']),
            'packUnit':unit,'amount':normalize_amount(value['amount'])}


def normalize_pack(value,dimension=None):
    """Normalize a hypothetical price pack with no effective date."""
    _fields(value,('packQuantity','packUnit','amount'),'Проверьте размер и цену упаковки.')
    return _pack_values(value,_pack_unit(value['packUnit'],dimension))


def normalize_price(value,dimension=None):
    _fields(value,('effectiveDate','packQuantity','packUnit','amount'),'Проверьте дату, размер и цену упаковки.')
    unit=_pack_unit(value['packUnit'],dimension)
    return {'effectiveDate':normalize_date(value['effectiveDate']),**_pack_values(value,unit)}


def normalize_ingredient(value):
    _fields(value,('id','name','dimension','prices'),'Проверьте поля ингредиента.')
    dim=value['dimension']
    if not isinstance(dim,str) or dim not in DIMENSIONS:
        raise CostError('Выберите измерение ингредиента: масса, объём или штуки.')
    prices=[]; dates=set()
    for raw in _list(value['prices'],MAX_PRICE_PER_INGREDIENT,'Слишком много цен одного ингредиента.'):
        price=normalize_price(raw,dim)
        if price['effectiveDate'] in dates:
            raise CostError('У ингредиента уже есть цена на эту дату.')
        dates.add(price['effectiveDate'])
        prices.append(price)
    return {'id':normalize_id(value['id']),'name':normalize_name(value['name']),'dimension':dim,
            'prices':sorted(prices,key=lambda price:price['effectiveDate'])}


def normalize_recipe(value):
    _fields(value,('id','name','yieldQuantity','yieldUnit','items'),'Проверьте название, выход и состав рецепта.')
    items=[]
    for raw in _list(value['items'],MAX_ITEMS,f'В рецепте должно быть от 1 до {MAX_ITEMS} строк.',minimum=1):
        _fields(raw,('kind','refId','quantity','unit','lossPct'),'В строке нужны вид, ссылка, количество, единица и потери.')
        kind=raw['kind']
        if kind not in ('ingredient','recipe'):
            raise CostError('Строка должна ссылаться на ингредиент или подрецепт.')
        items.append({'kind':kind,'refId':normalize_id(raw['refId']),'quantity':normalize_quantity(raw['quantity']),
                      'unit':normalize_unit(raw['unit']),'lossPct':normalize_loss(raw['lossPct'])})
    return {'id':normalize_id(value['id']),'name':normalize_name(value['name']),
            'yieldQuantity':normalize_quantity(value['yieldQuantity']),'yieldUnit':normalize_unit(value['yieldUnit']),'items':items}


def _validate_graph(ingredients,recipes):
    ingredient_by_id={row['id']:row for row in ingredients}
    recipe_by_id={row['id']:row for row in recipes}
    if len(ingredient_by_id)!=len(ingredients) or len(recipe_by_id)!=len(recipes) or set(ingredient_by_id)&set(recipe_by_id):
        raise CostError('Идентификаторы ингредиентов и рецептов должны быть уникальными.')
    if sum(len(item['prices']) for item in ingredients)>MAX_PRICES:
        raise CostError(f'В одной книге допускается до {MAX_PRICES} записей цены.')
    children={}
    for recipe in recipes:
        refs=[]
        for item in recipe['items']:
            ident=item['refId']
            if item['kind']=='ingredient':
                ingredient=ingredient_by_id.get(ident)
                if ingredient is None:
                    raise CostError('Строка ссылается на отсутствующий ингредиент.')
                dimension=ingredient['dimension']
            else:
                subrecipe=recipe_by_id.get(ident)
                if subrecipe is None:
                    raise CostError('Строка ссылается на отсутствующий подрецепт.')
                dimension=UNITS[subrecipe['yieldUnit']][0]
                refs.append(ident)
            if UNITS[item['unit']][0]!=dimension:
                raise CostError('Единица строки не совпадает с измерением ингредиента или выхода подрецепта.')
        children[recipe['id']]=refs
    ranks={}; active=set()

    def rank(ident):
        if ident in active:
            raise CostError('Подрецепты образуют цикл.')
        if ident in ranks:
            return ranks[ident]
        active.add(ident)
        level=1+max((rank(child) for child in children[ident]),default=0)
        active.remove(ident)
        if level>MAX_DEPTH:
            raise CostError(f'Глубина вложенности рецептов должна быть не больше {MAX_DEPTH}.')
        ranks[ident]=level
        return level

    for ident in children:
        rank(ident)


def normalize_catalog(ingredients,recipes):
    ing=[normalize_ingredient(row) for row in _list(ingredients,MAX_INGREDIENTS,'Слишком много ингредиентов.')]
    rec=[normalize_recipe(row) for row in _list(recipes,MAX_RECIPES,'Слишком много рецептов.')]
    _validate_graph(ing,rec)
    return ing,rec


def validate_catalog(ingredients,recipes):
    """Check and return normalized lists for a coherent recipe catalog."""
    return normalize_catalog(ingredients,recipes)


def normalize_state(state):
    _fields(state,('schema','revision','currency','ingredients','recipes'),'Формат рабочей книги не поддерживается.')
    if type(state['schema']) is not int or state['schema']!=SCHEMA:
        raise CostError('Версия рабочей книги не поддерживается.')
    revision=state['revision']
    if type(revision) is not int or not 0<=revision<=MAX_REVISION:
        raise CostError('Ревизия рабочей книги должна быть целым числом.')
    currency=normalize_currency(state['currency'])
    ingredients,recipes=normalize_catalog(state['ingredients'],state['recipes'])
    return {'schema':SCHEMA,'revision':revision,'currency':currency,'ingredients':ingredients,'recipes':recipes}


def _decimal_display(amount,places,*,fixed=False):
    """Decimal half-up display with no binary conversion or Decimal context loss."""
    scale=10**places
    scaled=abs(amount.numerator)*scale
    whole,r=divmod(scaled,amount.denominator)
    whole+=2*r>=amount.denominator
    a,b=divmod(whole,scale)
    tail=f'{b:0{places}d}'
    tail=tail if fixed else tail.rstrip('0')
    sign='-' if amount<0 and (a or b) else ''
    return sign+str(a)+('.'+tail if tail else '')


def _minor_text(amount):
    return None if amount is None else _decimal_display(amount,2,fixed=True)


def _gross(item):
    return Fraction(item['quantity'])*100/(100-Fraction(item['lossPct']))


def _effective_price(ingredient,day):
    return next((entry for entry in reversed(ingredient['prices']) if entry['effectiveDate']<=day),None)


def _price_cost(gross_base,price):
    if price is None:
        return None
    pack_base=Fraction(price['packQuantity'])*UNITS[price['packUnit']][1]
    return Fraction(price['amount'])*gross_base/pack_base


def _target_selection(recipe,quantity=None,unit=None):
    yield_q,yield_unit=recipe['yieldQuantity'],recipe['yieldUnit']
    if quantity is None and unit is not None and unit!=yield_unit:
        raise CostError('Чтобы сменить единицу, укажите и целевое количество.')
    target_q=yield_q if quantity is None else normalize_quantity(quantity)
    target_unit=yield_unit if unit is None else normalize_unit(unit)
    if UNITS[target_unit][0]!=UNITS[yield_unit][0]:
        raise CostError('Целевая единица должна соответствовать измерению выхода рецепта.')
    target_scale=Fraction(target_q)*UNITS[target_unit][1]/(Fraction(yield_q)*UNITS[yield_unit][1])
    return target_q,target_unit,target_scale


def build_quote(state,recipe_id,date,quantity=None,unit=None):
    """Return a dated, exact quote breakdown without making or saving a price.

    All internal values are Fraction; totals round independently only at the
    requested scale of currency minor units. A missing leaf suppresses any
    total that depends on it. A known zero pack price is still a known cost.
    """
    workspace=normalize_state(state)
    day=normalize_date(date)
    recipe_id=normalize_id(recipe_id)
    ingredients={row['id']:row for row in workspace['ingredients']}
    recipes={row['id']:row for row in workspace['recipes']}
    root=recipes.get(recipe_id)
    if root is None:
        raise CostError('Рецепт не найден.')
    yield_q,yield_unit=root['yieldQuantity'],root['yieldUnit']
    target_q,target_unit,target_scale=_target_selection(root,quantity,unit)
    active_prices={}
    memo={}

    def recorded_price(ingredient):
        key=ingredient['id']
        if key not in active_prices:
            active_prices[key]=_effective_price(ingredient,day)
        return active_prices[key]

    def compute(ident):
        if ident in memo:
            return memo[ident]
        recipe=recipes[ident]
        exact_sum=Fraction(0); needed=set(); details=[]
        for item in recipe['items']:
            ref=item['refId']
            gross=_gross(item)
            gross_base=gross*UNITS[item['unit']][1]
            price=None
            if item['kind']=='ingredient':
                ingredient=ingredients[ref]
                name=ingredient['name']
                price=recorded_price(ingredient)
                missing={ref} if price is None else set()
                cost=_price_cost(gross_base,price)
            else:
                subrecipe=recipes[ref]
                name=subrecipe['name']
                sub_total,missing,_=compute(ref)
                yield_base=Fraction(subrecipe['yieldQuantity'])*UNITS[subrecipe['yieldUnit']][1]
                cost=None if sub_total is None else sub_total*gross_base/yield_base
            needed.update(missing)
            if cost is not None:
                exact_sum+=cost
            details.append((item,name,gross,price,cost,missing))
        outcome=(None if needed else exact_sum,needed,details)
        memo[ident]=outcome
        return outcome

    def missing_rows(keys):
        return [{'id':key,'name':ingredients[key]['name']} for key in sorted(keys)]

    total,missing,detail=compute(recipe_id)
    rows=[]
    for item,name,gross,price,cost,unpriced in detail:
        shown=_decimal_display(gross,6)
        rows.append({**item,'name':name,'grossQuantity':shown,'grossApproximate':Fraction(shown)!=gross,
                     'price':price,'batchCost':_minor_text(cost),
                     'targetCost':_minor_text(None if cost is None else cost*target_scale),
                     'missingIngredients':missing_rows(unpriced)})
    return {'recipeId':recipe_id,'recipeName':root['name'],'currency':workspace['currency'],'date':day,
            'yieldQuantity':yield_q,'yieldUnit':yield_unit,'targetQuantity':target_q,'targetUnit':target_unit,
            'batchCost':_minor_text(total),'unitCost':_minor_text(None if total is None else total/Fraction(yield_q)),
            'targetCost':_minor_text(None if total is None else total*target_scale),
            'missingIngredients':missing_rows(missing),'rows':rows}


def _csv_literal(value):
    if not isinstance(value,str):
        return value
    head=next((char for char in value if not char.isspace() and unicodedata.category(char)!='Cf'),'')
    return "'"+value if head and head in '=+-@−' else value


QUOTE_CSV_FIELDS=('scenario','rowKind','recipe','date','currency','yieldQuantity','yieldUnit','targetQuantity','targetUnit',
                  'item','quantity','unit','lossPct','grossQuantity','grossApproximate','effectiveDate','packQuantity',
                  'packUnit','packAmount','batchCost','unitCost','targetCost','missingIngredients')


def export_quotes_csv(result):
    """Write generated quote/comparison figures, with unknown costs left blank."""
    import csv
    import io

    target=io.StringIO(newline='')
    out=csv.DictWriter(target,QUOTE_CSV_FIELDS,lineterminator='\r\n')
    out.writeheader()
    for scenario,value in (('quote',result['quote']),('comparison',result.get('comparison'))):
        if value is None:
            continue
        context={'scenario':scenario,'recipe':_csv_literal(value['recipeName']),
                 **{key:value[key] for key in ('date','currency','yieldQuantity','yieldUnit','targetQuantity','targetUnit')}}
        summary={key:value[key] for key in ('batchCost','unitCost','targetCost')}
        missing='; '.join(entry['name'] for entry in value['missingIngredients'])
        out.writerow({**context,'rowKind':'summary',**summary,'missingIngredients':_csv_literal(missing)})
        for row in value['rows']:
            item={key:row[key] for key in ('quantity','unit','lossPct','grossQuantity','batchCost','targetCost')}
            price=row['price'] or {}
            selected={key:price.get(key) for key in ('effectiveDate','packQuantity','packUnit')}
            unavailable='; '.join(entry['name'] for entry in row['missingIngredients'])
            out.writerow({**context,'rowKind':row['kind'],'item':_csv_literal(row['name']),**item,**selected,
                          'packAmount':price.get('amount'),'grossApproximate':'true' if row['grossApproximate'] else 'false',
                          'missingIngredients':_csv_literal(unavailable)})
    return '\ufeff'+target.getvalue()
