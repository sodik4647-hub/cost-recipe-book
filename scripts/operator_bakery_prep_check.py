"""Use raw ingredient quantities across direct recipes and reusable components."""

import csv
from decimal import Decimal as D
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from operator_probe import ROOT, call, command, fingerprint, opened
from paper_bakery import BASE, BEFORE, CHANGE, COCOA, CREAM, FLOUR, MISSING, TART, by_name, quotation

PREP_FIELDS = ['rowKind','date','currency','recipe','targetQuantity','targetUnit','ingredient',
               'grossQuantity','grossUnit','grossApproximate','effectiveDate','packQuantity','packUnit',
               'packAmount','cost','status','missingIngredients']


def item(recipe_id, quantity='1', unit='serving'):
    return {'recipeId': recipe_id, 'quantity': quantity, 'unit': unit}


def read_plan(port, payload, expected):
    data = call(port, '/api/quote/prep', payload)
    report = data['prep']
    assert data['revision'] == payload['revision'] and report['date'] == payload['date']
    assert report['currency'] == 'RUB' and report['total'] == expected, report
    assert report['recipeCount'] == len(payload['recipes']), report
    assert report['ingredientCount'] == len(report['ingredients']), report
    return report


def leaf(report, name, gross, unit, cost):
    rows = [row for row in report['ingredients'] if row['name'] == name]
    assert len(rows) == 1, (name, report)
    found = rows[0]
    assert D(found['grossQuantity']) == D(gross) and found['grossUnit'] == unit, found
    assert not found['grossApproximate'] and found['cost'] == cost, found
    return found


def read_csv(port, payload):
    headers, raw = call(port, '/api/quote/prep', dict(payload, format='csv'), raw=True)
    assert headers['content-type'].startswith('text/csv') and 'cost-recipe-prep.csv' in headers['content-disposition']
    assert raw.startswith(b'\xef\xbb\xbf')
    result = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
    assert result.fieldnames == PREP_FIELDS, result.fieldnames
    return list(result), raw


def main():
    source = ROOT / 'examples' / 'paper-bakery-demo-backup.json'
    original = fingerprint(source)
    with TemporaryDirectory(prefix='Cost Recipe Book заготовки ') as tmp:
        folder = Path(tmp)
        journal = folder / 'Пекарня план заготовок.json'
        command(folder, 'restore-backup', source, '--db', journal)
        with opened(journal, launcher=True) as port:
            state = call(port, '/api/state')
            revision = state['revision']
            base, tart, unknown = [by_name(state, 'recipes', key)['id'] for key in (BASE, TART, MISSING)]
            cream = by_name(state, 'ingredients', CREAM)['id']
            mark = fingerprint(journal)
            base_only = {'revision':revision, 'date':CHANGE, 'recipes':[item(base,'4')]}
            selected = dict(base_only, recipes=[item(base,'4'), item(tart)])
            prep = read_plan(port, selected, '90.00')
            assert prep['missingIngredients'] == []
            assert {row['recipeName']:row['targetCost'] for row in prep['recipes']} == {BASE:'80.00', TART:'10.00'}
            assert leaf(prep,FLOUR,225,'g','33.75')['price']['amount'] == '150.00'
            assert leaf(prep,CREAM,225,'ml','56.25')['price']['amount'] == '250.00'
            early = read_plan(port, dict(selected, date=BEFORE), '83.25')
            leaf(early,FLOUR,225,'g','27.00'); leaf(early,CREAM,225,'ml','56.25')
            singular = read_plan(port, base_only, '80.00')
            leaf(singular,FLOUR,200,'g','30.00'); leaf(singular,CREAM,200,'ml','50.00')

            # Exact portions are added before final 0.01 rounding: 0.01850+0.04625=0.06475.
            small = read_plan(port, dict(selected, date=BEFORE, recipes=[item(base,'0.001'),item(tart,'0.005')]), '0.06')
            assert {row['targetCost'] for row in small['recipes']} == {'0.02','0.05'}
            leaf(small,FLOUR,'0.175','g','0.02'); leaf(small,CREAM,'0.175','ml','0.04')

            incomplete_scope = dict(selected, recipes=[*selected['recipes'], item(unknown)])
            missing = read_plan(port, incomplete_scope, None)
            assert [row['name'] for row in missing['missingIngredients']] == [COCOA]
            assert {row['recipeName']:row['targetCost'] for row in missing['recipes']} == {BASE:'80.00', TART:'10.00', MISSING:None}
            assert leaf(missing,COCOA,5,'g',None)['price'] is None
            leaf(missing,FLOUR,250,'g','37.50'); leaf(missing,CREAM,250,'ml','62.50')

            rows, raw = read_csv(port, selected)
            assert len(rows) == 5 and rows[0]['rowKind'] == 'summary' and rows[0]['cost'] == '90.00'
            assert {r['recipe'] for r in rows if r['rowKind']=='recipe'} == {BASE, TART}
            assert {r['ingredient'] for r in rows if r['rowKind']=='ingredient'} == {FLOUR, CREAM}
            assert not any(row['id'].encode() in raw for row in state['recipes'] + state['ingredients'])
            unknown_rows, _ = read_csv(port, incomplete_scope)
            summary = next(row for row in unknown_rows if row['rowKind']=='summary')
            cocoa = next(row for row in unknown_rows if row['ingredient']==COCOA)
            assert summary['status'] == cocoa['status'] == 'unknown'
            assert summary['cost'] == cocoa['cost'] == '' and summary['missingIngredients'] == COCOA
            assert cocoa['grossQuantity'] == '5' and cocoa['packAmount'] == ''
            for wrong in ([], [item(base,'4'), item(base,'1')], [item(base,'4','ml')]):
                assert call(port, '/api/quote/prep', dict(selected, recipes=wrong), status=400)['error'] == 'invalid'
            assert fingerprint(journal)==mark and call(port, '/api/state')==state
            assert call(port, '/api/backup', raw=True)[1] == mark[0]
            assert call(port, '/api/quote', quotation(revision, base, CHANGE))['quote']['targetCost'] == '80.00'

            current = call(port, '/api/prices', {'revision':revision,'ingredientId':cream,'effectiveDate':CHANGE,
                                               'packQuantity':'1','packUnit':'l','amount':'260.00'})
            revised = fingerprint(journal)
            assert current['revision'] == revision+1 and revised != mark
            stale_head, stale_body = call(port, '/api/quote/prep', dict(selected,format='csv'), status=409, raw=True)
            assert json.loads(stale_body)['error']=='stale' and 'content-disposition' not in stale_head
            fresh = dict(selected, revision=current['revision'])
            recalculated = read_plan(port, fresh, '92.25')
            leaf(recalculated,FLOUR,225,'g','33.75'); leaf(recalculated,CREAM,225,'ml','58.50')
            assert current['recipes'] == state['recipes'] and fingerprint(journal) == revised
        with opened(journal) as reopened:
            assert read_plan(reopened, fresh, '92.25') == recalculated
        assert fingerprint(journal) == revised
    assert fingerprint(source) == original
    print('PASS: merged 225g/225ml and exact 90.00, unpriced 5g still listed with unknown blank, independent rounded totals, scoped CSV with no IDs, stale/read-only local recheck 92.25 and restart')


if __name__ == '__main__':
    main()
