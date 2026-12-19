"""Use the published contract through real local HTTP and exact dated pack arithmetic."""
from datetime import date
from fractions import Fraction
import csv
import io
import json

from crb_acceptance import BookCase, ROOT

HISTORY = '/api/quote/history'
DEMO = ROOT/'examples'/'paper-bakery-demo-backup.json'


def item(kind, row, units, unit, loss='0'):
    return {'kind':kind, 'refId':row['id'], 'quantity':str(units), 'unit':unit, 'lossPct':str(loss)}


class DatedCostAcceptance(BookCase):
    def ingredient(self, name, dimension='mass'):
        state = self.change('POST','/api/ingredients',name=name,dimension=dimension)
        return next(x for x in state['ingredients'] if x['name']==name)

    def cost(self, row, day, amount, qty=5, unit='g'):
        return self.change('POST','/api/prices',ingredientId=row['id'],effectiveDate=day,
                           packQuantity=str(qty),packUnit=unit,amount=str(amount))

    def recipe(self, name, batch_yield, unit, lines):
        state = self.change('POST','/api/recipes',name=name,yieldQuantity=str(batch_yield),yieldUnit=unit,items=lines)
        return next(r for r in state['recipes'] if r['name']==name)

    def params(self, r, a, b, q='1', unit='serving', revision=None, **extra):
        return {'revision':self.state()['revision'] if revision is None else revision,
                'recipeId':r['id'],'fromDate':a,'toDate':b,'quantity':str(q),'unit':unit,**extra}

    def history(self, *args, **kwargs):
        return self.json('POST',HISTORY,self.params(*args,**kwargs))['history']

    def open_demo(self):
        old = DEMO.read_bytes()
        self.assertEqual(self.book.stop(), 0)
        restored = self.book.cli('restore-backup',DEMO,'--db',self.book.path)
        self.assertEqual(restored.returncode,0,restored.stderr)
        self.assertEqual(self.book.path.read_bytes(),old)
        self.book.start()
        self.addCleanup(lambda: self.assertEqual(DEMO.read_bytes(),old))
        return self.state()

    def test_v1_real_demo_exact_nested_changes_current_recipe_only_and_no_write(self):
        state = self.open_demo()
        base = next(row for row in state['recipes'] if row['name']=='Сливочная основа')
        tart = next(row for row in state['recipes'] if row['name']=='Мини-тарт')
        saved = self.book.saved()
        before = self.history(base,'2026-10-14','2026-10-15',q='1.5')
        self.assertEqual((before['fromCost'],before['toCost'],before['delta']),('27.75','30.00','2.25'))
        middle = self.history(tart,'2026-10-14','2026-10-15')
        self.assertEqual((middle['fromCost'],middle['toCost'],middle['delta']),('9.25','10.00','0.75'))
        rows = {r['name']:r for r in middle['rows']}
        self.assertEqual(len(rows),2)
        flour = rows['Мука']
        self.assertEqual((flour['status'],flour['fromPrice']['effectiveDate'],flour['toPrice']['effectiveDate']),
                         ('superseded','2026-10-01','2026-10-15'))
        self.assertEqual(tuple(flour[k] for k in ('fromCost','toCost','delta')),('3.00','3.75','0.75'))
        self.assertEqual((Fraction(flour['grossQuantity']),flour['grossUnit']), (25,'g'))
        self.assertEqual((rows['Сливки']['status'],rows['Сливки']['delta']),('unchanged','0.00'))
        self.assertEqual(self.book.saved(),saved)
        # Editing the current saved recipe should alter both arms, never simulate an old composition.
        state = self.change('PATCH','/api/recipes',id=tart['id'],name=tart['name'],
                            yieldUnit=tart['yieldUnit'],yieldQuantity=tart['yieldQuantity'],
                            items=[{**tart['items'][0],'quantity':'1'}])
        changed = self.history(tart,'2026-10-14','2026-10-15')
        self.assertEqual((changed['fromCost'],changed['toCost'],changed['delta']),('18.50','20.00','1.50'))
        self.assertEqual(state['ingredients'],json.loads(saved[0])['ingredients'])
        self.assertEqual(base,next(x for x in state['recipes'] if x['id']==base['id']))

    def test_unknown_both_arms_is_not_zero_and_partial_delta_is_not_fabricated(self):
        n = self.ingredient('Новый учёт')
        f = self.ingredient('Бесплатный тест')
        m = self.ingredient('Ждём цену')
        self.cost(n,'2027-01-03','2.00',100)
        self.cost(f,'2026-12-01','0.00',100)
        mixture = self.recipe('Шаблон с неизвестной ценой',4,'serving',
                              [item('ingredient',n,100,'g'),item('ingredient',f,10,'g'),item('ingredient',m,1,'g')])
        parent = self.recipe('Контрольный образец',1,'serving',[item('recipe',mixture,'0.5','serving')]*2)
        snap = self.book.saved()
        result = self.history(parent,'2027-01-01','2027-01-04')
        self.assertTrue(all(result[k] is None for k in ('fromCost','toCost','delta')))
        self.assertEqual({r['id'] for r in result['fromMissingIngredients']},{n['id'],m['id']})
        self.assertEqual({r['id'] for r in result['toMissingIngredients']},{m['id']})
        rows = {r['id']:r for r in result['rows']}
        self.assertEqual((rows[n['id']]['status'],rows[n['id']]['toCost'],rows[n['id']]['delta']),('new_price','0.50',None))
        self.assertEqual((rows[m['id']]['status'],rows[m['id']]['fromCost'],rows[m['id']]['toCost']),('no_price',None,None))
        self.assertEqual((rows[f['id']]['status'],rows[f['id']]['fromCost'],rows[f['id']]['delta']),('unchanged','0.00','0.00'))
        self.assertEqual(self.book.saved(),snap)
        self.cost(m,'2027-01-04','0.00',1)
        partial = self.history(parent,'2027-01-01','2027-01-04')
        self.assertEqual((partial['fromCost'],partial['toCost'],partial['delta']),(None,'0.50',None))

    def test_rounding_true_delta_and_multiple_paths_into_one_ingredient(self):
        a = self.ingredient('Тонкий настил')
        self.cost(a,'2027-01-01','0.02')
        self.cost(a,'2027-01-02','0.03')
        base = self.recipe('Один грамм',2,'serving',[item('ingredient',a,1,'g')])
        parent = self.recipe('Повтор слоя',1,'serving',
                             [item('recipe',base,1,'serving'),item('recipe',base,1,'serving')])
        result = self.history(parent,'2027-01-01','2027-01-02')
        self.assertEqual((result['fromCost'],result['toCost'],result['delta']),('0.00','0.01','0.00'))
        self.assertEqual(len(result['rows']),1)
        row = result['rows'][0]
        self.assertEqual(row['id'],a['id'])
        self.assertEqual(Fraction(row['grossQuantity']),1)
        self.assertEqual((row['fromCost'],row['toCost'],row['delta']),('0.00','0.01','0.00'))

    def test_identical_rates_on_new_dates_have_exact_zero_price_effect(self):
        a = self.ingredient('Одинаковая ставка')
        self.cost(a,'2024-02-28','0.88',220)
        self.cost(a,'2024-02-29','4.00',1,'kg')
        self.cost(a,'2024-03-01','3.00',1,'kg')
        prep = self.recipe('Заготовка по массе','0.5','kg',[item('ingredient',a,200,'g',20)])
        ini = self.history(prep,'2024-02-28','2024-02-29',q='250',unit='g')
        self.assertEqual((ini['fromCost'],ini['toCost'],ini['delta']),('0.50','0.50','0.00'))
        row = ini['rows'][0]
        self.assertEqual(row['status'],'superseded')
        self.assertEqual((Fraction(row['grossQuantity']),row['grossUnit']),(125,'g'))
        later = self.history(prep,'2024-02-29','2024-03-01',q='250',unit='g')
        self.assertEqual((later['fromCost'],later['toCost'],later['delta']),('0.50','0.38','-0.13'))

    def test_csv_user_visible_review_and_stale_or_invalid_never_file(self):
        state = self.open_demo()
        recipe = next(r for r in state['recipes'] if r['name']=='Мини-тарт')
        snapshot = self.book.saved()
        query=self.params(recipe,'2026-10-14','2026-10-15',format='csv')
        fresh = self.http('POST',HISTORY,query)
        self.assertIn('cost-recipe-price-history.csv',fresh.headers['content-disposition'])
        rows=list(csv.DictReader(io.StringIO(fresh.body.decode('utf-8-sig'))))
        self.assertEqual([x['rowKind'] for x in rows].count('summary'),1)
        self.assertEqual([x['rowKind'] for x in rows].count('ingredient'),2)
        text = fresh.body.decode('utf-8-sig')
        for s in ('2026-10-14','2026-10-15','9.25','10.00','0.75','Мука','Сливки'):
            self.assertIn(s,text)
        for row in state['ingredients']+state['recipes']:
            self.assertNotIn(row['id'],text)
        for a,b in [('2026-10-15','2026-10-14'),('2026-10-14','2026-10-14'),
                    ('2026-02-29','2026-10-15'),('1999-12-31','2026-10-15')]:
            invalid=self.http('POST',HISTORY,{**query,'fromDate':a,'toDate':b},400)
            self.assertNotIn('content-disposition',invalid.headers)
        self.assertEqual(self.book.saved(),snapshot)
        self.ingredient('Независимая новая строка')
        shifted=self.book.saved()
        stale=self.http('POST',HISTORY,query,409)
        self.assertEqual(stale.json()['error'],'stale')
        self.assertNotIn('content-disposition',stale.headers)
        self.assertEqual(self.book.saved(),shifted)
