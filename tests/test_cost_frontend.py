"""Private Chromium regressions for real editor races, not synthetic response data."""
from crb_acceptance import BrowserCase


def expect(locator):
    from playwright.sync_api import expect as browser_expect
    return browser_expect(locator)


class CostFrontend(BrowserCase):
    def open(self, **args):
        page = self.page(**args)
        page.goto(self.book.origin, wait_until='domcontentloaded')
        expect(page.locator('#ingredient-open')).to_be_enabled()
        return page

    def seed(self):
        changed = self.change('POST', '/api/ingredients', name='Сухая смесь', dimension='mass')
        item_id = changed['ingredients'][0]['id']
        for date, money in (('2026-10-01', '120'), ('2026-10-15', '150')):
            self.change('POST', '/api/prices', ingredientId=item_id, effectiveDate=date,
                        packQuantity='1', packUnit='kg', amount=money)
        changed = self.change('POST', '/api/recipes', name='Булочки', yieldQuantity='4', yieldUnit='serving',
                              items=[{'kind':'ingredient','refId':item_id,'quantity':'200','unit':'g','lossPct':'0'}])
        return item_id, changed['recipes'][0]['id']

    def test_same_recipe_revision_requires_a_visible_rebase_without_losing_form(self):
        _, item_id = self.seed()
        first, second = self.open(), self.open()
        for page in [first,second]:
            page.locator(f'.recipe-edit[data-id="{item_id}"]').press('Enter')
            expect(page.locator('#recipe-name')).to_be_focused()
        first.locator('#recipe-name').fill('Булочки, мой вариант')
        first.locator('.recipe-line-quantity').fill('222,5')
        second.locator('#recipe-name').fill('Булочки, версия другой вкладки')
        second.locator('.recipe-line-quantity').fill('250')
        second.locator('#recipe-save').press('Enter')
        expect(second.locator('#recipe-dialog')).to_be_hidden()
        actual = self.state()
        self.assertEqual(actual['recipes'][0]['items'][0]['quantity'], '250')

        first.locator('#recipe-save').press('Enter')
        expect(first.locator('#recipe-rebase')).to_be_visible()
        expect(first.locator('#recipe-save')).to_be_disabled()
        expect(first.locator('#recipe-conflict')).to_contain_text('версия другой вкладки')
        expect(first.locator('#recipe-conflict')).to_contain_text('250 г')
        expect(first.locator('#recipe-name')).to_have_value('Булочки, мой вариант')
        expect(first.locator('.recipe-line-quantity')).to_have_value('222,5')
        self.assertEqual(self.state(),actual)
        first.locator('#recipe-rebase').press('Enter')
        expect(first.locator('#recipe-save')).to_be_focused()
        self.assertEqual(self.state(),actual)
        first.locator('#recipe-save').press('Enter')
        expect(first.locator('#recipe-dialog')).to_be_hidden()
        expect(first.locator(f'.recipe-edit[data-id="{item_id}"]')).to_be_focused()
        updated = self.state()
        self.assertEqual(updated['revision'],actual['revision']+1)
        self.assertEqual(updated['recipes'][0]['id'],item_id)
        self.assertEqual(updated['recipes'][0]['items'][0]['quantity'],'222.5')

    def test_late_real_quote_cannot_replace_edited_date_or_enable_old_export(self):
        _, recipe_id = self.seed()
        first = self.open(viewport={'width': 360, 'height': 820})
        recorded = self.book.path.read_bytes()
        first.evaluate("""() => {
          const native=window.fetch.bind(window); let held=false;
          window.fetch=async (path,options) => {
            if (path === '/api/quote' && !held) {
              held=true;
              const response=await native(path,{...options,signal:undefined});
              document.documentElement.dataset.heldQuoteReady='yes';
              await new Promise(resolve=>window.releaseQuote=resolve);
              window.releaseQuote=null;
              document.documentElement.dataset.heldQuoteReleased='yes';
              return response;
            }
            return native(path,options);
          };
        }""")
        first.locator('#quote-recipe').select_option(recipe_id)
        first.locator('#quote-date').fill('2026-10-14')
        first.locator('#quote-quantity').fill('4')
        first.locator('#quote-preview').click()
        expect(first.locator('html')).to_have_attribute('data-held-quote-ready','yes')
        first.locator('#quote-date').fill('2026-10-15')
        expect(first.locator('#quote-result')).to_be_hidden()
        expect(first.locator('#quote-export')).to_be_disabled()
        first.locator('#quote-preview').click()
        expect(first.locator('#quote-totals')).to_contain_text('30,00 RUB')
        first.evaluate('window.releaseQuote()')
        expect(first.locator('html')).to_have_attribute('data-held-quote-released','yes')
        expect(first.locator('#quote-totals')).to_contain_text('30,00 RUB')
        expect(first.locator('#quote-totals')).not_to_contain_text('24,00 RUB')

        with first.expect_download() as downloaded:
            first.locator('#quote-export').press('Enter')
        self.assertEqual(downloaded.value.suggested_filename,'cost-recipe-quote.csv')
        raw = downloaded.value.path().read_bytes()
        self.assertIn(b'2026-10-15',raw)
        self.assertNotIn(b'2026-10-14',raw)
        self.assertEqual(self.book.path.read_bytes(),recorded)

    def test_lost_create_ack_cannot_create_a_second_item_on_retry(self):
        page = self.open()
        page.evaluate("""() => {
          const native=window.fetch.bind(window);
          window.fetch=async (path,options) => {
            const response=await native(path,options);
            if (path === '/api/ingredients' && options?.method === 'POST' && response.ok) {
              document.documentElement.dataset.savedDespiteError='yes';
              throw new TypeError('simulated dropped browser connection after actual save');
            }
            return response;
          };
        }""")
        page.locator('#ingredient-open').press('Enter')
        page.locator('#ingredient-name').fill('Потерянный отклик с сиропом')
        page.locator('#ingredient-dimension').select_option('volume')
        page.locator('#ingredient-save').press('Enter')
        expect(page.locator('html')).to_have_attribute('data-saved-despite-error','yes')
        expect(page.locator('#ingredient-rebase')).to_be_visible()
        expect(page.locator('#ingredient-save')).to_be_disabled()
        expect(page.locator('#ingredient-name')).to_have_value('Потерянный отклик с сиропом')
        state = self.state()
        self.assertEqual(len(state['ingredients']),1)
        page.locator('#ingredient-rebase').press('Enter')
        expect(page.locator('#ingredient-feedback')).to_contain_text('предыдущая попытка могла пройти')
        expect(page.locator('#ingredient-save')).to_be_disabled()
        expect(page.locator('#ingredient-name')).to_have_value('Потерянный отклик с сиропом')
        self.assertEqual(self.state(),state)
        page.locator('#ingredient-close').press('Enter')
        expect(page.locator('#ingredient-dialog')).to_be_hidden()
        expect(page.locator('.ingredient-name')).to_have_text('Потерянный отклик с сиропом')
