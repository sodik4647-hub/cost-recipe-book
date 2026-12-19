"""Proof that a fictional proposed pack price never becomes a recorded price."""

from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from operator_probe import ROOT, call, command, fingerprint, opened
from paper_bakery import BASE, CHANGE, COCOA, CREAM, FLOUR, MISSING, TART, by_name, quotation


def hypothetical(revision, recipe_id, ingredient_id, *, date=CHANGE, quantity='4',
                 pack_quantity='1', pack_unit='kg', amount='180.00'):
    return quotation(revision, recipe_id, date, quantity,
                     proposal={'ingredientId': ingredient_id, 'packQuantity': pack_quantity,
                               'packUnit': pack_unit, 'amount': amount})


def scenario(port, body, totals, contributions):
    headers, raw = call(port, '/api/quote/scenario', body, raw=True)
    assert headers['content-type'].startswith('application/json') and 'content-disposition' not in headers
    result = json.loads(raw)
    assert result['revision'] == body['revision']
    data = result['scenario']
    assert (data['recordedTotal'], data['proposedTotal'], data['delta']) == totals, data
    assert (data['recordedContribution'], data['proposedContribution']) == contributions, data
    assert data['date'] == body['date'] and data['currency'] == 'RUB'
    assert data['targetUnit'] == body['unit'] and Decimal(data['targetQuantity']) == Decimal(body['quantity'])
    assert set(data['proposedPrice']) == {'packQuantity','packUnit','amount'}, data
    return data


def main():
    demo = ROOT / 'examples' / 'paper-bakery-demo-backup.json'
    source = fingerprint(demo)
    with TemporaryDirectory(prefix='Cost Recipe Book пробная цена ') as temp:
        directory = Path(temp)
        target = directory / 'Рабочая пекарня гипотеза.json'
        command(directory, 'restore-backup', demo, '--db', target)
        with opened(target) as port:
            state = call(port, '/api/state')
            base, tart, unknown = [by_name(state, 'recipes', key)['id'] for key in (BASE, TART, MISSING)]
            flour, cream, cocoa = [by_name(state, 'ingredients', key)['id'] for key in (FLOUR, CREAM, COCOA)]
            rev = state['revision']
            mark = fingerprint(target)
            target_scope = hypothetical(rev, base, flour)
            batch = scenario(port, target_scope, ('80.00','86.00','6.00'), ('30.00','36.00'))
            assert batch['ingredient']['name'] == FLOUR and Decimal(batch['ingredient']['grossQuantity']) == 200
            assert batch['ingredient']['grossUnit'] == 'g' and not batch['ingredient']['grossApproximate']
            assert batch['recordedPrice']['amount'] == '150.00' and batch['recordedPrice']['effectiveDate'] == CHANGE
            assert batch['proposedPrice']['amount'] == '180.00' and batch['proposedPrice']['packUnit'] == 'kg'

            nested = scenario(port, hypothetical(rev, tart, flour, quantity='1'), ('10.00','10.75','0.75'), ('3.75','4.50'))
            assert Decimal(nested['ingredient']['grossQuantity']) == 25
            uncovered = scenario(port, hypothetical(rev, unknown, cocoa, quantity='1', pack_quantity='100', pack_unit='g', amount='2.00'),
                                 (None,'10.10',None), (None,'0.10'))
            assert uncovered['recordedPrice'] is None and [entry['name'] for entry in uncovered['recordedMissingIngredients']] == [COCOA]
            assert uncovered['proposedMissingIngredients'] == []
            before_any = scenario(port, hypothetical(rev, base, flour, date='2026-09-30'), (None,None,None), (None,'36.00'))
            assert {entry['name'] for entry in before_any['recordedMissingIngredients']} == {FLOUR, CREAM}
            assert [entry['name'] for entry in before_any['proposedMissingIngredients']] == [CREAM]
            scenario(port, hypothetical(rev, base, flour, amount='0.00'), ('80.00','50.00','-30.00'), ('30.00','0.00'))

            for invalid in [hypothetical(rev, base, cocoa, pack_unit='g'),
                            hypothetical(rev, base, flour, pack_unit='ml'),
                            dict(target_scope, format='csv')]:
                assert call(port, '/api/quote/scenario', invalid, status=400)['error'] == 'invalid'
            assert call(port, '/api/state') == state and fingerprint(target) == mark
            assert call(port, '/api/backup', raw=True)[1] == mark[0]
            assert call(port, '/api/quote', quotation(rev, base, CHANGE))['quote']['targetCost'] == '80.00'

            # A deliberately entered new price is the only write. The late scenario must not overwrite it.
            changed = call(port, '/api/prices', {'revision':rev, 'ingredientId':cream, 'effectiveDate':CHANGE,
                                                 'packQuantity':'1', 'packUnit':'l', 'amount':'260.00'})
            revised = fingerprint(target)
            assert revised != mark and changed['revision'] == rev + 1
            assert call(port, '/api/quote/scenario', target_scope, status=409)['error'] == 'stale'
            current_scope = dict(target_scope, revision=changed['revision'])
            fresh = scenario(port, current_scope, ('82.00','88.00','6.00'), ('30.00','36.00'))
            assert fresh['recordedPrice'] == batch['recordedPrice'] and fingerprint(target) == revised
        with opened(target) as reopened:
            assert scenario(reopened, current_scope, ('82.00','88.00','6.00'), ('30.00','36.00')) == fresh
            assert by_name(call(reopened, '/api/state'), 'ingredients', FLOUR)['prices'] == by_name(state, 'ingredients', FLOUR)['prices']
        assert fingerprint(target) == revised
    assert fingerprint(demo) == source
    print('PASS: offline envelope 80.00→86.00 (+6.00) and nested 10.00→10.75, known-if-complete proposal with unknown baseline, no price history/backup write; stale/absent/unreachable scope rejection, deliberate second price only')


if __name__ == '__main__':
    main()
