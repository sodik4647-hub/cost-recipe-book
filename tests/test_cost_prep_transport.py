"""Independent actual localhost batch prep, exact amount and revision checks."""
from concurrent.futures import ThreadPoolExecutor
import csv
import io
from threading import Barrier
import unittest

from crb_acceptance import BookCase,RunningBook
from test_cost_transport_version import row


def selected(recipe,quantity='1',unit='serving'):
    return {'recipeId':recipe,'quantity':quantity,'unit':unit}


class CostPrepTransport(BookCase):
    route='/api/quote/prep'

    def ingredient(self,name,dimension):
        output=self.change('POST','/api/ingredients',name=name,dimension=dimension)
        return output['ingredients'][-1]['id']

    def price(self,id,day,quantity,unit,amount):
        self.change('POST','/api/prices',ingredientId=id,effectiveDate=day,
                    packQuantity=quantity,packUnit=unit,amount=amount)

    def recipe(self,name,qty,unit,items):
        result=self.change('POST','/api/recipes',name=name,yieldQuantity=qty,yieldUnit=unit,items=items)
        return result['recipes'][-1]['id']

    def request(self,items,day='2026-03-01'):
        return {'revision':self.state()['revision'],'date':day,'recipes':items}

    def test_explicit_recipes_consolidate_shared_gross_and_missing_keeps_known_rows_visible(self):
        flour=self.ingredient('Учебная мука','mass')
        cream=self.ingredient('Учебные сливки','volume')
        missing=self.ingredient('Учебное какао','mass')
        self.price(flour,'2026-03-01','1','kg','120')
        self.price(cream,'2026-03-01','1','l','250')
        base=self.recipe('Основа','4','serving',[row('ingredient',flour,'200','g'),
                                                 row('ingredient',cream,'190','ml','5')])
        tart=self.recipe('Мини-тарт','1','serving',[row('recipe',base,'0.5','serving')])
        crumbs=self.recipe('Посыпка','100','g',[row('ingredient',flour,'0.075','kg'),row('ingredient',missing,'5','g')])
        unused=self.recipe('Не включено','1','serving',[row('ingredient',missing,'999','g')])
        before=self.book.saved(); state=self.state()
        req=self.request([selected(tart),selected(base,'4'),selected(crumbs,'0,1','kg')])
        result=self.json('POST',self.route,req)['prep']
        self.assertEqual((result['recipeCount'],result['ingredientCount'],result['total']),(3,3,None))
        self.assertEqual([x['recipeId'] for x in result['recipes']],[tart,base,crumbs])
        self.assertNotIn(unused,[x['recipeId'] for x in result['recipes']])
        self.assertEqual([x['targetCost'] for x in result['recipes']],['9.25','74.00',None])
        merged={x['id']:x for x in result['ingredients']}
        self.assertEqual((merged[flour]['grossQuantity'],merged[flour]['grossUnit'],merged[flour]['cost']),('300','g','36.00'))
        self.assertEqual((merged[cream]['grossQuantity'],merged[cream]['grossUnit'],merged[cream]['cost']),('225','ml','56.25'))
        self.assertEqual((merged[missing]['grossQuantity'],merged[missing]['cost'],merged[missing]['price']),('5',None,None))
        self.assertEqual(result['missingIngredients'],[{'id':missing,'name':'Учебное какао'}])
        export=self.http('POST',self.route,{**req,'format':'csv'})
        self.assertEqual(export.headers['content-disposition'],'attachment; filename="cost-recipe-prep.csv"')
        text=export.body.decode('utf-8-sig')
        self.assertTrue(all(ident not in text for ident in (flour,cream,missing,base,tart,crumbs,unused)))
        lines=list(csv.DictReader(io.StringIO(text)))
        self.assertEqual([line['rowKind'] for line in lines],['summary','recipe','recipe','recipe','ingredient','ingredient','ingredient'])
        self.assertEqual((lines[0]['cost'],lines[0]['status'],lines[0]['missingIngredients']),('','unknown','Учебное какао'))
        self.assertEqual(self.state(),state)
        self.assertEqual(self.book.saved(),before)
        self.assertEqual(self.book.stop(),0); self.book.start()
        self.assertEqual(self.json('POST',self.route,req)['prep'],result)
        self.assertEqual(self.book.saved(),before)

    def test_batch_total_uses_exact_merged_not_rounded_recipe_lines(self):
        beads=self.ingredient('Учебные гранулы','count')
        self.price(beads,'2026-03-01','2','pc','0.01')
        first=self.recipe('Гранулы 1','1','pc',[row('ingredient',beads,'1','pc')])
        second=self.recipe('Гранулы 2','1','pc',[row('ingredient',beads,'1','pc')])
        request=self.request([selected(first,unit='pc'),selected(second,unit='pc')])
        before=self.book.saved()
        value=self.json('POST',self.route,request)['prep']
        self.assertEqual([item['targetCost'] for item in value['recipes']],['0.01','0.01'])
        self.assertEqual((value['total'],value['ingredients'][0]['grossQuantity'],value['ingredients'][0]['cost']),('0.01','2','0.01'))
        self.assertEqual(self.book.saved(),before)

    def test_eight_distinct_current_recipes_bound_and_normal_concurrent_price_refresh(self):
        base=self.ingredient('Общее сырьё','mass')
        self.price(base,'2026-03-01','1','kg','120')
        items=[self.recipe(f'Фиктивная порция {i}','1','serving',[row('ingredient',base,'100','g')]) for i in range(9)]
        scope=self.request([selected(i) for i in reversed(items[:8])],day='2026-03-02')
        original=self.book.saved(); first=self.json('POST',self.route,scope)
        self.assertEqual((first['prep']['recipeCount'],first['prep']['ingredientCount'],first['prep']['total']),(8,1,'96.00'))
        invalid=([],[selected(i) for i in items],[selected(items[0]),selected(items[0],'2')],
                 [selected(items[0],unit='pc')],None,{'recipeId':items[0]})
        for choices in invalid:
            with self.subTest(choices=choices):
                refused=self.http('POST',self.route,{**scope,'recipes':choices,'format':'csv'},400)
                self.assertEqual(refused.json()['error'],'invalid')
                self.assertNotIn('content-disposition',refused.headers)
        self.assertEqual(self.book.saved(),original)
        peer=RunningBook(self.folder/'Другой редактор'); peer.port=self.book.port
        produce={'revision':scope['revision'],'ingredientId':base,'effectiveDate':'2026-03-02',
                 'packQuantity':'1','packUnit':'kg','amount':'150'}
        gate=Barrier(2)
        def writer():
            gate.wait(timeout=4)
            return peer.api('POST','/api/prices',produce)
        def reader():
            gate.wait(timeout=4)
            return self.book.api('POST',self.route,scope)
        with ThreadPoolExecutor(max_workers=2) as threads:
            write=threads.submit(writer); read=threads.submit(reader)
            accepted=write.result(timeout=12); concurrent=read.result(timeout=12)
        self.assertEqual(accepted.status,200)
        if concurrent.status==200:
            self.assertEqual(concurrent.json(),first)
        else:
            self.assertEqual((concurrent.status,concurrent.json()['error']),(409,'stale'))
        changed=self.book.saved(); self.assertNotEqual(changed,original)
        stale=self.http('POST',self.route,{**scope,'format':'csv'},409)
        self.assertEqual(stale.json()['error'],'stale')
        self.assertNotIn('content-disposition',stale.headers)
        fresh={**scope,'revision':accepted.json()['revision']}
        after=self.json('POST',self.route,fresh)
        self.assertEqual(after['prep']['total'],'120.00')
        self.assertEqual(self.book.saved(),changed)
        self.assertEqual(self.book.stop(),0); self.book.start()
        self.assertEqual(self.json('POST',self.route,fresh),after)
        self.assertEqual(self.book.saved(),changed)


if __name__=='__main__':
    unittest.main()
