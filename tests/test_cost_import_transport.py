"""Independent actual transaction, stale confirmation and lost-ack checks."""
from concurrent.futures import ThreadPoolExecutor
import csv
import http.client
import io
import json
from threading import Barrier
from time import monotonic,sleep
import unittest

from crb_acceptance import BookCase,RunningBook

HEADER=('ingredientId','effectiveDate','packQuantity','packUnit','amount')
PREVIEW='/api/prices/import/preview'
APPLY='/api/prices/import'


def data(*values,ending='\n',bom=False):
    out=io.StringIO(newline='')
    writer=csv.writer(out,lineterminator=ending)
    writer.writerow(HEADER)
    writer.writerows(values)
    return ('\ufeff' if bom else '')+out.getvalue()


class CostImportTransport(BookCase):
    def ingredient(self,name,dimension='mass'):
        result=self.change('POST','/api/ingredients',name=name,dimension=dimension)
        return result['ingredients'][-1]['id']

    def payload(self,content):
        return {'revision':self.state()['revision'],'csv':content}

    def test_true_local_apply_without_reading_ack_is_safe_to_repreview_and_restart(self):
        flour=self.ingredient('Синтетическая мука')
        cream=self.ingredient('Синтетические сливки','volume')
        self.change('POST','/api/prices',ingredientId=flour,effectiveDate='2026-03-01',packQuantity='1',packUnit='kg',amount='120')
        original=self.book.saved(); revision=self.state()['revision']
        content=data((flour,'2026-03-01','1,00','kg','120'),(flour,'2026-03-02','1','kg','135.00'),
                     (flour,'2026-03-02','1,0','kg','135'),(cream,'2026-03-02','1','l','0.00'),ending='\r\n',bom=True)
        posted={'revision':revision,'csv':content}
        view=self.json('POST',PREVIEW,posted)['preview']
        self.assertTrue(view['canApply'])
        self.assertRegex(view['token'],r'^[0-9a-f]{64}$')
        self.assertEqual((view['newCount'],view['duplicateCount']), (2,2))
        self.assertEqual([x['rowNumber'] for x in view['rows']],[2,3,4,5])
        self.assertEqual(self.book.saved(),original)
        different=self.json('POST',APPLY,{**posted,'csv':content.replace('\r\n','\n'),'token':view['token']},expected=409)
        self.assertEqual(different['error'],'preflight')
        self.assertEqual(self.book.saved(),original)
        # Ordinary authorized POST sent once. Simulate a lost response by deliberately
        # discarding the socket before reading any acknowledgment; don't resend it.
        wire=json.dumps({**posted,'token':view['token']},ensure_ascii=False).encode('utf-8')
        connection=http.client.HTTPConnection('127.0.0.1',self.book.port,timeout=8)
        try:
            connection.request('POST',APPLY,body=wire,headers={'Content-Type':'application/json','Origin':self.book.origin})
        finally:
            connection.close()
        deadline=monotonic()+5
        received=self.state()
        while received['revision']==revision and monotonic()<deadline:
            sleep(.02)
            received=self.state()
        self.assertEqual(received['revision'],revision+1)
        saved=self.book.saved()
        self.assertNotEqual(saved,original)
        ingredients={row['id']:row for row in received['ingredients']}
        self.assertEqual([x['amount'] for x in ingredients[flour]['prices']],['120.00','135.00'])
        self.assertEqual([x['amount'] for x in ingredients[cream]['prices']],['0.00'])
        replay=self.json('POST',PREVIEW,{**posted,'revision':revision+1})['preview']
        self.assertEqual((replay['newCount'],replay['duplicateCount'],replay['canApply'],replay['token']),(0,4,False,None))
        self.assertEqual(self.book.saved(),saved)
        self.assertEqual(self.book.stop(),0); self.book.start()
        self.assertEqual(self.state(),received)
        self.assertEqual(self.book.saved(),saved)

    def test_conflicting_pack_and_bad_dimension_block_entire_eligible_set(self):
        flour=self.ingredient('Локальная мука')
        cream=self.ingredient('Локальные сливки','volume')
        self.change('POST','/api/prices',ingredientId=flour,effectiveDate='2026-03-01',packQuantity='1',packUnit='kg',amount='120')
        raw=self.book.saved(); revision=self.state()['revision']
        conflict=data((flour,'2026-03-01','1','kg','125'),(flour,'2026-03-02','1','kg','150'),
                      (flour,'2026-03-02','1.00','kg','155'),(cream,'2026-03-02','1','kg','250'),
                      (cream,'2026-03-03','1','l','260'),('f'*32,'2026-03-03','1','l','260'))
        report=self.json('POST',PREVIEW,{'revision':revision,'csv':conflict})['preview']
        self.assertEqual([line['status'] for line in report['rows']],['conflict','conflict','conflict','invalid','new','invalid'])
        self.assertEqual((report['newCount'],report['conflictCount'],report['invalidCount']), (1,3,2))
        self.assertFalse(report['canApply']);self.assertIsNone(report['token'])
        self.assertIsNone(report['rows'][-1]['ingredientId'])
        refusal=self.json('POST',APPLY,{'revision':revision,'csv':conflict,'token':'0'*64},expected=409)
        self.assertEqual(refusal['error'],'preflight')
        self.assertEqual(self.book.saved(),raw)
        self.assertEqual(self.state()['revision'],revision)

    def test_competing_tab_confirmation_one_commit_then_restart_token_expires(self):
        flour=self.ingredient('Две рабочие вкладки')
        initial=self.state()['revision']; raw=self.book.saved()
        first={'revision':initial,'csv':data((flour,'2026-03-10','1','kg','120'))}
        second={'revision':initial,'csv':data((flour,'2026-03-11','1','kg','140'))}
        other=RunningBook(self.folder/'Другой редактор'); other.port=self.book.port
        one={**first,'token':self.json('POST',PREVIEW,first)['preview']['token']}
        two={**second,'token':other.api('POST',PREVIEW,second).json()['preview']['token']}
        barrier=Barrier(2)
        def apply(client,body):
            barrier.wait(timeout=4)
            return client.api('POST',APPLY,body)
        with ThreadPoolExecutor(max_workers=2) as threads:
            result=[threads.submit(apply,c,b) for c,b in ((self.book,one),(other,two))]
            replies=[item.result(timeout=10) for item in result]
        wins=next(response for response in replies if response.status==200).json()
        rejected=next(response for response in replies if response.status==409).json()
        self.assertEqual(rejected['error'],'stale')
        self.assertEqual((wins['revision'],wins['report']),(initial+1,{'inserted':1,'duplicates':0}))
        self.assertEqual(len(wins['state']['ingredients'][0]['prices']),1)
        self.assertNotEqual(self.book.saved(),raw)
        apply_other=first if replies[0].status==409 else second
        renewed={**apply_other,'revision':initial+1}
        receipt=self.json('POST',PREVIEW,renewed)['preview']['token']
        exact=self.book.saved()
        self.assertEqual(self.book.stop(),0);self.book.start()
        stale_process=self.json('POST',APPLY,{**renewed,'token':receipt},expected=409)
        self.assertEqual(stale_process['error'],'preflight')
        self.assertEqual(self.book.saved(),exact)
        confirmed=self.json('POST',PREVIEW,renewed)['preview']['token']
        self.assertNotEqual(confirmed,receipt)
        actual=self.json('POST',APPLY,{**renewed,'token':confirmed})
        self.assertEqual((actual['revision'],len(actual['state']['ingredients'][0]['prices'])),(initial+2,2))

    def test_csv_row_and_utf8_bounds_refuse_without_touching_workspace(self):
        ident=self.ingredient('Локальная граница ввода')
        initial=self.book.saved(); row_value=(ident,'2026-03-20','1','kg','125')
        valid=data(*([row_value]*250))
        ready=self.json('POST',PREVIEW,self.payload(valid))['preview']
        self.assertEqual((ready['total'],ready['newCount'],ready['duplicateCount']),(250,1,249))
        for content in (data(*([row_value]*251)),valid+'☕'*90000,'amount,ingredientId\n1,'+ident):
            refusal=self.http('POST',PREVIEW,self.payload(content),400)
            self.assertEqual(refusal.json()['error'],'invalid')
            self.assertNotIn('content-disposition',refusal.headers)
            self.assertEqual(self.book.saved(),initial)


if __name__=='__main__':
    unittest.main()
