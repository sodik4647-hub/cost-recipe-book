"""Actual Chromium exercise of one read-only hypothetical pack on the older demo."""
from crb_acceptance import BrowserCase, ROOT

DEMO=ROOT/'examples'/'paper-bakery-demo-backup.json'
ROUTE='/api/quote/scenario'


class WhatIfBrowser(BrowserCase):
    def opened(self, *, touch=False):
        from playwright.sync_api import expect
        original=DEMO.read_bytes()
        self.assertEqual(self.book.stop(),0)
        restored=self.book.cli('restore-backup',DEMO,'--db',self.book.path)
        self.assertEqual(restored.returncode,0,restored.stderr)
        self.book.start()
        self.assertEqual(self.book.saved()[0],original)
        self.addCleanup(lambda: self.assertEqual(DEMO.read_bytes(),original))
        page=self.page(is_mobile=touch,has_touch=touch,timezone_id='Asia/Kathmandu')
        with page.expect_response(lambda r:r.url.endswith('/api/state')) as data:
            page.goto(self.book.origin,wait_until='domcontentloaded')
        self.assertEqual(data.value.status,200)
        page.locator('#scenario-summary').press('Enter')
        expect(page.locator('#scenario-form')).to_be_visible()
        return page,data.value.json()

    def inputs(self,page,recipe,ingredient,*,day='2026-10-14',amount='120,00',
               pack='600',pack_unit='g',quantity='1'):
        loc=page.locator
        loc('#scenario-recipe').select_option(recipe)
        loc('#scenario-date').fill(day)
        loc('#scenario-quantity').fill(quantity)
        loc('#scenario-unit').select_option('serving')
        loc('#scenario-ingredient').select_option(ingredient)
        loc('#scenario-pack-quantity').fill(pack)
        loc('#scenario-pack-unit').select_option(pack_unit)
        loc('#scenario-amount').fill(amount)

    def verify(self,page,*,tap=False):
        from playwright.sync_api import expect
        button=page.locator('#scenario-preview')
        with page.expect_response(lambda r:r.url.endswith(ROUTE) and r.request.method=='POST') as received:
            if tap: button.tap()
            else: button.press('Enter')
        self.assertEqual(received.value.status,200,received.value.text()[:300])
        expect(page.locator('#scenario-result')).to_be_visible()
        return received.value.json()['scenario']

    def test_mobile_reachable_ingredients_two_provenances_and_unmodified_browser_backup(self):
        from playwright.sync_api import expect
        page,state=self.opened(touch=True)
        rec=next(r for r in state['recipes'] if r['name']=='Мини-тарт')
        ing={x['name']:x['id'] for x in state['ingredients']}
        snapshot=self.book.saved()
        self.inputs(page,rec['id'],ing['Мука'])
        values=page.locator('#scenario-ingredient option').evaluate_all('(options) => options.map(o=>o.value).filter(Boolean)')
        self.assertEqual(set(values),{ing['Мука'],ing['Сливки']})
        units=page.locator('#scenario-pack-unit option').evaluate_all('(options) => options.map(o=>o.value).filter(Boolean)')
        self.assertEqual(set(units),{'g','kg'})
        self.assertEqual(self.book.saved(),snapshot)
        result=self.verify(page,tap=True)
        self.assertEqual((result['recordedTotal'],result['proposedTotal'],result['delta']),('9.25','11.25','2.00'))
        own=page.locator('#scenario-contributions')
        for label in ('Сохранённая цена','Пробная цена','2026-10-01','25','Не записана'):
            expect(own).to_contain_text(label)
        expect(page.locator('#scenario-totals')).to_contain_text('11,25')
        expect(page.locator('#scenario-result a[download]')).to_have_count(0)
        self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))
        page.locator('#files-summary').tap()
        with page.expect_download() as downloaded:
            page.locator('#backup-download').tap()
        self.assertEqual(downloaded.value.suggested_filename,'cost-recipe-workspace.json')
        self.assertEqual(downloaded.value.path().read_bytes(),snapshot[0])
        self.assertEqual(self.book.saved(),snapshot)
        page.locator('#scenario-clear').press('Enter')
        expect(page.locator('#scenario-result')).to_be_hidden()
        expect(page.locator('#scenario-recipe')).to_have_value('')
        expect(page.locator('#scenario-recipe')).to_be_focused()

    def test_unknown_versus_explicit_zero_and_no_legacy_preview_side_effect(self):
        from playwright.sync_api import expect
        page,state=self.opened()
        rec=next(r for r in state['recipes'] if r['name']=='Какао-тест')
        cocoa=next(i for i in state['ingredients'] if i['name']=='Какао')
        snapshot=self.book.saved()
        self.inputs(page,rec['id'],cocoa['id'],amount='0',pack='100')
        result=self.verify(page)
        self.assertIsNone(result['recordedTotal'])
        self.assertIsNone(result['delta'])
        self.assertEqual(result['proposedTotal'],'9.25')
        expect(page.locator('#scenario-missing')).to_contain_text('По книге нет цены: Какао')
        expect(page.locator('#scenario-missing')).not_to_contain_text('В пробном варианте')
        expect(page.locator('#scenario-contributions')).to_contain_text('0,00')
        self.assertEqual(self.book.saved(),snapshot)

        # The original dated quote still has no price even after the visible hypothetical.
        loc=page.locator
        loc('#quote-recipe').select_option(rec['id'])
        loc('#quote-date').fill('2026-10-14')
        loc('#quote-quantity').fill('1')
        with page.expect_response(lambda r:r.url.endswith('/api/quote')) as quote:
            loc('#quote-preview').press('Enter')
        self.assertIsNone(quote.value.json()['quote']['targetCost'])
        expect(loc('#quote-result')).to_be_visible()
        expect(loc('#scenario-result')).to_be_visible()
        loc('#scenario-date').fill('2026-09-30')
        expect(loc('#scenario-result')).to_be_hidden()
        expect(loc('#quote-result')).to_be_visible()
        partial=self.verify(page)
        self.assertIsNone(partial['proposedTotal'])
        expect(loc('#scenario-missing')).to_contain_text('В пробном варианте нет цены:')
        self.assertEqual(self.book.saved(),snapshot)
