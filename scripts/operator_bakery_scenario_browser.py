"""Run one price assumption on the actual local UI without saving it."""

import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import Error, expect, sync_playwright

from operator_probe import ROOT, call, command, fingerprint, opened
from paper_bakery import BASE, CHANGE, COCOA, CREAM, FLOUR, MISSING, TART


def browser_check(directory, executable):
    fixture = ROOT / 'examples' / 'paper-bakery-demo-backup.json'
    source = fingerprint(fixture)
    journal = directory / 'Рабочая пекарня гипотеза Chromium.json'
    command(directory, 'restore-backup', fixture, '--db', journal)
    original = fingerprint(journal)

    with opened(journal, launcher=True) as port, sync_playwright() as pw:
        address = f'http://127.0.0.1:{port}'
        browser = pw.chromium.launch(executable_path=executable, headless=True, args=['--no-sandbox'])
        context = browser.new_context(accept_downloads=True, locale='en-US', viewport={'width': 360, 'height': 820})
        context.set_default_timeout(8_000)
        requests, outside, errors = [], [], []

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
        page.get_by_text('Что изменит пробная цена?', exact=True).click()
        panel = page.locator('#scenario-panel')
        expect(panel).to_contain_text(re.compile(r'не записыва', re.I))
        assert not any(path == '/api/quote/scenario' for _, path in requests)

        recipe = panel.get_by_label('Рецепт', exact=True)
        date = panel.get_by_label('Дата цен', exact=True)
        quantity = panel.get_by_label('Нужное количество', exact=True)
        unit = panel.get_by_label('Единица выхода', exact=True)
        ingredient = panel.get_by_label('Ингредиент в составе', exact=True)
        pack_size = panel.get_by_label('Размер упаковки', exact=True)
        pack_unit = panel.get_by_label('Единица упаковки', exact=True)
        proposed = panel.get_by_label('Цена упаковки', exact=True)
        preview = panel.get_by_role('button', name='Проверить пробную цену', exact=True)
        result = panel.locator('#scenario-result')
        totals = result.locator('#scenario-totals')
        contributions = result.locator('#scenario-contributions')

        def choose(box, label):
            match = box.locator('option').filter(has_text=re.compile('^' + re.escape(label) + r'(?:$|\s|·)'))
            expect(match).to_have_count(1)
            box.select_option(match.get_attribute('value'))

        def fill(name, qty, component=FLOUR, *, day=CHANGE, size='1', unit_='kg', amount='180,00'):
            choose(recipe, name)
            date.fill(day)
            quantity.fill(qty)
            unit.select_option('serving')
            choose(ingredient, component)
            pack_size.fill(size)
            pack_unit.select_option(unit_)
            proposed.fill(amount)

        def check(wanted):
            with page.expect_response(lambda r: r.url.endswith('/api/quote/scenario') and r.status == 200) as actual:
                preview.click()
            got = actual.value.json()['scenario']
            assert (got['recordedTotal'], got['proposedTotal'], got['delta']) == wanted, got
            expect(result).to_be_visible()
            for value in (x for x in wanted if x is not None):
                expect(totals).to_contain_text(re.compile(r'\b' + value.replace('.',r'[.,]') + r'\b'), use_inner_text=True)
            return got

        fill(BASE, '4')
        options = pack_unit.locator('option').evaluate_all('(rows) => rows.map(x=>x.value).filter(Boolean)')
        assert set(options) == {'g','kg'}, options
        held = []

        def delayed(route):
            response = route.fetch(timeout=5000)
            assert response.status == 200 and response.json()['scenario']['proposedTotal'] == '86.00'
            held.append((route, response))
            page.evaluate("() => { document.documentElement.dataset.opScenarioHeld = 'yes'; }")

        page.route('**/api/quote/scenario', delayed)
        preview.click()
        expect(page.locator('html')).to_have_attribute('data-op-scenario-held', 'yes')
        proposed.fill('190,00')
        route, late = held.pop()
        try:
            route.fulfill(response=late)
        except Error:
            pass  # The old read may already have been canceled by AbortController.
        page.unroute('**/api/quote/scenario', delayed)
        expect(result).to_be_hidden()
        assert fingerprint(journal) == original

        proposed.fill('180,00')
        check(('80.00','86.00','6.00'))
        expect(contributions).to_contain_text(FLOUR)
        expect(contributions).to_contain_text(re.compile(r'150[.,]00'), use_inner_text=True)
        expect(contributions).to_contain_text(re.compile(r'180[.,]00'), use_inner_text=True)
        assert panel.get_by_role('button', name=re.compile('csv|сохранить', re.I)).count() == 0
        fill(TART, '1')
        assert check(('10.00','10.75','0.75'))['ingredient']['name'] == FLOUR
        fill(MISSING, '1', COCOA, size='100', unit_='g', amount='2,00')
        assert check((None,'10.10',None))['proposedMissingIngredients'] == []
        expect(result).to_contain_text(COCOA)
        expect(totals).to_contain_text(re.compile(r'нет цены|неизвест|недостаточно|—', re.I))
        assert fingerprint(journal) == original and call(port, '/api/backup', raw=True)[1] == original[0]

        fill(BASE, '4')
        check(('80.00','86.00','6.00'))
        another = context.new_page()
        another.on('pageerror', lambda e: errors.append(str(e)))
        another.goto(address)
        another.get_by_role('button', name=f'Цены: {CREAM}', exact=True).click()
        editor = another.locator('#price-dialog')
        editor.get_by_label('Действует с даты', exact=True).fill(CHANGE)
        editor.get_by_label('Размер упаковки', exact=True).fill('1')
        editor.get_by_label('Единица упаковки', exact=True).select_option('l')
        editor.get_by_label('Цена упаковки', exact=True).fill('260,00')
        with another.expect_response(lambda r: r.url.endswith('/api/prices') and r.status == 200):
            editor.get_by_role('button', name='Записать цену', exact=True).click()
        changed = fingerprint(journal)
        assert changed != original
        with page.expect_response(lambda r: r.url.endswith('/api/quote/scenario') and r.status == 409) as refusal:
            preview.click()
        assert refusal.value.json()['error'] == 'stale'
        expect(result).to_be_hidden()
        expect(date).to_have_value(CHANGE)
        expect(proposed).to_have_value('180,00')
        assert fingerprint(journal) == changed
        check(('82.00','88.00','6.00'))
        assert [x for x in requests if x[0] != 'GET' and x[1] != '/api/quote/scenario'] == [('POST','/api/prices')]
        assert fingerprint(journal) == changed and not outside and not errors, (outside, errors)
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
        browser.close()
    assert fingerprint(fixture) == source


def main():
    with TemporaryDirectory(prefix='Cost Recipe Book гипотеза Chromium ') as temp:
        browser_check(Path(temp), os.environ.get('CRB_CHROMIUM'))
    print('PASS: real Chromium 360, 80.00→86.00 and nested 10.00→10.75, one unknown baseline only, delayed scope discarded, real second-tab stale blocked, only deliberate price write, untouched backup on scenario')


if __name__ == '__main__':
    main()
