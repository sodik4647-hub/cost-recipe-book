"""Follow the fictional bakery through actual Linux Chromium and local files."""

import csv
import io
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from operator_probe import ROOT, call, command, fingerprint, opened
from paper_bakery import BASE, BEFORE, CHANGE, COCOA, CREAM, EARLY, FLOUR, MISSING, TART


def browser_check(directory, executable):
    fixture = ROOT / 'examples' / 'paper-bakery-demo-backup.json'
    fixture_mark = fingerprint(fixture)
    journal = directory / 'Рабочая пекарня Chromium.json'
    command(directory, 'restore-backup', fixture, '--db', journal)
    entered = fingerprint(journal)

    with opened(journal, launcher=True) as port, sync_playwright() as pw:
        address = f'http://127.0.0.1:{port}'
        chromium = pw.chromium.launch(executable_path=executable, headless=True, args=['--no-sandbox'])
        context = chromium.new_context(accept_downloads=True, locale='en-US', viewport={'width': 360, 'height': 820})
        context.set_default_timeout(8_000)
        outside, edits, errors = [], [], []

        def guarded(route):
            request = route.request
            endpoint = urlsplit(request.url)
            if endpoint.scheme != 'http' or endpoint.netloc != f'127.0.0.1:{port}':
                outside.append(request.url)
                return route.abort()
            if request.method in ('PUT', 'PATCH', 'DELETE') or (request.method == 'POST' and endpoint.path != '/api/quote'):
                edits.append((request.method, endpoint.path))
            return route.continue_()

        context.route('**/*', guarded)
        page = context.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(address)
        workbench = page.get_by_role('region', name='Расчёт по дате', exact=True)
        recipe = workbench.get_by_label('Рецепт', exact=True)
        date = workbench.get_by_label('Дата цен', exact=True)
        amount = workbench.get_by_label('Нужное количество', exact=True)
        unit = workbench.get_by_label('Единица выхода', exact=True)
        compare = workbench.get_by_label('Сравнить с другим количеством', exact=True)
        compare_amount = workbench.get_by_label('Количество для сравнения', exact=True)
        compare_unit = workbench.get_by_label('Единица для сравнения', exact=True)
        calculate = workbench.get_by_role('button', name='Рассчитать себестоимость', exact=True)
        csv_export = workbench.get_by_role('button', name='Скачать расчёт CSV', exact=True)
        result = workbench.locator('#quote-result')
        totals = result.locator('#quote-totals')
        detail = result.get_by_role('list', name='Из чего складывается стоимость', exact=True).get_by_role('listitem')

        def run(name, day, qty, *, compared=None):
            opt = recipe.locator('option').filter(has_text=name)
            expect(opt).to_have_count(1)
            recipe.select_option(opt.get_attribute('value'))
            date.fill(day)
            amount.fill(qty)
            unit.select_option('serving')
            compare.set_checked(compared is not None)
            if compared is not None:
                compare_amount.fill(compared)
                compare_unit.select_option('serving')
            with page.expect_response(lambda r: r.url.endswith('/api/quote') and r.status == 200):
                calculate.click()
            expect(result).to_be_visible()

        def amount_visible(where, value):
            expected = re.compile(r'\b' + value.replace('.', r'[.,]') + r'\b')
            expect(where).to_contain_text(expected)

        run(BASE, BEFORE, '4', compared='1')
        amount_visible(totals, '74.00')
        amount_visible(totals, '18.50')
        amount_visible(result.locator('#quote-comparison'), '18.50')
        expect(detail.filter(has_text=FLOUR)).to_contain_text(EARLY)
        cream = detail.filter(has_text=CREAM)
        expect(cream).to_contain_text('190')
        expect(cream).to_contain_text('200')
        amount_visible(cream, '50.00')
        assert fingerprint(journal) == entered and not edits
        with page.expect_download() as downloaded:
            csv_export.click()
        report = downloaded.value
        assert report.suggested_filename == 'cost-recipe-quote.csv'
        rows = list(csv.reader(io.StringIO(report.path().read_bytes().decode('utf-8-sig'))))
        assert any('74.00' in record for record in rows), rows
        assert any('18.50' in record for record in rows), rows
        assert fingerprint(journal) == entered and not edits

        date.fill(CHANGE)
        expect(result).to_be_hidden()
        run(BASE, CHANGE, '4')
        amount_visible(totals, '80.00')
        expect(detail.filter(has_text=FLOUR)).to_contain_text(CHANGE)
        run(BASE, BEFORE, '0,5')
        amount_visible(totals, '9.25')
        run(TART, BEFORE, '1')
        amount_visible(totals, '9.25')
        expect(detail.first).to_contain_text(BASE)
        run(MISSING, BEFORE, '1')
        expect(result).to_contain_text(COCOA)
        expect(totals).to_contain_text(re.compile(r'неизвест|нет цены|недостаточно|—', re.I))
        assert not edits and fingerprint(journal) == entered

        ingredient_list = page.get_by_role('list', name='Список ингредиентов', exact=True)
        flour = ingredient_list.get_by_role('listitem').filter(has_text=FLOUR)
        flour.get_by_role('button', name=re.compile(r'цен', re.I)).click()
        history = page.get_by_role('list', name='Действующие с даты цены упаковок', exact=True)
        expect(history).to_contain_text(EARLY)
        expect(history).to_contain_text(CHANGE)
        amount_visible(history, '120.00')
        amount_visible(history, '150.00')
        page.locator('#price-dialog').press('Escape')
        run(BASE, BEFORE, '4')

        second = context.new_page()
        second.on('pageerror', lambda e: errors.append(str(e)))
        second.goto(address)
        second.get_by_role('list', name='Список ингредиентов', exact=True).get_by_role('listitem').filter(has_text=FLOUR).get_by_role('button', name=re.compile(r'цен', re.I)).click()
        editor = second.locator('#price-dialog')
        editor.get_by_label('Действует с даты', exact=True).fill('2026-10-25')
        editor.get_by_label('Цена упаковки', exact=True).fill('200.00')
        editor.get_by_label('Размер упаковки', exact=True).fill('1')
        editor.get_by_label('Единица упаковки', exact=True).select_option('kg')
        with second.expect_response(lambda r: r.url.endswith('/api/prices') and r.request.method == 'POST') as applied:
            editor.get_by_role('button', name='Записать цену', exact=True).click()
        assert applied.value.status == 200, applied.value.text()
        edited = fingerprint(journal)
        assert edited != entered and edits == [('POST', '/api/prices')]

        stale_files = []
        page.on('download', lambda item: stale_files.append(item))
        with page.expect_response(lambda r: r.url.endswith('/api/quote') and r.status == 409) as stale:
            csv_export.click()
        assert stale.value.json()['error'] == 'stale'
        expect(result).to_be_hidden()
        expect(date).to_have_value(BEFORE)
        assert not stale_files and fingerprint(journal) == edited
        run(BASE, BEFORE, '4')
        amount_visible(totals, '74.00')

        page.get_by_text('Резервная копия и инструкция', exact=True).click()
        with page.expect_download() as copied:
            page.get_by_role('link', name='Скачать копию JSON', exact=True).click()
        item = copied.value
        assert item.suggested_filename == 'cost-recipe-workspace.json'
        backup = directory / 'Пекарня скачанная Chromium.json'
        item.save_as(backup)
        assert backup.read_bytes() == edited[0] and fingerprint(journal) == edited
        flour_record = next(row for row in call(port, '/api/state')['ingredients'] if row['name'] == FLOUR)
        assert len(flour_record['prices']) == 3
        assert not outside and not errors, (outside, errors)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        chromium.close()

    restored = directory / 'Пекарня восстановлена Chromium.json'
    command(directory, 'inspect-backup', backup)
    command(directory, 'restore-backup', backup, '--db', restored)
    assert restored.read_bytes() == edited[0] and fingerprint(journal) == edited and fingerprint(fixture) == fixture_mark


def main():
    with TemporaryDirectory(prefix='Cost Recipe Book Chromium ') as temp:
        browser_check(Path(temp), os.environ.get('CRB_CHROMIUM'))
    print('PASS: real Chromium 360, visible dated price/recipe flow, 74.00/18.50/9.25→80.00, compatible units, comparison and missing price, genuine new dated price in second tab, stale CSV refused, exact isolated recovery')


if __name__ == '__main__':
    main()
