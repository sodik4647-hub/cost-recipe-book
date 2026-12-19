"""One audited catalog transaction at a time; historical prices never update."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import hmac
import json
import re
from secrets import token_bytes
from threading import RLock
from uuid import uuid4

from cost_data import (SCHEMA,MAX_REVISION,CostError,normalize_currency,normalize_id,
                       normalize_price,normalize_state)
from cost_price_import import MAX_IMPORT_BYTES,build_import
from recipe_disk import RecipeDisk

IMPORT_TOKEN=re.compile(r'[0-9a-f]{64}',re.ASCII)


class Conflict(RuntimeError):
    def __init__(self,code,message):
        super().__init__(message)
        self.code=code


def _pairs(pairs):
    output={}
    for key,value in pairs:
        if key in output:
            raise ValueError('Repeated JSON field')
        output[key]=value
    return output


def _integer(text):
    if len(text)>17:
        raise ValueError('Invalid JSON integer size')
    return int(text)


def _not_supported(_value):
    raise ValueError('Floating-point JSON values are not supported')


def parse_json(raw):
    return json.loads(raw.decode('utf-8'),object_pairs_hook=_pairs,parse_int=_integer,
                      parse_float=_not_supported,parse_constant=_not_supported)


def json_bytes(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':'),sort_keys=True).encode('utf-8')+b'\n'


def decode_snapshot(raw):
    try:
        state=parse_json(raw)
    except (ValueError,RecursionError) as exc:
        raise CostError('Не удалось прочитать рабочий JSON.') from exc
    return normalize_state(state)


def initial_state():
    return {'schema':SCHEMA,'revision':0,'currency':'RUB','ingredients':[],'recipes':[]}


def about(state):
    return {'schema':state['schema'],'revision':state['revision'],'currency':state['currency'],
            'ingredientCount':len(state['ingredients']),'recipeCount':len(state['recipes']),
            'priceCount':sum(len(ingredient['prices']) for ingredient in state['ingredients'])}


def _record(state,group,ident):
    key=normalize_id(ident)
    for index,row in enumerate(state[group]):
        if row['id']==key:
            return index,row
    raise CostError('Указанная запись отсутствует в рабочей книге.')


def _id_for(state):
    known={row['id'] for group in ('ingredients','recipes') for row in state[group]}
    while True:
        value=uuid4().hex
        if value not in known:return value


class RecipeStore:
    def __init__(self,path):
        self.guard=RLock()
        self._import_secret=token_bytes(32)
        self.disk=RecipeDisk(path)
        try:
            raw=self.disk.current()
            self.state=initial_state() if raw is None else decode_snapshot(raw)
        except BaseException:
            self.disk.close()
            raise

    def close(self):
        with self.guard:
            self.disk.close()

    def _expect(self,revision):
        if type(revision) is not int or not 0<=revision<=MAX_REVISION:
            raise CostError('Ревизия рабочей книги должна быть целым числом.')
        if revision!=self.state['revision']:
            raise Conflict('stale','Данные изменились. Обновите рабочую книгу и проверьте действие заново.')

    def current(self):
        with self.guard:
            return deepcopy(self.state)

    def _apply(self,revision,change):
        with self.guard:
            self._expect(revision)
            draft=deepcopy(self.state)
            change(draft)
            valid=normalize_state(draft)
            if valid==self.state:
                return deepcopy(self.state)
            if revision==MAX_REVISION:
                raise CostError('Достигнут предел ревизий рабочей книги.')
            valid['revision']=revision+1
            self.disk.write(json_bytes(valid))
            self.state=valid
            return deepcopy(valid)

    def settings(self,revision,currency):
        def change(state):
            selected=normalize_currency(currency)
            if selected!=state['currency'] and any(row['prices'] for row in state['ingredients']):
                raise Conflict('currency_locked','Валюта закреплена первой записью цены; пересчёт валют не выполняется.')
            state['currency']=selected
        return self._apply(revision,change)

    def add_ingredient(self,revision,name,dimension):
        def change(state):
            state['ingredients'].append({'id':_id_for(state),'name':name,'dimension':dimension,'prices':[]})
        return self._apply(revision,change)

    def rename_ingredient(self,revision,id,name):
        def change(state):
            _,row=_record(state,'ingredients',id)
            row['name']=name
        return self._apply(revision,change)

    def add_price(self,revision,ingredientId,**price):
        def change(state):
            _,ingredient=_record(state,'ingredients',ingredientId)
            valid=normalize_price(price,ingredient['dimension'])
            for previous in ingredient['prices']:
                if previous['effectiveDate']!=valid['effectiveDate']:
                    continue
                if previous==valid:return
                raise Conflict('price_conflict','На эту дату уже записана другая цена. Сохраните новую цену с новой датой.')
            ingredient['prices'].append(valid)
        return self._apply(revision,change)

    def add_recipe(self,revision,**recipe):
        def change(state):
            state['recipes'].append({'id':_id_for(state),**recipe})
        return self._apply(revision,change)

    def revise_recipe(self,revision,id,**recipe):
        def change(state):
            position,existing=_record(state,'recipes',id)
            state['recipes'][position]={'id':existing['id'],**recipe}
        return self._apply(revision,change)

    def quote(self,revision,recipeId,date,quantity,unit,compare=None):
        from cost_data import build_quote

        with self.guard:
            self._expect(revision)
            frozen=deepcopy(self.state)
        if not isinstance(quantity,str) or not isinstance(unit,str):
            raise CostError('Для расчёта нужны количество строкой и единица.')
        if compare is not None and (not isinstance(compare,dict) or compare.keys()!={'quantity','unit'}):
            raise CostError('Для сравнения нужны количество и единица.')
        if compare is not None and any(not isinstance(value,str) for value in compare.values()):
            raise CostError('Для сравнения нужны количество строкой и единица.')
        result=build_quote(frozen,recipeId,date,quantity,unit)
        alternative=None if compare is None else build_quote(frozen,recipeId,date,compare['quantity'],compare['unit'])
        return {'revision':revision,'quote':result,'comparison':alternative}

    def price_history(self,revision,recipeId,fromDate,toDate,quantity,unit):
        from cost_history import build_history

        with self.guard:
            self._expect(revision)
            frozen=deepcopy(self.state)
        if not isinstance(quantity,str) or not isinstance(unit,str):
            raise CostError('Для сравнения дат нужны количество строкой и единица.')
        history=build_history(frozen,recipeId,fromDate,toDate,quantity,unit)
        return {'revision':revision,'history':history}

    def price_scenario(self,revision,recipeId,date,quantity,unit,proposal):
        from cost_scenario import build_scenario

        with self.guard:
            self._expect(revision)
            frozen=deepcopy(self.state)
        if (not isinstance(quantity,str) or not isinstance(unit,str) or not isinstance(proposal,dict)
                or proposal.keys()!={'ingredientId','packQuantity','packUnit','amount'}):
            raise CostError('Укажите количество, единицу и одну гипотетическую упаковку.')
        scenario=build_scenario(frozen,recipeId,date,quantity,unit,proposal)
        return {'revision':revision,'scenario':scenario}

    def prep_report(self,revision,date,recipes):
        from cost_prep import build_prep

        with self.guard:
            self._expect(revision)
            frozen=deepcopy(self.state)
        return {'revision':revision,'prep':build_prep(frozen,date,recipes)}

    def _import_receipt(self,revision,csv_text):
        if not isinstance(csv_text,str) or len(csv_text)>MAX_IMPORT_BYTES:
            raise CostError('CSV должен быть текстом UTF-8 не больше 256 КиБ.')
        try:
            raw=csv_text.encode('utf-8')
        except UnicodeError as exc:
            raise CostError('CSV должен быть корректным UTF-8.') from exc
        if len(raw)>MAX_IMPORT_BYTES:
            raise CostError('CSV должен быть текстом UTF-8 не больше 256 КиБ.')
        scope=f'cost-recipe-price-import-v1\x00{revision}\x00'.encode('ascii')
        return hmac.new(self._import_secret,scope+raw,sha256).hexdigest()

    def preview_price_import(self,revision,csv):
        with self.guard:
            self._expect(revision)
            frozen=deepcopy(self.state)
        receipt=self._import_receipt(revision,csv)
        preview,_=build_import(frozen,csv)
        return {'revision':revision,'preview':{**preview,'token':receipt if preview['canApply'] else None}}

    def apply_price_import(self,revision,csv,token):
        with self.guard:
            self._expect(revision)
            receipt=self._import_receipt(revision,csv)
            if (not isinstance(token,str) or IMPORT_TOKEN.fullmatch(token) is None or
                    not hmac.compare_digest(token,receipt)):
                raise Conflict('preflight','CSV изменился или проверка устарела. Проверьте этот файл заново.')
            preview,additions=build_import(self.state,csv)
            if not preview['canApply'] or not additions:
                raise Conflict('preflight','Вставка не проверена или не содержит допустимых новых цен.')

            def change(draft):
                by_id={row['id']:row for row in draft['ingredients']}
                for item in additions:
                    by_id[item['ingredientId']]['prices'].append(item['price'])

            committed=self._apply(revision,change)
            return {'revision':committed['revision'],'state':committed,
                    'report':{'inserted':len(additions),'duplicates':preview['duplicateCount']}}

    def backup(self):
        with self.guard:
            return json_bytes(self.state)
