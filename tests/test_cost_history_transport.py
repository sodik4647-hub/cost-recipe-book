"""Independent two-date contract exercised against the real local service."""
import csv
import io
import unittest

from crb_acceptance import BookCase,RunningBook
from test_cost_transport_version import row


class CostHistoryTransport(BookCase):
    route='/api/quote/history'

    def ingredient(self,name,dimension):
        output=self.change('POST','/api/ingredients',name=name,dimension=dimension)
        return output['ingredients'][-1]['id']

    def price(self,id,day,quantity,unit,amount):
        self.change('POST','/api/prices',ingredientId=id,effectiveDate=day,
                    packQuantity=quantity,packUnit=unit,amount=amount)

    def recipe(self,name,qty,unit,items):
        result=self.change('POST','/api/recipes',name=name,yieldQuantity=qty,yieldUnit=unit,items=items)
        return result['recipes'][-1]['id']

    def query(self,recipe,old='2026-03-01',new='2026-03-02',qty='1',unit='serving'):
        return {'revision':self.state()['revision'],'recipeId':recipe,'fromDate':old,'toDate':new,
                'quantity':qty,'unit':unit}

    def test_subrecipe_and_direct_usage_aggregate_exactly_and_missing_remains_unknown(self):
        flour=self.ingredient('Синтетическая мука','mass')
        cream=self.ingredient('Синтетические сливки','volume')
        self.price(flour,'2026-03-01','1','kg','120')
        self.price(flour,'2026-03-02','1000','g','150')
        self.price(cream,'2026-03-02','100','ml','10')
        dough=self.recipe('Партия','4','serving',[row('ingredient',flour,'200','g')])
        filling=self.recipe('Мини-тарт','1','serving',[
            row('recipe',dough,'0.5','serving','20'),row('ingredient',flour,'18.75','g'),
            row('ingredient',cream,'10','ml')])
        raw=self.book.saved(); before_state=self.state(); query=self.query(filling)
        result=self.json('POST',self.route,query)['history']
        self.assertEqual((result['fromCost'],result['toCost'],result['delta']),(None,'8.50',None))
        self.assertEqual(result['fromMissingIngredients'],[{'id':cream,'name':'Синтетические сливки'}])
        self.assertEqual(result['toMissingIngredients'],[])
        rows={item['id']:item for item in result['rows']}
        self.assertEqual(set(rows),{flour,cream})
        self.assertEqual((rows[flour]['grossQuantity'],rows[flour]['grossUnit'],rows[flour]['status'],
                         rows[flour]['fromCost'],rows[flour]['toCost'],rows[flour]['delta']),
                         ('50','g','superseded','6.00','7.50','1.50'))
        self.assertEqual((rows[cream]['grossQuantity'],rows[cream]['grossUnit'],rows[cream]['status'],
                         rows[cream]['fromPrice'],rows[cream]['fromCost'],rows[cream]['toCost'],rows[cream]['delta']),
                         ('10','ml','new_price',None,None,'1.00',None))
        self.assertFalse(rows[flour]['grossApproximate'])
        csv_answer=self.http('POST',self.route,{**query,'format':'csv'})
        self.assertEqual(csv_answer.headers['content-disposition'],'attachment; filename="cost-recipe-price-history.csv"')
        values=list(csv.DictReader(io.StringIO(csv_answer.body.decode('utf-8-sig'))))
        summary=next(item for item in values if item['rowKind']=='summary')
        self.assertEqual((summary['status'],summary['fromCost'],summary['toCost'],summary['delta']),('unknown','','8.50',''))
        self.assertIn('сливки',summary['fromMissingIngredients'])
        self.assertNotIn(flour,csv_answer.body.decode('utf-8-sig'))
        self.assertEqual(self.state(),before_state)
        self.assertEqual(self.book.saved(),raw)
        self.assertEqual(self.book.stop(),0); self.book.start()
        self.assertEqual(self.json('POST',self.route,query)['history'],result)
        self.assertEqual(self.book.saved(),raw)

    def test_signed_delta_independently_rounds_exact_values_without_negative_zero(self):
        component=self.ingredient('Вымышленная бусина','count')
        self.price(component,'2026-03-01','2','pc','0.01')
        self.price(component,'2026-03-02','5','pc','0.02')
        recipe=self.recipe('Образец округления','1','pc',[row('ingredient',component,'1','pc')])
        query=self.query(recipe,unit='pc')
        report=self.json('POST',self.route,query)['history']
        self.assertEqual((report['fromCost'],report['toCost'],report['delta']),('0.01','0.00','0.00'))
        self.assertEqual(report['rows'][0]['delta'],'0.00')
        double=self.json('POST',self.route,{**query,'quantity':'20'})['history']
        self.assertEqual((double['fromCost'],double['toCost'],double['delta']),('0.10','0.08','-0.02'))
        zero_days=self.json('POST',self.route,{**query,'fromDate':'2026-01-03','toDate':'2026-01-04'})['history']
        self.assertEqual(zero_days['rows'][0]['status'],'no_price')
        self.assertIsNone(zero_days['fromCost']); self.assertIsNone(zero_days['toCost']); self.assertIsNone(zero_days['delta'])

    def test_stale_or_invalid_download_does_not_send_attachment_and_current_recipe_applies_twice(self):
        ingredient=self.ingredient('Локальные учебные зерна','mass')
        self.price(ingredient,'2026-03-01','1','kg','120')
        self.price(ingredient,'2026-03-02','1','kg','150')
        recipe=self.recipe('Демонстрационная рецептура','1','serving',[row('ingredient',ingredient,'200','g')])
        initial=self.query(recipe)
        ready=self.json('POST',self.route,initial)['history']
        self.assertEqual((ready['fromCost'],ready['toCost'],ready['delta']),('24.00','30.00','6.00'))
        same=self.book.saved()
        invalid=({'fromDate':'2026-03-02'},{'toDate':'2026-02-28'},{'fromDate':'1999-12-31'},
                 {'toDate':'2026-02-29'},{'quantity':None},{'unit':'pc'},{'quantity':1})
        for extra in invalid:
            with self.subTest(extra=extra):
                output=self.http('POST',self.route,{**initial,**extra,'format':'csv'},400)
                self.assertEqual(output.json()['error'],'invalid')
                self.assertNotIn('content-disposition',output.headers)
        self.assertEqual(self.book.saved(),same)
        other=RunningBook(self.folder/'Другой оператор'); other.port=self.book.port
        changed=other.api('PATCH','/api/recipes',{'revision':initial['revision'],'id':recipe,
              'name':'Демонстрационная рецептура','yieldQuantity':'1','yieldUnit':'serving',
              'items':[row('ingredient',ingredient,'180','g')]})
        self.assertEqual(changed.status,200)
        saved=self.book.saved()
        stale=self.http('POST',self.route,{**initial,'format':'csv'},409)
        self.assertEqual(stale.json()['error'],'stale')
        self.assertNotIn('content-disposition',stale.headers)
        refreshed=self.json('POST',self.route,{**initial,'revision':changed.json()['revision']})['history']
        self.assertEqual((refreshed['fromCost'],refreshed['toCost'],refreshed['delta']),('21.60','27.00','5.40'))
        self.assertEqual(refreshed['rows'][0]['grossQuantity'],'180')
        self.assertEqual(self.book.saved(),saved)


if __name__=='__main__':
    unittest.main()
