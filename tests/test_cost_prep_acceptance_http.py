"""Actual operator prep across multiple saved recipes; zero purchasing or book mutation."""
import csv
from fractions import Fraction
import io
import random

from crb_acceptance import BookCase, ROOT

DEMO=ROOT/'examples'/'paper-bakery-demo-backup.json'
ROUTE='/api/quote/prep'


def choose(r,q,u='serving'):
    return {'recipeId':r['id'],'quantity':str(q),'unit':u}


def ingredient_item(source,q,u,loss='0',kind='ingredient'):
    return {'kind':kind,'refId':source['id'],'quantity':str(q),'unit':u,'lossPct':str(loss)}


def cents(value):
    minor, remainder=divmod(value.numerator*100,value.denominator)
    minor += remainder*2 >= value.denominator
    return f'{minor//100}.{minor%100:02d}'


class PrepAcceptance(BookCase):
    def open_demo(self):
        before=DEMO.read_bytes()
        self.assertEqual(self.book.stop(),0)
        restored=self.book.cli('restore-backup',DEMO,'--db',self.book.path)
        self.assertEqual(restored.returncode,0,restored.stderr)
        self.book.start()
        self.assertEqual(self.book.saved()[0],before)
        self.addCleanup(lambda: self.assertEqual(DEMO.read_bytes(),before))
        state=self.state()
        return {r['name']:r for r in state['recipes']},{r['name']:r for r in state['ingredients']}

    def params(self, recipes, day='2026-10-14', **kwargs):
        return {'date':day,'revision':self.state()['revision'],'recipes':recipes,**kwargs}

    def plan(self, recipes, day='2026-10-14'):
        return self.json('POST',ROUTE,self.params(recipes,day))['prep']

    def ingredient(self, name, dimension):
        state=self.change('POST','/api/ingredients',name=name,dimension=dimension)
        return next(x for x in state['ingredients'] if x['name']==name)

    def cost(self, row, day, qty, unit, money):
        return self.change('POST','/api/prices',ingredientId=row['id'],effectiveDate=day,
                           packQuantity=str(qty),packUnit=unit,amount=str(money))

    def recipe(self, name, q, unit, lines):
        state=self.change('POST','/api/recipes',name=name,yieldQuantity=str(q),yieldUnit=unit,items=lines)
        return next(x for x in state['recipes'] if x['name']==name)

    def test_batch_and_nested_target_share_one_gross_row_each_in_requested_order(self):
        rec, ing=self.open_demo()
        base=rec['Сливочная основа']; tart=rec['Мини-тарт']
        chosen=[choose(tart,2),choose(base,3)]
        snapshot=self.book.saved()
        first=self.plan(chosen)
        self.assertEqual((first['recipeCount'],first['ingredientCount'],first['total']),(2,2,'74.00'))
        self.assertEqual([x['recipeId'] for x in first['recipes']],[tart['id'],base['id']])
        self.assertEqual([x['targetCost'] for x in first['recipes']],['18.50','55.50'])
        lines={x['id']:x for x in first['ingredients']}
        self.assertEqual(set(lines),{ing['Мука']['id'],ing['Сливки']['id']})
        self.assertEqual((Fraction(lines[ing['Мука']['id']]['grossQuantity']),lines[ing['Мука']['id']]['grossUnit'],
                          lines[ing['Мука']['id']]['cost']), (200,'g','24.00'))
        self.assertEqual((Fraction(lines[ing['Сливки']['id']]['grossQuantity']),lines[ing['Сливки']['id']]['grossUnit'],
                          lines[ing['Сливки']['id']]['cost']), (200,'ml','50.00'))
        later=self.plan(chosen,'2026-10-15')
        self.assertEqual(later['total'],'80.00')
        self.assertEqual(first['missingIngredients'],[])
        self.assertEqual(later['missingIngredients'],[])
        self.assertEqual(self.book.saved(),snapshot)

    def test_unknown_whole_total_keeps_known_ingredients_and_recipe_totals_explicit(self):
        rec, ing=self.open_demo()
        mix=[choose(rec['Сливочная основа'],3),choose(rec['Мини-тарт'],2),choose(rec['Какао-тест'],1)]
        source=self.book.saved()
        plan=self.plan(mix)
        self.assertIsNone(plan['total'])
        self.assertEqual(plan['missingIngredients'],[{'id':ing['Какао']['id'],'name':'Какао'}])
        by_name={r['name']:r for r in plan['ingredients']}
        self.assertEqual((by_name['Какао']['cost'],by_name['Какао']['price']), (None,None))
        self.assertEqual((Fraction(by_name['Мука']['grossQuantity']),by_name['Мука']['cost']), (225,'27.00'))
        self.assertEqual((Fraction(by_name['Сливки']['grossQuantity']),by_name['Сливки']['cost']), (225,'56.25'))
        self.assertEqual([row['targetCost'] for row in plan['recipes']],['55.50','18.50',None])
        self.assertEqual(self.book.saved(),source)
        self.cost(ing['Какао'],'2026-10-14',1,'kg','0.00')
        stored=self.book.saved()
        free=self.plan(mix)
        cocoa=next(row for row in free['ingredients'] if row['name']=='Какао')
        self.assertEqual((free['total'],cocoa['cost'],cocoa['price']['amount']),('83.25','0.00','0.00'))
        self.assertEqual(free['missingIngredients'],[])
        self.assertEqual(self.book.saved(),stored)

    def test_actual_max_eight_distinct_and_invalid_does_not_change_revision_or_bytes(self):
        a=self.ingredient('Тестовый пробный набор','count')
        self.cost(a,'2026-11-01',6,'pc','12.00')
        choices=[self.recipe(f'Серия {i}',1,'serving',[ingredient_item(a,1,'pc')]) for i in range(9)]
        selected=[choose(row,1) for row in choices]
        snap=self.book.saved()
        self.assertEqual(self.plan(selected[:1],'2026-11-01')['total'],'2.00')
        grouped=self.plan(selected[:8],'2026-11-01')
        self.assertEqual((grouped['recipeCount'],grouped['ingredientCount'],grouped['total']),(8,1,'16.00'))
        self.assertEqual((grouped['ingredients'][0]['grossUnit'],Fraction(grouped['ingredients'][0]['grossQuantity'])),('pc',8))
        for bad in ([],selected,selected[:1]*2,[{**selected[0],'quantity':'0'}],
                    [{**selected[0],'unit':'pc'}],[{**selected[0],'recipeId':'d9'*16}]):
            self.http('POST',ROUTE,self.params(bad,'2026-11-01'),400)
        for day in ('2026-02-29','1999-12-31',''):
            self.http('POST',ROUTE,self.params(selected[:1],day),400)
        self.assertEqual(self.book.saved(),snap)

    def test_combined_raw_cost_not_sum_of_rounded_small_targets(self):
        a=self.ingredient('Дробный остаток','mass')
        self.cost(a,'2027-01-01',2,'g','0.01')
        picks=[]
        for i in range(2):
            r=self.recipe(f'Крошечная партия {i}',1,'serving',[ingredient_item(a,1,'g')])
            picks.append(choose(r,'1'))
        aggregate=self.plan(picks,'2027-01-01')
        self.assertEqual([r['targetCost'] for r in aggregate['recipes']],['0.01','0.01'])
        self.assertEqual(aggregate['ingredients'][0]['cost'],'0.01')
        self.assertEqual(aggregate['total'],'0.01')

    def test_one_date_exact_scope_in_csv_no_private_ids_and_stale_refuses_entire_file(self):
        rec, ing=self.open_demo()
        selected=[choose(rec['Мини-тарт'],2),choose(rec['Какао-тест'],'0.5')]
        state=self.state(); read=self.book.saved()
        req=self.params(selected,format='csv')
        fresh=self.http('POST',ROUTE,req)
        self.assertIn('cost-recipe-prep.csv',fresh.headers['content-disposition'])
        text=fresh.body.decode('utf-8-sig')
        rows=list(csv.DictReader(io.StringIO(text)))
        self.assertEqual([r['rowKind'] for r in rows].count('ingredient'),3)
        self.assertEqual([r['rowKind'] for r in rows].count('recipe'),2)
        summary=next(r for r in rows if r['rowKind']=='summary')
        self.assertEqual((summary['date'],summary['cost'],summary['status']),('2026-10-14','','unknown'))
        self.assertIn('Какао',summary['missingIngredients'])
        for r in state['ingredients']+state['recipes']:
            self.assertNotIn(r['id'],text)
        self.assertNotIn('Сливочная основа',text) # Nested leaf appears, not an unselected recipe row.
        self.assertEqual(self.book.saved(),read)
        self.cost(ing['Мука'],'2026-10-14',1,'kg','130.00')
        exact=self.book.saved()
        stale=self.http('POST',ROUTE,req,409)
        self.assertNotIn('content-disposition',stale.headers)
        self.assertEqual(stale.json()['error'],'stale')
        self.assertEqual(self.book.saved(),exact)

    def test_seeded_mixed_dimension_combined_wire_vs_independent_fraction_oracle(self):
        rnd=random.Random(616)
        a=self.ingredient('Расход по массе','mass'); b=self.ingredient('Расход по объёму','volume')
        self.cost(a,'2027-01-01',400,'g', '25.13')
        self.cost(a,'2027-02-01',1,'kg','80.07')
        self.cost(b,'2027-01-01','0.750','l','45.75')
        nodes=[]; per_leaf=[]
        for i in range(8):
            mg=rnd.randrange(1,799); ml=rnd.randrange(1,991); discard=rnd.randrange(1,47)
            yield_q=rnd.randrange(1,12)
            rows=[ingredient_item(a,f'0.{mg:03d}','kg',discard),ingredient_item(b,ml,'ml',5)]
            direct=(Fraction(mg)*100/(100-discard),Fraction(ml)*100/95)
            if i:
                rows.append(ingredient_item(nodes[-1],'0.125','serving',2,kind='recipe'))
                nested=per_leaf[-1]
                direct=tuple(direct[j]+nested[j]*Fraction('0.125')*100/98 for j in (0,1))
            p=self.recipe(f'Независимый рецепт {i}',yield_q,'serving',rows)
            nodes.append(p); per_leaf.append(tuple(v/yield_q for v in direct))
        saved=self.book.saved()
        for i in range(12):
            targets=[rnd.randrange(1,6000) for _ in range(8)]
            day, gram_price=('2027-01-31',Fraction('25.13')/400) if i%2 else ('2027-02-01',Fraction('80.07')/1000)
            wire=[choose(p,f'{target//1000}.{target%1000:03d}') for p,target in zip(nodes,targets)]
            calc=self.plan(wire,day)
            independently=[sum(per_leaf[k][j]*Fraction(targets[k],1000) for k in range(8)) for j in (0,1)]
            expected=cents(independently[0]*gram_price + independently[1]*Fraction('45.75')/750)
            self.assertEqual(calc['total'],expected, (i,calc))
            merged={row['id']:row for row in calc['ingredients']}
            for key, units, cost in [(a['id'],'g',gram_price),(b['id'],'ml',Fraction('45.75')/750)]:
                idx=0 if key==a['id'] else 1
                self.assertEqual((merged[key]['grossUnit'],merged[key]['cost']),(units,cents(independently[idx]*cost)))
        self.assertEqual(self.book.saved(),saved)
