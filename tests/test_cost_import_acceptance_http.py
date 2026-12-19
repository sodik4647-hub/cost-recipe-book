"""Actual operator import, synthetic dated packs and immutable existing price history."""
import csv
from datetime import date, timedelta
import io
import re

from crb_acceptance import BookCase, ROOT

DEMO=ROOT/'examples'/'paper-bakery-demo-backup.json'
PREVIEW='/api/prices/import/preview'
COMMIT='/api/prices/import'
FIELDS=('ingredientId','effectiveDate','packQuantity','packUnit','amount')


def wire(*rows, preamble=''):
    buf=io.StringIO(newline='')
    writer=csv.writer(buf,lineterminator='\r\n')
    writer.writerow(FIELDS)
    writer.writerows(rows)
    return preamble+buf.getvalue()


class DatedImport(BookCase):
    def demo(self):
        old=DEMO.read_bytes()
        self.assertEqual(self.book.stop(),0)
        restored=self.book.cli('restore-backup',DEMO,'--db',self.book.path)
        self.assertEqual(restored.returncode,0,restored.stderr)
        self.book.start()
        self.assertEqual(self.book.saved()[0],old)
        self.addCleanup(lambda: self.assertEqual(DEMO.read_bytes(),old))
        original=self.state()
        return original,{r['name']:r for r in original['ingredients']}

    def preview(self,csv_text,revision=None,expected=200):
        return self.json('POST',PREVIEW,{'revision':self.state()['revision'] if revision is None else revision,
                                         'csv':csv_text},expected)

    def commit(self,csv_text,pending,expected=200):
        return self.json('POST',COMMIT,{'revision':pending['revision'],'csv':csv_text,
                                        'token':pending['preview']['token']},expected)

    def ordinary(self,r,day,revision):
        return self.json('POST','/api/quote',{'revision':revision,'recipeId':r['id'],'date':day,
                                              'quantity':'4','unit':'serving'})['quote']['targetCost']

    def test_preview_explicit_commit_once_then_duplicate_restores_original_date(self):
        initial, ing=self.demo()
        flour=ing['Мука']['id']; cream=ing['Сливки']['id']
        source=self.book.saved()
        payload=wire((flour,'2026-10-01','1,000','kg','120,00'),
                     (flour,'2026-10-20','1','kg','160.00'),
                     (cream,'2026-10-20','1000','ml','260.00'),preamble='\ufeff')
        probe=self.preview(payload)
        audit=probe['preview']
        self.assertEqual([audit[x] for x in ('total','newCount','duplicateCount','conflictCount','invalidCount','canApply')],
                         [3,2,1,0,0,True])
        self.assertEqual([r['status'] for r in audit['rows']],['duplicate','new','new'])
        self.assertEqual([r['rowNumber'] for r in audit['rows']],[2,3,4])
        self.assertRegex(audit['token'],r'^[0-9a-f]{64}$')
        self.assertEqual(self.book.saved(),source)
        self.assertEqual(self.state(),initial)
        mutated=self.commit(payload,probe)
        self.assertEqual(mutated['report'],{'inserted':2,'duplicates':1})
        self.assertEqual(mutated['revision'],initial['revision']+1)
        self.assertEqual(mutated['state'],self.state())
        self.assertEqual(mutated['state']['recipes'],initial['recipes'])
        by_id={x['id']:x for x in mutated['state']['ingredients']}
        self.assertEqual(by_id[flour]['prices'][:2],ing['Мука']['prices'])
        self.assertEqual(by_id[cream]['prices'][:1],ing['Сливки']['prices'])
        target=next(r for r in initial['recipes'] if r['name']=='Сливочная основа')
        self.assertEqual([self.ordinary(target,day,mutated['revision']) for day in
                          ('2026-10-14','2026-10-15','2026-10-20')],['74.00','80.00','84.00'])
        persisted=self.book.saved()
        duplicate=self.preview(payload)
        self.assertEqual(duplicate['preview']['newCount'],0)
        self.assertEqual(duplicate['preview']['duplicateCount'],3)
        self.assertFalse(duplicate['preview']['canApply'])
        self.assertIsNone(duplicate['preview']['token'])
        self.assertEqual(self.commit(payload,duplicate,409)['error'],'preflight')
        self.assertEqual(self.state()['revision'],mutated['revision'])
        self.assertEqual(self.book.saved(),persisted)
        self.assertEqual(self.book.stop(),0)
        self.book.start()
        self.assertEqual(self.state(),mutated['state'])
        self.assertEqual(self.book.saved(),persisted)

    def test_conflicting_or_wrong_dimension_and_unknown_id_never_partially_persist(self):
        initial, ing=self.demo()
        flour=ing['Мука']['id']; cream=ing['Сливки']['id']
        snapshot=self.book.saved()
        for failing,status in [((flour,'2026-10-01','1','kg','121.00'),'conflict'),
                               ((flour,'2026-11-02','1','l','125.00'),'invalid'),
                               (('e6'*16,'2026-11-02','1','g','0.00'),'invalid'),
                               ((flour,'2027-02-29','1','g','0.00'),'invalid')]:
            csv_text=wire(failing,(cream,'2026-11-03','1','l','280.00'))
            v=self.preview(csv_text)['preview']
            self.assertFalse(v['canApply'])
            self.assertIsNone(v['token'])
            self.assertEqual(v['rows'][0]['status'],status)
            self.assertEqual(v['rows'][1]['status'],'new')
            accidental=self.book.api('POST',COMMIT,{'revision':initial['revision'],'csv':csv_text,'token':'a'*64})
            self.assertIn(accidental.status,(400,409))
            self.assertEqual(self.book.saved(),snapshot)
            self.assertEqual(self.state(),initial)
        # Another contradictory row on the same future date cannot be quietly chosen.
        disagree=wire((flour,'2026-11-04','1','kg','126'),(flour,'2026-11-04','1','kg','127'),
                     (cream,'2026-11-04','1','l','281'))
        bad=self.preview(disagree)['preview']
        self.assertTrue(bad['conflictCount'])
        self.assertFalse(bad['canApply'])
        self.assertIsNone(bad['token'])
        self.assertEqual(self.book.saved(),snapshot)

    def test_preview_token_is_exact_raw_revision_and_instance_bound(self):
        start, ing=self.demo()
        payload=wire((ing['Мука']['id'],'2026-12-01','1','kg','140.00'))
        source=self.book.saved()
        first=self.preview(payload)
        amended=payload.replace('140.00','140.01')
        rejected=self.commit(amended,first,409)
        self.assertEqual(rejected['error'],'preflight')
        same_numbers_other_newline=payload.replace('\r\n','\n')
        conflict=self.commit(same_numbers_other_newline,first,409)
        self.assertEqual(conflict['error'],'preflight')
        self.assertEqual(self.book.saved(),source)
        self.assertEqual(self.book.stop(),0)
        self.book.start()
        expired=self.commit(payload,first,409)
        self.assertEqual(expired['error'],'preflight')
        self.assertEqual(self.book.saved(),source)
        fresh=self.preview(payload)
        latest=self.change('POST','/api/ingredients',name='Отдельная сохранённая строка',dimension='mass')
        persisted=self.book.saved()
        late=self.commit(payload,fresh,409)
        self.assertEqual(late['error'],'stale')
        self.assertEqual(self.book.saved(),persisted)
        self.assertEqual(self.state(),latest)
        self.assertEqual(len(latest['ingredients']),len(start['ingredients'])+1)
        self.assertEqual(self.commit(payload,self.preview(payload))['report']['inserted'],1)

    def test_maximum_250_rows_revision_once_and_exact_duplicate_order(self):
        items=[]
        for i in range(3):
            state=self.change('POST','/api/ingredients',name=f'Учебная коробка {i}',dimension='count')
            items.append(state['ingredients'][-1])
        header_value=self.book.saved()
        start=date(2027,1,1)
        rows=[(items[i%3]['id'],(start+timedelta(days=i//3)).isoformat(),'3','pc',f'{i%8}.00')
              for i in range(249)]
        multiline=wire(*rows,rows[7])
        good=self.preview(multiline)
        row_result=good['preview']
        self.assertTrue(row_result['canApply'])
        self.assertEqual([row_result[x] for x in ('total','newCount','duplicateCount')],[250,249,1])
        self.assertEqual(self.book.saved(),header_value)
        bigger=wire(*rows,rows[7],rows[7])
        answer=self.book.api('POST',PREVIEW,{'revision':good['revision'],'csv':bigger})
        self.assertEqual(answer.status,400,answer.body[:250])
        self.assertEqual(answer.json()['error'],'invalid')
        self.assertEqual(self.book.saved(),header_value)
        first=self.commit(multiline,good)
        self.assertEqual(first['revision'],good['revision']+1)
        self.assertEqual(first['report'],{'inserted':249,'duplicates':1})
        self.assertEqual([len(x['prices']) for x in self.state()['ingredients']],[83,83,83])
        again=self.preview(multiline)
        self.assertEqual(again['preview']['duplicateCount'],250)
        final_before=self.book.saved()
        self.assertFalse(again['preview']['canApply'])
        self.assertIsNone(again['preview']['token'])
        self.assertEqual(self.commit(multiline,again,409)['error'],'preflight')
        self.assertEqual(self.book.saved(),final_before)
