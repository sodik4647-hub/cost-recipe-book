"""Bounded local CSV price import plan; never writes or resolves real suppliers."""

from __future__ import annotations

from collections import Counter, defaultdict
import csv
import io

from cost_data import (CostError, MAX_PRICE_PER_INGREDIENT, MAX_PRICES, normalize_id, normalize_price,
                       normalize_state)

PRICE_IMPORT_FIELDS=('ingredientId','effectiveDate','packQuantity','packUnit','amount')
MAX_IMPORT_BYTES=256*1024
MAX_IMPORT_ROWS=250


def _csv_rows(csv_text):
    if not isinstance(csv_text,str):
        raise CostError('CSV должен быть текстом UTF-8.')
    try:
        size=len(csv_text.encode('utf-8'))
    except UnicodeEncodeError as exc:
        raise CostError('CSV должен быть текстом UTF-8.') from exc
    if size>MAX_IMPORT_BYTES:
        raise CostError('CSV должен быть не больше 256 КиБ.')
    if '\x00' in csv_text:
        raise CostError('CSV не должен содержать нулевые символы.')
    if csv_text.startswith('\ufeff'):
        csv_text=csv_text[1:]
    reader=csv.reader(io.StringIO(csv_text,newline=''),strict=True)
    try:
        header=next(reader, None)
        if header is None or tuple(header)!=PRICE_IMPORT_FIELDS:
            raise CostError('Нужны ровно столбцы ingredientId,effectiveDate,packQuantity,packUnit,amount в этом порядке.')
        count=0
        while True:
            row_number=reader.line_num+1
            values=next(reader,None)
            if values is None:
                break
            count+=1
            if count>MAX_IMPORT_ROWS:
                raise CostError('В одном CSV допускается не больше 250 строк с ценами.')
            yield row_number, values
    except csv.Error as exc:
        raise CostError('CSV не разобран: проверьте разделители и кавычки.') from exc


def build_import(state,csv_text):
    """Return preview and proposed append-only price records, no writes.

    Classification uses existing immutable ingredient IDs and exact normalized
    date+pack entries. Ambiguous new date groups never choose a first winner.
    Raw untrusted cells are not repeated back through diagnostics.
    """
    current=normalize_state(state)
    ingredients={item['id']:item for item in current['ingredients']}
    prices={item['id']:{price['effectiveDate']:price for price in item['prices']} for item in current['ingredients']}
    parsed=[]; new_groups=defaultdict(list)
    for number, values in _csv_rows(csv_text):
        item={'rowNumber':number,'ingredientId':None,'ingredientName':None,'record':None,'status':'invalid','message':''}
        parsed.append(item)
        if len(values)!=len(PRICE_IMPORT_FIELDS):
            item['message']='В строке должно быть ровно пять полей.'
            continue
        keys=dict(zip(PRICE_IMPORT_FIELDS,values))
        try:
            ident=normalize_id(keys.pop('ingredientId'))
            ingredient=ingredients.get(ident)
            if ingredient is None:
                raise CostError('Ингредиент с таким ID не найден в этой книге.')
            item.update(ingredientId=ident,ingredientName=ingredient['name'])
            price=normalize_price(keys,ingredient['dimension'])
        except CostError as exc:
            item['message']=str(exc)
            continue
        item['record']=price
        day=price['effectiveDate']
        same_day=prices[ident].get(day)
        if same_day is None:
            new_groups[(ident,day)].append(item)
        elif same_day==price:
            item.update(status='duplicate',message='Такая цена уже есть в книге.')
        else:
            item.update(status='conflict',message='На эту дату уже записана другая цена. Запись остаётся без изменений.')

    for group in new_groups.values():
        first=group[0]
        if any(item['record']!=first['record'] for item in group[1:]):
            for item in group:
                item.update(status='conflict',message='В CSV есть разные цены для одного ингредиента на одну дату.')
        else:
            first.update(status='new',message='Новая цена на указанную дату.')
            for copy in group[1:]:
                copy.update(status='duplicate',message='Та же цена уже указана в этом CSV.')

    additions=[{'ingredientId':item['ingredientId'],'price':item['record']} for item in parsed if item['status']=='new']
    counts=Counter(item['status'] for item in parsed)
    incoming=Counter(item['ingredientId'] for item in additions)
    errors=[]
    if not parsed:
        errors.append('В CSV нет строк с ценами.')
    if any(len(prices[ident])+count>MAX_PRICE_PER_INGREDIENT for ident,count in incoming.items()):
        errors.append('После импорта для одного или нескольких ингредиентов будет больше 100 записей цены.')
    if sum(map(len,prices.values()))+len(additions)>MAX_PRICES:
        errors.append('После импорта в книге будет больше 4000 записей цены.')
    can_apply=bool(additions and not errors and not counts['invalid'] and not counts['conflict'])
    preview={'total':len(parsed),'newCount':counts['new'],'duplicateCount':counts['duplicate'],
             'conflictCount':counts['conflict'],'invalidCount':counts['invalid'],'canApply':can_apply,
             'errors':errors,'rows':parsed}
    return preview, additions
