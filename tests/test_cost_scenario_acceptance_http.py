"""One hypothetical ingredient price must never become a recorded price."""
from fractions import Fraction
import random

from crb_acceptance import BookCase, ROOT

DEMO = ROOT/'examples'/'paper-bakery-demo-backup.json'
ROUTE = '/api/quote/scenario'


def rounded_rational(figure):
    minor, remainder = divmod(abs(figure.numerator)*100,figure.denominator)
    minor += remainder*2 >= figure.denominator
    return ('-' if figure<0 and minor else '')+f'{minor//100}.{minor%100:02d}'


class WhatIfAcceptance(BookCase):
    def demo(self):
        before=DEMO.read_bytes()
        self.assertEqual(self.book.stop(),0)
        restored=self.book.cli('restore-backup',DEMO,'--db',self.book.path)
        self.assertEqual(restored.returncode,0,restored.stderr)
        self.assertEqual(self.book.path.read_bytes(),before)
        self.book.start()
        self.addCleanup(lambda: self.assertEqual(DEMO.read_bytes(),before))
        state=self.state()
        return {r['name']:r for r in state['recipes']},{r['name']:r for r in state['ingredients']}

    def params(self, r, i, *, pack='600', pack_unit='g', amount='120.00',
               on='2026-10-14', qty='1', unit='serving', revision=None):
        return {'revision':self.state()['revision'] if revision is None else revision,
                'recipeId':r['id'],'date':on,'quantity':str(qty),'unit':unit,
                'proposal':{'ingredientId':i['id'],'packQuantity':str(pack),
                            'packUnit':pack_unit,'amount':str(amount)}}

    def outcome(self, r, i, **values):
        return self.json('POST',ROUTE,self.params(r,i,**values))['scenario']

    def test_existing_nested_price_provenance_no_write_restart_and_report_not_changed(self):
        recipes, ingredients = self.demo()
        tart = recipes['Мини-тарт']
        flour = ingredients['Мука']
        source = self.book.saved()
        ordinary={'revision':self.state()['revision'],'recipeId':tart['id'],'date':'2026-10-14',
                  'quantity':'1','unit':'serving'}
        api = self.http('POST','/api/quote',ordinary).body
        situation = self.outcome(tart,flour)
        self.assertEqual((situation['recordedTotal'],situation['proposedTotal'],situation['delta']),
                         ('9.25','11.25','2.00'))
        self.assertEqual((situation['recordedContribution'],situation['proposedContribution']),('3.00','5.00'))
        self.assertEqual(situation['ingredient'],{'id':flour['id'],'name':'Мука','grossQuantity':'25',
                                                  'grossUnit':'g','grossApproximate':False})
        self.assertEqual(situation['recordedPrice'],{'effectiveDate':'2026-10-01','packQuantity':'1',
                                                      'packUnit':'kg','amount':'120.00'})
        self.assertEqual(situation['proposedPrice'],{'packQuantity':'600','packUnit':'g','amount':'120.00'})
        self.assertEqual(situation['recordedMissingIngredients'],[])
        self.assertEqual(situation['proposedMissingIngredients'],[])
        on_late = self.outcome(tart,flour,on='2026-10-15')
        self.assertEqual((on_late['recordedTotal'],on_late['proposedTotal'],on_late['delta']),('10.00','11.25','1.25'))
        self.assertEqual(on_late['recordedPrice']['effectiveDate'],'2026-10-15')
        free = self.outcome(tart,flour,amount='0')
        self.assertEqual((free['proposedContribution'],free['proposedTotal'],free['delta']),('0.00','6.25','-3.00'))
        self.assertEqual(self.http('POST','/api/quote',ordinary).body,api)
        self.assertEqual(self.book.saved(),source)
        self.assertEqual(self.book.stop(),0)
        self.book.start()
        self.assertEqual(self.http('POST','/api/quote',ordinary).body,api)
        self.assertEqual(self.book.saved(),source)

    def test_explicit_free_proposal_fills_single_gap_but_never_manufactures_delta(self):
        recipes, ingredients = self.demo()
        cocoa = ingredients['Какао']
        flour = ingredients['Мука']
        recipe = recipes['Какао-тест']
        source = self.book.saved()
        free = self.outcome(recipe,cocoa,pack='100',amount='0')
        self.assertIsNone(free['recordedPrice'])
        self.assertIsNone(free['recordedContribution'])
        self.assertIsNone(free['recordedTotal'])
        self.assertEqual(free['proposedContribution'],'0.00')
        self.assertEqual(free['proposedTotal'],'9.25')
        self.assertIsNone(free['delta'])
        self.assertEqual(free['recordedMissingIngredients'],[{'id':cocoa['id'],'name':'Какао'}])
        self.assertEqual(free['proposedMissingIngredients'],[])
        still_missing = self.outcome(recipe,cocoa,on='2026-09-30')
        self.assertIsNone(still_missing['recordedTotal'])
        self.assertIsNone(still_missing['proposedTotal'])
        self.assertIsNone(still_missing['delta'])
        self.assertEqual({row['name'] for row in still_missing['proposedMissingIngredients']},{'Мука','Сливки'})
        other_gap = self.outcome(recipe,flour)
        self.assertEqual(other_gap['recordedContribution'],'3.00')
        self.assertEqual(other_gap['proposedContribution'],'5.00')
        self.assertIsNone(other_gap['proposedTotal'])
        self.assertEqual(other_gap['proposedMissingIngredients'],[{'id':cocoa['id'],'name':'Какао'}])
        self.assertEqual(self.book.saved(),source)

    def test_ordinary_input_mismatch_nonleaf_unrelated_and_stale_fail_without_attachment(self):
        recipes, ingredients = self.demo()
        target = recipes['Мини-тарт']
        selected = ingredients['Мука']
        params = self.params(target,selected)
        exact = self.book.saved()
        for bad in [self.params(target,ingredients['Какао']),
                    self.params(target,recipes['Сливочная основа']),
                    self.params(target,selected,pack_unit='ml'),
                    self.params(target,selected,pack='0'),
                    self.params(target,selected,amount='-1'),
                    self.params(target,selected,on='2027-02-29'),
                    self.params(target,selected,unit='pc'),
                    {**params,'format':'csv'}]:
            refused = self.http('POST',ROUTE,bad,400)
            self.assertNotIn('content-disposition',refused.headers)
        self.assertEqual(self.book.saved(),exact)
        newer = self.change('POST','/api/prices',ingredientId=selected['id'],effectiveDate='2026-10-16',
                            packQuantity='1',packUnit='kg',amount='125')
        data = self.book.saved()
        rejected = self.http('POST',ROUTE,params,409)
        self.assertEqual(rejected.json()['error'],'stale')
        self.assertNotIn('content-disposition',rejected.headers)
        self.assertEqual(self.book.saved(),data)
        self.assertEqual(self.state(),newer)

    def test_real_transport_scenarios_follow_exact_independent_rational_oracle(self):
        recipes, ingredients = self.demo()
        base=recipes['Сливочная основа']; flour=ingredients['Мука']; cream=ingredients['Сливки']
        # A nonterminating repeated nested leaf. Formula computes gross demand independently.
        product=self.change('POST','/api/recipes',name='Три траектории расхода',yieldQuantity='3',yieldUnit='serving',
             items=[{'kind':'recipe','refId':base['id'],'quantity':'0.5','unit':'serving','lossPct':'7'},
                    {'kind':'recipe','refId':base['id'],'quantity':'0.75','unit':'serving','lossPct':'13'},
                    {'kind':'ingredient','refId':cream['id'],'quantity':'5','unit':'ml','lossPct':'11'}])
        output=next(r for r in product['recipes'] if r['name']=='Три траектории расхода')
        snap=self.book.saved()
        rng=random.Random(271611)
        for i in range(24):
            before='2026-10-14' if i%2 else '2026-10-15'
            minor_qty=rng.randrange(1,3700)
            target=Fraction(minor_qty,1000)
            target_string=f'{minor_qty//1000}.{minor_qty%1000:03d}'
            factor = target / 3
            sub = Fraction('0.5')*100/93/4 + Fraction('0.75')*100/87/4
            gross_g = 200*sub*factor
            gross_ml = (200*sub+Fraction(500,89))*factor
            changed_f = bool(i%3)
            amount = Fraction(rng.randrange(0,100001),100)
            amount_text = rounded_rational(amount)
            weight = rng.randrange(1,8000)
            paid_g = Fraction(120 if i%2 else 150,1000); paid_ml = Fraction(250,1000)
            rate=amount/weight
            expected_real=gross_g*paid_g+gross_ml*paid_ml
            expected_test=gross_g*rate+gross_ml*paid_ml if changed_f else gross_g*paid_g+gross_ml*rate
            scenario=self.outcome(output,flour if changed_f else cream,on=before,
                                  qty=target_string,pack=weight,
                                  pack_unit='g' if changed_f else 'ml',amount=amount_text)
            self.assertEqual((scenario['recordedTotal'],scenario['proposedTotal'],scenario['delta']),
                             tuple(map(rounded_rational,(expected_real,expected_test,expected_test-expected_real))), (i,scenario))
            self.assertTrue(scenario['ingredient']['grossApproximate'])
        self.assertEqual(self.book.saved(),snap)
