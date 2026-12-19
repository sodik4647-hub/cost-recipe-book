"""Actual local Chromium prep list, merged gross preview and explicit scoped CSV."""
import csv
import io
import re

from crb_acceptance import BrowserCase, ROOT

DEMO=ROOT/'examples'/'paper-bakery-demo-backup.json'
ROUTE='/api/quote/prep'


class PrepBrowser(BrowserCase):
    def open(self,*,demo=True,touch=False):
        from playwright.sync_api import expect
        if demo:
            pristine=DEMO.read_bytes()
            self.assertEqual(self.book.stop(),0)
            restored=self.book.cli('restore-backup',DEMO,'--db',self.book.path)
            self.assertEqual(restored.returncode,0,restored.stderr)
            self.book.start()
            self.assertEqual(self.book.saved()[0],pristine)
            self.addCleanup(lambda: self.assertEqual(DEMO.read_bytes(),pristine))
        page=self.page(is_mobile=touch,has_touch=touch,timezone_id='Pacific/Kiritimati')
        with page.expect_response(lambda r:r.url.endswith('/api/state')) as data:
            page.goto(self.book.origin,wait_until='domcontentloaded')
        self.assertEqual(data.value.status,200)
        page.locator('#prep-summary').press('Enter')
        expect(page.locator('#prep-form')).to_be_visible()
        return page,data.value.json()

    def queue(self,page,choice,index,quantity='1',unit='serving'):
        from playwright.sync_api import expect
        row=page.locator('#prep-lines .prep-line')
        if row.count()<=index:
            page.locator('#prep-add').press('Enter')
            expect(row).to_have_count(index+1)
        active=row.nth(index)
        active.locator('.prep-recipe').select_option(choice)
        active.locator('.prep-quantity').fill(quantity)
        active.locator('.prep-unit').select_option(unit)

    def verify(self,page):
        from playwright.sync_api import expect
        with page.expect_response(lambda r:r.url.endswith(ROUTE) and r.request.method=='POST') as request:
            page.locator('#prep-preview').press('Enter')
        self.assertEqual(request.value.status,200,request.value.text()[:250])
        expect(page.locator('#prep-result')).to_be_visible()
        return request.value.json()['prep']

    def test_mobile_one_scope_preview_unknown_and_later_explicit_scoped_file(self):
        from playwright.sync_api import expect
        page,state=self.open(touch=True)
        q=page.locator
        ids={x['name']:x['id'] for x in state['recipes']}
        snap=self.book.saved()
        q('#prep-date').fill('2026-10-14')
        self.queue(page,ids['Сливочная основа'],0,'3')
        self.queue(page,ids['Мини-тарт'],1,'2')
        expect(q('#prep-export')).to_be_disabled()
        first=self.verify(page)
        self.assertEqual((first['total'],first['ingredientCount'],first['recipeCount']),('74.00',2,2))
        expect(q('#prep-totals')).to_contain_text('74,00')
        expect(q('#prep-ingredients')).to_contain_text('200 г')
        expect(q('#prep-ingredients')).to_contain_text('200 мл')
        expect(q('#prep-recipes').get_by_text('Сливочная основа',exact=True)).to_have_count(1)
        self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
        self.assertEqual(self.book.saved(),snap)
        q('#prep-add').press('Enter')
        expect(q('#prep-lines .prep-line')).to_have_count(3)
        expect(q('#prep-result')).to_be_hidden()
        expect(q('#prep-export')).to_be_disabled()
        self.queue(page,ids['Какао-тест'],2)
        later=self.verify(page)
        self.assertIsNone(later['total'])
        expect(q('#prep-missing')).to_contain_text('Какао')
        expect(q('#prep-totals')).to_contain_text(re.compile(r'неизвест|нет цены|недоступ',re.I))
        self.assertEqual(self.book.saved(),snap)
        with page.expect_download() as downloaded:
            q('#prep-export').tap()
        self.assertEqual(downloaded.value.suggested_filename,'cost-recipe-prep.csv')
        table=list(csv.DictReader(io.StringIO(downloaded.value.path().read_bytes().decode('utf-8-sig'))))
        self.assertEqual([x['rowKind'] for x in table].count('recipe'),3)
        self.assertEqual([x['rowKind'] for x in table].count('ingredient'),3)
        missing=next(r for r in table if r['rowKind']=='summary')
        self.assertEqual((missing['cost'],missing['status']),('','unknown'))
        self.assertEqual(self.book.saved(),snap)
        q('#prep-clear').press('Enter')
        expect(q('#prep-date')).to_have_value('2026-10-14')
        expect(q('#prep-result')).to_be_hidden()
        expect(q('#prep-lines .prep-line')).to_have_count(0)
        expect(q('#prep-add')).to_be_focused()

    def test_eight_distinct_native_options_add_remove_no_unplanned_capture(self):
        from playwright.sync_api import expect
        state=self.change('POST','/api/ingredients',name='Семена синтетические',dimension='count')
        ingredient=state['ingredients'][0]
        self.change('POST','/api/prices',ingredientId=ingredient['id'],effectiveDate='2026-11-01',
                    packQuantity='3',packUnit='pc',amount='1.02')
        for i in range(9):
            self.change('POST','/api/recipes',name=f'Пробная линейка {i}',yieldQuantity='2',yieldUnit='serving',
                        items=[{'kind':'ingredient','refId':ingredient['id'],'quantity':'1','unit':'pc','lossPct':'0'}])
        page,data=self.open(demo=False)
        q=page.locator
        original=self.book.saved()
        q('#prep-date').fill('2026-11-01')
        ids=[r['id'] for r in data['recipes']]
        self.queue(page,ids[0],0,'2')
        self.queue(page,ids[1],1,'2')
        duplicate=q('#prep-lines .prep-line').nth(1).locator(f'.prep-recipe option[value="{ids[0]}"]')
        expect(duplicate).to_have_count(1)
        self.assertTrue(duplicate.evaluate('(o) => o.disabled'))
        for i in range(2,8):
            self.queue(page,ids[i],i,'2')
        expect(q('#prep-add')).to_be_disabled()
        expect(q('#prep-lines .prep-line')).to_have_count(8)
        self.assertEqual(self.book.saved(),original)
        full=self.verify(page)
        self.assertEqual((full['total'],full['recipeCount'],full['ingredientCount']),('2.72',8,1))
        self.assertEqual([row['recipeId'] for row in full['recipes']],ids[:8])
        existing=q('#prep-lines .prep-line').nth(4)
        existing.locator('.prep-remove').press('Enter')
        expect(q('#prep-result')).to_be_hidden()
        expect(q('#prep-add')).to_be_enabled()
        self.queue(page,ids[8],7,'2')
        now=self.verify(page)
        self.assertEqual(now['total'],'2.72')
        self.assertEqual([row['recipeId'] for row in now['recipes']],ids[:4]+ids[5:9])
        self.assertEqual(self.book.saved(),original)
