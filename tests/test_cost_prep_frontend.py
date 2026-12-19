"""Browser-selected prep rows, exact date CSV and real writer concurrency."""
from crb_acceptance import BrowserCase


def expect(locator):
    from playwright.sync_api import expect as browser_expect
    return browser_expect(locator)


class PrepFrontend(BrowserCase):
    def open(self):
        page=self.page(viewport={'width':360,'height':660},reduced_motion='reduce')
        page.goto(self.book.origin,wait_until='domcontentloaded')
        expect(page.locator('#ingredient-open')).to_be_enabled()
        page.locator('[data-prep-nav]').press('Enter')
        expect(page.locator('#prep-summary')).to_be_focused()
        return page

    def seed(self):
        flour=self.change('POST','/api/ingredients',name='Мука для плана',dimension='mass')['ingredients'][-1]['id']
        cream=self.change('POST','/api/ingredients',name='Сливки для плана',dimension='volume')['ingredients'][-1]['id']
        for ingredient, unit,cost in [(flour,'kg','150'),(cream,'l','250')]:
            self.change('POST','/api/prices',ingredientId=ingredient,effectiveDate='2026-10-01',packQuantity='1',packUnit=unit,amount=cost)
        batch=self.change('POST','/api/recipes',name='Сливочная основа для двух процессов',yieldQuantity='4',yieldUnit='serving',items=[
            {'kind':'ingredient','refId':flour,'quantity':'200','unit':'g','lossPct':'0'},
            {'kind':'ingredient','refId':cream,'quantity':'190','unit':'ml','lossPct':'5'}
        ])['recipes'][-1]['id']
        nested=self.change('POST','/api/recipes',name='Вложенные тарталетки',yieldQuantity='1',yieldUnit='pc',
           items=[{'kind':'recipe','refId':batch,'quantity':'0.5','unit':'serving','lossPct':'0'}])['recipes'][-1]['id']
        return flour,cream,batch,nested

    def add(self,page,index,rid,quantity,unit):
        page.locator('#prep-add').press('Enter')
        row=page.locator('.prep-line').nth(index)
        expect(row.locator('.prep-recipe')).to_be_focused()
        row.locator('.prep-recipe').select_option(rid)
        row.locator('.prep-quantity').fill(quantity)
        row.locator('.prep-unit').select_option(unit)
        return row

    def test_explicit_rows_invalidate_held_real_prep_and_clear_keeps_date(self):
        flour,_,batch,nested=self.seed()
        self.change('POST','/api/recipes',name='Третья позиция для проверки',yieldQuantity='2',yieldUnit='pc',
                    items=[{'kind':'ingredient','refId':flour,'quantity':'5','unit':'g','lossPct':'0'}])
        page=self.open()
        expect(page.locator('.prep-line')).to_have_count(0)
        expect(page.locator('#prep-preview')).to_be_disabled()
        expect(page.locator('#prep-clear')).to_be_disabled()
        page.locator('#prep-date').fill('2026-10-15')
        self.add(page,0,batch,'4','serving')
        second=self.add(page,1,nested,'1','pc')
        expect(second.locator(f'option[value="{batch}"]')).to_have_attribute('disabled','')
        expect(page.locator('#prep-add')).to_be_enabled()

        page.evaluate("""() => {
          const native=window.fetch.bind(window); let held=false;
          window.fetch=async (path,options) => {
            if (path === '/api/quote/prep' && !held) {
              held=true;
              const response=await native(path,{...options,signal:undefined});
              document.documentElement.dataset.heldPrepStatus=String(response.status);
              await new Promise(resolve=>window.releasePrep=resolve);
              window.releasePrep=null;
              document.documentElement.dataset.heldPrepReleased='yes';
              return response;
            }
            return native(path,options);
          };
        }""")
        original=self.book.saved()
        page.locator('#prep-preview').press('Enter')
        expect(page.locator('html')).to_have_attribute('data-held-prep-status','200')
        page.locator('#prep-add').press('Enter')
        expect(page.locator('.prep-line')).to_have_count(3)
        expect(page.locator('#prep-result')).to_be_hidden()
        expect(page.locator('#prep-export')).to_be_disabled()
        page.evaluate('window.releasePrep()')
        expect(page.locator('html')).to_have_attribute('data-held-prep-released','yes')
        expect(page.locator('#prep-result')).to_be_hidden()
        expect(page.locator('#prep-export')).to_be_disabled()
        page.locator('.prep-remove').last.press('Enter')
        second.locator('.prep-quantity').fill('2')
        page.locator('#prep-preview').press('Enter')
        expect(page.locator('#prep-totals')).to_contain_text('100,00 RUB')
        expect(page.locator('.prep-ingredient-row').filter(has_text='Мука')).to_contain_text('250 г')
        expect(page.locator('.prep-ingredient-row').filter(has_text='Сливки')).to_contain_text('250 мл')
        expect(page.locator('#prep-result-title')).to_be_focused()
        expect(page.locator('#prep-totals')).to_contain_text('100,00 RUB')
        expect(page.locator('#prep-totals')).not_to_contain_text('90,00 RUB')
        self.assertEqual(self.book.saved(),original)
        page.locator('#prep-clear').press('Enter')
        expect(page.locator('#prep-date')).to_have_value('2026-10-15')
        expect(page.locator('.prep-line')).to_have_count(0)
        expect(page.locator('#prep-add')).to_be_focused()
        self.add(page,0,nested,'1','pc')
        page.locator('.prep-remove').press('Enter')
        expect(page.locator('.prep-line')).to_have_count(0)
        expect(page.locator('#prep-add')).to_be_focused()

    def test_two_tabs_stale_csv_preserves_exact_plan_and_later_explicit_download(self):
        flour,cream,batch,nested=self.seed()
        self.change('POST','/api/recipes',name='Не выбранное тесто',yieldQuantity='2',yieldUnit='pc',
                    items=[{'kind':'ingredient','refId':flour,'quantity':'5','unit':'g','lossPct':'0'}])
        first,second=self.open(),self.open()
        first.locator('#prep-date').fill('2026-10-15')
        self.add(first,0,batch,'4','serving')
        self.add(first,1,nested,'1','pc')
        first.locator('#prep-preview').press('Enter')
        expect(first.locator('#prep-totals')).to_contain_text('90,00 RUB')
        second.locator(f'.ingredient-add-price[data-id="{cream}"]').press('Enter')
        second.locator('#price-date').fill('2026-10-15')
        second.locator('#price-pack-quantity').fill('1')
        second.locator('#price-pack-unit').select_option('l')
        second.locator('#price-amount').fill('260')
        second.locator('#price-save').press('Enter')
        expect(second.locator('#price-dialog')).to_be_hidden()
        actual=self.book.saved()
        downloads=[]
        first.on('download',lambda event:downloads.append(event.suggested_filename))
        with first.expect_response(lambda response:response.url.endswith('/api/quote/prep')) as captured:
            first.locator('#prep-export').press('Enter')
        self.assertEqual(captured.value.status,409)
        expect(first.locator('#prep-feedback')).to_contain_text('Книга обновилась')
        expect(first.locator('#prep-preview')).to_be_focused()
        expect(first.locator('#prep-export')).to_be_disabled()
        expect(first.locator('#prep-date')).to_have_value('2026-10-15')
        expect(first.locator('.prep-recipe').nth(0)).to_have_value(batch)
        expect(first.locator('.prep-recipe').nth(1)).to_have_value(nested)
        expect(first.locator('.prep-quantity').nth(0)).to_have_value('4')
        expect(first.locator('.prep-unit').nth(1)).to_have_value('pc')
        self.assertEqual(downloads,[])
        first.locator('#prep-preview').press('Enter')
        expect(first.locator('#prep-totals')).to_contain_text('92,25 RUB')
        with first.expect_download() as downloaded:
            first.locator('#prep-export').press('Enter')
        self.assertEqual(downloaded.value.suggested_filename,'cost-recipe-prep.csv')
        payload=downloaded.value.path().read_bytes()
        self.assertIn(b'92.25',payload)
        self.assertNotIn(b'90.00',payload)
        first.locator('#prep-add').press('Enter')
        expect(first.locator('.prep-line')).to_have_count(3)
        expect(first.locator('.prep-recipe').last).to_be_focused()
        expect(first.locator('#prep-result')).to_be_hidden()
        expect(first.locator('#prep-export')).to_be_disabled()
        self.assertEqual(downloads,['cost-recipe-prep.csv'])
        self.assertEqual(self.book.saved(),actual)

    def test_two_tabs_changed_yield_never_silently_reinterprets_the_typed_quantity(self):
        _,_,_,nested=self.seed()
        first,second=self.open(),self.open()
        first.locator('#prep-date').fill('2026-10-15')
        row=self.add(first,0,nested,'0,5','pc')
        second.locator(f'.recipe-edit[data-id="{nested}"]').press('Enter')
        second.locator('#recipe-yield-unit').select_option('serving')
        second.locator('#recipe-save').press('Enter')
        expect(second.locator('#recipe-dialog')).to_be_hidden()
        actual=self.book.saved()
        first.locator('#prep-preview').press('Enter')
        expect(first.locator('#prep-feedback')).to_contain_text('Книга обновилась')
        expect(row.locator('.prep-unit')).to_have_value('')
        expect(row.locator('.prep-quantity')).to_have_value('0,5')
        expect(first.locator('#prep-result')).to_be_hidden()
        row.locator('.prep-unit').select_option('serving')
        first.locator('#prep-preview').press('Enter')
        expect(first.locator('#prep-totals')).to_contain_text('5,00 RUB')
        self.assertEqual(self.book.saved(),actual)
