"""Perform two-date pricing and stale-export recovery in Chromium."""

import csv
import io
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from operator_probe import ROOT, call, command, fingerprint, opened
from paper_bakery import BASE, BEFORE, CHANGE, CREAM, FLOUR, MISSING, TART


def browser_check(directory, executable):
    fixture = ROOT / 'examples' / 'paper-bakery-demo-backup.json'
    fixture_mark = fingerprint(fixture)
    journal = directory / 'Рабочая пекарня даты Chromium.json'
    command(directory, 'restore-backup', fixture, '--db', journal)
    original = fingerprint(journal)

    with opened(journal, launcher=True) as port, sync_playwright() as pw:
        address = f'http://127.0.0.1:{port}'
        browser = pw.chromium.launch(executable_path=executable, headless=True, args=['--no-sandbox'])
        context = browser.new_context(accept_downloads=True, locale='en-US', viewport={'width': 360, 'height': 820})
        context.set_default_timeout(8_000)
        outside, requests, errors = [], [], []

        def guarded(route):
            req = route.request
            endpoint = urlsplit(req.url)
            if endpoint.scheme != 'http' or endpoint.netloc != f'127.0.0.1:{port}':
                outside.append(req.url)
                return route.abort()
            requests.append((req.method, endpoint.path))
            return route.continue_()

        context.route('**/*', guarded)
        page = context.new_page()
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(address)
        page.get_by_text('Почему изменилась себестоимость?', exact=True).click()
        panel = page.locator('#history-panel')
        expect(panel).to_contain_text(re.compile(r'текущ.*состав|состав.*текущ', re.I))
        assert not any(path == '/api/quote/history' for _, path in requests), requests

        recipe = panel.get_by_label('Рецепт', exact=True)
        before = panel.get_by_label('Ранняя дата цен', exact=True)
        after = panel.get_by_label('Поздняя дата цен', exact=True)
        quantity = panel.get_by_label('Нужное количество', exact=True)
        unit = panel.get_by_label('Единица выхода', exact=True)
        preview = panel.get_by_role('button', name='Сравнить даты цен', exact=True)
        export = panel.get_by_role('button', name='Скачать сравнение CSV', exact=True)
        result = panel.locator('#history-result')
        totals = result.locator('#history-totals')
        prices = result.locator('#history-list .history-price-row')

        def visible_money(where, value):
            expect(where).to_contain_text(re.compile(r'\b' + value.replace('.', r'[.,]') + r'\b'), use_inner_text=True)

        def compare(name, qty, *, first=BEFORE, last=CHANGE):
            option = recipe.locator('option').filter(has_text=name)
            expect(option).to_have_count(1)
            recipe.select_option(option.get_attribute('value'))
            before.fill(first)
            after.fill(last)
            quantity.fill(qty)
            unit.select_option('serving')
            with page.expect_response(lambda r: r.url.endswith('/api/quote/history') and r.status == 200):
                preview.click()
            expect(result).to_be_visible()

        compare(BASE, '4')
        for value in ('74.00','80.00','6.00'):
            visible_money(totals, value)
        flour, cream = [prices.filter(has_text=name) for name in (FLOUR, CREAM)]
        expect(flour.locator('.history-price-status')).to_have_attribute('data-status', 'superseded')
        expect(cream.locator('.history-price-status')).to_have_attribute('data-status', 'unchanged')
        visible_money(flour, '30.00')
        visible_money(cream, '50.00')
        with page.expect_download() as downloaded:
            export.click()
        attachment = downloaded.value
        assert attachment.suggested_filename == 'cost-recipe-price-history.csv'
        rows = list(csv.reader(io.StringIO(attachment.path().read_bytes().decode('utf-8-sig'))))
        assert any(all(value in row for value in ('74.00', '80.00', '6.00')) for row in rows), rows

        compare(BASE, '0,01')
        for value in ('0.19', '0.20', '0.02'):
            visible_money(totals, value)

        compare(TART, '1')
        for value in ('9.25', '10.00', '0.75'):
            visible_money(totals, value)
        expect(prices).to_have_count(2)
        visible_money(flour, '3.75')
        visible_money(cream, '6.25')
        compare(BASE, '4', first='2026-09-30')
        visible_money(totals, '80.00')
        expect(totals).to_contain_text(re.compile(r'нет цены|неизвест|недостаточно|—', re.I))
        expect(flour.locator('.history-price-status')).to_have_attribute('data-status', 'new_price')
        compare(MISSING, '1')
        expect(totals).to_contain_text(re.compile(r'нет цены|неизвест|недостаточно|—', re.I))
        expect(prices.filter(has_text='Какао').locator('.history-price-status')).to_have_attribute('data-status', 'no_price')
        assert fingerprint(journal) == original

        compare(BASE, '4')
        other = context.new_page()
        other.on('pageerror', lambda e: errors.append(str(e)))
        other.goto(address)
        other.get_by_role('button', name='Цены: Мука', exact=True).click()
        editor = other.locator('#price-dialog')
        editor.get_by_label('Действует с даты', exact=True).fill(BEFORE)
        editor.get_by_label('Цена упаковки', exact=True).fill('125.00')
        editor.get_by_label('Размер упаковки', exact=True).fill('1')
        editor.get_by_label('Единица упаковки', exact=True).select_option('kg')
        with other.expect_response(lambda r: r.url.endswith('/api/prices') and r.status == 200):
            editor.get_by_role('button', name='Записать цену', exact=True).click()
        changed = fingerprint(journal)
        assert changed != original
        blocked = []
        page.on('download', lambda item: blocked.append(item))
        with page.expect_response(lambda r: r.url.endswith('/api/quote/history') and r.status == 409) as refusal:
            export.click()
        assert refusal.value.json()['error'] == 'stale'
        expect(result).to_be_hidden()
        expect(before).to_have_value(BEFORE)
        expect(after).to_have_value(CHANGE)
        expect(quantity).to_have_value('4')
        assert not blocked and fingerprint(journal) == changed
        compare(BASE, '4')
        for value in ('75.00', '80.00', '5.00'):
            visible_money(totals, value)
        assert not blocked and fingerprint(journal) == changed
        assert [x for x in requests if x[0] != 'GET' and x[1] not in ('/api/quote', '/api/quote/history')] == [('POST','/api/prices')]
        assert not outside and not errors, (outside, errors)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        assert call(port, '/api/state')['revision'] == 10
        browser.close()
    assert fingerprint(fixture) == fixture_mark


def main():
    with TemporaryDirectory(prefix='Cost Recipe Book сравнение Chromium ') as temp:
        browser_check(Path(temp), os.environ.get('CRB_CHROMIUM'))
    print('PASS: real Chromium 360 dated cost history, nested +0.75, missing price stays unknown, exact CSV, only one explicit price write in second tab, stale export refused, recheck +5.00; zero outside requests')


if __name__ == '__main__':
    main()
