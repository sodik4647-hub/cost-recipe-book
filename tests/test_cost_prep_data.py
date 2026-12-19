"""Independent exact numeric and scope checks for a multi-recipe prep list."""

from copy import deepcopy
import csv
from decimal import Decimal as D, ROUND_HALF_UP, localcontext
import io
import json
import random
import unittest

from cost_data import CostError, build_quote, normalize_state
from cost_prep import PREP_CSV_FIELDS, build_prep, export_prep_csv
from crb_acceptance import BookCase
from test_cost_data import demonstration, ident, ingredient, line, pack, recipe, workspace


def goal(i,q='1',u='serving'):
    return {'recipeId':ident(i),'quantity':q,'unit':u}


def quant(value,places):
    return format(value.quantize(D('1').scaleb(-places),rounding=ROUND_HALF_UP),'f')


class PrepData(unittest.TestCase):
    def test_selected_order_mixed_targets_cross_repeated_subrecipe_after_losses(self):
        data=demonstration()
        data['recipes'].append(recipe(27,'Жидкая основа','2','l',[line(1,'500','g')]))
        original=deepcopy(data)
        prep=build_prep(data,'2026-10-15',[goal(22,'2'),goal(27,'500','ml'),goal(21)])
        self.assertEqual(prep['date'],'2026-10-15')
        self.assertEqual((prep['recipeCount'],prep['ingredientCount'],prep['total']),(3,2,'52.00'))
        self.assertEqual([x['recipeId'] for x in prep['recipes']],[ident(22),ident(27),ident(21)])
        self.assertEqual([x['targetCost'] for x in prep['recipes']],['18.50','15.00','18.50'])
        self.assertEqual([(x['grossQuantity'],x['grossUnit'],x['cost']) for x in prep['ingredients']],
                         [('225','g','27.00'),('100','ml','25.00')])
        self.assertEqual(prep['missingIngredients'],[])
        self.assertEqual(data,original)
        same=build_prep(data,'2026-10-20',[goal(21),goal(22,'2'),goal(27,'0,5','l')])
        self.assertEqual(same['total'],'58.75')
        self.assertEqual(same['ingredients'][0]['price']['effectiveDate'],'2026-10-20')
        self.assertEqual([x['recipeId'] for x in same['recipes']],[ident(21),ident(22),ident(27)])

    def test_two_individually_subcent_targets_sum_before_rounding(self):
        data=workspace([ingredient(1,'Доли','count',[pack(quantity='10',unit='pc',amount='0.01')])],
                       [recipe(21,'Пример А',items=[line(1,'3','pc')]),
                        recipe(22,'Пример Б',items=[line(1,'3','pc')])])
        res=build_prep(data,'2026-10-15',[goal(21),goal(22)])
        self.assertEqual([r['targetCost'] for r in res['recipes']],['0.00','0.00'])
        self.assertEqual((res['total'],res['ingredients'][0]['cost'],res['ingredients'][0]['grossQuantity']),
                         ('0.01','0.01','6'))

    def test_unknown_not_zero_and_unused_rows_absent_from_csv_and_projection(self):
        data=demonstration()
        data['ingredients'].append(ingredient(99,'Рабочая запись вне отчёта','mass',[pack()]))
        data['recipes'][2]['name']='\u200b=Проба без цены'
        data['ingredients'][2]['name']='-Нужна цена'
        preview=build_prep(data,'2026-10-15',[goal(21),goal(23)])
        self.assertEqual((preview['total'],[r['targetCost'] for r in preview['recipes']]),(None,['18.50',None]))
        self.assertEqual(preview['missingIngredients'],[{'id':ident(3),'name':'-Нужна цена'}])
        self.assertEqual(preview['ingredients'][2]['price'],None)
        self.assertEqual(preview['ingredients'][3]['cost'],'0.00')
        content=export_prep_csv(preview)
        self.assertTrue(content.startswith('\ufeff'))
        rows=list(csv.DictReader(io.StringIO(content[1:])))
        self.assertEqual(tuple(rows[0]),PREP_CSV_FIELDS)
        self.assertEqual([r['rowKind'] for r in rows],['summary','recipe','recipe','ingredient','ingredient','ingredient','ingredient'])
        self.assertEqual((rows[0]['status'],rows[0]['cost'],rows[0]['missingIngredients']),('unknown','',"'-Нужна цена"))
        self.assertEqual(rows[2]['recipe'],"'\u200b=Проба без цены")
        self.assertEqual((rows[5]['ingredient'],rows[5]['cost'],rows[5]['packAmount']),("'-Нужна цена",'',''))
        self.assertEqual((rows[6]['status'],rows[6]['cost'],rows[6]['packAmount']),('known','0.00','0.00'))
        self.assertNotIn('Рабочая запись вне отчёта',content)
        self.assertTrue(all(ident(i) not in content for i in (1,2,3,4,21,23,99)))

    def test_bound_and_cross_dimension_and_scope_owned_inputs(self):
        data=workspace([ingredient(1,'Данные','count',[pack(quantity='1',unit='pc',amount='1')])],
                       [recipe(i,'Тест '+str(i),items=[line(1,'1','pc')]) for i in range(21,30)])
        eight=[goal(i) for i in range(21,29)]
        prep=build_prep(data,'2026-10-15',eight)
        self.assertEqual((prep['recipeCount'],prep['ingredientCount'],prep['total']),(8,1,'8.00'))
        for fault in ([],{},None,eight+[goal(29)],[goal(21),goal(21,'2')],[goal(500)],
                      [goal(21,'0')],[goal(21,'-1')],[goal(21,1)],[goal(21,'1','pc')],
                      [{**goal(21),'price':'1.00'}],[{'recipeId':ident(21),'quantity':'1'}]):
            with self.subTest(fault=fault),self.assertRaises(CostError):
                build_prep(data,'2026-10-15',fault)
        with self.assertRaises(CostError):
            build_prep(data,'2026-02-29',[goal(21)])

    def test_seeded_96_cross_target_exact_decimal_oracles(self):
        rng=random.Random(631711)
        for check in range(96):
            with localcontext() as ctx:
                ctx.prec=96
                mass_net=D(rng.randrange(1,3700))/1000
                liquid_net=D(rng.randrange(1,9900))/1000
                mass_price=D(rng.randrange(1,170_000))/100
                liquid_price=D(rng.randrange(1,70_000))/100
                first_target=D(rng.randrange(1,1500))/1000
                second_target=D(rng.randrange(1,1500))
                state=workspace([ingredient(1,'Проба массы','mass',[pack(unit='kg',amount=str(mass_price))]),
                                 ingredient(2,'Проба объёма','volume',[pack(unit='l',amount=str(liquid_price))])],[
                    recipe(21,'База','3',items=[line(1,str(mass_net),'kg','13.65'),line(2,str(liquid_net),'l','5.44')]),
                    recipe(22,'Перенос','2','kg',items=[line(21,'1.25','serving','12.09',kind='recipe'),
                                                      line(2,'75','ml','11.15')]),
                    recipe(23,'Второй путь','4',items=[line(21,'0.5','serving',kind='recipe'),
                                                      line(22,'0.6','kg','2.1',kind='recipe')])],currency='EUR')
                def pair(p_ad,p_base):
                    a=(D('1.25')/D('.8791')*p_ad+p_base)/3
                    return (a*mass_net/D('.8635'),a*liquid_net/D('.9456')+p_ad*D('.075')/D('.8885'))
                m1,v1=pair(first_target/4*D('.6')/D('.979')/2,first_target/4*D('.5'))
                m2,v2=pair(second_target/2000,D(0))
                expected=(m1*mass_price+v1*liquid_price,m2*mass_price+v2*liquid_price,
                          (m1+m2)*mass_price+(v1+v2)*liquid_price)
                report=build_prep(state,'2026-10-15',[goal(23,str(first_target)),goal(22,str(second_target),'g')])
                with self.subTest(check=check):
                    self.assertEqual([r['targetCost'] for r in report['recipes']]+[report['total']],
                                     [quant(num,2) for num in expected])
                    self.assertEqual([r['grossQuantity'] for r in report['ingredients']],
                        [quant(n*1000,6).rstrip('0').rstrip('.') for n in (m1+m2,v1+v2)])
                    for row in report['recipes']:
                        quoted=build_quote(state,row['recipeId'],'2026-10-15',row['targetQuantity'],row['targetUnit'])
                        self.assertEqual(quoted['targetCost'],row['targetCost'])


class PrepTransportData(BookCase):
    def load_demo(self,data):
        data['revision']=23
        self.book.stop()
        original=(json.dumps(normalize_state(data),ensure_ascii=False,indent=2)+'\n').encode()
        self.book.path.write_bytes(original)
        self.book.start()
        return self.book.saved()

    def test_real_state_projection_csv_and_stale_dates_no_mutation(self):
        checkpoint=self.load_demo(demonstration())
        fields={'revision':23,'date':'2026-10-15','recipes':[goal(22,'2'),goal(21,'1')]}
        payload=self.json('POST','/api/quote/prep',fields)
        self.assertEqual(set(payload),{'revision','prep'})
        self.assertEqual(payload['revision'],23)
        self.assertEqual(payload['prep']['total'],'37.00')
        self.assertEqual([x['grossQuantity'] for x in payload['prep']['ingredients']],['100','100'])
        self.assertEqual(self.book.saved(),checkpoint)
        csv_response=self.http('POST','/api/quote/prep',{**fields,'format':'csv'})
        self.assertIn('cost-recipe-prep.csv',csv_response.headers['content-disposition'])
        prep_csv=list(csv.DictReader(io.StringIO(csv_response.body.decode('utf-8-sig'))))
        self.assertEqual([r['cost'] for r in prep_csv],['37.00','18.50','18.50','12.00','25.00'])
        self.assertEqual([r['recipe'] for r in prep_csv if r['rowKind']=='recipe'],['Половина порции','Основа'])
        self.assertEqual(self.book.saved(),checkpoint)
        later=self.change('POST','/api/prices',ingredientId=ident(2),effectiveDate='2026-10-18',
                          packQuantity='1000',packUnit='ml',amount='0')
        self.assertEqual(later['revision'],24)
        rewritten=self.book.saved()
        self.assertEqual(self.json('POST','/api/quote/prep',{**fields,'format':'csv'},expected=409)['error'],'stale')
        old=self.json('POST','/api/quote/prep',{**fields,'revision':24})
        self.assertEqual(old['prep'],payload['prep'])
        new=self.json('POST','/api/quote/prep',{**fields,'revision':24,'date':'2026-10-18'})
        self.assertEqual((new['prep']['total'],new['prep']['ingredients'][1]['cost']),('12.00','0.00'))
        self.assertEqual(self.book.saved(),rewritten)
        self.book.stop(); self.book.start()
        self.assertEqual(self.json('POST','/api/quote/prep',{**fields,'revision':24,'date':'2026-10-18'}),new)
        self.assertEqual(self.book.saved(),rewritten)

    def test_invalid_scope_never_returns_attachment_or_rewrites(self):
        checkpoint=self.load_demo(demonstration())
        fields={'revision':23,'date':'2026-10-15','recipes':[goal(21)]}
        for invalid in ({'recipes':[goal(21),goal(21)]},{'recipes':[]},{'recipes':[goal(21,'1','pc')]},
                        {'recipes':[{**goal(21),'stockDelta':'5'}]}, {'recipes':[goal(500)]},
                        {'format':'txt'}, {'other':'estimate'}, {'date':'2026-02-29'}):
            with self.subTest(invalid=invalid):
                result=self.http('POST','/api/quote/prep',{**fields,'format':'csv',**invalid},expected=400)
                self.assertNotIn('content-disposition',result.headers)
        self.assertEqual(self.book.saved(),checkpoint)
