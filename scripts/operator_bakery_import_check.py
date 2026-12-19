"""Review a fictional pack CSV, explicitly commit, and verify recovery without retrying a write."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from operator_probe import ROOT, call, command, fingerprint, opened
from paper_bakery import BASE, CHANGE, CREAM, FLOUR, by_name, quotation

SAMPLE = 'paper-bakery-price-import.csv'
CONFLICT = 'paper-bakery-price-import-conflict.csv'
PRICE_DATE = '2026-10-20'
HEAD = 'ingredientId,effectiveDate,packQuantity,packUnit,amount'


def review(origin, revision, text, counts):
    response = call(origin, '/api/prices/import/preview', dict(revision=revision,csv=text))
    preview = response['preview']
    assert response['revision'] == revision
    got = tuple(preview[k] for k in ('total','newCount','duplicateCount','conflictCount','invalidCount'))
    assert got == counts, preview
    return preview


def read_cost(port, state, date):
    recipe = by_name(state, 'recipes', BASE)['id']
    return call(port, '/api/quote', quotation(state['revision'], recipe, date))['quote']['targetCost']


def main():
    fixture = ROOT / 'examples' / 'paper-bakery-demo-backup.json'
    base_fingerprint = fingerprint(fixture)
    csv = (ROOT / 'examples' / SAMPLE).read_text(encoding='utf-8')
    conflict = (ROOT / 'examples' / CONFLICT).read_text(encoding='utf-8')
    assert csv.splitlines()[0] == conflict.splitlines()[0] == HEAD
    with TemporaryDirectory(prefix='Cost Recipe Book импорт ') as tmp:
        directory = Path(tmp)
        target = directory / 'Рабочая пекарня импорт цен.json'
        command(directory, 'restore-backup', fixture, '--db', target)
        with opened(target) as port:
            state = call(port, '/api/state')
            revision = state['revision']
            mark = fingerprint(target)
            flour, cream = [by_name(state, 'ingredients', name)['id'] for name in (FLOUR, CREAM)]
            assert {row.split(',')[0] for row in csv.splitlines()[1:]} == {flour, cream}
            assert read_cost(port,state,PRICE_DATE) == '80.00'
            good = review(port, revision, csv, (3,2,1,0,0))
            assert good['canApply'] and good['token'] and not good['errors'], good
            assert [row['ingredientName'] for row in good['rows']] == [FLOUR,FLOUR,CREAM]
            assert [row['status'] for row in good['rows']] == ['duplicate','new','new'], good
            failed = review(port, revision, conflict, (2,1,0,1,0))
            assert not failed['canApply'] and failed['token'] is None
            wrong = (f'{HEAD}\n{cream},2026-10-22,1,l,270.00\n{flour},2026-10-22,1,l,160.00\n'
                     'ffffffffffffffffffffffffffffffff,2026-10-22,1,kg,160.00\n')
            bad = review(port, revision, wrong, (3,1,0,0,2))
            assert not bad['canApply'] and bad['token'] is None
            assert review(port, revision, '\ufeff'+csv, (3,2,1,0,0))['canApply']
            broken = call(port, '/api/prices/import/preview', dict(revision=revision,csv=csv.replace(HEAD,'ingredientId,amount')), status=400)
            assert broken['error'] == 'invalid'
            assert len(call(port,'/api/state')['ingredients']) == 3 and fingerprint(target) == mark
            for other in (conflict, wrong, csv + '\n'):
                miss = call(port, '/api/prices/import', dict(revision=revision,csv=other,token=good['token']), status=409)
                assert miss['error'] == 'preflight', miss
            assert fingerprint(target) == mark and call(port, '/api/backup', raw=True)[1] == mark[0]

            applied = call(port, '/api/prices/import', dict(revision=revision,csv=csv,token=good['token']))
            current = applied['state']
            updated = fingerprint(target)
            assert applied['revision'] == current['revision'] == revision+1
            assert applied['report'] == {'inserted':2,'duplicates':1}, applied
            assert updated != mark and current['recipes'] == state['recipes']
            assert read_cost(port,current,CHANGE)=='80.00' and read_cost(port,current,PRICE_DATE)=='84.00'
            for old in state['ingredients']:
                saved = next(x for x in current['ingredients'] if x['id']==old['id'])
                assert all(price in saved['prices'] for price in old['prices']), (old,saved)

            refused = call(port, '/api/prices/import', dict(revision=revision,csv=csv,token=good['token']), status=409)
            assert refused['error'] == 'stale'
            checked = review(port, current['revision'], csv, (3,0,3,0,0))
            assert all(row['status']=='duplicate' for row in checked['rows'])
            assert not checked['canApply'] and checked['token'] is None
            assert fingerprint(target) == updated and call(port,'/api/state') == current
            exported = call(port,'/api/backup',raw=True)[1]
            assert exported == updated[0]

        secondary = directory / 'Пекарня импорт восстановлена отдельно.json'
        archived = directory / 'Скачанная книга после импорта.json'
        archived.write_bytes(exported)
        inspector = json.loads(command(directory,'inspect-backup',archived))
        assert inspector['priceCount']==5 and inspector['ingredientCount']==3, inspector
        command(directory,'restore-backup',archived,'--db',secondary)
        assert secondary.read_bytes()==exported and fingerprint(target)==updated
        with opened(secondary) as restarted:
            assert read_cost(restarted,call(restarted,'/api/state'),PRICE_DATE)=='84.00'
            review(restarted,current['revision'],csv,(3,0,3,0,0))
        assert secondary.read_bytes()==exported
    assert fingerprint(fixture) == base_fingerprint
    print('PASS: sample known-IDs preview 2 new/1 duplicate, conflict+invalid and changed preflight atomic, 2 explicit records in one revision, missing historical overwrite, 80→84 cutoff, stale refused, re-preview identical no write and exact recovery')


if __name__ == '__main__':
    main()
