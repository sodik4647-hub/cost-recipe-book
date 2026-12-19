"""Local price draft/preview/confirmation in real Chromium with CAS and lost ACK."""
from crb_acceptance import BrowserCase


HEADER='ingredientId,effectiveDate,packQuantity,packUnit,amount\n'


def expect(locator):
    from playwright.sync_api import expect as browser_expect
    return browser_expect(locator)


class ImportFrontend(BrowserCase):
    def open(self,*,clipboard=False):
        page=self.page(viewport={'width':360,'height':660},reduced_motion='reduce',
                       permissions=['clipboard-read','clipboard-write'] if clipboard else [])
        page.goto(self.book.origin,wait_until='domcontentloaded')
        expect(page.locator('#ingredient-open')).to_be_enabled()
        page.locator('[data-price-import-nav]').press('Enter')
        expect(page.locator('#price-import-summary')).to_be_focused()
        return page

    def seed(self):
        item=self.change('POST','/api/ingredients',name='Мука для импорта цен',dimension='mass')['ingredients'][-1]['id']
        another=self.change('POST','/api/ingredients',name='Сливки для импорта цен',dimension='volume')['ingredients'][-1]['id']
        return item,another

    def test_explicit_upload_and_paste_edit_revoke_a_delayed_authentic_preview(self):
        a,b=self.seed()
        page=self.open(clipboard=True)
        page.locator('#price-import-catalog').select_option(a)
        expect(page.locator('#price-import-id')).to_have_value(a)
        page.locator('#price-import-copy-id').press('Enter')
        expect(page.locator('#price-import-feedback')).to_contain_text('ID скопирован')
        self.assertEqual(page.evaluate('navigator.clipboard.readText()'),a)
        with page.expect_download() as downloaded:
            page.locator('#price-import-template').press('Enter')
        self.assertEqual(downloaded.value.path().read_text(),HEADER)
        history=[]
        page.on('request',lambda request:history.append(request.url) if '/api/prices/import' in request.url else None)
        first=HEADER+f'{a},2026-10-15,1,kg,120\n'
        page.locator('#price-import-file').set_input_files({
           'name':'Есть цена.csv','mimeType':'text/csv','buffer':('\ufeff'+first.replace('\n','\r\n')).encode()
        })
        expect(page.locator('#price-import-csv')).to_have_value('\ufeff'+first)
        expect(page.locator('#price-import-preview')).to_be_enabled()
        self.assertEqual(history,[])
        before=self.book.saved()
        page.evaluate("""() => {
          const native=window.fetch.bind(window); let held=false;
          window.fetch=async (path,options) => {
            if (path === '/api/prices/import/preview' && !held) {
              held=true;
              const response=await native(path,{...options,signal:undefined});
              document.documentElement.dataset.heldImportStatus=String(response.status);
              await new Promise(resolve=>window.releaseImport=resolve);
              window.releaseImport=null;
              document.documentElement.dataset.heldImportReleased='yes';
              return response;
            }
            return native(path,options);
          };
        }""")
        page.locator('#price-import-preview').press('Enter')
        expect(page.locator('html')).to_have_attribute('data-held-import-status','200')
        next_csv=HEADER+f'{b},2026-10-16,1,l,260\n'
        page.locator('#price-import-csv').fill(next_csv)
        expect(page.locator('#price-import-result')).to_be_hidden()
        expect(page.locator('#price-import-commit')).to_be_disabled()
        page.evaluate('window.releaseImport()')
        expect(page.locator('html')).to_have_attribute('data-held-import-released','yes')
        expect(page.locator('#price-import-result')).to_be_hidden()
        expect(page.locator('#price-import-commit')).to_be_disabled()
        page.locator('#price-import-preview').press('Enter')
        expect(page.locator('#price-import-rows')).to_contain_text('Сливки')
        expect(page.locator('#price-import-rows')).not_to_contain_text('Мука')
        self.assertEqual(self.book.saved(),before)
        page.locator('#price-import-commit').press('Enter')
        expect(page.locator('#price-import-feedback')).to_contain_text('Добавлено записей: 1')
        expect(page.locator('#price-import-csv')).to_have_value(next_csv)
        changed=self.state()
        self.assertEqual(changed['ingredients'][0]['prices'],[])
        self.assertEqual(changed['ingredients'][1]['prices'][0]['amount'],'260.00')
        self.assertEqual(sum(url.endswith('/api/prices/import') for url in history),1)

    def test_stale_preview_from_other_tab_preserves_exact_csv_and_never_partially_commits(self):
        flour,cream=self.seed()
        first,second=self.open(),self.open()
        csv=HEADER+f'{flour},2026-10-20,1,kg,160\n{cream},2026-10-20,1,l,260\n'
        first.locator('#price-import-csv').fill(csv)
        first.locator('#price-import-preview').press('Enter')
        expect(first.locator('#price-import-rows .price-import-row-status[data-status="new"]')).to_have_count(2)
        second.locator(f'.ingredient-add-price[data-id="{flour}"]').press('Enter')
        second.locator('#price-date').fill('2026-10-20')
        second.locator('#price-pack-quantity').fill('1')
        second.locator('#price-pack-unit').select_option('kg')
        second.locator('#price-amount').fill('160')
        second.locator('#price-save').press('Enter')
        expect(second.locator('#price-dialog')).to_be_hidden()
        changed=self.book.saved()
        with first.expect_response(lambda response:response.url.endswith('/api/prices/import')) as rejected:
            first.locator('#price-import-commit').press('Enter')
        self.assertEqual(rejected.value.status,409)
        expect(first.locator('#price-import-feedback')).to_contain_text('Проверьте его заново')
        expect(first.locator('#price-import-csv')).to_have_value(csv)
        expect(first.locator('#price-import-result')).to_be_hidden()
        expect(first.locator('#price-import-commit')).to_be_disabled()
        expect(first.locator('#price-import-preview')).to_be_focused()
        self.assertEqual(self.book.saved(),changed)
        first.locator('#price-import-preview').press('Enter')
        expect(first.locator('#price-import-rows .price-import-row-status[data-status="new"]')).to_have_count(1)
        expect(first.locator('#price-import-rows .price-import-row-status[data-status="duplicate"]')).to_have_count(1)
        self.assertEqual(self.book.saved(),changed)
        first.locator('#price-import-commit').press('Enter')
        expect(first.locator('#price-import-feedback')).to_contain_text('Добавлено записей: 1')
        prices=self.state()['ingredients']
        self.assertEqual([len(x['prices']) for x in prices],[1,1])

    def test_actual_lost_commit_ack_is_never_retried_and_fresh_preview_is_all_duplicate(self):
        item,_=self.seed()
        page=self.open()
        csv=HEADER+f'{item},2026-10-20,1,kg,160\n'
        page.locator('#price-import-csv').fill(csv)
        page.locator('#price-import-preview').press('Enter')
        expect(page.locator('#price-import-commit')).to_be_enabled()
        base_revision=self.state()['revision']
        page.evaluate("""() => {
          const native=window.fetch.bind(window); let held=false;
          window.fetch=async (path,options) => {
            const response=await native(path,options);
            if (path === '/api/prices/import' && response.ok && !held) {
              held=true;
              document.documentElement.dataset.lostPriceCommit='yes';
              throw new TypeError('local response acknowledgement lost');
            }
            return response;
          };
        }""")
        writes=[]
        page.on('request',lambda request:writes.append(request.url) if request.url.endswith('/api/prices/import') else None)
        page.locator('#price-import-commit').press('Enter')
        expect(page.locator('html')).to_have_attribute('data-lost-price-commit','yes')
        expect(page.locator('#price-import-feedback')).to_contain_text('Возможно, запись уже прошла')
        expect(page.locator('#price-import-csv')).to_have_value(csv)
        expect(page.locator('#price-import-commit')).to_be_disabled()
        state=self.state()
        self.assertEqual(state['revision'],base_revision+1)
        self.assertEqual(len(state['ingredients'][0]['prices']),1)
        page.locator('#price-import-preview').press('Enter')
        expect(page.locator('#price-import-feedback')).to_contain_text('Все цены из файла уже есть')
        expect(page.locator('#price-import-commit')).to_be_disabled()
        self.assertEqual(self.state(),state)
        self.assertEqual(len(writes),1)

    def test_blank_template_and_actual_mobile_clipboard_denial_keep_manual_id_copy(self):
        page=self.open()
        with page.expect_download() as downloaded:
            page.locator('#price-import-template').press('Enter')
        self.assertEqual(downloaded.value.path().read_text(),HEADER)
        self.assertFalse(self.book.path.exists())

        iid,_=self.seed()
        page.locator('#reload-state').click()
        expect(page.locator(f'#price-import-catalog option[value="{iid}"]')).to_have_count(1)
        cdp=page.context.new_cdp_session(page)
        cdp.send('Browser.setPermission',{'origin':self.book.origin,'permission':{'name':'clipboard-write','allowWithoutSanitization':True},'setting':'denied'})
        self.assertEqual(page.evaluate("navigator.permissions.query({name:'clipboard-write'}).then(p=>p.state)"),'denied')
        before=self.book.saved()
        page.locator('#price-import-catalog').select_option(iid)
        page.locator('#price-import-copy-id').press('Enter')
        expect(page.locator('#price-import-feedback')).to_contain_text('или меню телефона')
        expect(page.locator('#price-import-id')).to_be_focused()
        self.assertEqual(page.locator('#price-import-id').evaluate('el => [el.selectionStart,el.selectionEnd,el.value]'),[0,32,iid])
        self.assertEqual(self.book.saved(),before)

    def test_exact_repeat_badge_never_claims_an_uncommitted_csv_row_is_in_the_book(self):
        item,_=self.seed()
        self.change('POST','/api/prices',ingredientId=item,effectiveDate='2026-10-01',packQuantity='1',packUnit='kg',amount='120')
        page=self.open()
        csv=HEADER+f'{item},2026-10-20,1,kg,160\n{item},2026-10-20,1.0,kg,160.00\n{item},2026-10-01,1,kg,120\n'
        before=self.book.saved()
        page.locator('#price-import-csv').fill(csv)
        page.locator('#price-import-preview').press('Enter')
        dupes=page.locator('.price-import-row').filter(has=page.locator('.price-import-row-status[data-status="duplicate"]'))
        expect(dupes).to_have_count(2)
        expect(dupes.nth(0).locator('.price-import-row-status')).to_have_text('Точный повтор')
        expect(dupes.nth(0)).to_contain_text('Та же цена уже указана в этом CSV.')
        expect(dupes.nth(1).locator('.price-import-row-status')).to_have_text('Точный повтор')
        expect(dupes.nth(1)).to_contain_text('Такая цена уже есть в книге.')
        expect(page.locator('#price-import-counts')).to_contain_text('Точные повторы')
        expect(page.locator('#price-import-commit')).to_be_enabled()
        self.assertEqual(self.book.saved(),before)

        page.locator('#price-import-csv').fill(HEADER+f'{item},2026-10-20,1,kg,160\n{item},2026-10-20,1,kg,161\n')
        page.locator('#price-import-preview').press('Enter')
        conflicts=page.locator('.price-import-row').filter(has=page.locator('.price-import-row-status[data-status="conflict"]'))
        expect(conflicts).to_have_count(2)
        expect(conflicts.nth(0).locator('.price-import-row-status')).to_have_text('Конфликт')
        expect(conflicts.nth(0)).to_contain_text('В CSV есть разные цены')
        expect(page.locator('#price-import-commit')).to_be_disabled()
        self.assertEqual(self.book.saved(),before)
