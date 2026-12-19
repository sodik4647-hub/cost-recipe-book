"""Chromium concurrency and separation checks for hypothetical prices."""
from crb_acceptance import BrowserCase


def expect(locator):
    from playwright.sync_api import expect as browser_expect
    return browser_expect(locator)


class ScenarioFrontend(BrowserCase):
    def open(self):
        page=self.page(viewport={'width':360,'height':660},reduced_motion='reduce')
        page.goto(self.book.origin,wait_until='domcontentloaded')
        expect(page.locator('#ingredient-open')).to_be_enabled()
        page.locator('[data-scenario-nav]').press('Enter')
        expect(page.locator('#scenario-summary')).to_be_focused()
        return page

    def seed(self):
        wheat=self.change('POST','/api/ingredients',name='Мука для мини-партии',dimension='mass')['ingredients'][-1]['id']
        cream=self.change('POST','/api/ingredients',name='Сливки для мини-партии',dimension='volume')['ingredients'][-1]['id']
        idle=self.change('POST','/api/ingredients',name='Неиспользуемый ванильный сахар',dimension='mass')['ingredients'][-1]['id']
        for ingredient, unit,cost in [(wheat,'kg','120'),(cream,'l','250')]:
            self.change('POST','/api/prices',ingredientId=ingredient,effectiveDate='2026-10-01',packQuantity='1',packUnit=unit,amount=cost)
        batch=self.change('POST','/api/recipes',name='Пробный крем с длинным именем',yieldQuantity='4',yieldUnit='serving',items=[
            {'kind':'ingredient','refId':wheat,'quantity':'200','unit':'g','lossPct':'0'},
            {'kind':'ingredient','refId':cream,'quantity':'190','unit':'ml','lossPct':'5'}
        ])['recipes'][-1]['id']
        nested=self.change('POST','/api/recipes',name='Вложенные тарталетки',yieldQuantity='1',yieldUnit='pc',
           items=[{'kind':'recipe','refId':batch,'quantity':'0.5','unit':'serving','lossPct':'0'}])['recipes'][-1]['id']
        return wheat,cream,idle,batch,nested

    def set_form(self,page,rid,ingredient,*,unit='kg',amount='160',date='2026-10-14',target='4',target_unit='serving'):
        page.locator('#scenario-recipe').select_option(rid)
        page.locator('#scenario-date').fill(date)
        page.locator('#scenario-quantity').fill(target)
        page.locator('#scenario-unit').select_option(target_unit)
        page.locator('#scenario-ingredient').select_option(ingredient)
        page.locator('#scenario-pack-quantity').fill('1')
        page.locator('#scenario-pack-unit').select_option(unit)
        page.locator('#scenario-amount').fill(amount)

    def test_authentic_late_hypothetical_ingredient_cannot_replace_new_form_or_live_quote(self):
        wheat,cream,idle,batch,nested=self.seed()
        page=self.open()
        self.set_form(page,nested,wheat,target='1',target_unit='pc')
        expect(page.locator(f'#scenario-ingredient option[value="{idle}"]')).to_have_count(0)
        expect(page.locator(f'#scenario-ingredient option[value="{wheat}"]')).to_have_count(1)
        expect(page.locator(f'#scenario-ingredient option[value="{cream}"]')).to_have_count(1)
        original=self.book.saved()
        page.locator('#quote-recipe').select_option(nested)
        page.locator('#quote-date').fill('2026-10-14')
        page.locator('#quote-quantity').fill('1')
        page.locator('#quote-preview').press('Enter')
        expect(page.locator('#quote-totals')).to_contain_text('9,25 RUB')
        page.evaluate("""() => {
          const native=window.fetch.bind(window); let held=false;
          window.fetch=async (path,options) => {
            if (path === '/api/quote/scenario' && !held) {
              held=true;
              const response=await native(path,{...options,signal:undefined});
              document.documentElement.dataset.heldScenarioStatus=String(response.status);
              await new Promise(resolve=>window.releaseScenario=resolve);
              window.releaseScenario=null;
              document.documentElement.dataset.heldScenarioReleased='yes';
              return response;
            }
            return native(path,options);
          };
        }""")
        page.locator('#scenario-preview').press('Enter')
        expect(page.locator('html')).to_have_attribute('data-held-scenario-status','200')
        page.locator('#scenario-ingredient').select_option(cream)
        expect(page.locator('#scenario-pack-unit')).to_have_value('')
        expect(page.locator('#scenario-result')).to_be_hidden()
        page.locator('#scenario-pack-unit').select_option('l')
        page.locator('#scenario-amount').fill('0')
        page.locator('#scenario-preview').press('Enter')
        expect(page.locator('#scenario-totals')).to_contain_text('−6,25 RUB')
        expect(page.locator('#scenario-totals')).to_contain_text('3,00 RUB')
        expect(page.locator('.scenario-price-proposal')).to_contain_text('0,00 RUB')
        expect(page.locator('#scenario-result-title')).to_be_focused()
        page.evaluate('window.releaseScenario()')
        expect(page.locator('html')).to_have_attribute('data-held-scenario-released','yes')
        expect(page.locator('#scenario-contributions')).to_contain_text('Сливки')
        expect(page.locator('#scenario-totals')).not_to_contain_text('10,25 RUB')
        expect(page.locator('#quote-totals')).to_contain_text('9,25 RUB')
        self.assertEqual(self.book.saved(),original)
        page.locator('#scenario-clear').press('Enter')
        expect(page.locator('#scenario-amount')).to_have_value('')
        expect(page.locator('#scenario-recipe')).to_have_value('')
        expect(page.locator('#scenario-result')).to_be_hidden()

    def test_two_tabs_true_price_revision_keeps_hypothetical_pack_and_requires_retry(self):
        wheat,cream,_,batch,_=self.seed()
        first,second=self.open(),self.open()
        self.set_form(first,batch,wheat,amount='160')
        first.locator('#scenario-preview').press('Enter')
        expect(first.locator('#scenario-totals')).to_contain_text('74,00 RUB')
        expect(first.locator('#scenario-totals')).to_contain_text('82,00 RUB')

        second.locator(f'.ingredient-add-price[data-id="{cream}"]').press('Enter')
        second.locator('#price-date').fill('2026-10-14')
        second.locator('#price-pack-quantity').fill('1')
        second.locator('#price-pack-unit').select_option('l')
        second.locator('#price-amount').fill('260')
        second.locator('#price-save').press('Enter')
        expect(second.locator('#price-dialog')).to_be_hidden()
        actual=self.book.saved()
        with first.expect_response(lambda response:response.url.endswith('/api/quote/scenario')) as received:
            first.locator('#scenario-preview').press('Enter')
        self.assertEqual(received.value.status,409)
        expect(first.locator('#scenario-feedback')).to_contain_text('Книга обновилась')
        expect(first.locator('#scenario-preview')).to_be_focused()
        expect(first.locator('#scenario-result')).to_be_hidden()
        expect(first.locator('#scenario-date')).to_have_value('2026-10-14')
        expect(first.locator('#scenario-quantity')).to_have_value('4')
        expect(first.locator('#scenario-ingredient')).to_have_value(wheat)
        expect(first.locator('#scenario-amount')).to_have_value('160')
        expect(first.locator('#scenario-pack-unit')).to_have_value('kg')
        first.locator('#scenario-preview').press('Enter')
        expect(first.locator('#scenario-totals')).to_contain_text('76,00 RUB')
        expect(first.locator('#scenario-totals')).to_contain_text('84,00 RUB')
        expect(first.locator('#scenario-totals')).to_contain_text('+8,00 RUB')
        self.assertEqual(self.book.saved(),actual)
