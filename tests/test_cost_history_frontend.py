"""Normal two-date interface behavior against the real private server in Chromium."""
from crb_acceptance import BrowserCase


def expect(locator):
    from playwright.sync_api import expect as browser_expect
    return browser_expect(locator)


class CostHistoryFrontend(BrowserCase):
    def open(self):
        page=self.page(viewport={'width':360,'height':660},reduced_motion='reduce')
        page.goto(self.book.origin,wait_until='domcontentloaded')
        expect(page.locator('#ingredient-open')).to_be_enabled()
        requests=[]
        page.on('request',lambda request:requests.append(request.url) if request.url.endswith('/api/quote/history') else None)
        page.locator('[data-history-nav]').press('Enter')
        expect(page.locator('#history-form')).to_be_visible()
        expect(page.locator('#history-summary')).to_be_focused()
        self.assertEqual(requests,[])
        return page

    def seed(self):
        item=self.change('POST','/api/ingredients',name='Какао для проверки',dimension='mass')['ingredients'][0]['id']
        for day,money in [('2026-10-01','120'),('2026-10-15','150')]:
            self.change('POST','/api/prices',ingredientId=item,effectiveDate=day,
                        packQuantity='1',packUnit='kg',amount=money)
        recipe=self.change('POST','/api/recipes',name='Пробные тарталетки с очень длинным названием',yieldQuantity='4',yieldUnit='serving',
                           items=[{'kind':'ingredient','refId':item,'quantity':'200','unit':'g','lossPct':'0'}])['recipes'][0]['id']
        return item,recipe

    def select(self,page,recipe_id,from_day='2026-10-14',to_day='2026-10-15'):
        page.locator('#history-recipe').select_option(recipe_id)
        expect(page.locator('#history-selection')).to_contain_text('с очень длинным названием')
        page.locator('#history-from').fill(from_day)
        page.locator('#history-to').fill(to_day)
        page.locator('#history-quantity').fill('4')
        page.locator('#history-unit').select_option('serving')

    def test_authentic_delayed_csv_cannot_download_after_scope_edit(self):
        _,rid=self.seed()
        page=self.open()
        self.select(page,rid)
        state=self.book.saved()
        page.locator('#history-preview').press('Enter')
        expect(page.locator('#history-totals')).to_contain_text('+6,00 RUB')
        expect(page.locator('#history-result-title')).to_be_focused()
        page.evaluate("""() => {
          const native=window.fetch.bind(window); let held=false;
          window.fetch=async (path,options) => {
            if (path === '/api/quote/history' && JSON.parse(options.body).format === 'csv' && !held) {
              held=true;
              const response=await native(path,{...options,signal:undefined});
              document.documentElement.dataset.heldHistoryStatus = String(response.status);
              await new Promise(resolve=>window.releaseHistory=resolve);
              window.releaseHistory=null;
              document.documentElement.dataset.heldHistoryReleased='yes';
              return response;
            }
            return native(path,options);
          };
        }""")
        downloads=[]
        page.on('download',lambda event:downloads.append(event.suggested_filename))
        page.locator('#history-export').press('Enter')
        expect(page.locator('html')).to_have_attribute('data-held-history-status','200')
        page.locator('#history-from').fill('2026-09-30')
        expect(page.locator('#history-result')).to_be_hidden()
        expect(page.locator('#history-export')).to_be_disabled()
        page.locator('#history-preview').press('Enter')
        expect(page.locator('#history-missing')).to_contain_text('2026-09-30')
        expect(page.locator('#history-totals')).to_contain_text('Неизвестно')
        expect(page.locator('#history-totals')).to_contain_text('30,00 RUB')
        page.evaluate('window.releaseHistory()')
        expect(page.locator('html')).to_have_attribute('data-held-history-released','yes')
        expect(page.locator('#history-totals')).to_contain_text('Неизвестно')
        self.assertEqual(downloads,[])
        with page.expect_download() as downloaded:
            page.locator('#history-export').press('Enter')
        self.assertEqual(downloaded.value.suggested_filename,'cost-recipe-price-history.csv')
        payload=downloaded.value.path().read_bytes()
        self.assertIn(b'2026-09-30',payload)
        self.assertNotIn(b'2026-10-14',payload)
        self.assertEqual(self.book.saved(),state)

    def test_real_second_tab_invalidates_csv_and_recomputes_actual_dated_price(self):
        iid,rid=self.seed()
        first,second=self.open(),self.open()
        self.select(first,rid,to_day='2026-10-16')
        first.locator('#quote-recipe').select_option(rid)
        first.locator('#quote-date').fill('2026-10-14')
        first.locator('#quote-quantity').fill('4')
        first.locator('#quote-preview').press('Enter')
        expect(first.locator('#quote-totals')).to_contain_text('24,00 RUB')
        first.locator('#history-preview').press('Enter')
        expect(first.locator('#history-totals')).to_contain_text('+6,00 RUB')
        expect(first.locator('#quote-totals')).to_contain_text('24,00 RUB')
        second.locator(f'.ingredient-add-price[data-id="{iid}"]').press('Enter')
        second.locator('#price-date').fill('2026-10-16')
        second.locator('#price-pack-quantity').fill('1')
        second.locator('#price-pack-unit').select_option('kg')
        second.locator('#price-amount').fill('200')
        second.locator('#price-save').press('Enter')
        expect(second.locator('#price-dialog')).to_be_hidden()
        changed=self.book.saved()

        downloads=[]
        first.on('download',lambda event:downloads.append(event.suggested_filename))
        with first.expect_response(lambda response:response.url.endswith('/api/quote/history')) as submitted:
            first.locator('#history-export').press('Enter')
        self.assertEqual(submitted.value.status,409)
        expect(first.locator('#history-feedback')).to_contain_text('Книга обновилась')
        expect(first.locator('#history-result')).to_be_hidden()
        expect(first.locator('#history-export')).to_be_disabled()
        expect(first.locator('#history-preview')).to_be_focused()
        expect(first.locator('#history-from')).to_have_value('2026-10-14')
        expect(first.locator('#history-to')).to_have_value('2026-10-16')
        expect(first.locator('#history-quantity')).to_have_value('4')
        expect(first.locator('#quote-result')).to_be_hidden()
        self.assertEqual(downloads,[])

        first.locator('#history-preview').press('Enter')
        expect(first.locator('#history-totals')).to_contain_text('+16,00 RUB')
        expect(first.locator('#history-totals')).to_contain_text('40,00 RUB')
        expect(first.locator('#history-list time[datetime="2026-10-16"]')).to_have_text('2026-10-16')
        self.assertEqual(self.book.saved(),changed)
