"""Independent local storage+HTTP semantics for the recorded pricing book."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
import csv
import io
import json
import stat
import unittest

from crb_acceptance import BookCase,RunningBook


def row(kind,ref,qty,unit,loss='0'):
    return {'kind':kind,'refId':ref,'quantity':qty,'unit':unit,'lossPct':loss}


class CostTransportVersion(BookCase):
    def ingredient(self,name,dimension='mass'):
        return self.change('POST','/api/ingredients',name=name,dimension=dimension)['ingredients'][-1]['id']

    def price(self,id,day,amount,qty='1',unit='kg'):
        return self.change('POST','/api/prices',ingredientId=id,effectiveDate=day,
                           amount=amount,packQuantity=qty,packUnit=unit)

    def recipe(self,name,qty,unit,items):
        accepted=self.change('POST','/api/recipes',name=name,yieldQuantity=qty,yieldUnit=unit,items=items)
        return accepted['recipes'][-1]['id']

    def test_one_concurrent_writer_and_second_client_reads_exact_backup(self):
        self.assertIsNone(self.book.saved())
        revision=self.state()['revision']; gate=Barrier(2)
        def save(name):
            gate.wait(timeout=5)
            return self.book.api('POST','/api/ingredients',{'revision':revision,'name':name,'dimension':'mass'})
        with ThreadPoolExecutor(max_workers=2) as pool:
            first=pool.submit(save,'Вымышленное зерно')
            second=pool.submit(save,'Учебная мука')
            results=[future.result(timeout=10) for future in (first,second)]
        self.assertEqual(sorted(result.status for result in results),[200,409])
        accepted,rejected=sorted(results,key=lambda result:result.status)
        self.assertEqual(rejected.json()['error'],'stale')
        self.assertEqual(len(accepted.json()['ingredients']),1)
        self.assertEqual(accepted.json()['revision'],revision+1)
        saved=self.book.saved()
        self.assertIsNotNone(saved)
        self.assertEqual(stat.S_IMODE(self.book.path.stat().st_mode)&0o077,0)
        self.assertEqual(self.http('GET','/api/backup').body,saved[0])
        self.assertEqual(self.book.stop(),0); self.book.start()
        self.assertEqual(self.state(),accepted.json())
        self.assertEqual(self.book.saved(),saved)

    def test_currency_and_canonical_duplicate_price_preserve_exact_historical_bytes(self):
        configured=self.change('PATCH','/api/settings',currency='EUR')
        self.assertEqual(configured['currency'],'EUR')
        ingredient=self.ingredient('Мука для демо')
        registered=self.price(ingredient,'2026-02-01','120,0')
        original=self.book.saved()
        same=self.price(ingredient,'2026-02-01','120.00',qty='1,00')
        self.assertEqual(same,registered)
        self.assertEqual(self.book.saved(),original)
        same_currency=self.change('PATCH','/api/settings',currency='EUR')
        self.assertEqual(same_currency,registered)
        self.assertEqual(self.book.saved(),original)
        updates=(('PATCH','/api/settings',{'currency':'RUB'},'currency_locked'),
                 ('POST','/api/prices',{'ingredientId':ingredient,'effectiveDate':'2026-02-01',
                    'packQuantity':'1','packUnit':'kg','amount':'121.00'},'price_conflict'))
        for verb,path,body,error in updates:
            refused=self.json(verb,path,{'revision':registered['revision'],**body},expected=409)
            self.assertEqual(refused['error'],error)
            self.assertEqual(self.book.saved(),original)
        self.assertEqual(self.state(),registered)

    def test_selected_compare_and_explicit_null_rejected_no_write(self):
        ingredient=self.ingredient('Мука учебной партии')
        self.price(ingredient,'2026-02-01','120')
        named=self.recipe('Партия без округления на строках','1','kg',[row('ingredient',ingredient,'200','g')])
        state=self.state(); original=self.book.saved()
        base={'revision':state['revision'],'recipeId':named,'date':'2026-02-01',
              'quantity':'500','unit':'g','compare':{'quantity':'0,25','unit':'kg'}}
        quoted=self.json('POST','/api/quote',base)
        self.assertEqual((quoted['quote']['batchCost'],quoted['quote']['unitCost'],quoted['quote']['targetCost'],
                         quoted['comparison']['targetCost']),('24.00','24.00','12.00','6.00'))
        exported=self.http('POST','/api/quote',{**base,'format':'csv'})
        self.assertEqual(exported.headers['content-disposition'],'attachment; filename="cost-recipe-quote.csv"')
        rendered=list(csv.DictReader(io.StringIO(exported.body.decode('utf-8-sig'))))
        self.assertEqual([(item['scenario'],item['targetCost']) for item in rendered if item['rowKind']=='summary'],
                         [('quote','12.00'),('comparison','6.00')])
        invalid=({'quantity':None},{'unit':None},{'quantity':0.5},{'compare':None},
                 {'compare':{'quantity':None,'unit':'kg'}},{'compare':{'quantity':'0.5','unit':None}},
                 {'compare':{'quantity':'0.5','unit':'serving'}})
        for change in invalid:
            with self.subTest(change=change):
                out=self.http('POST','/api/quote',{**base,**change,'format':'csv'},400)
                self.assertEqual(out.json()['error'],'invalid')
                self.assertNotIn('content-disposition',out.headers)
        self.assertEqual(self.state(),state)
        self.assertEqual(self.book.saved(),original)

    def test_restore_refuses_active_empty_workspace_and_existing_bytes(self):
        self.ingredient('Вымышленная манка')
        before=self.book.saved()
        download=self.folder/'Скачанный учебный архив.json'
        download.write_bytes(self.http('GET','/api/backup').body)
        target=self.folder/'Новая отдельная копия.json'
        with RunningBook(target) as other:
            self.assertIsNone(other.saved())
            rejected=self.book.cli('restore-backup',download,'--db',target)
            self.assertNotEqual(rejected.returncode,0)
            self.assertIn('открыт другим экземпляром',rejected.stderr)
            self.assertIsNone(other.saved())
        restored=self.book.cli('restore-backup',download,'--db',target)
        self.assertEqual(restored.returncode,0,restored.stderr)
        self.assertEqual(target.read_bytes(),download.read_bytes())
        self.assertEqual(json.loads(restored.stdout)['ingredientCount'],1)
        with RunningBook(target) as twin:
            self.assertEqual(twin.api('GET','/api/state').json(),self.state())
            self.assertEqual(twin.api('GET','/api/backup').body,download.read_bytes())
        denied=self.book.cli('restore-backup',download,'--db',target)
        self.assertNotEqual(denied.returncode,0)
        self.assertIn('уже существует',denied.stderr)
        self.assertEqual(target.read_bytes(),download.read_bytes())
        self.assertEqual(self.book.saved(),before)


if __name__=='__main__':
    unittest.main()
