"""Private Chrome acceptance via shipped forms, local downloads and a second tab."""
import csv
import io

from crb_acceptance import BrowserCase


class CostBrowser(BrowserCase):
    def open(self, **args):
        from playwright.sync_api import expect
        page = self.page(**args)
        with page.expect_response(lambda r:r.url.endswith('/api/state')) as request:
            page.goto(self.book.origin, wait_until='domcontentloaded')
        self.assertEqual(request.value.status, 200)
        expect(page.locator('#ingredient-open')).to_be_enabled()
        return page

    def add_ingredient(self, page, name, dimension):
        from playwright.sync_api import expect
        page.locator('#ingredient-open').press('Enter')
        expect(page.locator('#ingredient-dialog')).to_be_visible()
        page.locator('#ingredient-name').fill(name)
        page.locator('#ingredient-dimension').select_option(dimension)
        with page.expect_response(lambda r:r.url.endswith('/api/ingredients') and r.request.method=='POST') as sent:
            page.locator('#ingredient-save').press('Enter')
        self.assertEqual(sent.value.status, 200, sent.value.text()[:300])
        expect(page.locator('#ingredient-dialog')).to_be_hidden()
        item = page.locator('#ingredients-list .ingredient-row').filter(has_text=name)
        expect(item).to_be_visible()
        return item.locator('button.ingredient-add-price').get_attribute('data-id')

    def add_price(self, page, name, date, qty, unit, money, *, expected=200):
        from playwright.sync_api import expect
        add = page.locator('#ingredients-list .ingredient-row').filter(has_text=name).locator('.ingredient-add-price')
        add.click()
        expect(page.locator('#price-dialog')).to_be_visible()
        page.locator('#price-date').fill(date)
        page.locator('#price-pack-quantity').fill(qty)
        page.locator('#price-pack-unit').select_option(unit)
        page.locator('#price-amount').fill(money)
        with page.expect_response(lambda r:r.url.endswith('/api/prices')) as sent:
            page.locator('#price-save').click()
        self.assertEqual(sent.value.status, expected, sent.value.text()[:240])
        if expected == 200:
            expect(page.locator('#price-dialog')).to_be_hidden()
        else:
            expect(page.locator('#price-dialog')).to_be_visible()
            expect(page.locator('#price-amount')).to_have_value(money)
        return sent.value.json()

    def add_recipe(self, page, name, qty, unit, entries):
        from playwright.sync_api import expect
        page.locator('#recipe-open').click()
        expect(page.locator('#recipe-dialog')).to_be_visible()
        page.locator('#recipe-name').fill(name)
        page.locator('#recipe-yield-quantity').fill(qty)
        page.locator('#recipe-yield-unit').select_option(unit)
        for ix, (kind, ref, amount, item_unit, loss) in enumerate(entries):
            fields = page.locator('#recipe-items .recipe-line-kind')
            if fields.count() <= ix:
                page.locator('#recipe-add-line').click()
            fields.nth(ix).select_option(kind)
            page.locator('#recipe-items .recipe-line-reference').nth(ix).select_option(ref)
            page.locator('#recipe-items .recipe-line-quantity').nth(ix).fill(amount)
            page.locator('#recipe-items .recipe-line-unit').nth(ix).select_option(item_unit)
            page.locator('#recipe-items .recipe-line-loss').nth(ix).fill(loss)
        with page.expect_response(lambda r:r.url.endswith('/api/recipes')) as sent:
            page.locator('#recipe-save').press('Enter')
        self.assertEqual(sent.value.status, 200, sent.value.text()[:300])
        expect(page.locator('#recipe-dialog')).to_be_hidden()
        return next(x['id'] for x in sent.value.json()['recipes'] if x['name'] == name)

    def inputs(self, page, rec_id, day, quantity, unit):
        page.locator('#quote-recipe').select_option(rec_id)
        page.locator('#quote-date').fill(day)
        page.locator('#quote-quantity').fill(quantity)
        page.locator('#quote-unit').select_option(unit)

    def preview(self, page):
        from playwright.sync_api import expect
        with page.expect_response(lambda r:r.url.endswith('/api/quote') and r.request.method=='POST') as offered:
            page.locator('#quote-preview').press('Enter')
        self.assertEqual(offered.value.status, 200)
        expect(page.locator('#quote-result')).to_be_visible()
        return offered.value.json()

    def test_mobile_creates_two_dimensions_explains_loss_compares_exports_without_saving(self):
        from playwright.sync_api import expect
        page = self.open(is_mobile=True, has_touch=True, timezone_id='America/Los_Angeles')
        a = self.add_ingredient(page, 'Мобильная мука', 'mass')
        b = self.add_ingredient(page, 'Мобильные сливки', 'volume')
        self.add_price(page, 'Мобильная мука', '2026-12-01', '1000', 'g', '120,00')
        self.add_price(page, 'Мобильные сливки', '2026-12-01', '1', 'l', '250,00')
        parent = self.add_recipe(page, 'Мобильная партия', '4', 'serving', [
            ('ingredient', a, '0,200', 'kg', '0'), ('ingredient', b, '190', 'ml', '5')
        ])
        smaller = self.add_recipe(page, 'Половина мобильной партии', '1', 'pc', [
            ('recipe', parent, '0,5', 'serving', '0')
        ])
        saved = self.book.saved()
        self.inputs(page, parent, '2026-12-31', '1', 'serving')
        page.locator('#quote-compare').check()
        page.locator('#quote-compare-quantity').fill('0,5')
        page.locator('#quote-compare-unit').select_option('serving')
        original = self.preview(page)
        self.assertEqual(original['quote']['batchCost'], '74.00')
        self.assertEqual(original['quote']['targetCost'], '18.50')
        self.assertEqual(original['comparison']['targetCost'], '9.25')
        expect(page.locator('#quote-totals')).to_contain_text('74,00')
        expect(page.locator('#quote-comparison')).to_contain_text('9,25')
        expect(page.locator('#quote-breakdown')).to_contain_text('190')
        expect(page.locator('#quote-breakdown')).to_contain_text('200')
        self.assertEqual(self.book.saved(), saved)
        with page.expect_download() as downloaded:
            page.locator('#quote-export').click()
        self.assertEqual(downloaded.value.suggested_filename, 'cost-recipe-quote.csv')
        payload = downloaded.value.path().read_bytes()
        table = list(csv.DictReader(io.StringIO(payload.decode('utf-8-sig'))))
        self.assertEqual({row['scenario'] for row in table}, {'quote', 'comparison'})
        self.assertEqual([row['targetCost'] for row in table if row['rowKind']=='summary'], ['18.50', '9.25'])
        self.assertEqual(self.book.saved(), saved)
        page.locator('#quote-compare').uncheck()
        self.inputs(page, smaller, '2026-12-31', '1', 'pc')
        expect(page.locator('#quote-result')).to_be_hidden()
        standalone = self.preview(page)
        self.assertEqual(standalone['quote']['targetCost'], '9.25')
        self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))

    def test_missing_price_and_conflicting_price_form_carry_typed_values(self):
        from playwright.sync_api import expect
        page = self.open()
        a = self.add_ingredient(page, 'Отложенная цена образца', 'mass')
        self.add_price(page, 'Отложенная цена образца', '2027-01-02', '1', 'kg', '120')
        rec = self.add_recipe(page, 'Старт без акта', '2', 'serving', [
            ('ingredient', a, '100', 'g', '0')
        ])
        before = self.book.saved()
        self.inputs(page, rec, '2027-01-01', '1', 'serving')
        unknown = self.preview(page)['quote']
        self.assertIsNone(unknown['targetCost'])
        expect(page.locator('#quote-totals')).to_contain_text('Нет цены')
        expect(page.locator('#quote-result')).to_contain_text('Отложенная цена образца')
        self.assertEqual(self.book.saved(), before)
        conflict = self.add_price(page, 'Отложенная цена образца', '2027-01-02', '1', 'kg', '140', expected=409)
        self.assertEqual(conflict['error'], 'price_conflict')
        expect(page.locator('#price-history')).to_contain_text('120')
        self.assertEqual(self.book.saved(), before)
        page.locator('#price-close').press('Enter')
        expect(page.locator('#price-dialog')).to_be_hidden()
        self.add_price(page, 'Отложенная цена образца', '2027-01-01', '1', 'kg', '0')
        exact_free = self.preview(page)['quote']
        self.assertEqual(exact_free['targetCost'], '0.00')
        expect(page.locator('#quote-totals')).to_contain_text('0,00')

    def test_second_real_tab_stale_csv_denied_then_old_and_new_dates_reconcile(self):
        from playwright.sync_api import expect
        primary = self.open(viewport={'width': 1200, 'height': 850})
        ingredient = self.add_ingredient(primary, 'Учебная мука двух вкладок', 'mass')
        self.add_price(primary, 'Учебная мука двух вкладок', '2026-12-01', '1000', 'g', '120')
        rec = self.add_recipe(primary, 'Партия другого окна', '4', 'serving', [
            ('ingredient', ingredient, '200', 'g', '0')
        ])
        self.inputs(primary, rec, '2027-01-01', '1', 'serving')
        self.assertEqual(self.preview(primary)['quote']['targetCost'], '6.00')
        other = self.open()
        self.add_price(other, 'Учебная мука двух вкладок', '2027-01-01', '1000', 'g', '150')
        after = self.book.saved()
        downloaded = []
        primary.on('download', lambda download: downloaded.append(download))
        export = primary.locator('#quote-export')
        with primary.expect_response(lambda r:r.url.endswith('/api/quote')) as refused:
            export.click()
        self.assertEqual(refused.value.status, 409)
        self.assertEqual(refused.value.json()['error'], 'stale')
        expect(primary.locator('#quote-result')).to_be_hidden()
        expect(export).to_be_disabled()
        expect(primary.locator('#quote-date')).to_have_value('2027-01-01')
        expect(primary.locator('#quote-quantity')).to_have_value('1')
        self.assertEqual(downloaded, [])
        self.assertEqual(self.preview(primary)['quote']['targetCost'], '7.50')
        primary.locator('#quote-date').fill('2026-12-31')
        self.assertEqual(self.preview(primary)['quote']['targetCost'], '6.00')
        self.assertEqual(self.book.saved(), after)
