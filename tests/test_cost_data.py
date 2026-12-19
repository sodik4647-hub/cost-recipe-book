"""Independent Cost Recipe Book direct validation, historical math and CSV cases."""

from copy import deepcopy
import csv
import io
import unittest

from cost_data import (CostError, build_quote, export_quotes_csv, normalize_amount, normalize_date,
                       normalize_loss, normalize_price, normalize_quantity, normalize_state)


def ident(n):
    return f'{n:032x}'


def pack(date='2026-10-01',quantity='1',unit='kg',amount='120'):
    return {'effectiveDate':date,'packQuantity':quantity,'packUnit':unit,'amount':amount}


def ingredient(i,name,dimension,prices=()):
    return {'id':ident(i),'name':name,'dimension':dimension,'prices':list(prices)}


def line(i,quantity,unit,loss='0',kind='ingredient'):
    return {'kind':kind,'refId':ident(i),'quantity':quantity,'unit':unit,'lossPct':loss}


def recipe(i,name,qty='1',unit='serving',items=()):
    return {'id':ident(i),'name':name,'yieldQuantity':qty,'yieldUnit':unit,'items':list(items)}


def workspace(ingredients,recipes,currency='RUB'):
    return {'schema':1,'revision':0,'currency':currency,'ingredients':list(ingredients),'recipes':list(recipes)}


def demonstration():
    return workspace([
        ingredient(1,'Мука демо','mass',[pack('2026-10-20',amount='150.00'),pack('2026-10-01',amount='120,00')]),
        ingredient(2,'Сливки демо','volume',[pack(unit='l',amount='250.00')]),
        ingredient(3,'Без цены','count'),
        ingredient(4,'Образец бесплатно','count',[pack(quantity='2',unit='pc',amount='0')]),
    ],[
        recipe(21,'Основа',qty='4',items=[line(1,'200','g'),line(2,'190','ml','5')]),
        recipe(22,'Половина порции',items=[line(21,'0.5','serving',kind='recipe')]),
        recipe(23,'С примесью без цены',items=[line(22,'1','serving',kind='recipe'),line(3,'1','pc'),line(4,'1','pc')]),
    ])


class DecimalAndGraphCases(unittest.TestCase):
    def test_strict_decimal_and_bounds_allow_exact_known_zero(self):
        self.assertEqual(normalize_quantity(' 001,250 '),'1.25')
        self.assertEqual(normalize_quantity('0.001'),'0.001')
        self.assertEqual(normalize_quantity('1000000.000'),'1000000')
        self.assertEqual(normalize_loss('99,99'),'99.99')
        self.assertEqual(normalize_amount('0'),'0.00')
        self.assertEqual(normalize_amount('10000000'),'10000000.00')
        self.assertEqual(normalize_date('2024-02-29'),'2024-02-29')
        for invalid in (None,True,1,1.0,'0','-0.1','+1','1e3','1.0001','1 000','1.00,9','.5','1.', '∞','1000000.001'):
            with self.subTest(value=invalid),self.assertRaises(CostError):
                normalize_quantity(invalid)
        for invalid in ('100','-0.01','99.999',1.0):
            with self.subTest(loss=invalid),self.assertRaises(CostError):
                normalize_loss(invalid)
        for invalid in ('-0.01','10000000.01','0.001',0):
            with self.subTest(amount=invalid),self.assertRaises(CostError):
                normalize_amount(invalid)
        for invalid in ('1999-12-31','2100-01-01','2026-02-29','2026-W48-1','2026-12-31T00:00'):
            with self.subTest(day=invalid),self.assertRaises(CostError):
                normalize_date(invalid)
        with self.assertRaises(CostError):
            normalize_price(pack(unit='serving'))

    def test_invalid_dimension_orphan_duplicate_history_and_cycle(self):
        before=demonstration()
        for fault in ('old_price_duplicate','pack_dimension','line_dimension','orphan','self','indirect','pc_serving','duplicate_catalogue_id'):
            data=deepcopy(before)
            with self.subTest(fault=fault):
                if fault=='old_price_duplicate':
                    data['ingredients'][0]['prices'].append(pack('2026-10-01',amount='111.00'))
                elif fault=='pack_dimension':
                    data['ingredients'][0]['prices'][0]['packUnit']='ml'
                elif fault=='line_dimension':
                    data['recipes'][0]['items'][0]['unit']='ml'
                elif fault=='orphan':
                    data['recipes'][0]['items'][0]['refId']=ident(600)
                elif fault=='self':
                    data['recipes'][0]['items']=[line(21,'1','serving',kind='recipe')]
                elif fault=='indirect':
                    data['recipes'][0]['items']=[line(22,'1','serving',kind='recipe')]
                elif fault=='pc_serving':
                    data['recipes'][1]['items'][0]['unit']='pc'
                else:
                    data['recipes'][0]['id']=data['ingredients'][0]['id']
                with self.assertRaises(CostError):
                    normalize_state(data)
        with self.assertRaises(CostError):
            build_quote(before,ident(21),'2026-10-15','1','pc')
        with self.assertRaises(CostError):
            build_quote(before,ident(1),'2026-10-15','1','serving')

    def test_depth_10_allowed_and_structural_bound_is_global_not_view_local(self):
        chain=[recipe(40+i,f'Шаг {i}',items=[line(1,'1','pc') if i==0 else line(39+i,'1','serving',kind='recipe')]) for i in range(10)]
        data=workspace([ingredient(1,'Поштучный образец','count',[pack(quantity='1',unit='pc',amount='1')])],chain)
        self.assertEqual(build_quote(data,ident(49),'2026-10-15')['batchCost'],'1.00')
        data['recipes'].append(recipe(50,'Глубина 11',items=[line(49,'1','serving',kind='recipe')]))
        with self.assertRaises(CostError):
            build_quote(data,ident(40),'2026-10-15')


class ExactQuoteCases(unittest.TestCase):
    def test_historical_pack_conversions_loss_and_target_use_exact_cents(self):
        data=demonstration()
        original=deepcopy(data)
        before=build_quote(data,ident(21),'2026-10-15','0.5','serving')
        after=build_quote(data,ident(21),'2026-10-20','0.5','serving')
        self.assertEqual((before['batchCost'],before['unitCost'],before['targetCost']),('74.00','18.50','9.25'))
        self.assertEqual((after['batchCost'],after['unitCost'],after['targetCost']),('80.00','20.00','10.00'))
        self.assertEqual(before['rows'][0]['price']['effectiveDate'],'2026-10-01')
        self.assertEqual(after['rows'][0]['price']['effectiveDate'],'2026-10-20')
        self.assertEqual((before['rows'][1]['quantity'],before['rows'][1]['grossQuantity']),('190','200'))
        self.assertFalse(before['rows'][1]['grossApproximate'])
        self.assertEqual(before['rows'][1]['batchCost'],'50.00')
        derived=build_quote(data,ident(22),'2026-10-15','1','serving')
        self.assertEqual(derived['batchCost'],'9.25')
        self.assertIsNone(derived['rows'][0]['price'])
        self.assertEqual(data,original)

    def test_round_once_in_diamond_half_tie_and_nonterminating_gross_display(self):
        data=workspace([ingredient(1,'Одна деталь','count',[pack(quantity='3',unit='pc',amount='0.01')]),
                        ingredient(2,'Парная деталь','count',[pack(quantity='2',unit='pc',amount='0.01')])],[
            recipe(31,'Маленькая часть',items=[line(1,'1','pc')]),
            recipe(32,'Сборка',items=[line(31,'1','serving',kind='recipe'),line(31,'1','serving',kind='recipe')]),
            recipe(33,'Половина цента',items=[line(2,'1','pc')]),
            recipe(34,'Неокруглённые потери',items=[line(2,'1','pc','30')]),
        ])
        root=build_quote(data,ident(32),'2026-10-15','0.5','serving')
        self.assertEqual([row['batchCost'] for row in root['rows']],['0.00','0.00'])
        self.assertEqual((root['batchCost'],root['targetCost']),('0.01','0.00'))
        self.assertEqual(build_quote(data,ident(33),'2026-10-15')['batchCost'],'0.01')
        gross=build_quote(data,ident(34),'2026-10-15')['rows'][0]
        self.assertEqual(gross['grossQuantity'],'1.428571')
        self.assertTrue(gross['grossApproximate'])

    def test_missing_is_null_in_entire_dependent_graph_and_zero_is_known(self):
        data=demonstration()
        incomplete=build_quote(data,ident(23),'2026-10-15')
        self.assertIsNone(incomplete['batchCost'])
        self.assertIsNone(incomplete['targetCost'])
        self.assertEqual(incomplete['missingIngredients'],[{'id':ident(3),'name':'Без цены'}])
        self.assertEqual([row['batchCost'] for row in incomplete['rows']],['9.25',None,'0.00'])
        self.assertEqual(incomplete['rows'][2]['price']['amount'],'0.00')
        old=build_quote(data,ident(23),'2026-09-30')
        self.assertTrue(all(row['batchCost'] is None for row in old['rows']))
        self.assertEqual([x['id'] for x in old['rows'][0]['missingIngredients']],[ident(1),ident(2)])
        self.assertEqual([x['id'] for x in old['missingIngredients']],[ident(x) for x in (1,2,3,4)])

    def test_target_units_convert_within_recipe_yield_not_across_dimensions(self):
        data=workspace([ingredient(1,'Сухой образец','mass',[pack(amount='20')])],
                       [recipe(21,'Гранулы','2','kg',[line(1,'1','kg')])],currency='GBP')
        quote=build_quote(data,ident(21),'2026-10-15','400','g')
        self.assertEqual((quote['batchCost'],quote['unitCost'],quote['targetCost'],quote['targetUnit']),('20.00','10.00','4.00','g'))
        with self.assertRaises(CostError):
            build_quote(data,ident(21),'2026-10-15','400','ml')

    def test_csv_distinct_scope_unknown_empty_and_formula_literal_fields(self):
        data=demonstration()
        data['recipes'][-1]['name']='\u200b=Локальный демо рецепт'
        data['ingredients'][2]['name']='-Неизвестный образец, оттенок'
        unknown=build_quote(data,ident(23),'2026-10-15')
        known=build_quote(data,ident(22),'2026-10-15','0.5','serving')
        raw=export_quotes_csv({'quote':unknown,'comparison':known})
        self.assertTrue(raw.startswith('\ufeff'))
        self.assertTrue(raw.endswith('\r\n'))
        records=list(csv.DictReader(io.StringIO(raw[1:])))
        base,alternate=[row for row in records if row['rowKind']=='summary']
        self.assertEqual((base['scenario'],base['recipe'],base['targetCost']),('quote',"'\u200b=Локальный демо рецепт",''))
        self.assertEqual(base['missingIngredients'],"'-Неизвестный образец, оттенок")
        self.assertEqual((alternate['scenario'],alternate['targetCost']),('comparison','4.63'))
        self.assertNotIn(ident(23),raw)
        self.assertTrue(all('supplier' not in row and 'id' not in row for row in records))
