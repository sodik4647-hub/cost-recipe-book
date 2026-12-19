"""Independent exact two-date price attribution checks on current recipe shape."""

from copy import deepcopy
import csv
from decimal import Decimal as D, ROUND_HALF_UP, localcontext
import io
import json
import random
import unittest

from cost_data import CostError, build_quote, normalize_state
from cost_history import HISTORY_CSV_FIELDS, build_history, export_history_csv
from crb_acceptance import BookCase
from test_cost_data import demonstration, ident, ingredient, line, pack, recipe, workspace


def history(state,i=21,earlier='2026-10-15',later='2026-10-20',qty='0.5',unit='serving'):
    return build_history(state,ident(i),earlier,later,qty,unit)


class HistoricalCostData(unittest.TestCase):
    def test_exact_components_and_nested_same_half_yield(self):
        data=demonstration()
        original=deepcopy(data)
        earlier=history(data)
        self.assertEqual((earlier['fromCost'],earlier['toCost'],earlier['delta']),('9.25','10.00','0.75'))
        flour,cream=earlier['rows']
        self.assertEqual((flour['grossQuantity'],flour['grossUnit'],flour['status'],flour['fromCost'],flour['toCost'],flour['delta']),
                         ('25','g','superseded','3.00','3.75','0.75'))
        self.assertEqual((cream['grossQuantity'],cream['grossUnit'],cream['status'],cream['fromCost'],cream['toCost'],cream['delta']),
                         ('25','ml','unchanged','6.25','6.25','0.00'))
        nested=history(data,i=22,qty='1')
        self.assertEqual(nested['rows'],earlier['rows'])
        self.assertEqual(data,original)
        # Today's recipe composition is used at both dates, no implied earlier recipe version.
        changed=deepcopy(data)
        changed['recipes'][0]['items'][0]['quantity']='400'
        changed_history=history(changed)
        self.assertEqual((changed_history['fromCost'],changed_history['toCost']),('12.25','13.75'))
        self.assertEqual(changed_history['rows'][0]['grossQuantity'],'50')

    def test_first_explicit_zero_and_never_quoted_targets_keep_unknown_null(self):
        data=demonstration()
        data['recipes'].append(recipe(27,'Бесплатный тест',items=[line(4,'1','pc')]))
        no_old=history(data,i=27,earlier='2026-09-30',later='2026-10-15',qty='1')
        self.assertEqual((no_old['fromCost'],no_old['toCost'],no_old['delta']),(None,'0.00',None))
        self.assertEqual(no_old['rows'][0]['status'],'new_price')
        self.assertEqual(no_old['rows'][0]['toPrice']['amount'],'0.00')
        self.assertEqual(no_old['fromMissingIngredients'],[{'id':ident(4),'name':'Образец бесплатно'}])
        both=history(data,i=23,qty='1')
        self.assertEqual((both['fromCost'],both['toCost'],both['delta']),(None,None,None))
        missing=next(row for row in both['rows'] if row['id']==ident(3))
        self.assertEqual((missing['status'],missing['fromCost'],missing['toCost'],missing['delta']),('no_price',None,None,None))

    def test_pack_replacements_are_visible_but_signed_delta_is_exact_before_rounding(self):
        data=workspace([
            ingredient(1,'Доля цента','count',[pack('2026-10-01','2','pc','0.01'),pack('2026-10-20','2.5','pc','0.01')]),
            ingredient(2,'Эквивалентная тара','mass',[pack('2026-10-01','1','kg','120'),pack('2026-10-20','1000','g','120')]),
        ],[recipe(21,'Смешанная проба',items=[line(1,'1','pc'),line(2,'100','g')])])
        a=history(data,qty='1')
        self.assertEqual((a['fromCost'],a['toCost'],a['delta']),('12.01','12.00','0.00'))
        self.assertEqual((a['rows'][0]['fromCost'],a['rows'][0]['toCost'],a['rows'][0]['delta']),('0.01','0.00','0.00'))
        self.assertEqual(a['rows'][1]['status'],'superseded')
        self.assertEqual(a['rows'][1]['delta'],'0.00')
        self.assertNotEqual(a['rows'][1]['fromPrice']['packUnit'],a['rows'][1]['toPrice']['packUnit'])
        data['ingredients'][0]['prices'][-1]['amount']='0'
        signed=history(data,qty='1')
        self.assertEqual(signed['delta'],'-0.01')  # exact −0.005 tie, signed HALF_UP

    def test_strict_dates_scope_and_formula_safe_csv(self):
        data=demonstration()
        for earlier,later,qty,unit in (('2026-10-15','2026-10-15','1','serving'),
                                      ('2026-10-16','2026-10-15','1','serving'),
                                      ('2026-02-29','2026-10-15','1','serving'),
                                      ('2026-10-01','2026-10-15',None,'serving'),
                                      ('2026-10-01','2026-10-15','1','pc')):
            with self.subTest(earlier=earlier,later=later,qty=qty,unit=unit),self.assertRaises(CostError):
                history(data,earlier=earlier,later=later,qty=qty,unit=unit)
        data['recipes'][-1]['name']='\u200b=Локальная формула'
        data['ingredients'][2]['name']='-Неизвестный образец'
        content=export_history_csv(history(data,i=23,qty='1'))
        self.assertTrue(content.startswith('\ufeff'))
        rows=list(csv.DictReader(io.StringIO(content[1:])))
        self.assertEqual(tuple(rows[0]),HISTORY_CSV_FIELDS)
        self.assertEqual((rows[0]['status'],rows[0]['recipe'],rows[0]['delta']),('unknown',"'\u200b=Локальная формула",''))
        missing=next(row for row in rows if row['status']=='no_price')
        self.assertEqual((missing['ingredient'],missing['fromCost'],missing['toCost']),("'-Неизвестный образец",'',''))
        self.assertNotIn(ident(3),content)


class DatedGrossOracle(unittest.TestCase):
    def test_closed_form_diamond_allocation_before_and_after(self):
        rng=random.Random(631083)
        for i in range(96):
            with localcontext() as ctx:
                ctx.prec=96
                first=int(rng.randint(10,10000)); later=int(rng.randint(10,10000)); second=int(rng.randint(20,8000))
                net=D(rng.randint(12,450))/100
                portions=D(rng.randint(25,112))/100
                second_net=D(rng.randint(35,375))/100
                q=D(rng.randint(36,212))/100
                data=workspace([
                    ingredient(1,'Мучная проба','mass',[pack('2026-10-01','1','kg',str(D(first)/100)),
                                                       pack('2026-10-20','500','g',str(D(later)/100))]),
                    ingredient(2,'Жидкая проба','volume',[pack('2026-10-01','1','l',str(D(second)/100))]),
                ],[
                    recipe(21,'Крошка','3',items=[line(1,str(net),'kg','7.31')]),
                    recipe(22,'Смесь','2',items=[line(21,str(portions),'serving','6.22',kind='recipe'),
                                               line(2,str(second_net),'l','12.75')]),
                    recipe(23,'Корж','4',items=[line(22,'1.25','serving','5.13',kind='recipe'),
                                               line(21,'0.5','serving',kind='recipe')]),
                ])
                root_scale=q/4
                via_mixture=D('1.25')/(2*D('.9487'))
                mass=net*1000/D('.9269')*(via_mixture*portions/(3*D('.9378'))+D('.5')/3)*root_scale
                volume=(second_net*1000/D('.8725'))*via_mixture*root_scale
                old_cost=mass*D(first)/100000+volume*D(second)/100000
                new_cost=mass*D(later)/50000+volume*D(second)/100000
                expected=tuple(format(x.quantize(D('0.01'),rounding=ROUND_HALF_UP),'f') for x in (old_cost,new_cost,new_cost-old_cost))
                actual=history(data,i=23,qty=str(q))
                with self.subTest(case=i):
                    self.assertEqual(tuple(actual[key] for key in ('fromCost','toCost','delta')),expected)
                    quantities=[format(x.quantize(D('0.000001'),rounding=ROUND_HALF_UP),'f').rstrip('0').rstrip('.') for x in (mass,volume)]
                    self.assertEqual([x['grossQuantity'] for x in actual['rows']],quantities)
                    self.assertEqual([x['grossUnit'] for x in actual['rows']],['g','ml'])
                    self.assertEqual(actual['fromCost'],build_quote(data,ident(23),'2026-10-15',str(q),'serving')['targetCost'])
                    self.assertEqual(actual['toCost'],build_quote(data,ident(23),'2026-10-20',str(q),'serving')['targetCost'])


class HistoricalCostTransport(BookCase):
    def load_demo(self,data):
        data['revision']=23
        self.book.stop()
        original=(json.dumps(normalize_state(data),ensure_ascii=False,indent=3)+'\n').encode()
        self.book.path.write_bytes(original)
        self.book.start()
        fields={'revision':23,'recipeId':ident(22),'fromDate':'2026-10-15',
                'toDate':'2026-10-20','quantity':'1','unit':'serving'}
        return fields,self.book.saved()

    def test_dates_are_read_only_including_csv_and_stale_scope_after_recipe_edit(self):
        fields,checkpoint=self.load_demo(demonstration())
        both=self.json('POST','/api/quote/history',fields)
        self.assertEqual(set(both),{'revision','history'})
        self.assertEqual(both['revision'],23)
        first=both['history']
        self.assertEqual(tuple(first[key] for key in ('fromCost','toCost','delta')),('9.25','10.00','0.75'))
        self.assertEqual([x['grossUnit'] for x in first['rows']],['g','ml'])
        download=self.http('POST','/api/quote/history',{**fields,'format':'csv'})
        self.assertIn('cost-recipe-price-history.csv',download.headers['content-disposition'])
        parsed=list(csv.DictReader(io.StringIO(download.body.decode('utf-8-sig'))))
        self.assertEqual(parsed[0]['delta'],'0.75')
        self.assertEqual(self.book.saved(),checkpoint)
        self.book.stop(); self.book.start()
        self.assertEqual(self.json('POST','/api/quote/history',fields),both)
        self.assertEqual(self.book.saved(),checkpoint)
        updated=self.change('PATCH','/api/recipes',id=ident(22),name='Порция сегодня',yieldQuantity='1',
                            yieldUnit='serving',items=[line(21,'1','serving',kind='recipe')])
        self.assertEqual(updated['revision'],24)
        post_edit=self.book.saved()
        for options in (fields,{**fields,'format':'csv'}):
            self.assertEqual(self.json('POST','/api/quote/history',options,expected=409)['error'],'stale')
        fresh=self.json('POST','/api/quote/history',{**fields,'revision':24})['history']
        self.assertEqual((fresh['recipeName'],fresh['fromCost'],fresh['toCost'],fresh['delta']),
                         ('Порция сегодня','18.50','20.00','1.50'))
        self.assertEqual(self.book.saved(),post_edit)

    def test_missing_dates_and_incompatible_targets_do_not_touch_state_or_report_zero(self):
        data=demonstration()
        data['recipes'].append(recipe(27,'Бесплатная крошка',items=[line(4,'1','pc')]))
        fields,checkpoint=self.load_demo(data)
        fields={**fields,'recipeId':ident(27),'fromDate':'2026-09-30','toDate':'2026-10-01'}
        first=self.json('POST','/api/quote/history',fields)['history']
        self.assertEqual((first['fromCost'],first['toCost'],first['delta']),(None,'0.00',None))
        self.assertEqual(first['rows'][0]['status'],'new_price')
        response=self.http('POST','/api/quote/history',{**fields,'format':'csv'})
        summary=next(csv.DictReader(io.StringIO(response.body.decode('utf-8-sig'))))
        self.assertEqual(tuple(summary[key] for key in ('status','fromCost','toCost','delta')),('unknown','','0.00',''))
        for options in ({'fromDate':'2026-10-02'}, {'fromDate':'2026-10-01'}, {'toDate':'2026-02-29'},
                        {'unit':'pc'}, {'quantity':1}, {'format':'txt'}, {'other':'no'}):
            with self.subTest(case=options):
                self.json('POST','/api/quote/history',{**fields,**options},expected=400)
        self.assertEqual(self.book.saved(),checkpoint)
