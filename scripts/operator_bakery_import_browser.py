"""Exercise the local price importer including a genuinely lost write acknowledgement."""

import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from operator_bakery_import_check import CONFLICT, HEAD, PRICE_DATE, SAMPLE, read_cost
from operator_probe import ROOT, call, command, fingerprint, opened
from paper_bakery import CHANGE, CREAM, FLOUR, by_name


def browser_check(directory, executable):
    fixture = ROOT / 'examples' / 'paper-bakery-demo-backup.json'
    sample_dir = ROOT / 'examples'
    source = fingerprint(fixture)
    journal = directory / 'Рабочая пекарня импорт Chromium.json'
    command(directory,'restore-backup',fixture,'--db',journal)
    original = fingerprint(journal)
    valid_text = (sample_dir / SAMPLE).read_text()

    with opened(journal, launcher=True) as port, sync_playwright() as pw:
        address = f'http://127.0.0.1:{port}'
        browser = pw.chromium.launch(executable_path=executable, headless=True, args=['--no-sandbox'])
        context = browser.new_context(accept_downloads=True, locale='en-US', viewport={'width':360,'height':820})
        context.set_default_timeout(8_000)
        requests, outside, errors = [], [], []

        def guarded(route):
            req=route.request
            endpoint=urlsplit(req.url)
            if endpoint.scheme!='http' or endpoint.netloc!=f'127.0.0.1:{port}':
                outside.append(req.url)
                return route.abort()
            requests.append((req.method,endpoint.path))
            return route.continue_()

        context.route('**/*',guarded)
        page=context.new_page()
        page.on('pageerror',lambda e: errors.append(str(e)))
        page.goto(address)
        page.get_by_text('Импорт истории цен',exact=True).click()
        panel=page.locator('#price-import-panel')
        catalog=panel.get_by_label('Ингредиент из книги',exact=True)
        shown_id=panel.get_by_label('ID для CSV',exact=True)
        file=panel.get_by_label('Открыть файл CSV (необязательно)',exact=True)
        draft=panel.get_by_label('Черновик CSV',exact=True)
        preview=panel.get_by_role('button',name='Проверить CSV',exact=True)
        commit=panel.get_by_role('button',name='Добавить проверенные цены',exact=True)
        feedback=panel.locator('#price-import-feedback')
        result=panel.locator('#price-import-result')
        rows=result.locator('#price-import-rows .price-import-row')

        def inspect_counts(expected):
            with page.expect_response(lambda r:r.url.endswith('/api/prices/import/preview') and r.status==200) as incoming:
                preview.click()
            report=incoming.value.json()['preview']
            observed=tuple(report[k] for k in ('total','newCount','duplicateCount','conflictCount','invalidCount'))
            assert observed==expected,report
            expect(result).to_be_visible()
            expect(rows).to_have_count(expected[0])
            return report

        assert not any('/api/prices/import' in path for _,path in requests)
        catalog.select_option(label=FLOUR)
        first_state=call(port,'/api/state')
        flour=by_name(first_state,'ingredients',FLOUR)
        expect(shown_id).to_have_value(flour['id'])
        assert shown_id.get_attribute('readonly') is not None
        with page.expect_download() as downloaded:
            panel.get_by_role('button',name='Скачать пустой шаблон CSV',exact=True).click()
        template=downloaded.value
        assert template.suggested_filename=='cost-recipe-price-template.csv'
        assert template.path().read_bytes().decode('utf-8-sig').splitlines()==[HEAD]

        file.set_input_files(sample_dir / CONFLICT)
        inspect_counts((2,1,0,1,0))
        expect(commit).to_be_disabled()
        expect(rows.filter(has_text=FLOUR).locator('.price-import-row-status')).to_have_attribute('data-status','conflict')
        assert fingerprint(journal)==original

        file.set_input_files(sample_dir / SAMPLE)
        inspect_counts((3,2,1,0,0))
        expect(commit).to_be_enabled()
        assert fingerprint(journal)==original
        draft.fill(valid_text.replace('160.00','161.00'))
        expect(result).to_be_hidden()
        draft.fill(valid_text)
        inspect_counts((3,2,1,0,0))

        # A concurrent user writes one of these exact records. An older preview must never commit the rest.
        peer=context.new_page()
        peer.on('pageerror',lambda e: errors.append(str(e)))
        peer.goto(address)
        peer.get_by_role('button',name=f'Цены: {FLOUR}',exact=True).click()
        editor=peer.locator('#price-dialog')
        editor.get_by_label('Действует с даты',exact=True).fill(PRICE_DATE)
        editor.get_by_label('Цена упаковки',exact=True).fill('160,00')
        editor.get_by_label('Размер упаковки',exact=True).fill('1')
        editor.get_by_label('Единица упаковки',exact=True).select_option('kg')
        with peer.expect_response(lambda r:r.url.endswith('/api/prices') and r.status==200):
            editor.get_by_role('button',name='Записать цену',exact=True).click()
        concurrent=fingerprint(journal)
        assert concurrent!=original
        with page.expect_response(lambda r:r.url.endswith('/api/prices/import') and r.status==409) as refusal:
            commit.click()
        assert refusal.value.json()['error']=='stale'
        expect(result).to_be_hidden()
        expect(preview).to_be_enabled()
        assert fingerprint(journal)==concurrent
        assert read_cost(port,call(port,'/api/state'),PRICE_DATE)=='82.00'

        # The next explicit write really succeeds on disk. Only its response fails to reach the client.
        inspect_counts((3,1,2,0,0))
        outages=[]

        def lose_ack(route):
            assert urlsplit(route.request.url).netloc==f'127.0.0.1:{port}'
            requests.append((route.request.method,'/api/prices/import'))
            accepted=route.fetch(timeout=5000)
            assert accepted.status==200 and accepted.json()['report']=={'inserted':1,'duplicates':2}, accepted.status
            outages.append(accepted.json())
            return route.abort('failed')

        page.route('**/api/prices/import',lose_ack)
        commit.click()
        expect(feedback).to_contain_text(re.compile(r'запись уже прошла|не повторяя запись',re.I))
        expect(preview).to_be_enabled()
        page.unroute('**/api/prices/import',lose_ack)
        assert len(outages)==1
        committed=fingerprint(journal)
        assert committed!=concurrent
        current=call(port,'/api/state')
        assert current['revision']==first_state['revision']+2
        assert read_cost(port,current,CHANGE)=='80.00' and read_cost(port,current,PRICE_DATE)=='84.00'
        after=inspect_counts((3,0,3,0,0))
        assert after['token'] is None
        expect(commit).to_be_disabled()
        expect(feedback).to_contain_text(re.compile(r'уже есть|добавлять нечего',re.I))
        assert [x for x in requests if x[1]=='/api/prices/import']==[('POST','/api/prices/import')]*2, requests
        assert fingerprint(journal)==committed and call(port,'/api/backup',raw=True)[1]==committed[0]
        assert len(by_name(current,'ingredients',CREAM)['prices'])==2 and not outside and not errors,(outside,errors)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        browser.close()
    assert fingerprint(fixture)==source


def main():
    with TemporaryDirectory(prefix='Cost Recipe Book импорт Chromium ') as temp:
        browser_check(Path(temp), os.environ.get('CRB_CHROMIUM'))
    print('PASS: real Chromium 360 demo ID and empty template, conflict permits no apply, changing draft drops preview, genuine stale refuses write, actual successful commit with lost ACK recovered by read-only duplicate re-preview, no automatic retry/external traffic')


if __name__ == '__main__':
    main()
