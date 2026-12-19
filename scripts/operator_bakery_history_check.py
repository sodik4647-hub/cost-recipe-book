"""Use two recorded price dates, not two versions of the recipe."""

import csv
from decimal import Decimal
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from operator_probe import ROOT, call, command, fingerprint, opened
from paper_bakery import BASE, BEFORE, CHANGE, COCOA, CREAM, EARLY, FLOUR, MISSING, TART, by_name, line


def interval(revision, recipe_id, begin=BEFORE, end=CHANGE, quantity='4', **extra):
    return dict(revision=revision, recipeId=recipe_id, fromDate=begin, toDate=end, quantity=quantity, unit='serving', **extra)


def compare(port, body, expected):
    data = call(port, '/api/quote/history', body)
    report = data['history']
    assert data['revision'] == body['revision']
    assert (report['fromCost'], report['toCost'], report['delta']) == expected, report
    assert (report['fromDate'], report['toDate']) == (body['fromDate'], body['toDate']), report
    assert report['currency'] == 'RUB' and Decimal(report['targetQuantity']) == Decimal(body['quantity']), report
    return report


def by_leaf(report, name):
    rows = [row for row in report['rows'] if row['name'] == name]
    assert len(rows) == 1, (report, name)
    return rows[0]


def leaf(item, amount, unit, verdict, start, end, increase):
    assert Decimal(item['grossQuantity']) == Decimal(amount) and item['grossUnit'] == unit, item
    assert not item['grossApproximate'] and item['status'] == verdict, item
    assert (item['fromCost'], item['toCost'], item['delta']) == (start, end, increase), item


def main():
    demo = ROOT / 'examples' / 'paper-bakery-demo-backup.json'
    demo_mark = fingerprint(demo)
    with TemporaryDirectory(prefix='Cost Recipe Book сравнение ') as tmp:
        directory = Path(tmp)
        db = directory / 'Рабочая книга сравнить.json'
        command(directory, 'restore-backup', demo, '--db', db)
        with opened(db) as port:
            state = call(port, '/api/state')
            rev = state['revision']
            base, tart, incomplete = [by_name(state, 'recipes', key) for key in (BASE, TART, MISSING)]
            first = fingerprint(db)
            scope = interval(rev, base['id'])
            dates = compare(port, scope, ('74.00', '80.00', '6.00'))
            flour, cream = by_leaf(dates, FLOUR), by_leaf(dates, CREAM)
            leaf(flour, 200, 'g', 'superseded', '24.00', '30.00', '6.00')
            leaf(cream, 200, 'ml', 'unchanged', '50.00', '50.00', '0.00')
            assert flour['fromPrice']['effectiveDate'] == EARLY and flour['toPrice']['effectiveDate'] == CHANGE
            assert cream['fromPrice'] == cream['toPrice']
            # 18.50×0.01 = 0.185; 20×0.01 = 0.20; the exact difference 0.015 rounds to 0.02.
            compare(port, interval(rev, base['id'], quantity='0.01'), ('0.19', '0.20', '0.02'))

            nested = compare(port, interval(rev, tart['id'], quantity='1'), ('9.25', '10.00', '0.75'))
            leaf(by_leaf(nested, FLOUR), 25, 'g', 'superseded', '3.00', '3.75', '0.75')
            leaf(by_leaf(nested, CREAM), 25, 'ml', 'unchanged', '6.25', '6.25', '0.00')
            assert all(row['name'] != BASE for row in nested['rows']), nested
            no_start = compare(port, interval(rev, base['id'], begin='2026-09-30'), (None, '80.00', None))
            assert {row['name'] for row in no_start['fromMissingIngredients']} == {FLOUR, CREAM}
            assert no_start['toMissingIngredients'] == []
            assert all(row['status'] == 'new_price' and row['delta'] is None for row in no_start['rows'])
            missing = compare(port, interval(rev, incomplete['id'], quantity='1'), (None, None, None))
            cocoa = by_leaf(missing, COCOA)
            assert cocoa['status'] == 'no_price' and cocoa['fromPrice'] is None and cocoa['toPrice'] is None
            assert cocoa['delta'] is None and [row['name'] for row in missing['fromMissingIngredients']] == [COCOA]

            headers, data = call(port, '/api/quote/history', dict(scope, format='csv'), raw=True)
            assert headers['content-type'].startswith('text/csv') and 'cost-recipe-price-history.csv' in headers['content-disposition']
            rows = list(csv.reader(io.StringIO(data.decode('utf-8-sig'))))
            assert any(all(v in row for v in ('74.00','80.00','6.00')) for row in rows), rows
            assert any(all(v in row for v in (FLOUR,'24.00','30.00','6.00')) for row in rows), rows
            assert 'error' in call(port, '/api/quote/history', dict(scope, fromDate=CHANGE, toDate=BEFORE), status=400)
            assert fingerprint(db) == first and call(port, '/api/state') == state

            # Intentionally edit the saved recipe once. Both old price dates must use this new formula.
            changed_lines = [dict(base['items'][0], quantity='180'), base['items'][1]]
            current = call(port, '/api/recipes', dict(revision=rev, id=base['id'], name=base['name'],
                                                      yieldQuantity=base['yieldQuantity'], yieldUnit=base['yieldUnit'],
                                                      items=changed_lines), method='PATCH')
            changed = fingerprint(db)
            assert current['revision'] == rev + 1 and changed != first
            head, raw = call(port, '/api/quote/history', dict(scope, format='csv'), status=409, raw=True)
            assert json.loads(raw)['error'] == 'stale' and 'content-disposition' not in head
            revised = compare(port, dict(scope, revision=current['revision']), ('71.60', '77.00', '5.40'))
            leaf(by_leaf(revised, FLOUR), 180, 'g', 'superseded', '21.60', '27.00', '5.40')
            assert current['ingredients'] == state['ingredients'] and fingerprint(db) == changed
        with opened(db) as restarted:
            assert compare(restarted, dict(scope, revision=current['revision']), ('71.60','77.00','5.40')) == revised
        assert fingerprint(db) == changed
    assert fingerprint(demo) == demo_mark
    print('PASS: fixed batch 74.00→80.00 (+6.00), nested tart 9.25→10.00 (+0.75), exact independently rounded delta, missing unknown, exact CSV/stale no attachment, current composition used for both dates, unchanged reads/restart')


if __name__ == '__main__':
    main()
