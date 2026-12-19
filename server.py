"""Cost Recipe Book localhost entry point and explicit offline backup commands."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
import re
import sys

from cost_data import CostError
from recipe_disk import DiskError,RecipeDisk,backup_bytes
from recipe_store import Conflict,RecipeStore,about,decode_snapshot,json_bytes,parse_json

BASE=Path(__file__).resolve().parent
BODY_LIMIT=1024*1024
GET={'GET','HEAD'}
STATIC={
    '/':('assets/index.html','text/html; charset=utf-8'),
    '/assets/app.js':('assets/app.js','text/javascript; charset=utf-8'),
    '/assets/style.css':('assets/style.css','text/css; charset=utf-8'),
    '/assets/mark.svg':('assets/mark.svg','image/svg+xml'),
    '/README.md':('README.md','text/plain; charset=utf-8'),
}
POSTS={'POST'}
API={
    '/api/state':GET,'/api/backup':GET,'/api/settings':{'PATCH'},
    '/api/ingredients':{'POST','PATCH'},'/api/prices':POSTS,'/api/recipes':{'POST','PATCH'},
    '/api/prices/import/preview':POSTS,'/api/prices/import':POSTS,
    '/api/quote':POSTS,'/api/quote/history':POSTS,'/api/quote/scenario':POSTS,'/api/quote/prep':POSTS,
}
POLICY=("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; font-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
RECIPE_FIELDS={'name','yieldQuantity','yieldUnit','items'}


class HTTPError(RuntimeError):
    def __init__(self,status,code,message,headers=None):
        super().__init__(message)
        self.status=status
        self.code=code
        self.headers=dict(headers or {})


class LocalServer(ThreadingHTTPServer):
    daemon_threads=True

    def __init__(self,store,port):
        self.store=store
        super().__init__(('127.0.0.1',port),Handler)

    def get_request(self):
        peer,address=super().get_request()
        peer.settimeout(8)
        return peer,address

    def handle_error(self,_request,_address):
        print('Локальное соединение прервано.',file=sys.stderr)


class Handler(BaseHTTPRequestHandler):
    server_version='CostRecipeBook'
    sys_version=''

    def log_message(self,*_unused):
        return

    def _reply(self,status,body,mime,headers=None):
        self.send_response(status)
        policy={'Content-Type':mime,'Content-Length':str(len(body)),'Cache-Control':'no-store',
                'Content-Security-Policy':POLICY,'X-Content-Type-Options':'nosniff',
                'X-Frame-Options':'DENY','Cross-Origin-Resource-Policy':'same-origin',
                'Referrer-Policy':'no-referrer','Permissions-Policy':'camera=(), microphone=(), geolocation=()',
                'Connection':'close'}
        policy.update(headers or {})
        for name,value in policy.items():self.send_header(name,value)
        self.end_headers()
        if self.command!='HEAD':self.wfile.write(body)

    def _json(self,status,data,headers=None):
        self._reply(status,json_bytes(data),'application/json; charset=utf-8',headers)

    def _file(self,body,mime,name):
        if isinstance(body,str):body=body.encode('utf-8')
        self._reply(200,body,mime,{'Content-Disposition':f'attachment; filename="{name}"'})

    def send_error(self,code,message=None,explain=None):
        self._json(405 if code==501 else code,{'error':'http','message':'HTTP-операция не поддерживается.'})

    def _local(self):
        port=self.server.server_port
        valid={f'127.0.0.1:{port}',f'localhost:{port}'}
        if port==80:valid.update(('127.0.0.1','localhost'))
        hosts=self.headers.get_all('Host') or []
        origins=self.headers.get_all('Origin') or []
        site=self.headers.get_all('Sec-Fetch-Site') or []
        if len(hosts)!=1 or hosts[0].lower() not in valid:
            raise HTTPError(403,'origin','Откройте показанный локальный адрес приложения.')
        if ((origins and origins!=[f'http://{hosts[0].lower()}']) or
                (site and site not in (['none'],['same-origin']))):
            raise HTTPError(403,'origin','Запрос должен исходить из открытого локального приложения.')

    def _object(self,required,optional=()):
        lengths=self.headers.get_all('Content-Length') or []
        types=self.headers.get_all('Content-Type') or []
        if (len(lengths)!=1 or re.fullmatch(r'[0-9]{1,9}',lengths[0]) is None or
                self.headers.get_all('Transfer-Encoding')):
            raise HTTPError(400,'invalid','Не указан корректный размер JSON.')
        length=int(lengths[0])
        if length>BODY_LIMIT:
            raise HTTPError(413,'too-large','Запрос превышает 1 МиБ.')
        if (len(types)!=1 or self.headers.get_content_type()!='application/json' or
                self.headers.get_content_charset() not in (None,'utf-8')):
            raise HTTPError(415,'media','Ожидается UTF-8 application/json.')
        try:
            raw=self.rfile.read(length)
        except TimeoutError as exc:
            raise HTTPError(408,'timeout','Локальный запрос не дочитан вовремя.') from exc
        try:
            if len(raw)!=length:raise ValueError('Incomplete body')
            value=parse_json(raw)
        except (ValueError,RecursionError) as exc:
            raise HTTPError(400,'invalid','Не удалось прочитать JSON.') from exc
        if not isinstance(value,dict) or not set(required)<=value.keys()<=set(required).union(optional):
            raise HTTPError(400,'invalid','Проверьте обязательные поля запроса.')
        return value

    def _serve_static(self,path):
        filename,mime=STATIC[path]
        try:
            actual=(BASE/filename).resolve(strict=True)
            actual.relative_to(BASE)
            with actual.open('rb') as file:body=file.read(BODY_LIMIT+1)
        except (FileNotFoundError,ValueError,RuntimeError) as exc:
            raise HTTPError(404,'not-found','Файл интерфейса не найден.') from exc
        except OSError as exc:
            raise DiskError('Локальный интерфейс недоступен.') from exc
        if len(body)>BODY_LIMIT:
            raise DiskError('Файл интерфейса слишком большой.')
        self._reply(200,body,mime)

    def _handle(self):
        self._local()
        path=self.path
        allowed=GET if path in STATIC else API.get(path)
        if not allowed:
            raise HTTPError(404,'not-found','Такой локальной операции нет.')
        if self.command not in allowed:
            raise HTTPError(405,'method','Метод не поддерживается.',{'Allow':', '.join(sorted(allowed))})
        if path in STATIC:
            return self._serve_static(path)
        book=self.server.store
        if path=='/api/state':
            return self._json(200,book.current())
        if path=='/api/backup':
            return self._file(book.backup(),'application/json; charset=utf-8','cost-recipe-workspace.json')
        if path=='/api/settings':
            result=book.settings(**self._object(('revision','currency')))
        elif path=='/api/ingredients' and self.command=='POST':
            result=book.add_ingredient(**self._object(('revision','name','dimension')))
        elif path=='/api/ingredients':
            result=book.rename_ingredient(**self._object(('revision','id','name')))
        elif path=='/api/prices':
            result=book.add_price(**self._object(('revision','ingredientId','effectiveDate','packQuantity','packUnit','amount')))
        elif path=='/api/prices/import/preview':
            result=book.preview_price_import(**self._object(('revision','csv')))
        elif path=='/api/prices/import':
            result=book.apply_price_import(**self._object(('revision','csv','token')))
        elif path=='/api/recipes' and self.command=='POST':
            result=book.add_recipe(**self._object(RECIPE_FIELDS|{'revision'}))
        elif path=='/api/recipes':
            result=book.revise_recipe(**self._object(RECIPE_FIELDS|{'revision','id'}))
        elif path=='/api/quote/history':
            request=self._object(('revision','recipeId','fromDate','toDate','quantity','unit'),('format',))
            format_name=request.pop('format','json')
            if format_name not in ('json','csv'):
                raise CostError('Выберите формат json или csv.')
            result=book.price_history(**request)
            if format_name=='csv':
                from cost_history import export_history_csv

                return self._file(export_history_csv(result['history']),'text/csv; charset=utf-8','cost-recipe-price-history.csv')
        elif path=='/api/quote/scenario':
            result=book.price_scenario(**self._object(('revision','recipeId','date','quantity','unit','proposal')))
        elif path=='/api/quote/prep':
            request=self._object(('revision','date','recipes'),('format',))
            format_name=request.pop('format','json')
            if format_name not in ('json','csv'):
                raise CostError('Выберите формат json или csv.')
            result=book.prep_report(**request)
            if format_name=='csv':
                from cost_prep import export_prep_csv

                return self._file(export_prep_csv(result['prep']),'text/csv; charset=utf-8','cost-recipe-prep.csv')
        else:
            request=self._object(('revision','recipeId','date','quantity','unit'),('compare','format'))
            format_name=request.pop('format','json')
            if format_name not in ('json','csv'):
                raise CostError('Выберите формат json или csv.')
            if 'compare' in request and request['compare'] is None:
                raise CostError('Для сравнения нужны количество и единица.')
            result=book.quote(**request)
            if format_name=='csv':
                from cost_data import export_quotes_csv

                return self._file(export_quotes_csv(result),'text/csv; charset=utf-8','cost-recipe-quote.csv')
        self._json(200,result)

    def _dispatch(self):
        try:
            try:
                self._handle()
            except HTTPError as exc:
                self._json(exc.status,{'error':exc.code,'message':str(exc)},exc.headers)
            except CostError as exc:
                self._json(400,{'error':'invalid','message':str(exc)})
            except Conflict as exc:
                self._json(409,{'error':exc.code,'message':str(exc)})
            except DiskError as exc:
                self._json(503,{'error':'storage','message':str(exc)})
        except (BrokenPipeError,ConnectionResetError,TimeoutError):
            return

    do_GET=do_HEAD=do_POST=do_PATCH=do_PUT=do_DELETE=do_OPTIONS=do_TRACE=_dispatch


def offline(action,args):
    parser=argparse.ArgumentParser(prog=f'server.py {action}')
    parser.add_argument('file',type=Path)
    if action=='restore-backup':parser.add_argument('--db',type=Path,required=True)
    options=parser.parse_args(args)
    try:
        payload=backup_bytes(options.file)
        snapshot=decode_snapshot(payload)
        if action=='restore-backup':
            with RecipeDisk(options.db) as destination:
                destination.write(payload,only_new=True)
    except (DiskError,CostError) as exc:
        print(str(exc),file=sys.stderr)
        return 1
    sys.stdout.buffer.write(json_bytes(about(snapshot)))
    return 0


def main(args=None):
    args=list(sys.argv[1:] if args is None else args)
    if args and args[0] in ('inspect-backup','restore-backup'):
        return offline(args[0],args[1:])
    parser=argparse.ArgumentParser(description='Локальный расчёт себестоимости рецептов.')
    parser.add_argument('--db',type=Path,required=True)
    parser.add_argument('--port',type=int,default=0)
    options=parser.parse_args(args)
    if not 0<=options.port<=65535:parser.error('Порт должен быть от 0 до 65535.')
    try:
        store=RecipeStore(options.db)
        try:
            with LocalServer(store,options.port) as listening:
                print(f'Cost Recipe Book: http://127.0.0.1:{listening.server_port}',flush=True)
                try:
                    listening.serve_forever()
                except KeyboardInterrupt:
                    pass
        finally:
            store.close()
    except (OSError,ValueError,DiskError) as exc:
        message='Локальный порт недоступен. Выберите другой порт.' if isinstance(exc,OSError) else str(exc)
        print(f'Не удалось запустить: {message}',file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    raise SystemExit(main())
