"""Run the fictional bakery through real API, CSV requests, and isolated recovery."""

from argparse import ArgumentParser
import csv
from decimal import Decimal
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from operator_probe import ROOT, call, command, fingerprint, opened
from paper_bakery import BASE, BEFORE, CHANGE, COCOA, CREAM, EARLY, FLOUR, MISSING, TART, by_name, line, prepare, quotation


def money(quote, batch, unit, target):
    assert (quote['batchCost'], quote['unitCost'], quote['targetCost']) == (batch, unit, target), quote


def actual_quote(port, revision, recipe, date=BEFORE, quantity='4', **extra):
    reply = call(port, '/api/quote', quotation(revision, recipe, date, quantity, **extra))
    assert reply['revision'] == revision, reply
    return reply


def check_lesson(port, state):
    revision = state['revision']
    base, tart, incomplete = [by_name(state, 'recipes', name)['id'] for name in (BASE, TART, MISSING)]
    one = {'quantity': '1', 'unit': 'serving'}
    result = actual_quote(port, revision, base, compare=one)
    early, comparison = result['quote'], result['comparison']
    money(early, '74.00', '18.50', '74.00')
    money(comparison, '74.00', '18.50', '18.50')
    assert early['currency'] == 'RUB' and Decimal(early['yieldQuantity']) == 4 and early['yieldUnit'] == 'serving'
    flour, cream = early['rows']
    assert flour['name'] == FLOUR and flour['price']['effectiveDate'] == EARLY and flour['price']['packUnit'] == 'kg'
    assert Decimal(flour['quantity']) == Decimal(flour['grossQuantity']) == 200 and flour['batchCost'] == '24.00'
    assert cream['name'] == CREAM and cream['price']['packUnit'] == 'l' and cream['unit'] == 'ml'
    assert Decimal(cream['quantity']) == 190 and Decimal(cream['grossQuantity']) == 200 and Decimal(cream['lossPct']) == 5
    assert not cream['grossApproximate'] and cream['batchCost'] == '50.00'
    later = actual_quote(port, revision, base, CHANGE)['quote']
    money(later, '80.00', '20.00', '80.00')
    assert later['rows'][0]['price']['effectiveDate'] == CHANGE and later['rows'][1]['price']['effectiveDate'] == EARLY
    half = actual_quote(port, revision, base, quantity='0.5')['quote']
    money(half, '74.00', '18.50', '9.25')
    nested = actual_quote(port, revision, tart, quantity='1')['quote']
    money(nested, '9.25', '9.25', '9.25')
    assert nested['rows'][0]['name'] == BASE and Decimal(nested['rows'][0]['quantity']) == Decimal('0.5')
    money(actual_quote(port, revision, tart, CHANGE, '1')['quote'], '10.00', '10.00', '10.00')
    no_price = actual_quote(port, revision, incomplete, quantity='1')['quote']
    money(no_price, None, None, None)
    assert [row['name'] for row in no_price['missingIngredients']] == [COCOA]
    assert no_price['rows'][1]['price'] is None and no_price['rows'][1]['batchCost'] is None
    before_first = actual_quote(port, revision, base, '2026-09-30')['quote']
    money(before_first, None, None, None)
    assert {row['name'] for row in before_first['missingIngredients']} == {FLOUR, CREAM}
    return base, tart, incomplete


def exercise(folder):
    journal = folder / 'Пекарня активная.json'
    with opened(journal) as port:
        assert call(port, '/api/state')['revision'] == 0 and not journal.exists()
        state = prepare(port)
        original_mark = fingerprint(journal)
        revision = state['revision']
        base, tart, incomplete = check_lesson(port, state)

        result_headers, csv_file = call(port, '/api/quote', quotation(revision, base, format='csv'), raw=True)
        assert result_headers['content-type'].startswith('text/csv')
        assert 'cost-recipe-quote.csv' in result_headers['content-disposition']
        rows = list(csv.reader(io.StringIO(csv_file.decode('utf-8-sig'))))
        assert rows and any('74.00' in record for record in rows), rows
        assert any(CREAM in record and '50.00' in record for record in rows), rows
        _, incomplete_file = call(port, '/api/quote', quotation(revision, incomplete, quantity='1', format='csv'), raw=True)
        summary = next(row for row in csv.DictReader(io.StringIO(incomplete_file.decode('utf-8-sig'))) if row['rowKind'] == 'summary')
        assert summary['targetCost'] == summary['batchCost'] == summary['unitCost'] == '' and summary['missingIngredients'] == COCOA, summary
        assert fingerprint(journal) == original_mark and call(port, '/api/state') == state

        ingredient = by_name(state, 'ingredients', FLOUR)['id']
        price = dict(revision=revision, ingredientId=ingredient, effectiveDate=EARLY, packQuantity='1', packUnit='kg', amount='120.00')
        assert call(port, '/api/prices', price) == state
        conflict = call(port, '/api/prices', dict(price, amount='120.01'), status=409)
        assert conflict['error'] == 'price_conflict', conflict
        assert 'error' in call(port, '/api/prices', dict(price, packUnit='ml', effectiveDate='2026-10-24'), status=400)
        ring = dict(revision=revision, id=base, name=BASE, yieldQuantity='4', yieldUnit='serving',
                    items=[line('recipe', tart, '1', 'serving')])
        assert 'error' in call(port, '/api/recipes', ring, method='PATCH', status=400)
        assert 'error' in call(port, '/api/quote', quotation(revision, base, unit='ml'), status=400)
        assert fingerprint(journal) == original_mark and call(port, '/api/state') == state

        _, backup = call(port, '/api/backup', raw=True)
        assert backup == original_mark[0]
        newer = call(port, '/api/prices', dict(price, effectiveDate='2026-10-25', amount='200.00'))
        new_mark = fingerprint(journal)
        assert newer['revision'] == revision + 1 and new_mark != original_mark
        stale_headers, failure = call(port, '/api/quote', quotation(revision, base, format='csv'), status=409, raw=True)
        assert json.loads(failure)['error'] == 'stale' and 'content-disposition' not in stale_headers
        money(actual_quote(port, newer['revision'], base, '2026-10-25')['quote'], '90.00', '22.50', '90.00')
        check_lesson(port, newer)
        assert fingerprint(journal) == new_mark

        cocoa_id = by_name(newer, 'ingredients', COCOA)['id']
        zero = call(port, '/api/prices', dict(revision=newer['revision'], ingredientId=cocoa_id, effectiveDate='2026-10-24',
                                             packQuantity='100', packUnit='g', amount='0.00'))
        with_zero = actual_quote(port, zero['revision'], incomplete, '2026-10-25', quantity='1')['quote']
        money(with_zero, '11.25', '11.25', '11.25')
        assert with_zero['missingIngredients'] == [] and with_zero['rows'][1]['batchCost'] == '0.00'
        assert actual_quote(port, zero['revision'], incomplete, quantity='1')['quote']['targetCost'] is None
        new_mark = fingerprint(journal)

    copy = folder / 'Пекарня скачанная.json'
    copy.write_bytes(backup)
    inspected = json.loads(command(folder, 'inspect-backup', copy))
    assert inspected == {'schema': 1, 'revision': revision, 'currency': 'RUB', 'ingredientCount': 3,
                         'recipeCount': 3, 'priceCount': 3}, inspected
    restored = folder / 'Пекарня восстановлена отдельно.json'
    command(folder, 'restore-backup', copy, '--db', restored)
    command(folder, 'restore-backup', copy, '--db', restored, succeeds=False)
    assert restored.read_bytes() == backup and fingerprint(journal) == new_mark
    with opened(restored, launcher=True) as duplicate:
        assert call(duplicate, '/api/state') == state
        check_lesson(duplicate, state)
    assert restored.read_bytes() == backup and fingerprint(journal) == new_mark
    return backup


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--write-demo', type=Path, help='write the new checked demo file; never overwrites')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='Cost Recipe Book меню ') as tmp:
        folder = Path(tmp)
        saved_demo = exercise(folder)
        if args.write_demo is not None:
            with args.write_demo.open('xb') as output:
                output.write(saved_demo)
        else:
            demo = ROOT / 'examples' / 'paper-bakery-demo-backup.json'
            start_mark = fingerprint(demo)
            current = folder / 'Проверяем демо.json'
            command(folder, 'restore-backup', demo, '--db', current)
            with opened(current) as port:
                check_lesson(port, call(port, '/api/state'))
            assert current.read_bytes() == start_mark[0] and fingerprint(demo) == start_mark
    print(f'PASS: exact 74.00/18.50/9.25→80.00, pack/gross/history/nesting, missing JSON/CSV distinct from recorded zero, conflict/no write, stale CSV/refusal, exact separate recovery; verified new workspace SHA {hashlib.sha256(saved_demo).hexdigest()}')


if __name__ == '__main__':
    main()
