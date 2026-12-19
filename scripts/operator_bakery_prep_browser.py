"""Build and export a fictional shared prep list through the real local UI."""

import csv
import io
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from operator_bakery_prep_check import PREP_FIELDS
from operator_probe import ROOT, call, command, fingerprint, opened
from paper_bakery import BASE, CHANGE, COCOA, CREAM, FLOUR, MISSING, TART


def browser_check(directory, executable):
    fixture = ROOT / 'examples' / 'paper-bakery-demo-backup.json'
    source = fingerprint(fixture)
    journal = directory / 'Рабочая пекарня заготовки Chromium.json'
    command(directory, 'restore-backup', fixture, '--db', journal)
    original = fingerprint(journal)

    with opened(journal, launcher=True) as port, sync_playwright() as pw:
        address = f'http://127.0.0.1:{port}'
        browser = pw.chromium.launch(executable_path=executable, headless=True, args=['--no-sandbox'])
        context = browser.new_context(accept_downloads=True, locale='en-US', viewport={'width': 360, 'height': 820})
        context.set_default_timeout(8_000)
        requests, outside, errors = [], [], []

        def guarded(route):
            request = route.request
            endpoint = urlsplit(request.url)
            if endpoint.scheme != 'http' or endpoint.netloc != f'127.0.0.1:{port}':
                outside.append(request.url)
                return route.abort()
            requests.append((request.method, endpoint.path))
            return route.continue_()

        context.route('**/*', guarded)
        page = context.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(address)
        panel = page.locator('#prep-panel')
        heading = panel.locator('#prep-summary')
        expect(heading).to_have_text('План заготовок')
        heading.click()
        assert not any(path == '/api/quote/prep' for _, path in requests)
        date = panel.get_by_label('Дата цен', exact=True)
        add = panel.get_by_role('button', name='Добавить рецепт в план', exact=True)
        preview = panel.get_by_role('button', name='Рассчитать план', exact=True)
        export = panel.get_by_role('button', name='Скачать план CSV', exact=True)
        lines = panel.locator('#prep-lines .prep-line')
        result = panel.locator('#prep-result')
        totals = result.locator('#prep-totals')
        recipes = result.locator('#prep-recipes')
        ingredients = result.locator('#prep-ingredients')

        def choose(index, name, qty):
            row = lines.nth(index)
            menu = row.locator('.prep-recipe')
            option = menu.locator('option').filter(has_text=re.compile('^' + re.escape(name) + r'(?:$|\s|·)'))
            expect(option).to_have_count(1)
            menu.select_option(option.get_attribute('value'))
            row.locator('.prep-quantity').fill(qty)
            row.locator('.prep-unit').select_option('serving')

        def compare(value):
            with page.expect_response(lambda r:r.url.endswith('/api/quote/prep') and r.status==200) as response:
                preview.click()
            report = response.value.json()['prep']
            assert report['total'] == value, report
            expect(result).to_be_visible()
            if value is not None:
                expect(totals).to_contain_text(re.compile(r'\b' + value.replace('.',r'[.,]') + r'\b'), use_inner_text=True)
            else:
                expect(totals).to_contain_text(re.compile(r'нет цены|неизвест|недостаточно|—', re.I))
            return report

        date.fill(CHANGE)
        expect(lines).to_have_count(0)
        add.click()
        choose(0, BASE, '4')
        add.click()
        choose(1, TART, '1')
        exact = compare('90.00')
        assert exact['ingredientCount'] == 2 and exact['missingIngredients'] == []
        expect(recipes).to_contain_text(BASE)
        expect(recipes).to_contain_text(TART)
        expect(ingredients).to_contain_text(FLOUR)
        expect(ingredients).to_contain_text(CREAM)
        expect(ingredients).to_contain_text(re.compile(r'225\s*г'))
        expect(ingredients).to_contain_text(re.compile(r'225\s*мл'))
        with page.expect_download() as downloaded:
            export.click()
        complete = downloaded.value
        assert complete.suggested_filename == 'cost-recipe-prep.csv'
        reader = csv.DictReader(io.StringIO(complete.path().read_bytes().decode('utf-8-sig')))
        complete_rows = list(reader)
        assert reader.fieldnames == PREP_FIELDS and len(complete_rows) == 5
        assert complete_rows[0]['cost'] == '90.00'
        assert {row['grossQuantity'] for row in complete_rows if row['rowKind']=='ingredient'} == {'225'}
        assert fingerprint(journal) == original

        add.click()
        expect(result).to_be_hidden()
        choose(2, MISSING, '1')
        incomplete = compare(None)
        assert incomplete['recipeCount'] == 3 and [row['name'] for row in incomplete['missingIngredients']] == [COCOA]
        expect(ingredients).to_contain_text(re.compile(r'250\s*г'))
        expect(ingredients).to_contain_text(re.compile(r'250\s*мл'))
        expect(result.locator('#prep-missing')).to_contain_text(COCOA)
        with page.expect_download() as downloaded:
            export.click()
        incomplete_csv = list(csv.DictReader(io.StringIO(downloaded.value.path().read_bytes().decode('utf-8-sig'))))
        cocoa = next(row for row in incomplete_csv if row['ingredient']==COCOA)
        assert incomplete_csv[0]['status']=='unknown' and incomplete_csv[0]['cost']==''
        assert cocoa['grossQuantity']=='5' and cocoa['cost']=='' and cocoa['status']=='unknown'
        assert fingerprint(journal) == original and call(port, '/api/backup', raw=True)[1] == original[0]

        lines.nth(2).locator('.prep-remove').click()
        expect(result).to_be_hidden()
        compare('90.00')
        peer = context.new_page()
        peer.on('pageerror', lambda e: errors.append(str(e)))
        peer.goto(address)
        peer.get_by_role('button', name=f'Цены: {CREAM}', exact=True).click()
        editor = peer.locator('#price-dialog')
        editor.get_by_label('Действует с даты', exact=True).fill(CHANGE)
        editor.get_by_label('Цена упаковки', exact=True).fill('260,00')
        editor.get_by_label('Размер упаковки', exact=True).fill('1')
        editor.get_by_label('Единица упаковки', exact=True).select_option('l')
        with peer.expect_response(lambda r:r.url.endswith('/api/prices') and r.status==200):
            editor.get_by_role('button', name='Записать цену', exact=True).click()
        revised = fingerprint(journal)
        assert revised != original
        blocked = []
        page.on('download', lambda attachment: blocked.append(attachment))
        with page.expect_response(lambda r:r.url.endswith('/api/quote/prep') and r.status==409) as refusal:
            export.click()
        assert refusal.value.json()['error']=='stale'
        expect(result).to_be_hidden()
        expect(date).to_have_value(CHANGE)
        expect(lines).to_have_count(2)
        expect(lines.first.locator('.prep-quantity')).to_have_value('4')
        assert not blocked and fingerprint(journal) == revised
        compare('92.25')
        assert [x for x in requests if x[0]!='GET' and x[1]!='/api/quote/prep'] == [('POST','/api/prices')]
        assert not blocked and not outside and not errors, (blocked, outside, errors)
        assert fingerprint(journal) == revised and page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        browser.close()
    assert fingerprint(fixture) == source


def main():
    with TemporaryDirectory(prefix='Cost Recipe Book заготовки Chromium ') as temp:
        browser_check(Path(temp), os.environ.get('CRB_CHROMIUM'))
    print('PASS: real Chromium 360 merged 225g/225ml, 90.00 and explicit CSV, unknown cocoa kept without fake amount, real second-tab stale blocked and recheck 92.25; only explicit price write, no outside requests')


if __name__ == '__main__':
    main()
