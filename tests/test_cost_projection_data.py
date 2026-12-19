"""Actual dated local projection: unknown vs explicit zero and re-open."""

import csv
import io
import json
from crb_acceptance import BookCase
from cost_data import normalize_state
from test_cost_data import demonstration, ident, ingredient, line, pack, recipe


class DatedCostTransportData(BookCase):
    def test_whole_old_catalogue_preserved_and_live_new_price_applies_only_on_date(self):
        old=demonstration()
        old['currency']='GBP'
        old['revision']=15
        old['ingredients'].append(ingredient(7,'Дополнительная проба','mass',[pack('2026-10-01','1','kg','20')]))
        old['recipes'].append(recipe(27,'Двухкилограммовая смесь','2','kg',[line(7,'1','kg')]))
        self.book.stop()
        self.book.path.write_bytes((json.dumps(normalize_state(old),ensure_ascii=False,separators=(',',':'))+'\n').encode())
        self.book.start()
        fields={'recipeId':ident(27),'date':'2026-10-15','quantity':'400','unit':'g',
                'compare':{'quantity':'0,4','unit':'kg'}}
        checkpoint=self.book.saved()
        first=self.change('POST','/api/quote',**fields)
        self.assertEqual(first['revision'],15)
        self.assertEqual((first['quote']['targetCost'],first['comparison']['targetCost']),('4.00','4.00'))
        self.assertEqual(first['quote']['currency'],'GBP')
        self.assertEqual(first['quote']['unitCost'],'10.00')
        self.assertEqual(first['quote']['rows'][0]['price']['effectiveDate'],'2026-10-01')
        csv_response=self.http('POST','/api/quote',{'revision':15,**fields,'format':'csv'})
        actual=list(csv.DictReader(io.StringIO(csv_response.body.decode('utf-8-sig'))))
        self.assertEqual([r['targetCost'] for r in actual if r['rowKind']=='summary'],['4.00','4.00'])
        self.assertEqual(self.book.saved(),checkpoint)
        new=self.change('POST','/api/prices',ingredientId=ident(7),effectiveDate='2026-11-15',packQuantity='1000',packUnit='g',amount='27.50')
        self.assertEqual(new['revision'],16)
        self.assertEqual(len(new['ingredients'][-1]['prices']),2)
        after=self.book.saved()
        stale=self.json('POST','/api/quote',{'revision':15,**fields,'format':'csv'},expected=409)
        self.assertEqual(stale['error'],'stale')
        old_again=self.change('POST','/api/quote',**fields)
        self.assertEqual(old_again['quote'],first['quote'])
        self.assertEqual(old_again['comparison'],first['comparison'])
        current=self.change('POST','/api/quote',**{**fields,'date':'2026-11-15'})
        self.assertEqual((current['quote']['targetCost'],current['comparison']['targetCost']),('5.50','5.50'))
        no_price=self.change('POST','/api/quote',**{**fields,'date':'2026-09-30'})
        self.assertIsNone(no_price['quote']['targetCost'])
        self.assertEqual(no_price['quote']['missingIngredients'][0]['id'],ident(7))
        tagged=self.change('POST','/api/quote',recipeId=ident(23),date='2026-10-15',quantity='1',unit='serving')
        self.assertIsNone(tagged['quote']['targetCost'])
        self.assertEqual([r['batchCost'] for r in tagged['quote']['rows']],['9.25',None,'0.00'])
        self.assertEqual(self.book.saved(),after)
        self.book.stop(); self.book.start()
        self.assertEqual(self.change('POST','/api/quote',**{**fields,'date':'2026-11-15'}),current)
        self.assertEqual(self.book.saved(),after)
