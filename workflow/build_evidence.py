"""Capture worker publications outside disposable worktrees and resolve historical citations."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from hashlib import sha256
from html.parser import HTMLParser
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import shutil
import stat
import subprocess
import tempfile
import time
from urllib.parse import quote, unquote, urlsplit

import mod_transport

MAX_FILE = 256 * 1024 ** 2
MAX_BUNDLE = 512 * 1024 ** 2
MAX_FILES = 512
LINK = re.compile(r'!?\[[^\]\n]*\]\((<[^>]+>|(?:[^()\n]|\([^()\n]*\))+?)\)')
LOCATION = re.compile(r'(?::\d+(?:[-–:]\d+)?)?(?:[?#].*)$|:\d+(?:[-–:]\d+)?$')
CSS_URL = re.compile(r"""(?<![\w-])url\(\s*(?:"([^"]*)"|'([^']*)'|([^()'"]+?))\s*\)""", re.I)
STATIC_URL = re.compile(r"""\{\{\s*static_url\(\s*(['"])([^'"]+)\1\s*\)\s*\}\}(?:[?&#].*)?""")


def read(path, default=None):
    return json.loads(path.read_bytes()) if path.is_file() else default


def relative(name):
    if not isinstance(name, str) or not name or '\x00' in name:
        raise ValueError('Invalid evidence path')
    p = PurePosixPath(name)
    if p.is_absolute() or '..' in p.parts or not p.parts or '.git' in p.parts:
        raise ValueError(f'Evidence leaves the allowed workspace: {name}')
    return str(p)


@contextmanager
def opened(root, name):
    """Resolve every worker-writable component relative to a pinned directory fd."""
    parts = PurePosixPath(relative(name)).parts
    with ExitStack() as stack:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        parent = os.open(root, flags)
        stack.callback(os.close, parent)
        for part in parts[:-1]:
            parent = os.open(part, flags, dir_fd=parent)
            stack.callback(os.close, parent)
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            raise IsADirectoryError(name)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(f'Evidence must be a private regular file: {name}')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            yield stream
            if (info.st_size, info.st_ctime_ns) != (os.fstat(fd).st_size, os.fstat(fd).st_ctime_ns):
                raise ValueError(f'Evidence changed during capture: {name}')


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def citations(value, workspace):
    roots = {str(workspace), str(workspace.resolve())}
    for s in strings(value):
        for m in LINK.finditer(s):
            # Split before decoding so a literal %23 remains part of the filename.
            target = unquote(LOCATION.sub('', m[1].strip('<>')))
            if not target:
                continue
            for root in roots:
                if target.startswith(root + '/'):
                    yield target[len(root) + 1:]
                    break
            else:
                if not target.startswith('/') and not urlsplit(target).scheme:
                    yield target


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.names = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        for key in ('src', 'poster', 'href' if tag == 'link' else ''):
            if fields.get(key):
                self.names.append(fields[key])


def dependencies(name, path, *, runtime_links=None):
    suffix = Path(name).suffix.lower()
    if suffix not in {'.html', '.htm', '.css'}:
        return []
    if path.stat().st_size > 16 * 1024 ** 2:
        raise ValueError(f'Page too large to collect its assets: {name}')
    data = path.read_text(errors='replace')
    assets = Assets()
    if suffix != '.css':
        assets.feed(data)
    # Consume quoted data URIs whole. An embedded SVG url(%23v) is not a local file.
    assets.names.extend(next(g for g in m.groups() if g is not None) for m in CSS_URL.finditer(data))
    result = []
    for asset in assets.names:
        static = STATIC_URL.fullmatch(asset.strip())
        if static:
            result.append(relative('static/' + unquote(static[2])))
            continue
        if name.startswith('templates/') and re.fullmatch(r'\{\{\s*\w+\s*\}\}', asset.strip()):
            # A template parameter has no concrete file until the server renders it.
            if runtime_links is not None:
                runtime_links.append({'source': name, 'expression': asset})
            continue
        url = urlsplit(asset.strip())
        if url.scheme or url.netloc or not url.path:
            continue
        if url.path.startswith('/'):
            if url.path.startswith('/static/'):
                result.append(relative(unquote(url.path[1:])))
                continue
            raise ValueError(f'{name} requires a server-root asset: {url.path}')
        result.append(relative(posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(url.path)))))
    return result


def digest_file(path):
    h = sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 ** 2), b''):
            h.update(chunk)
    return h.hexdigest()


@contextmanager
def git_file(repo, tree, name):
    if not re.fullmatch(r'[a-f0-9]{40,64}', tree):
        raise ValueError('Invalid saved Git tree')
    cmd = ['git', '--literal-pathspecs', '-C', str(repo)]
    result = subprocess.run([*cmd, 'ls-tree', '-z', tree, '--', relative(name)], capture_output=True, check=True)
    entries = result.stdout.rstrip(b'\0').split(b'\0')
    if len(entries) != 1 or not entries[0]:
        raise FileNotFoundError(name)
    header, actual = entries[0].split(b'\t', 1)
    mode, kind, oid = header.split()
    if os.fsdecode(actual) != name:
        raise FileNotFoundError(name)
    if kind == b'tree':
        raise IsADirectoryError(name)
    if mode not in (b'100644', b'100755') or kind != b'blob':
        raise ValueError(f'Unsupported Git entry: {name}')
    with subprocess.Popen([*cmd, 'cat-file', 'blob', oid.decode()], stdout=subprocess.PIPE) as proc:
        try:
            yield proc.stdout
        finally:
            proc.stdout.close()
        if proc.wait():
            raise ValueError(f'Cannot read saved blob: {name}')


def directory_members(workspace, name, repo, tree):
    if tree:
        result = subprocess.run(['git', '--literal-pathspecs', '-C', str(repo), 'ls-tree', '-r', '-z',
                                 '--name-only', tree, '--', name], check=True, capture_output=True)
        return [os.fsdecode(path) for path in result.stdout.split(b'\0') if path]
    result = []
    with ExitStack() as stack:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open(workspace, flags)
        stack.callback(os.close, fd)
        for part in PurePosixPath(relative(name)).parts:
            fd = os.open(part, flags, dir_fd=fd)
            stack.callback(os.close, fd)
        if 'index.html' in os.listdir(fd):
            return [name + '/index.html']
        def visit(parent, prefix):
            for item in sorted(os.listdir(parent)):
                if item == '.git':
                    continue
                path = prefix + '/' + item
                info = os.stat(item, dir_fd=parent, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    sub = os.open(item, flags, dir_fd=parent)
                    try:
                        visit(sub, path)
                    finally:
                        os.close(sub)
                else:
                    result.append(path)
                if len(result) > MAX_FILES:
                    raise ValueError(f'Cited directory exceeds {MAX_FILES} files: {name}')
        visit(fd, name)
    return result


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def capture(folder, workspace, names, *, repo=None, tree=None):
    """Publish a complete immutable directory. A failed dependency never yields a playable link."""
    root = folder / 'evidence' / 'artifacts'
    blobs = root / 'blobs'
    blobs.mkdir(parents=True, exist_ok=True, mode=0o700)
    queue = list(dict.fromkeys(relative(n) for n in names))
    members = {}
    runtime_links = []
    total = 0
    with tempfile.TemporaryDirectory(dir=root, prefix='.capture-') as staging:
        temp = Path(staging)
        for name in queue:
            if name in members:
                continue
            if len(queue) > MAX_FILES:
                raise ValueError(f'Evidence bundle exceeds {MAX_FILES} paths at {name}')
            source = git_file(repo, tree, name) if tree else opened(workspace, name)
            new = temp / 'incoming'
            try:
                with source as stream, new.open('wb') as out:
                    h = sha256()
                    size = 0
                    for chunk in iter(lambda: stream.read(1024 ** 2), b''):
                        size += len(chunk)
                        if size > MAX_FILE or total + size > MAX_BUNDLE:
                            raise ValueError(f'Evidence size allowance exceeded at {name}')
                        out.write(chunk)
                        h.update(chunk)
                    out.flush()
                    os.fsync(out.fileno())
            except IsADirectoryError:
                children = directory_members(workspace, name, repo, tree)
                if not children:
                    raise ValueError(f'Cited directory is empty: {name}')
                for child in children:
                    if child not in queue:
                        queue.append(child)
                continue
            total += size
            digest = h.hexdigest()
            blob = blobs / digest
            new.chmod(0o400)
            try:
                os.link(new, blob)
            except FileExistsError:
                if blob.stat().st_size != size or digest_file(blob) != digest:
                    raise ValueError(f'Corrupt saved blob for {name}')
            new.unlink()
            members[name] = digest
            for dep in dependencies(name, blob, runtime_links=runtime_links):
                if dep not in queue:
                    queue.append(dep)
        identity = sha256(json.dumps(members, sort_keys=True).encode()).hexdigest()
        bundle = root / identity
        staged = temp / 'bundle'
        staged.mkdir()
        for name, digest in members.items():
            target = staged / name
            target.parent.mkdir(parents=True, exist_ok=True)
            os.link(blobs / digest, target)
        for directory, _, _ in os.walk(staged, topdown=False):
            sync_directory(directory)
        sync_directory(blobs)
        try:
            staged.rename(bundle)
        except OSError:
            if not bundle.is_dir():
                raise
        sync_directory(root)
        for name, digest in members.items():
            if digest_file(bundle / name) != digest:
                raise ValueError(f'Published evidence failed verification: {name}')
        return {'bundle': str(bundle), 'files': members, 'captured_at': time.time(),
                **({'unrendered_template_links': runtime_links} if runtime_links else {})}


def verify(record):
    for name, digest in record['files'].items():
        if digest_file(Path(record['bundle']) / relative(name)) != digest:
            raise ValueError(f'Invalid saved evidence: {name}')


def carry_publication(record, scratch):
    """Give the next provider a workspace-readable copy, keeping the archive independent."""
    verify(record)
    target = scratch / 'prior-discovery'
    target.mkdir()
    for name in record['files']:
        destination = target / relative(name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(record['bundle']) / name, destination)
    return {'finding': record['finding'], 'files': list(record['files']),
            'directory': str(target.relative_to(scratch.parent)), 'published_at': record['captured_at']}


def checkpoint(folder, directory, job):
    """Consume atomically published worker findings. All receipts live outside the writable tree."""
    scratch = read(directory / 'scratch.json')
    if not scratch:
        return
    ws = Path(job['workspace'])
    try:
        try:
            with opened(ws, scratch['path'] + '/publish.json') as stream:
                raw = stream.read(65537)
        except FileNotFoundError:
            return
        if len(raw) > 65536:
            raise ValueError('Publication exceeds 64 KiB')
        key = sha256(raw).hexdigest()
        receipt = directory / 'discoveries' / (key + '.json')
        latest = directory / 'latest-discovery.json'
        failure = directory / 'publication-error.json'
        if receipt.exists():
            if not failure.exists() and read(latest, {}).get('id') == key:
                return
            saved = read(receipt)
            verify(saved)
        else:
            data = json.loads(raw)
            names = data['files']
            if (not isinstance(names, list) or not names or len(names) > MAX_FILES
                    or not isinstance(data['finding'], str) or not data['finding'].strip()
                    or len(data['finding']) > 4000):
                raise ValueError('Publication needs finding and workspace-relative files')
            saved = capture(folder, ws, names)
            saved.update(finding=data['finding'], id=key, provenance='worker publication')
            progress = read(directory / 'progress.json', {})
            saved['phase'] = progress.get('phase')
            saved['activity_at_capture'] = progress.get('activity', {})
            mod_transport.write_json(receipt, saved)
        mod_transport.write_json(latest, saved)
        failure.unlink(missing_ok=True)
    except (ValueError, KeyError, TypeError, OSError) as error:
        mod_transport.write_json(directory / 'publication-error.json', {'error': str(error)})


def collect_attempt(folder, directory, job, *, retired=None, verify_saved=False, result=None):
    result = result or read(directory / 'result.json') or read(directory / 'recovered.json') or {}
    record = directory / 'citation-index.json'
    prior = read(record, {})
    rows = dict(prior.get('targets', {}))
    errors = {}
    ws = Path(job['workspace'])
    for target_name in sorted(set(citations(result.get('structured'), ws))):
        try:
            name = relative(target_name)
            if name in rows:
                if verify_saved:
                    verify(rows[name])
                continue
            # Preserve the explicit dependencies of a published dynamic demo as one unit.
            publications = (read(f) for f in (directory / 'discoveries').glob('*.json'))
            prior_bundle = max((r for r in publications if name in r['files']),
                               key=lambda r: r['captured_at'], default=None)
            group = list(prior_bundle['files']) if prior_bundle else [name]
            try:
                saved = capture(folder, ws, group, repo=job.get('repository', job['owner']),
                                tree=retired['tree'] if retired else None)
                saved['provenance'] = ('retirement tree ' + retired['tree']) if retired else 'worktree at capture'
            except FileNotFoundError:
                if prior_bundle is None:
                    raise
                verify(prior_bundle)
                saved = dict(prior_bundle, provenance='earlier worker publication')
            target = Path(saved['bundle']) / name
            saved['link'] = str(target / 'index.html' if (target / 'index.html').is_file() else target)
            rows[name] = saved
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            errors[target_name] = str(error)
    data = {'targets': rows, 'unresolved': errors}
    if prior != data:
        mod_transport.write_json(record, data)
        sync_directory(directory)
    return data


def in_owner_history(job, snapshot):
    repo = job.get('owner')
    if not snapshot or job.get('owner_mode') == 'folder':
        return {'status': 'unavailable', 'matches': []}
    try:
        cmd = ['git', '--literal-pathspecs', '-C', repo]
        def pairs(raw):
            fields = raw.split(b'\0')
            return {(os.fsdecode(fields[i+1]), parts[3]) for i, field in enumerate(fields[:-1])
                    if field.strip().startswith(b':') and len(parts := field.split()) == 5
                    and parts[2] != parts[3] and parts[-1] != b'D'
                    and not fields[i+1].startswith((b'.omc/', b'.abide/'))}
        flags = ['--no-ext-diff', '--no-renames', '--raw', '--no-abbrev', '-z']
        seed = job['seed']
        delta = pairs(subprocess.check_output([*cmd, 'diff', *flags, seed, snapshot, '--'], timeout=20))
        names = sorted({name for name, _ in delta})
        hits = set()
        for i in range(0, len(names), 100):
            raw = subprocess.check_output([*cmd, 'log', '--format=', '--full-history', *flags, seed+'..HEAD',
                                           '--', *names[i:i+100]], timeout=20)
            hits.update(delta & pairs(raw))
        return {'status': 'compared', 'head': subprocess.check_output([*cmd,'rev-parse','HEAD'],text=True).strip(),
                'tree': snapshot, 'matches': sorted(name for name, oid in hits), 'changed_files': len(delta)}
    except (OSError, subprocess.SubprocessError) as error:
        return {'status': 'unavailable', 'error': str(error), 'matches': []}


def presented(value, workspace, index):
    """Project worker Markdown onto saved files while preserving the signed/raw result."""
    if isinstance(value, str):
        def replace(match):
            try:
                target = next(citations(match[0], workspace), None)
                name = relative(target) if target else None
            except ValueError:
                return match[0]
            row = index.get('targets', {}).get(name)
            if not row:
                return match[0]
            target = match[1].strip('<>')
            suffix = LOCATION.search(target)
            destination = quote(row['link']) + (suffix[0] if suffix else '')
            return match[0][:match.start(1)-match.start()] + '<' + destination + '>)'
        return LINK.sub(replace, value)
    if isinstance(value, dict):
        return {key: presented(v, workspace, index) for key,v in value.items()}
    if isinstance(value, list):
        return [presented(v, workspace, index) for v in value]
    return value


def command_evidence(directory):
    """Raw event locations, including the exact phase and byte offset, for executed checks."""
    rows = []
    for log in sorted(directory.glob('events*.jsonl')):
        with log.open('rb') as stream:
            while True:
                offset = stream.tell()
                raw = stream.readline()
                if not raw:
                    break
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                item = event.get('item') or {}
                if event.get('type') == 'item.completed' and item.get('type') == 'command_execution':
                    cmd, code = item.get('command', ''), item.get('exit_code')
                else:
                    step = event.get('step_update') or {}
                    tool = step.get('tool_info') or {}
                    if step.get('state') != 'DONE' or tool.get('name') != 'run_command':
                        continue
                    cmd, code = str(tool.get('parameters', '')), None
                if re.search(r'pytest|unittest|cargo test|swift test|vitest|playwright|replay|regression', cmd, re.I):
                    rows.append({'log': str(log), 'byte_offset': offset, 'exit_code': code})
    return rows


def salvage(folder, directory, workspace):
    """Recover completed small scratch outputs on interruption even without a published finding."""
    scratch = read(directory / 'scratch.json')['path']
    paths = []
    root = workspace / scratch
    if root.is_symlink() or not root.is_dir():
        return []
    for parent, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in {'.git','node_modules','target','__pycache__'}
                         and not (Path(parent) == root and d == 'prior-discovery'))
        for filename in sorted(files):
            path = Path(parent) / filename
            if filename in {'direction.json','publish.json'} or path.is_symlink():
                continue
            info = path.lstat()
            if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                paths.append((info.st_mtime_ns, str(path.relative_to(workspace)), info.st_size))
            if len(paths) >= 1024:
                break
        if len(paths) >= 1024:
            break
    rows = []
    remaining = 20 * 1024 ** 2
    for _, path, size in sorted(paths, reverse=True):
        if size > remaining:
            continue
        try:
            rows.append(capture(folder, workspace, [path]))
            remaining -= size
        except (OSError, ValueError):
            continue
        if len(rows) >= 12:
            break
    return rows
