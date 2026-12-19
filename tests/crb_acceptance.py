"""Acceptance helpers. All network traffic is confined to this synthetic workspace."""
from __future__ import annotations

from dataclasses import dataclass
import http.client
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
PROLOGUE = re.compile(r'^Cost Recipe Book: http://127\.0\.0\.1:(\d+)$')


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self):
        if not self.headers.get('content-type', '').lower().startswith('application/json'):
            raise AssertionError((self.status, self.headers, self.body[:240]))
        return json.loads(self.body)


class RunningBook:
    def __init__(self, path: Path, source: Path = ROOT):
        self.path, self.source = path, source
        self.proc = None
        self.port = None
        self.reader = None

    @property
    def origin(self):
        if not self.port:
            raise RuntimeError('No live book')
        return f'http://127.0.0.1:{self.port}'

    def command(self):
        return [os.environ.get('CRB_SERVER_PYTHON', sys.executable), '-B', '-E', '-s', '-S',
                str(self.source / 'server.py')]

    def start(self, port=0):
        if self.proc is not None:
            raise RuntimeError('Stop first')
        noticed = Queue()
        observations = []
        self.proc = subprocess.Popen(
            self.command() + ['--db', str(self.path), '--port', str(port)],
            cwd=self.path.parent, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace'
        )
        output = self.proc.stdout

        def read_output():
            for item in output:
                line = item.rstrip()
                if len(observations) < 20:
                    observations.append(line)
                joined = PROLOGUE.fullmatch(line)
                if joined:
                    noticed.put(int(joined[1]))
            noticed.put(None)

        self.reader = Thread(target=read_output, daemon=True)
        self.reader.start()
        try:
            port = noticed.get(timeout=10)
        except Empty:
            port = None
        if port is None:
            self.stop()
            raise RuntimeError(f'No readiness line: {observations!r}')
        self.port = port
        return self

    def stop(self):
        process, self.proc = self.proc, None
        self.port = None
        if process is None:
            return None
        try:
            if process.poll() is None:
                if os.name == 'posix':
                    process.send_signal(signal.SIGINT)
                else:
                    process.terminate()
            return process.wait(timeout=6)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
            raise
        finally:
            self.reader.join(timeout=3)
            process.stdout.close()
            self.reader = None

    def __enter__(self):
        return self.start()

    def __exit__(self, exc_type, exc_value, _):
        self.stop()

    def api(self, verb: str, path: str, payload=None):
        rel = urlsplit(path)
        if rel.netloc or rel.scheme or not rel.path.startswith('/'):
            raise ValueError('Local absolute API path required')
        connection = http.client.HTTPConnection('127.0.0.1', self.port, timeout=12)
        headers, body = {}, None
        if payload is not None:
            headers = {'Content-Type': 'application/json', 'Origin': self.origin}
            body = json.dumps(payload, allow_nan=False, ensure_ascii=False).encode('utf-8')
        try:
            connection.request(verb, path, body=body, headers=headers)
            response = connection.getresponse()
            return Response(response.status, {k.lower(): v for k, v in response.getheaders()}, response.read())
        finally:
            connection.close()

    def cli(self, *args):
        return subprocess.run(self.command() + list(map(str, args)), cwd=self.path.parent,
                              text=True, encoding='utf-8', capture_output=True, timeout=12)

    def saved(self):
        if not self.path.exists():
            return None
        return self.path.read_bytes(), self.path.stat().st_mtime_ns


class BookCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='cost-recipe-acceptance-')
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name) / 'Цены и мини-пекарня'
        self.folder.mkdir()
        self.book = RunningBook(self.folder / 'Рецептуры на дату.json')
        self.addCleanup(self.book.stop)
        self.book.start()

    def http(self, verb, path, payload=None, expected=200):
        response = self.book.api(verb, path, payload)
        self.assertEqual(response.status, expected, response.body[:400])
        return response

    def json(self, verb, path, payload=None, expected=200):
        return self.http(verb, path, payload, expected).json()

    def state(self):
        return self.json('GET', '/api/state')

    def change(self, verb, path, **fields):
        return self.json(verb, path, {'revision': self.state()['revision'], **fields})


class BrowserCase(BookCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        try:
            from playwright.sync_api import sync_playwright
        except ModuleNotFoundError as e:
            if os.environ.get('CRB_REQUIRE_BROWSER') == '1':
                raise RuntimeError('Playwright required for this browser gate') from e
            raise unittest.SkipTest('Playwright is not installed') from e
        session = sync_playwright().start()
        cls.addClassCleanup(session.stop)
        chromium = os.environ.get('CRB_CHROMIUM') or shutil.which('chromium')
        try:
            cls.browser = session.chromium.launch(
                executable_path=chromium,
                args=['--no-proxy-server', '--disable-background-networking',
                      '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1'],
                headless=True,
            )
        except Exception as e:
            if os.environ.get('CRB_REQUIRE_BROWSER') == '1':
                raise
            raise unittest.SkipTest('Local Chromium is not available') from e
        cls.addClassCleanup(cls.browser.close)

    def page(self, viewport=None, **options):
        context = self.browser.new_context(
            viewport=viewport or {'width': 360, 'height': 820}, locale='ru-RU',
            service_workers='block', accept_downloads=True, **options
        )
        off_origin, errors = [], []

        def observe_request(route):
            dst = urlsplit(route.request.url)
            if (dst.scheme, dst.netloc) != ('http', f'127.0.0.1:{self.book.port}'):
                off_origin.append(route.request.url)
                route.abort()
            else:
                route.continue_()

        context.route('**/*', observe_request)
        page = context.new_page()
        page.on('pageerror', lambda error: errors.append(getattr(error, 'stack', str(error))))
        page.set_default_timeout(6500)

        def finish():
            context.close()
            self.assertEqual(off_origin, [])
            self.assertEqual(errors, [])

        self.addCleanup(finish)
        return page
