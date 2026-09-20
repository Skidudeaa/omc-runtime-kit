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
if (Path(__file__).resolve().parent.parent / 'runtime/observer_session.py').is_file():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'runtime'))
from observer_session import SESSION_ENV, descriptor, process_start, session_path


def identity(pid):
    return process_start(int(pid))


def marker(leader=None):
    if os.environ.get(SESSION_ENV):
        return session_path(os.environ[SESSION_ENV]) / 'owner.json'
    return Path(leader or os.getcwd()) / '.omc/pair-process-observer.json'


def request(operation, **args):
    """None means a host-side standalone invocation; workers must have an observer."""
    if sys.platform != 'linux':
        return None
    if not os.environ.get(SESSION_ENV):
        if os.environ.get('OMC_TEAM_WORKER'):
            raise RuntimeError('Linux worker process observer unavailable; restart through supervised OMC')
        return None
    owner = descriptor(os.environ)
    directory = Path(owner['directory'])
    key = uuid.uuid4().hex
    query = directory / (key + '.request')
    reply = directory / (key + '.response')
    staging = directory / (key + '.tmp')
    data = dict(operation=operation, session=owner['session'], namespace=os.readlink('/proc/self/ns/pid'),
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
        if result.get('session') != owner['session'] or result.get('started') != owner['started']:
            raise RuntimeError('Process observer response identity mismatch')
        if not result.get('ok'):
            raise RuntimeError('Process observer: ' + str(result.get('error')))
        return result
    finally:
        for file in (staging, query, reply):
            file.unlink(missing_ok=True)


def require_ready() -> dict:
    """Check Linux supervision before dispatch or allocating an attempt."""
    if sys.platform != 'linux':
        return {'process_observer': 'not_required'}
    try:
        owner = descriptor(os.environ, require_live=True)
        if not request('caller'):
            raise RuntimeError('process observer unavailable')
        return {'process_observer': 'ready', 'observer_session': owner['session']}
    except (OSError, ValueError, RuntimeError) as error:
        raise ValueError(f'process_observer_unavailable: {error}. No worker attempt was allocated.') from error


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
    previous = os.environ.get(SESSION_ENV)
    if previous:
        descriptor(os.environ, require_live=True)
        raise RuntimeError('This session already has a live process observer')
    session = uuid.uuid4().hex
    root = session_path(session)
    root.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.mkdir(mode=0o700)
    record = root / 'owner.json'
    directory = root / 'mailbox'
    directory.mkdir(mode=0o700)
    stopped = threading.Event()
    def serve():
        while not stopped.wait(.05):
            for query in directory.glob('*.request'):
                try:
                    if query.is_symlink() or query.stat().st_size > 8192:
                        raise ValueError('invalid metadata query')
                    data = json.loads(query.read_text())
                    if data.get('session') != session:
                        raise ValueError('observer session mismatch')
                    result = {'ok': True, 'data': dispatch(data)}
                except Exception as error:
                    result = {'ok': False, 'error': str(error)}
                result.update(session=session, started=identity(os.getpid()))
                temporary = query.with_suffix('.tmp-response')
                temporary.write_text(json.dumps(result))
                temporary.chmod(0o600)
                temporary.replace(query.with_suffix('.response'))
                query.unlink(missing_ok=True)
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    content = json.dumps({'schema_version': 1, 'session': session, 'directory': str(directory),
                          'pid': os.getpid(), 'started': identity(os.getpid())})
    try:
        record.write_text(content)
        record.chmod(0o600)
        os.environ[SESSION_ENV] = session
        yield
    finally:
        if previous is None:
            os.environ.pop(SESSION_ENV, None)
        else:
            os.environ[SESSION_ENV] = previous
        if record.exists() and record.read_text() == content:
            record.unlink()
        stopped.set()
        thread.join(timeout=6)
        if not thread.is_alive():
            import shutil
            shutil.rmtree(root)


if __name__ == '__main__':
    with observe(Path.cwd()):
        raise SystemExit(subprocess.call(sys.argv[1:]))
