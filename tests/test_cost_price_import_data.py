"""Synthetic strict CSV classification and price-catalogue bound checks."""

from copy import deepcopy
import csv
from datetime import date, timedelta
import io
import json
import random
import unittest

from cost_data import CostError, normalize_state
from cost_price_import import MAX_IMPORT_BYTES, PRICE_IMPORT_FIELDS, build_import
from crb_acceptance import BookCase
from test_cost_data import demonstration, ident, ingredient, pack, workspace


def row(i=1,day='2026-10-25',quantity='1',unit='kg',amount='120.00'):
    return [ident(i),day,quantity,unit,amount]


def as_csv(rows,header=PRICE_IMPORT_FIELDS,*,bom=False,ending='\r\n'):
    out=io.StringIO(newline='')
    writer=csv.writer(out,lineterminator=ending)
    writer.writerow(header)
    writer.writerows(rows)
    return ('\ufeff' if bom else '')+out.getvalue()


class CsvImportData(unittest.TestCase):
    def test_canonical_repeats_existing_and_new_but_other_pack_conflict(self):
        data=demonstration(); restart=deepcopy(data)
        preview, added=build_import(data,as_csv([
            row(day='2026-10-01',quantity='01,000',amount='120,0'),
            row(day='2026-10-25',quantity='1',amount='8'),
            row(day='2026-10-25',quantity='1.0',amount='8.00'),
            row(day='2026-10-01',quantity='1000',unit='g',amount='120'),
            row(i=2,day='2026-10-25',quantity='5',unit='ml',amount='0'),
        ],bom=True))
        self.assertEqual(preview['total'],5)
        self.assertEqual([r['status'] for r in preview['rows']],['duplicate','new','duplicate','conflict','new'])
        self.assertEqual([r['rowNumber'] for r in preview['rows']],[2,3,4,5,6])
        self.assertEqual([r['ingredientId'] for r in added],[ident(1),ident(2)])
        self.assertEqual([r['price']['amount'] for r in added],['8.00','0.00'])
        self.assertEqual((preview['newCount'],preview['duplicateCount'],preview['conflictCount'],preview['invalidCount']),
                         (2,2,1,0))
        self.assertFalse(preview['canApply'])
        self.assertEqual(data,restart)
        exact,_=build_import(data,as_csv([row(day='2026-10-01')]))
        self.assertFalse(exact['canApply']);self.assertEqual(exact['errors'],[])

    def test_all_unresolved_changes_to_one_new_day_conflict_without_first_winner(self):
        baseline=demonstration(); payloads=[row(amount='2'),row(amount='3'),row(amount='2.00')]
        for order in (payloads,list(reversed(payloads)),payloads[1:]+payloads[:1]):
            report, added=build_import(baseline,as_csv([*order,row(i=4,unit='pc',amount='0')]))
            self.assertEqual([x['status'] for x in report['rows']],['conflict','conflict','conflict','new'])
            self.assertEqual([x['ingredientId'] for x in added],[ident(4)])
            self.assertFalse(report['canApply'])
        good, added=build_import(baseline,as_csv([row(amount='2'),row(amount='2.00')]))
        self.assertTrue(good['canApply']);self.assertEqual((good['newCount'],good['duplicateCount'],len(added)),(1,1,1))

    def test_diagnostics_omit_untrusted_raw_fields_and_follow_physical_lines(self):
        data=demonstration()
        report,_=build_import(data,as_csv([
            row(i=999),row(day='2026-02-29'),row(unit='ml'),row(quantity='0'),row(amount='1e3'),
            [ident(1),'raw-PRIVATE-marker\ncontinues','1','kg','5'], [], row(i=2,unit='ml'),
            [ident(1),'2026-10-25','1','kg','5','SECRET_EXCESS_COLUMN'],
        ]))
        self.assertEqual([x['rowNumber'] for x in report['rows']],[2,3,4,5,6,7,9,10,11])
        self.assertEqual((report['invalidCount'],report['newCount']),(8,1))
        self.assertFalse(report['canApply'])
        self.assertEqual((report['rows'][0]['ingredientId'],report['rows'][0]['record']),(None,None))
        self.assertEqual(report['rows'][1]['ingredientName'],'Мука демо')
        for invalid in ('raw-PRIVATE-marker','SECRET_EXCESS_COLUMN',ident(999),'1e3'):
            self.assertNotIn(invalid,repr(report))

    def test_header_body_utf8_and_cap_exactly(self):
        data=demonstration(); good=as_csv([row()]); header=as_csv([])
        for bad in (None, '', '\ufeff'+ '\ufeff'+good, header.replace('amount','Amount')+'\n',
                    as_csv([row()],(*PRICE_IMPORT_FIELDS,'currency')), '\x00'+good,
                    header+'"broken\n', header+'"bad"extra\n', good+'\udfff'):
            with self.subTest(bad=str(bad)[:48]),self.assertRaises(CostError):
                build_import(data,bad)
        empty,adds=build_import(data,header)
        self.assertFalse(empty['canApply']);self.assertEqual((empty['total'],adds),(0,[]))
        # Two large cells individually below csv's process-wide field limit. Bytes, not Unicode character count.
        prefix=header+ident(1)+','
        cap_csv=prefix+'é'*65000+','+'é'*65000+',kg,'+' '* (MAX_IMPORT_BYTES-len((prefix+'é'*65000+','+'é'*65000+',kg,').encode()))
        self.assertEqual(len(cap_csv.encode()),MAX_IMPORT_BYTES)
        result,_=build_import(data,cap_csv); self.assertEqual(result['invalidCount'],1)
        with self.assertRaises(CostError):
            build_import(data,cap_csv+'é')

    def test_row_and_catalogue_exact_capacity(self):
        start=date(2000,1,1)
        entries=(start+timedelta(days=n) for n in range(120))
        dates=[d.isoformat() for d in entries]
        data=workspace([ingredient(i,f'Проба {i}','count') for i in range(1,4)],[])
        allowable=[row(i,day,'1','pc','2') for i,count in ((1,84),(2,83),(3,83)) for day in dates[:count]]
        report,adds=build_import(data,as_csv(allowable))
        self.assertEqual((report['newCount'],len(adds),report['canApply']),(250,250,True))
        with self.assertRaises(CostError):
            build_import(data,as_csv(allowable+[row(1,dates[85],'1','pc')]))
        big=workspace([ingredient(i,'А '+str(i),'count',[pack(day,'1','pc','1') for day in dates[:99 if i==40 else 100]])
                       for i in range(1,41)],[])
        big['ingredients'].append(ingredient(41,'Пустая карточка','count'))
        full,_=build_import(big,as_csv([row(40,dates[99],'1','pc')]))
        self.assertTrue(full['canApply'])
        # Same incoming rows exceed both limits, untouched summary should show both blockers.
        overflow,adds=build_import(big,as_csv([row(40,dates[99],'1','pc'),row(40,dates[100],'1','pc'),row(41,dates[0],'1','pc')]))
        self.assertFalse(overflow['canApply']); self.assertEqual((overflow['invalidCount'],overflow['newCount'],len(adds)),(0,3,3))
        self.assertEqual(len(overflow['errors']),2)
        self.assertIn('100',overflow['errors'][0]);self.assertIn('4000',overflow['errors'][1])

    def test_seeded_group_oracle_order_and_new_record_economy(self):
        rng=random.Random(631951)
        data=workspace([ingredient(n,'Метка '+str(n),'count',[pack('2026-10-10','1','pc','2')]) for n in range(1,5)],[])
        for check in range(40):
            requests=[(rng.randrange(1,5),rng.choice((10,11,12)),rng.choice((2,3))) for _ in range(30)]
            values=[row(i,f'2026-10-{day}','01,000','pc',f'{price},00') for i,day,price in requests]
            records={}; count_keys=set()
            for i,day,price in requests:
                records.setdefault((i,day),set()).add(price)
            result=[]; apps=[]
            for i,day,price in requests:
                if day==10:
                    result.append('duplicate' if price==2 else 'conflict')
                elif len(records[i,day])!=1:
                    result.append('conflict')
                elif (i,day) not in count_keys:
                    count_keys.add((i,day))
                    result.append('new'); apps.append((ident(i),f'2026-10-{day}',f'{price}.00'))
                else:
                    result.append('duplicate')
            preview,added=build_import(data,as_csv(values))
            with self.subTest(check=check):
                self.assertEqual([x['status'] for x in preview['rows']],result)
                self.assertEqual([(r['ingredientId'],r['price']['effectiveDate'],r['price']['amount']) for r in added],apps)
                self.assertEqual(preview['canApply'],bool(apps and 'conflict' not in result))


class CsvImportTransportData(BookCase):
    preview_path='/api/prices/import/preview'
    apply_path='/api/prices/import'

    def load_demo(self,data):
        data['revision']=31
        self.book.stop()
        original=(json.dumps(normalize_state(data),ensure_ascii=False,indent=2)+'\n').encode()
        self.book.path.write_bytes(original)
        self.book.start()
        return self.book.saved()

    def test_atomically_apply_once_then_reports_exact_duplicate_and_restarts(self):
        before=self.load_demo(demonstration())
        baseline=self.state()
        csv_text=as_csv([row(1,day='2026-10-25',amount='0'),row(1,day='2026-10-25',amount='0,00'),
                         row(1,day='2026-10-01',amount='120.00'),row(2,day='2026-10-25',unit='l',amount='200')],bom=True)
        original={'revision':31,'csv':csv_text}
        parsed=self.json('POST',self.preview_path,original)
        view=parsed['preview']
        self.assertEqual((view['newCount'],view['duplicateCount'],view['canApply']),(2,2,True))
        self.assertEqual(len(view['token']),64)
        self.assertEqual(self.book.saved(),before)
        # A local edit of the selected file calls for a fresh preview, even if normalization agrees.
        changed={'revision':31,'csv':csv_text.replace('200','200.00'),'token':view['token']}
        self.assertEqual(self.json('POST',self.apply_path,changed,expected=409)['error'],'preflight')
        self.assertEqual(self.book.saved(),before)
        answer=self.json('POST',self.apply_path,{**original,'token':view['token']})
        self.assertEqual((answer['revision'],answer['report']),(32,{'inserted':2,'duplicates':2}))
        self.assertEqual(answer['state']['recipes'],baseline['recipes'])
        after=self.book.saved()
        self.assertNotEqual(after[0],before[0])
        self.assertEqual(self.json('POST',self.apply_path,{**original,'token':view['token']},expected=409)['error'],'stale')
        repeats=self.json('POST',self.preview_path,{**original,'revision':32})['preview']
        self.assertEqual((repeats['newCount'],repeats['duplicateCount'],repeats['token']),(0,4,None))
        self.assertFalse(repeats['canApply'])
        quote_fields={'revision':32,'recipeId':ident(21),'quantity':'4','unit':'serving'}
        old=self.json('POST','/api/quote',{**quote_fields,'date':'2026-10-24'})['quote']
        new=self.json('POST','/api/quote',{**quote_fields,'date':'2026-10-25'})['quote']
        self.assertEqual((old['targetCost'],new['targetCost']),('80.00','40.00'))
        self.book.stop(); self.book.start()
        self.assertEqual(self.state(),answer['state'])
        self.assertEqual(self.book.saved(),after)

    def test_unrelated_valid_row_not_saved_when_another_is_conflicting_or_malformed(self):
        before=self.load_demo(demonstration())
        payload=as_csv([row(2,unit='l',amount='0'),row(1,day='2026-10-01',amount='130'),row(999)])
        view=self.json('POST',self.preview_path,{'revision':31,'csv':payload})['preview']
        self.assertEqual((view['newCount'],view['conflictCount'],view['invalidCount'],view['token']),(1,1,1,None))
        self.assertEqual(self.book.saved(),before)
        self.json('POST',self.preview_path,{'revision':31,'csv':as_csv([])+'"broken'},expected=400)
        self.assertEqual(self.book.saved(),before)
        self.assertEqual(self.state()['revision'],31)
