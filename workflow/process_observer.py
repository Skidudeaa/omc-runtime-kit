"""Session-owned, read-only Linux process inspection across PID namespaces.

The file mailbox accepts fixed metadata queries only: no commands, arbitrary
files, signals or state mutations. It works with sandbox networking disabled.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
import threading
from host_runtime import linux_descendants


def identity(pid):
    try:
        # Linux start ticks distinguish PID reuse and are namespace independent.
        fields = Path(f'/proc/{int(pid)}/stat').read_text().rsplit(')', 1)[1].split()
        return fields[19]
    except (FileNotFoundError, ProcessLookupError):
        return None


def marker(leader=None):
    return Path(leader or os.environ.get('OMC_TEAM_LEADER_CWD') or os.getcwd()) / '.omc/pair-process-observer.json'


def request(operation, **args):
    """None means a host-side standalone invocation; workers must have an observer."""
    if sys.platform != 'linux':
        return None
    path = marker()
    if not path.exists():
        if os.environ.get('OMC_TEAM_WORKER'):
            raise RuntimeError('Linux worker process observer unavailable; restart through supervised OMC')
        return None
    directory = Path(json.loads(path.read_text())['directory'])
    key = uuid.uuid4().hex
    query = directory / (key + '.request')
    reply = directory / (key + '.response')
    staging = directory / (key + '.tmp')
    data = dict(operation=operation, namespace=os.readlink('/proc/self/ns/pid'),
                caller=os.getpid(), caller_started=identity(os.getpid()), **args)
    try:
        staging.write_text(json.dumps(data))
        staging.chmod(0o600)
        staging.replace(query)
        deadline = time.monotonic() + 10
        while not reply.exists():
            if time.monotonic() >= deadline:
                raise RuntimeError('Process observer did not respond; preserve state and restart the session')
            time.sleep(.05)
        result = json.loads(reply.read_text())
        if not result.get('ok'):
            raise RuntimeError('Process observer: ' + str(result.get('error')))
        return result
    finally:
        for file in (staging, query, reply):
            file.unlink(missing_ok=True)


def resolve_pid(pid, namespace, started=None):
    """Translate a caller-visible PID within exactly that caller's namespace."""
    for entry in Path('/proc').iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if os.readlink(entry / 'ns/pid') != namespace:
                continue
            line = next(l for l in (entry / 'status').read_text().splitlines() if l.startswith('NSpid:'))
            if int(line.split()[-1]) == pid and (started is None or identity(int(entry.name)) == started):
                return int(entry.name)
        except (FileNotFoundError, ProcessLookupError):
            continue
    raise ValueError('reported PID is not live in the caller namespace')


def dispatch(data):
    op = data['operation']
    if op == 'caller':
        peer = resolve_pid(int(data['caller']), data['namespace'], data['caller_started'])
        return {'pid': peer, 'started': identity(peer)}
    if op == 'resolve':
        return resolve_pid(int(data['pid']), data['namespace'])
    if op == 'identity':
        return identity(int(data['pid']))
    if op == 'descendants':
        rows = linux_descendants(int(data['root']))
        return [{**r, 'started': identity(r['pid'])} for r in rows]
    if op == 'descendant':
        return int(data['pid']) in {r['pid'] for r in linux_descendants(int(data['root']))}
    raise ValueError('unsupported metadata query')


@contextmanager
def observe(leader, candidate=None, journal=None):
    if sys.platform != 'linux':
        yield
        return
    record = marker(leader)
    record.parent.mkdir(parents=True, exist_ok=True)
    if record.exists():
        old = json.loads(record.read_text())
        if identity(old['pid']) == old['started']:
            raise RuntimeError('This project already has a live process observer')
    if journal is None:
        from pair_runtime import Native
        native = Native(Path(leader), Path(candidate) if candidate else Path(__file__).resolve().parent)
        journal = native.team_root('pair-ledger').parent.parent / 'pair-ledger'
    journal = Path(journal)
    journal.mkdir(parents=True, exist_ok=True)
    if journal.is_symlink():
        raise RuntimeError('Process observer journal must not be symlinked')
    # Reuse only the existing narrow journal write grant; no sandbox expansion.
    directory = journal / ('process-observer-' + uuid.uuid4().hex)
    directory.mkdir(mode=0o700)
    stopped = threading.Event()
    def serve():
        while not stopped.wait(.05):
            for query in directory.glob('*.request'):
                try:
                    if query.is_symlink() or query.stat().st_size > 8192:
                        raise ValueError('invalid metadata query')
                    data = json.loads(query.read_text())
                    result = {'ok': True, 'data': dispatch(data)}
                except Exception as error:
                    result = {'ok': False, 'error': str(error)}
                temporary = query.with_suffix('.tmp-response')
                temporary.write_text(json.dumps(result))
                temporary.chmod(0o600)
                temporary.replace(query.with_suffix('.response'))
                query.unlink(missing_ok=True)
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    content = json.dumps({'directory': str(directory), 'pid': os.getpid(), 'started': identity(os.getpid())})
    try:
        record.write_text(content)
        record.chmod(0o600)
        yield
    finally:
        if record.exists() and record.read_text() == content:
            record.unlink()
        stopped.set()
        thread.join(timeout=6)
        if not thread.is_alive():
            import shutil
            shutil.rmtree(directory)


if __name__ == '__main__':
    with observe(Path.cwd()):
        raise SystemExit(subprocess.call(sys.argv[1:]))
