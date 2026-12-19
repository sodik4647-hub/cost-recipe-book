"""Public-facing two-date flow on real Chromium and an immutable original V1 demo."""
import csv
import io
import re

from crb_acceptance import BrowserCase, ROOT

DEMO = ROOT/'examples'/'paper-bakery-demo-backup.json'
HISTORY = '/api/quote/history'


class DatedCostBrowser(BrowserCase):
    def restore_v1_demo(self):
        raw = DEMO.read_bytes()
        self.assertEqual(self.book.stop(),0)
        restored=self.book.cli('restore-backup',DEMO,'--db',self.book.path)
        self.assertEqual(restored.returncode,0,restored.stderr)
        self.assertEqual(self.book.path.read_bytes(),raw)
        self.book.start()
        self.addCleanup(lambda: self.assertEqual(DEMO.read_bytes(),raw))
        return self.state()

    def compare(self,page,recipe,left,right,quantity='1'):
        loc=page.locator
        loc('#history-recipe').select_option(recipe)
        loc('#history-from').fill(left)
        loc('#history-to').fill(right)
        loc('#history-quantity').fill(quantity)
        loc('#history-unit').select_option('serving')
        return self.submit(page)

    def submit(self,page):
        from playwright.sync_api import expect
        with page.expect_response(lambda r:r.url.endswith(HISTORY) and r.request.method=='POST') as pair:
            page.locator('#history-preview').press('Enter')
        sent=pair.value
        self.assertEqual(sent.status,200,sent.text()[:300])
        expect(page.locator('#history-result')).to_be_visible()
        return sent.json()['history']

    def open_comparison(self, *, touch=False):
        from playwright.sync_api import expect
        page=self.page(is_mobile=touch,has_touch=touch,timezone_id='Pacific/Honolulu')
        with page.expect_response(lambda r:r.url.endswith('/api/state')) as data:
            page.goto(self.book.origin,wait_until='domcontentloaded')
        self.assertEqual(data.value.status,200)
        page.locator('#history-summary').press('Enter')
        expect(page.locator('#history-form')).to_be_visible()
        return page

    def test_mobile_dated_nested_preview_export_and_v1_quantity_compare_are_independent(self):
        from playwright.sync_api import expect
        state=self.restore_v1_demo()
        rec=next(r for r in state['recipes'] if r['name']=='Мини-тарт')
        base=next(r for r in state['recipes'] if r['name']=='Сливочная основа')
        page=self.open_comparison(touch=True)
        snapshots=self.book.saved()
        result=self.compare(page,rec['id'],'2026-10-14','2026-10-15')
        self.assertEqual((result['fromCost'],result['toCost'],result['delta']),('9.25','10.00','0.75'))
        visible=page.locator('#history-result')
        expect(visible).to_contain_text('9,25')
        expect(visible).to_contain_text('10,00')
        expect(visible).to_contain_text('0,75')
        expect(page.locator('#history-list .history-price-row')).to_have_count(2)
        expect(page.locator('#history-list .history-price-row').filter(has_text='Мука')
               .locator('.history-price-status')).to_have_attribute('data-status','superseded')
        expect(page.locator('#history-list .history-price-row').filter(has_text='Сливки')
               .locator('.history-price-status')).to_have_attribute('data-status','unchanged')
        with page.expect_download() as downloaded:
            page.locator('#history-export').tap()
        self.assertEqual(downloaded.value.suggested_filename,'cost-recipe-price-history.csv')
        table=list(csv.DictReader(io.StringIO(downloaded.value.path().read_bytes().decode('utf-8-sig'))))
        self.assertEqual([r['rowKind'] for r in table].count('ingredient'),2)
        self.assertEqual(self.book.saved(),snapshots)

        # Original quantity comparison still runs its own one-day query, and does not
        # substitute the selected dates from the history report.
        q=page.locator
        q('#quote-recipe').select_option(base['id'])
        q('#quote-date').fill('2026-10-14')
        q('#quote-quantity').fill('1')
        q('#quote-compare').check()
        q('#quote-compare-quantity').fill('0,5')
        with page.expect_response(lambda r:r.url.endswith('/api/quote')) as original:
            q('#quote-preview').press('Enter')
        standard=original.value.json()
        self.assertEqual((standard['quote']['targetCost'],standard['comparison']['targetCost']),('18.50','9.25'))
        expect(q('#quote-result')).to_be_visible()
        expect(visible).to_be_visible()
        q('#history-to').fill('2026-10-16')
        expect(visible).to_be_hidden()
        expect(q('#history-export')).to_be_disabled()
        expect(q('#quote-result')).to_be_visible()
        self.assertEqual(self.book.saved(),snapshots)
        self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))

    def test_gap_is_visible_and_export_does_not_make_up_a_delta(self):
        from playwright.sync_api import expect
        state=self.restore_v1_demo()
        cocoa=next(r for r in state['recipes'] if r['name']=='Какао-тест')
        page=self.open_comparison()
        before=self.book.saved()
        result=self.compare(page,cocoa['id'],'2026-10-14','2026-10-15')
        self.assertIsNone(result['delta'])
        self.assertIsNone(result['fromCost'])
        self.assertIsNone(result['toCost'])
        q=page.locator
        expect(q('#history-totals')).to_contain_text(re.compile(r'неизвест|нет цены|недоступ',re.I))
        expect(q('#history-list .history-price-row').filter(has_text='Какао')
               .locator('.history-price-status')).to_have_attribute('data-status','no_price')
        with page.expect_download() as downloaded:
            q('#history-export').press('Enter')
        raw=downloaded.value.path().read_text(encoding='utf-8-sig')
        self.assertIn('Какао',raw)
        parsed=list(csv.DictReader(io.StringIO(raw)))
        row=next(x for x in parsed if x['rowKind']=='summary')
        self.assertEqual([row[k] for k in ('fromCost','toCost','delta')],['','',''])
        self.assertEqual(self.book.saved(),before)
