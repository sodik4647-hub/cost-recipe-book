"""Small local process harness used only with fictitious Cost Recipe Book data."""

from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
import json
import re
import select
import signal
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
READY = re.compile(r'^Cost Recipe Book: http://127\.0\.0\.1:(\d+)\s*$')


def call(port, endpoint, payload=None, *, method=None, status=200, raw=False):
    wire = None if payload is None else json.dumps(payload, ensure_ascii=False).encode()
    headers = {'Content-Type': 'application/json'} if wire is not None else {}
    conn = HTTPConnection('127.0.0.1', port, timeout=5)
    try:
        conn.request(method or ('POST' if wire else 'GET'), endpoint, wire, headers)
        reply = conn.getresponse()
        data = reply.read()
        assert reply.status == status, (method, endpoint, reply.status, status, data[:500])
        return ({k.lower(): v for k, v in reply.getheaders()}, data) if raw else json.loads(data)
    finally:
        conn.close()


@contextmanager
def opened(database, *, launcher=False):
    argv = ['sh', str(ROOT / 'run.sh')] if launcher else [sys.executable, '-B', str(ROOT / 'server.py')]
    command = [*argv, '--db', str(database), '--port', '0']
    process = subprocess.Popen(command, cwd=database.parent, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        assert process.stdout is not None
        ready, _, _ = select.select([process.stdout], [], [], 10)
        assert ready, (command, process.poll())
        line = process.stdout.readline()
        found = READY.fullmatch(line)
        assert found, (command, line)
        yield int(found[1])
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
        try:
            output, _ = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait(timeout=5)
            raise
        assert process.returncode == 0, (command, process.returncode, output)


def command(directory, *args, succeeds=True):
    result = subprocess.run([sys.executable, '-B', str(ROOT / 'server.py'), *map(str, args)],
                            cwd=directory, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    assert (result.returncode == 0) == succeeds, (args, result.returncode, result.stdout, result.stderr)
    return result.stdout


def fingerprint(path):
    return path.read_bytes(), path.stat().st_mtime_ns
