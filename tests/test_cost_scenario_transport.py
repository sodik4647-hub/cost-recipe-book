"""Independent localhost boundaries of a hypothetical price, not a catalog write."""
import unittest

from crb_acceptance import BookCase,RunningBook
from test_cost_transport_version import row


class CostScenarioTransport(BookCase):
    route='/api/quote/scenario'

    def ingredient(self,name,dimension):
        output=self.change('POST','/api/ingredients',name=name,dimension=dimension)
        return output['ingredients'][-1]['id']

    def price(self,id,day,quantity,unit,amount):
        self.change('POST','/api/prices',ingredientId=id,effectiveDate=day,
                    packQuantity=quantity,packUnit=unit,amount=amount)

    def recipe(self,name,qty,unit,items):
        result=self.change('POST','/api/recipes',name=name,yieldQuantity=qty,yieldUnit=unit,items=items)
        return result['recipes'][-1]['id']

    def request(self,recipe,ingredient,*,day='2026-03-01',proposal_unit='kg',pack='1',amount='150'):
        return {'revision':self.state()['revision'],'recipeId':recipe,'date':day,'quantity':'1','unit':'serving',
                'proposal':{'ingredientId':ingredient,'packQuantity':pack,'packUnit':proposal_unit,'amount':amount}}

    def test_existing_record_and_proposed_pack_have_distinct_provenance_no_write_after_restart(self):
        flour=self.ingredient('Мука для примера','mass')
        cream=self.ingredient('Сливки для примера','volume')
        self.price(flour,'2026-03-01','1','kg','120')
        self.price(flour,'2026-03-02','1','kg','180')
        self.price(cream,'2026-03-01','1','l','250')
        base=self.recipe('Основа','4','serving',[row('ingredient',flour,'200','g'),
                                                 row('ingredient',cream,'190','ml','5')])
        item=self.recipe('Мини-тарт','1','serving',[row('recipe',base,'0.5','serving'),
                                                   row('ingredient',flour,'25','g')])
        before=self.book.saved(); state=self.state()
        req=self.request(item,flour,proposal_unit='g',pack='1000',amount='150,0')
        response=self.http('POST',self.route,req)
        self.assertNotIn('content-disposition',response.headers)
        value=response.json()['scenario']
        self.assertEqual(value['ingredient'],{'id':flour,'name':'Мука для примера','grossQuantity':'50','grossUnit':'g','grossApproximate':False})
        self.assertEqual(value['recordedPrice'],{'effectiveDate':'2026-03-01','packQuantity':'1','packUnit':'kg','amount':'120.00'})
        self.assertEqual(value['proposedPrice'],{'packQuantity':'1000','packUnit':'g','amount':'150.00'})
        self.assertEqual((value['recordedContribution'],value['proposedContribution'],value['recordedTotal'],value['proposedTotal'],value['delta']),
                         ('6.00','7.50','12.25','13.75','1.50'))
        self.assertEqual(value['recordedMissingIngredients'],[])
        normal={key:req[key] for key in ('revision','recipeId','date','quantity','unit')}
        self.assertEqual(self.json('POST','/api/quote',normal)['quote']['targetCost'],'12.25')
        self.assertEqual(self.state(),state)
        self.assertEqual(self.book.saved(),before)
        self.assertEqual(self.book.stop(),0); self.book.start()
        self.assertEqual(self.http('POST',self.route,req).body,response.body)
        self.assertEqual(self.state(),state)
        self.assertEqual(self.book.saved(),before)

    def test_unknown_selected_forecast_can_recover_but_other_missing_still_blocks(self):
        ingredient=self.ingredient('Ингредиент без цены','mass')
        second=self.ingredient('Второй без цены','volume')
        self.price(ingredient,'2026-03-02','1','kg','125')  # the selected day is before it
        r=self.recipe('Неполная рецептура','1','serving',[row('ingredient',ingredient,'100','g'),
                                                         row('ingredient',second,'10','ml')])
        query=self.request(r,ingredient,amount='0')
        raw=self.book.saved()
        first=self.json('POST',self.route,query)['scenario']
        self.assertEqual((first['recordedPrice'],first['recordedContribution'],first['proposedContribution'],
                         first['recordedTotal'],first['proposedTotal'],first['delta']),(None,None,'0.00',None,None,None))
        self.assertEqual({entry['id'] for entry in first['recordedMissingIngredients']},{ingredient,second})
        self.assertEqual([entry['id'] for entry in first['proposedMissingIngredients']],[second])
        self.assertEqual(self.book.saved(),raw)
        self.price(second,'2026-03-01','1','l','100')
        changed=self.book.saved()
        now=self.json('POST',self.route,{**query,'revision':self.state()['revision']})['scenario']
        self.assertEqual((now['recordedTotal'],now['proposedTotal'],now['delta']),(None,'1.00',None))
        self.assertEqual(now['proposedMissingIngredients'],[])
        self.assertEqual([entry['id'] for entry in now['recordedMissingIngredients']],[ingredient])
        self.assertEqual(self.book.saved(),changed)

    def test_explicit_one_compatible_leaf_and_no_attachment_on_stale_or_invalid(self):
        flour=self.ingredient('Учебная мука','mass')
        unrelated=self.ingredient('Неиспользуемый сахар','mass')
        self.price(flour,'2026-03-01','1','kg','120')
        recipe=self.recipe('Учебная лепёшка','1','serving',[row('ingredient',flour,'250','g')])
        payload=self.request(recipe,flour)
        before=self.book.saved(); part=payload['proposal']
        invalid=({'format':'csv'},{'quantity':None},{'unit':'pc'},{'date':'2026-02-29'},
                 {'proposal':None},{'proposal':[part]},{'proposal':{**part,'ingredientId':unrelated}},
                 {'proposal':{**part,'packUnit':'l'}},{'proposal':{**part,'amount':50}},
                 {'proposal':{**part,'effectiveDate':'2026-03-01'}},{'proposal':{**part,'currency':'EUR'}})
        for extra in invalid:
            with self.subTest(extra=extra):
                result=self.http('POST',self.route,{**payload,**extra},400)
                self.assertEqual(result.json()['error'],'invalid')
                self.assertNotIn('content-disposition',result.headers)
                self.assertNotIn('scenario',result.json())
        self.assertEqual(self.book.saved(),before)
        second=RunningBook(self.folder/'Другой редактор'); second.port=self.book.port
        changed=second.api('PATCH','/api/ingredients',{'revision':payload['revision'],'id':flour,'name':'Новое учебное имя'})
        self.assertEqual(changed.status,200)
        complete=self.book.saved()
        stale=self.http('POST',self.route,payload,409)
        self.assertEqual(stale.json()['error'],'stale')
        self.assertNotIn('scenario',stale.json())
        self.assertNotIn('content-disposition',stale.headers)
        latest=self.json('POST',self.route,{**payload,'revision':changed.json()['revision']})['scenario']
        self.assertEqual(latest['ingredient']['name'],'Новое учебное имя')
        self.assertEqual((latest['recordedTotal'],latest['proposedTotal'],latest['delta']),('30.00','37.50','7.50'))
        self.assertEqual(self.book.saved(),complete)


if __name__=='__main__':
    unittest.main()
