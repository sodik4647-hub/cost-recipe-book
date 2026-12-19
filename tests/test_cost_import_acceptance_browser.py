"""Actual Chromium file/paste/template flows. Only fictional, existing ingredient IDs."""
import csv
import io
import re

from crb_acceptance import BrowserCase, ROOT

SOURCE=ROOT/'examples'/'paper-bakery-demo-backup.json'
VALID=ROOT/'examples'/'paper-bakery-price-import.csv'
CONFLICT=ROOT/'examples'/'paper-bakery-price-import-conflict.csv'
BASE='/api/prices/import'
FIELDS=['ingredientId','effectiveDate','packQuantity','packUnit','amount']


class RecordedImportBrowser(BrowserCase):
    def open(self,*,touch=False):
        from playwright.sync_api import expect
        original=SOURCE.read_bytes()
        self.assertEqual(self.book.stop(),0)
        restored=self.book.cli('restore-backup',SOURCE,'--db',self.book.path)
        self.assertEqual(restored.returncode,0,restored.stderr)
        self.book.start()
        self.assertEqual(self.book.saved()[0],original)
        self.addCleanup(lambda: self.assertEqual(SOURCE.read_bytes(),original))
        page=self.page(is_mobile=touch,has_touch=touch,timezone_id='America/St_Johns')
        with page.expect_response(lambda r:r.url.endswith('/api/state')) as data:
            page.goto(self.book.origin,wait_until='domcontentloaded')
        self.assertEqual(data.value.status,200)
        page.locator('#price-import-summary').press('Enter')
        expect(page.locator('#price-import-form')).to_be_visible()
        return page,data.value.json()

    def preview(self,page):
        from playwright.sync_api import expect
        with page.expect_response(lambda r:r.url.endswith(BASE+'/preview') and r.request.method=='POST') as request:
            page.locator('#price-import-preview').press('Enter')
        self.assertEqual(request.value.status,200,request.value.text()[:300])
        expect(page.locator('#price-import-result')).to_be_visible()
        return request.value.json()['preview']

    def test_mobile_download_empty_template_read_display_id_upload_bom_and_explicit_apply(self):
        from playwright.sync_api import expect
        page,state=self.open(touch=True)
        q=page.locator
        marks=self.book.saved()
        flour=next(row for row in state['ingredients'] if row['name']=='Мука')
        select=q('#price-import-catalog')
        select.select_option(flour['id'])
        expect(q('#price-import-id')).to_have_value(flour['id'])
        self.assertTrue(q('#price-import-id').evaluate('(e)=>e.readOnly'))
        with page.expect_download() as downloaded:
            q('#price-import-template').tap()
        self.assertEqual(downloaded.value.suggested_filename,'cost-recipe-price-template.csv')
        fields=list(csv.reader(io.StringIO(downloaded.value.path().read_bytes().decode('utf-8-sig'))))
        self.assertEqual(fields,[FIELDS])
        fixture=VALID.read_bytes().removeprefix(b'\xef\xbb\xbf')
        upload={'name':'Учебные упаковки с BOM.csv','mimeType':'text/csv',
                'buffer':b'\xef\xbb\xbf'+fixture}
        q('#price-import-file').set_input_files(upload)
        expect(q('#price-import-filename')).to_contain_text(upload['name'])
        expect(q('#price-import-csv')).to_have_value(re.compile(r'ingredi.*effectiveDate'))
        expect(q('#price-import-commit')).to_be_disabled()
        self.assertEqual(self.book.saved(),marks)
        before=self.preview(page)
        self.assertEqual((before['newCount'],before['duplicateCount']), (2,1))
        expect(q('#price-import-rows .price-import-row-status')).to_have_count(3)
        badges=q('#price-import-rows .price-import-row-status').evaluate_all('(m)=>m.map(x=>x.dataset.status)')
        self.assertEqual(badges,['duplicate','new','new'])
        expect(q('#price-import-commit')).to_have_count(1)
        self.assertTrue(page.evaluate("Boolean(document.getElementById('price-import-commit').compareDocumentPosition(document.getElementById('price-import-rows')) & Node.DOCUMENT_POSITION_FOLLOWING)"))
        self.assertEqual(self.book.saved(),marks)
        with page.expect_response(lambda r:r.url.endswith(BASE) and r.request.method=='POST') as applied:
            q('#price-import-commit').tap()
        self.assertEqual(applied.value.status,200,applied.value.text()[:300])
        changed=applied.value.json()
        self.assertEqual(changed['report'],{'inserted':2,'duplicates':1})
        self.assertEqual(changed['revision'],state['revision']+1)
        expect(q('#price-import-feedback')).to_contain_text('Добавлено записей: 2')
        expect(q('#price-import-commit')).to_be_disabled()
        saved=self.book.saved()
        self.assertNotEqual(saved,marks)
        q('#price-import-file').set_input_files(upload)
        duplicate=self.preview(page)
        self.assertEqual((duplicate['newCount'],duplicate['duplicateCount']),(0,3))
        expect(q('#price-import-commit')).to_be_disabled()
        expect(q('#price-import-feedback')).to_contain_text('Добавлять нечего')
        self.assertEqual(self.book.saved(),saved)
        self.assertTrue(page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'))

    def test_paste_conflict_refuses_all_and_any_edit_invalidates_review(self):
        from playwright.sync_api import expect
        page,state=self.open()
        q=page.locator
        snap=self.book.saved()
        source=VALID.read_text(encoding='utf-8-sig')
        bad=CONFLICT.read_text(encoding='utf-8-sig')
        ta=q('#price-import-csv')
        touched=[]
        page.on('request',lambda r: touched.append(r.url) if '/api/prices/import' in r.url else None)
        ta.fill(source)
        first=self.preview(page)
        self.assertEqual(first['newCount'],2)
        expect(q('#price-import-commit')).to_be_enabled()
        self.assertEqual(self.book.saved(),snap)
        ta.fill(bad)
        expect(q('#price-import-result')).to_be_hidden()
        expect(q('#price-import-commit')).to_be_disabled()
        self.assertEqual(len(touched),1)
        rejected=self.preview(page)
        self.assertEqual(rejected['conflictCount'],1)
        self.assertFalse(rejected['canApply'])
        expect(q('#price-import-rows .price-import-row-status[data-status=conflict]')).to_have_count(1)
        expect(q('#price-import-commit')).to_be_disabled()
        expect(q('#price-import-feedback')).to_contain_text('Ничего не добавлено')
        self.assertEqual(self.state(),state)
        self.assertEqual(self.book.saved(),snap)
        self.assertEqual(touched,[self.book.origin+BASE+'/preview']*2)
        q('#price-import-clear').press('Enter')
        expect(ta).to_have_value('')
        expect(q('#price-import-result')).to_be_hidden()
