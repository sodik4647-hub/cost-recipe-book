"""Synthetic one-leaf pack comparison, independent of catalogue mutation."""

from copy import deepcopy
from decimal import Decimal as D, ROUND_HALF_UP, localcontext
import json
import random
import unittest

from cost_data import CostError, build_quote, normalize_state
from cost_scenario import build_scenario
from crb_acceptance import BookCase
from test_cost_data import demonstration, ident, ingredient, line, pack, recipe, workspace


def compare(state,i=21,leaf=1,qty='0.5',unit='serving',date='2026-10-15',pack_q='500',pack_u='g',amount='90,00',**extra):
    return build_scenario(state,ident(i),date,qty,unit,{'ingredientId':ident(leaf),'packQuantity':pack_q,
                                                       'packUnit':pack_u,'amount':amount,**extra})


class HypotheticalData(unittest.TestCase):
    def test_subrecipe_shared_leaf_same_target_and_selected_date(self):
        data=demonstration()
        data['recipes'].append(recipe(27,'Общий спрос',items=[line(21,'0.5','serving',kind='recipe'),
                                                             line(22,'1','serving',kind='recipe')]))
        backup=deepcopy(data)
        earlier=compare(data,i=27,qty='1')
        self.assertEqual((earlier['recordedContribution'],earlier['proposedContribution'],earlier['recordedTotal'],
                          earlier['proposedTotal'],earlier['delta']),('6.00','9.00','18.50','21.50','3.00'))
        self.assertEqual(earlier['ingredient'],{'id':ident(1),'name':'Мука демо','grossQuantity':'50',
                                              'grossUnit':'g','grossApproximate':False})
        self.assertEqual(earlier['recordedPrice']['effectiveDate'],'2026-10-01')
        self.assertEqual(earlier['proposedPrice'],{'packQuantity':'500','packUnit':'g','amount':'90.00'})
        late=compare(data,i=27,qty='1',date='2026-10-20')
        self.assertEqual((late['recordedPrice']['effectiveDate'],late['recordedTotal'],late['proposedTotal'],late['delta']),
                         ('2026-10-20','20.00','21.50','1.50'))
        self.assertEqual(data,backup)

    def test_one_missing_can_complete_scenario_but_not_its_baseline_or_delta(self):
        data=demonstration()
        result=compare(data,i=23,leaf=3,qty='1',pack_q='1',pack_u='pc',amount='0')
        self.assertEqual((result['recordedContribution'],result['proposedContribution'],result['recordedTotal'],
                          result['proposedTotal'],result['delta']),(None,'0.00',None,'9.25',None))
        self.assertEqual(result['recordedMissingIngredients'],[{'id':ident(3),'name':'Без цены'}])
        self.assertEqual(result['proposedMissingIngredients'],[])
        self.assertIsNone(result['recordedPrice'])
        self.assertEqual(result['proposedPrice']['amount'],'0.00')
        still_missing=compare(data,i=23,leaf=1,qty='1')
        self.assertEqual((still_missing['recordedContribution'],still_missing['proposedContribution'],
                          still_missing['recordedTotal'],still_missing['proposedTotal'],still_missing['delta']),
                         ('3.00','4.50',None,None,None))
        self.assertEqual(still_missing['recordedMissingIngredients'],still_missing['proposedMissingIngredients'])

    def test_signed_exact_delta_not_subtracting_rounded_output(self):
        data=workspace([ingredient(1,'Доли цента','count',[pack('2026-10-01','2','pc','0.01')])],
                       [recipe(21,'Один образец',items=[line(1,'1','pc')])])
        scenario=compare(data,qty='1',pack_q='2.5',pack_u='pc',amount='0.01')
        self.assertEqual((scenario['recordedTotal'],scenario['proposedTotal'],scenario['delta']),('0.01','0.00','0.00'))
        lower=compare(data,qty='1',pack_q='2.5',pack_u='pc',amount='0')
        self.assertEqual(lower['delta'],'-0.01')

    def test_reject_incompatible_or_unused_leaves_scope_and_additive_fields(self):
        data=demonstration()
        for fault in ({'leaf':3,'pack_u':'pc'}, {'leaf':21}, {'leaf':999}, {'pack_u':'ml'},
                      {'pack_q':'0'}, {'amount':0}, {'amount':'1.999'}, {'date':'2026-02-29'},
                      {'unit':'pc'}, {'qty':None}, {'effectiveDate':'2026-10-01'}):
            with self.subTest(fault=fault),self.assertRaises(CostError):
                compare(data,**fault)

    def test_independent_96_mixed_unit_diamond_pair_oracles(self):
        random_numbers=random.Random(631272)
        for check in range(96):
            with localcontext() as ctx:
                ctx.prec=96
                q=D(random_numbers.randrange(5,375))/100
                flour=D(random_numbers.randrange(1,317))/100
                cream=D(random_numbers.randrange(1,10_000))/100
                cost=D(random_numbers.randrange(1,70_000))/100
                future=D(random_numbers.randrange(1,70_000))/100
                proposed=D(random_numbers.randrange(0,200_000))/100
                size=D(random_numbers.randrange(1,1000))/1000
                rows=[ingredient(1,'Мука','mass',[pack('2026-10-01','1','kg',str(cost)),
                                               pack('2026-10-20','1','kg',str(future))]),
                      ingredient(2,'Сливки','volume',[pack('2026-10-01','1000','ml',str(cream))])]
                recipes=[recipe(29,'Ветвь','3','serving',[line(1,str(flour),'kg','13.65')]),
                         recipe(31,'База','2','serving',[line(29,'1.25','serving','12.09',kind='recipe'),line(2,'300','ml','5')]),
                         recipe(21,'Алмаз','6','serving',[line(29,'0.5','serving',kind='recipe'),
                                                          line(31,'1.05','serving','2.1',kind='recipe')])]
                data=workspace(rows,recipes,'EUR')
                direct_share=(D('.5')+D('1.25')/D('.8791')*D('1.05')/D('.979')/2)/3
                mass=flour/D('.8635')*direct_share*q/6  # base fixture mass in kg
                volume=(D('.300')/D('.95'))*D('1.05')/D('.979')/2*q/6  # litres
                current=mass*cost
                alternate=mass*proposed/size
                old_total=current+volume*cream
                hypothetical_total=alternate+volume*cream
                expected=tuple(format(x.quantize(D('0.01'),rounding=ROUND_HALF_UP),'f') for x in
                               (current,alternate,old_total,hypothetical_total,hypothetical_total-old_total))
                result=compare(data,qty=str(q),pack_q=str(size),pack_u='kg',amount=str(proposed))
                with self.subTest(check=check):
                    self.assertEqual(tuple(result[key] for key in ('recordedContribution','proposedContribution','recordedTotal',
                                                                   'proposedTotal','delta')),expected)
                    self.assertEqual(result['recordedTotal'],build_quote(data,ident(21),'2026-10-15',str(q),'serving')['targetCost'])


class HypotheticalTransportData(BookCase):
    def test_existing_book_no_price_record_or_revision_changed_by_proposal(self):
        data=demonstration(); data['currency']='GBP'; data['revision']=41
        self.book.stop()
        self.book.path.write_bytes((json.dumps(normalize_state(data),ensure_ascii=False,indent=2)+'\n').encode())
        self.book.start()
        persisted=self.book.saved()
        baseline=self.state()
        quote_request={'revision':41,'recipeId':ident(23),'date':'2026-10-15','quantity':'1','unit':'serving'}
        historical_request={k:v for k,v in quote_request.items() if k!='date'}
        historical_request.update(fromDate='2026-10-15',toDate='2026-10-20')
        earlier_history=self.json('POST','/api/quote/history',historical_request)
        earlier_quote=self.json('POST','/api/quote',quote_request)
        scenario_request={**quote_request,'proposal':{'ingredientId':ident(3),'packQuantity':'1','packUnit':'pc','amount':'0,00'}}
        response=self.json('POST','/api/quote/scenario',scenario_request)
        scenario=response['scenario']
        self.assertEqual(response['revision'],41)
        self.assertEqual((scenario['recordedTotal'],scenario['proposedTotal'],scenario['delta']),(None,'9.25',None))
        self.assertEqual(scenario['currency'],'GBP')
        self.assertEqual(earlier_quote['quote']['targetCost'],scenario['recordedTotal'])
        self.assertEqual(self.state(),baseline)
        self.assertEqual(self.book.saved(),persisted)
        revised=self.change('POST','/api/prices',ingredientId=ident(3),effectiveDate='2026-10-15',
                            packQuantity='1',packUnit='pc',amount='0')
        self.assertEqual(revised['revision'],42)
        after=self.book.saved()
        self.assertEqual(self.json('POST','/api/quote/scenario',scenario_request,expected=409)['error'],'stale')
        fresh=self.json('POST','/api/quote/scenario',{**scenario_request,'revision':42})['scenario']
        self.assertEqual((fresh['recordedTotal'],fresh['proposedTotal'],fresh['delta']),('9.25','9.25','0.00'))
        self.assertEqual(fresh['recordedPrice']['effectiveDate'],'2026-10-15')
        self.assertEqual(fresh['proposedPrice'],scenario['proposedPrice'])
        self.book.stop(); self.book.start()
        self.assertEqual(self.json('POST','/api/quote/scenario',{**scenario_request,'revision':42})['scenario'],fresh)
        self.assertEqual(self.book.saved(),after)
        validated_history=self.json('POST','/api/quote/history',{**historical_request,'revision':42})
        self.assertEqual(earlier_history['history']['fromCost'],None)
        self.assertEqual(validated_history['history']['fromCost'],'9.25')

    def test_scope_and_non_json_export_cannot_commit_other_leaf(self):
        data=demonstration(); data['revision']=7
        self.book.stop(); self.book.path.write_text(json.dumps(normalize_state(data)),encoding='utf-8'); self.book.start()
        persisted=self.book.saved()
        request={'revision':7,'recipeId':ident(22),'date':'2026-10-15','quantity':'1','unit':'serving',
                 'proposal':{'ingredientId':ident(1),'packQuantity':'1','packUnit':'kg','amount':'100.00'}}
        for fields in ({'format':'csv'}, {'proposal':{**request['proposal'],'effectiveDate':'2026-10-15'}},
                       {'proposal':{**request['proposal'],'ingredientId':ident(3),'packUnit':'pc'}},
                       {'proposal':{**request['proposal'],'packUnit':'pc'}}, {'proposal':[]}, {'quantity':1}):
            with self.subTest(fields=fields):
                self.json('POST','/api/quote/scenario',{**request,**fields},expected=400)
        self.assertEqual(self.book.saved(),persisted)
        self.assertEqual(self.state()['revision'],7)
