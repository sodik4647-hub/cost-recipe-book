"""Portable entry points and recoverable local files under independent processes."""
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
from queue import Empty, Queue
import signal
import subprocess
import sys
import tempfile
from threading import Thread
import unittest

from crb_acceptance import ROOT, PROLOGUE, RunningBook


def read_book(port, verb='GET', path='/api/state', body=None):
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=8)
    headers = {'Content-Type': 'application/json', 'Origin': f'http://127.0.0.1:{port}'} if body else {}
    try:
        connection.request(verb, path, body=json.dumps(body).encode() if body else None, headers=headers)
        incoming = connection.getresponse()
        return incoming.status, json.loads(incoming.read())
    finally:
        connection.close()


@contextmanager
def launcher(env, cwd, *args, command=None):
    process = subprocess.Popen([*(command or [str(ROOT / 'run.sh')]), *map(str, args)], cwd=cwd,
                               env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding='utf-8')
    queue = Queue()

    def watch():
        for line in process.stdout:
            queue.put(line)
        queue.put(None)

    thread = Thread(target=watch, daemon=True)
    thread.start()
    try:
        try:
            greeting = queue.get(timeout=8)
        except Empty:
            greeting = None
        match = PROLOGUE.fullmatch((greeting or '').rstrip())
        if not match:
            raise AssertionError(f'No launcher loopback port: {greeting!r}')
        yield int(match[1])
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
        try:
            rc = process.wait(timeout=6)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=3)
            raise
        finally:
            thread.join(timeout=3)
            process.stdout.close()
        if rc != 0:
            raise AssertionError(f'Launcher exited {rc}')


@unittest.skipUnless(os.name == 'posix', 'POSIX shell entry point')
class LauncherProof(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='cost-recipe-launch-')
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.external_cwd = base / 'Другой каталог'
        self.home = base / 'Вымышленный дом с пробелами'
        self.storage = base / 'Данные проекта'
        for p in (self.external_cwd, self.home, self.storage):
            p.mkdir()
        self.env = {**os.environ, 'HOME': str(self.home), 'XDG_DATA_HOME': str(self.storage),
                    'COST_RECIPE_PYTHON': os.environ.get('CRB_SERVER_PYTHON', sys.executable)}

    def test_from_other_cwd_and_xdg_default_only_saved_on_explicit_action(self):
        self.assertTrue(os.access(ROOT / 'run.sh', os.X_OK))
        expected_file = self.storage / 'cost-recipe-book' / 'workspace.json'
        with launcher(self.env, self.external_cwd) as port:
            status, state = read_book(port)
            self.assertEqual(status, 200)
            self.assertEqual(state['revision'], 0)
            self.assertFalse(expected_file.exists())
            status, state = read_book(port, 'POST', '/api/ingredients',
                                      {'revision': 0, 'name': 'Пробный набор', 'dimension': 'count'})
            self.assertEqual(status, 200, state)
            self.assertEqual(state['revision'], 1)
        self.assertTrue(expected_file.is_file())
        self.assertEqual(list(self.external_cwd.iterdir()), [])
        with launcher(self.env, self.external_cwd, command=['sh', str(ROOT / 'run.sh')]) as port:
            self.assertEqual(read_book(port), (200, state))

    def test_diagnose_explicit_path_and_inspect_through_launcher(self):
        explicit = self.storage / 'Смета выпечки.json'
        with launcher(self.env, self.external_cwd, '--db', explicit) as port:
            status, changed = read_book(port, 'POST', '/api/ingredients',
                                        {'revision': 0, 'name': 'Проверка выбора файла', 'dimension': 'volume'})
            self.assertEqual(status, 200, changed)
        exact = explicit.read_bytes()
        inspected = subprocess.run([str(ROOT/'run.sh'), 'inspect-backup', str(explicit)],
                                   cwd=self.external_cwd, env=self.env, text=True,
                                   encoding='utf-8', capture_output=True, timeout=8)
        self.assertEqual(inspected.returncode, 0, inspected.stderr)
        self.assertEqual(json.loads(inspected.stdout)['revision'], 1)
        self.assertEqual(explicit.read_bytes(), exact)
        self.assertFalse((self.storage / 'cost-recipe-book').exists())

    def test_truncated_copy_fails_without_creating_target_and_intact_source_survives(self):
        path = self.storage / 'Источник.json'
        app = RunningBook(path)
        with app:
            response = app.api('POST', '/api/ingredients', {'revision': 0, 'name': 'Независимый оригинал', 'dimension': 'mass'})
            self.assertEqual(response.status, 200, response.body[:250])
            intact = app.saved()
        partial = self.storage / 'Копия после прерывания.json'
        truncated = intact[0][:-7]
        partial.write_bytes(truncated)
        restored = self.storage / 'Восстановление.json'
        inspected = app.cli('inspect-backup', partial)
        refused = app.cli('restore-backup', partial, '--db', restored)
        self.assertNotEqual(inspected.returncode, 0)
        self.assertNotEqual(refused.returncode, 0)
        self.assertFalse(restored.exists())
        self.assertEqual(partial.read_bytes(), truncated)
        self.assertEqual(app.saved(), intact)
        with app:
            self.assertEqual(app.api('GET', '/api/state').json()['revision'], 1)
