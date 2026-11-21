"""Bounded expanded OMC storage; verified, indexed archives preserve historical bytes.

All mutations use the same maintenance lock as launch/activation. Unknown sessions
and unfinished transactions are roots, never inferred dead from a missing process.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import sys
import tarfile
import time
import uuid

import release_manager as release

GRACE_SECONDS = 7 * 86400


def base(home: Path) -> Path:
    return home / '.local/share/omc-runtime-kit'


@contextmanager
def storage_lock(home: Path):
    # Serializes whole builds/preparation as well as collection, independently of
    # the launch/activation mutex (which is acquired only for mutation).
    with release.maintenance_lock(base(home) / 'storage-operation.json'):
        yield


def canonical_source(home: Path, source: Path, *, register: bool = False) -> None:
    source = source.resolve(strict=True)
    path = base(home) / 'layout.json'
    if path.exists():
        value = release.object_at(path)
        if value.get('canonical_source') != str(source):
            raise ValueError(f"Use canonical OMC source: {value.get('canonical_source')}")
    elif register:
        release.atomic_file(path, release.encoded({'schema': 1, 'canonical_source': str(source),
            'managed_root': str(base(home)), 'expanded_releases': 'active + previous + recovery references',
            'expanded_transactions': 'latest two successful + unresolved + seven-day prepared grace',
            'archive_policy': 'verified gzip, indexed, no automatic evidence expiry',
            'compatibility_state': str(home / '.local/share/omc-pair')}), 0o600)


def children(root: Path, pattern: str = '*') -> list[Path]:
    return sorted(p for p in root.glob(pattern) if p.is_dir() and not p.is_symlink())


def metadata_files(root: Path):
    # No node_modules/.git traversal or following external symlinks.
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if d not in {'.git', 'node_modules', '__pycache__'}
                   and not (Path(directory) / d).is_symlink()]
        for name in files:
            path = Path(directory) / name
            if not path.is_symlink() and (path.suffix in {'.json', '.jsonl', '.bin', '.sh', '.toml', '.jsonc'}
                    or name in {'codex', 'omc', 'omc-pair', 'omc-check'}):
                yield path


def ledger_references(root: Path) -> list[str]:
    """Read the real durable SQLite ledger, including committed WAL state."""
    result = []
    for path in root.glob('**/pair-ledger/steps.sqlite3'):
        release.no_symlinks(path)
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
            result.extend(row[0] for row in db.execute('SELECT body FROM steps'))
    return result


def terminal_session(record: Path, value: dict) -> dict | None:
    """Only positive native cleanup plus terminal ledger evidence retires a root.

    No inference from age, a vanished tmux pane, or a stopped provider. Preserve
    uncertain/no-work sessions until their ownership is explicitly resolved.
    """
    if not value.get('candidate_root') or not value.get('team_root'):
        return None
    teams = Path(value['team_root'])
    if not teams.is_absolute():
        return None
    archives = teams.parent / 'team-archive'
    matches = []
    for config in archives.glob('*/config.json'):
        data = release.object_at(config)
        if str(data.get('tmux_session', '')).split(':', 1)[0] != record.stem:
            continue
        receipt_path = config.parent / 'archived.json'
        if data.get('lifecycle_state') != 'stopped' or not receipt_path.exists():
            return None
        receipt = release.object_at(receipt_path)
        source = Path(receipt.get('source', ''))
        if source.parent != teams or source.exists():
            return None
        tasks = list((config.parent / 'tasks').glob('task-*.json'))
        if not tasks or any(release.object_at(p).get('status') not in {'completed', 'failed'} for p in tasks):
            return None
        matches.append({'team': receipt.get('team'), 'config': str(config),
                        'config_sha256': digest_file(config), 'receipt': receipt})
    if not matches:
        return None
    # A surviving team belonging to this coordinator can still need recovery.
    for config in teams.glob('*/config.json'):
        if str(release.object_at(config).get('tmux_session', '')).split(':', 1)[0] == record.stem:
            return None
    database = teams.parent / 'pair-ledger/steps.sqlite3'
    if not database.exists():
        return None
    release.no_symlinks(database)
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
        steps = [json.loads(row[0]) for row in db.execute('SELECT body FROM steps')]
    # Unknown/unbound or unfinished project work is conservatively retained.
    if not steps or any(s.get('phase') not in {'completed', 'failed'} or s.get('pending') for s in steps):
        return None
    matched = {m['team'] for m in matches}
    if not any(s.get('binding', {}).get('team') in matched for s in steps):
        return None
    return {'record': value, 'record_sha256': digest_file(record), 'native_cleanup': matches,
            'ledger_terminal_steps': [{'work_id': s.get('work_id'), 'phase': s['phase'], 'revision': s.get('revision')} for s in steps]}


def plan(home: Path, source: Path) -> dict:
    """Read-only reachability and retention plan; all reasons are inspectable."""
    canonical_source(home, source)
    root, pair = base(home), home / '.local/share/omc-pair'
    groups = {'runtime': children(root / 'runtimes') + children(pair, 'staged-*'),
              'transaction': children(root / 'transactions'),
              'helper': children(root / 'releases'),
              'evidence': children(pair / 'evaluations') + children(pair / 'repair-sources')}
    old_source = home / 'jan25/omc-runtime-kit'
    if old_source.is_dir() and not old_source.is_symlink() and old_source.resolve() != source.resolve():
        groups['evidence'].append(old_source)
    kinds = {p: k for k, paths in groups.items() for p in paths}
    keep: dict[Path, set[str]] = {}

    def protect(p: Path, reason: str):
        for unit in kinds:
            if p == unit or unit in p.parents:
                keep.setdefault(unit, set()).add(reason)

    active_path = pair / 'candidate.json'
    active = release.object_at(active_path) if active_path.exists() else {}
    active_root = Path(active['root']) if active.get('root') else None
    previous = None
    if active_root:
        if not active_root.is_dir():
            raise ValueError(f'Active runtime is missing: {active_root}')
        protect(active_root, 'active runtime')
        receipt_path = active_root.parent / 'activation-receipt.json'
        if receipt_path.exists():
            receipt = release.object_at(receipt_path)
            # Older live-session publications stored a fixed sibling backup.
            # A null predecessor denotes first activation on a new installation.
            sibling = str(receipt_path.with_name('previous-candidate.json'))
            backup = receipt.get('previous_manifest', sibling)
            if backup is None and receipt.get('state') != 'active':
                backup = sibling
            if backup is not None:
                if not isinstance(backup, str) or not Path(backup).is_absolute():
                    raise ValueError(f'Invalid previous manifest in {receipt_path}')
                if not Path(backup).is_file():
                    raise ValueError(f'Activation receipt names no readable previous manifest: {receipt_path}')
                previous = release.object_at(Path(backup)).get('root')
                if not isinstance(previous, str) or not Path(previous).is_absolute() or not Path(previous).is_dir():
                    raise ValueError(f'Previous runtime is missing: {previous}')
                protect(Path(previous), 'previous runtime')
    successful = []
    for p in groups['transaction']:
        receipt = release.object_at(p / 'activation-receipt.json') if (p / 'activation-receipt.json').exists() else {}
        state = receipt.get('state')
        if state == 'active':
            successful.append((receipt.get('finishedAt', ''), p))
        elif state not in {None, 'rolled-back'}:
            protect(p, 'unresolved transaction')
        elif not state and time.time() - p.stat().st_mtime < GRACE_SECONDS:
            protect(p, 'prepared transaction grace (7 days)')
    latest = [p for _, p in sorted(successful, reverse=True)[:2]]
    for p in latest:
        protect(p, 'current/previous installation transaction')
    for p in groups['runtime']:
        if p.parent == root / 'runtimes' and not (p / 'activation-receipt.json').exists() and time.time() - p.stat().st_mtime < GRACE_SECONDS:
            protect(p, 'unactivated build grace (7 days)')
    # Session records are conservative recovery roots even when tmux is gone.
    retirements_path = root / 'archive/retired-sessions.json'
    retired = release.object_at(retirements_path) if retirements_path.exists() else {}
    seeds = []
    ledger_texts = []
    for record in (pair / 'sessions').glob('*.json'):
        value = release.object_at(record)
        prior = retired.get(str(record))
        if prior and prior.get('record_sha256') == digest_file(record):
            continue
        terminal = terminal_session(record, value)
        if terminal:
            retired[str(record)] = terminal
            continue
        seeds.append(record)
        if not value.get('candidate_root'):
            # Early session schema did not record the candidate. Preserve the
            # whole runtime set rather than guessing which release it used.
            for runtime in groups['runtime']:
                protect(runtime, f'legacy session with unknown runtime: {record.name}')
        else:
            if not Path(value['candidate_root']).is_absolute() or not Path(value['candidate_root']).is_dir():
                raise ValueError(f'Session runtime is missing: {record}')
            protect(Path(value['candidate_root']), f'session {record.name}')
        team_root = value.get('team_root')
        if team_root and Path(team_root).exists():
            seeds.extend(metadata_files(Path(team_root)))
        if team_root and Path(team_root).parent.exists():
            ledger_texts.extend(ledger_references(Path(team_root).parent))
        repo = value.get('repository')
        if repo:
            journal = Path(repo).parent / 'state/pair-ledger'
            if journal.is_dir():
                seeds.extend(metadata_files(journal))
    # Retain evaluation trees that still contain native team or durable ledger state.
    # Explicit retirement can happen later; an old mtime is not completion proof.
    for p in groups['evidence']:
        if any(p.glob('**/.omc/state/team/*/config.json')) or any(p.glob('**/pair-ledger/steps.sqlite3')) or any(p.glob('**/state/pair-ledger/journal.json')):
            protect(p, 'recoverable evaluation/team state')
            ledger_texts.extend(ledger_references(p))
    for text in ledger_texts:
        for unit in kinds:
            if str(unit) in text:
                protect(unit, 'durable SQLite ledger reference')
    for directory in [home / '.local/bin', home / '.claude', home / '.codex', home / '.config/claude-omc']:
        if directory.exists():
            seeds.extend(p for p in directory.iterdir() if p.is_file() and not p.is_symlink()
                         and (p.name in {'codex', 'omc', 'omc-pair', 'omc-check', 'settings.json', 'runtime-lock.json', 'config.jsonc'}
                              or p.name.startswith('omc-')))
    # Follow runtime baseline dependencies and rollback payload/backup references.
    # Do not follow a previous-manifest chain: only one rollback release is retained.
    scanned = set()
    pending = list(seeds)
    while pending or any(p not in scanned for p in keep):
        for p in list(keep):
            if p in scanned:
                continue
            scanned.add(p)
            if kinds[p] == 'runtime':
                manifest = p / 'candidate.json'
                if manifest.exists():
                    data = release.object_at(manifest)
                    for dependency in data.get('baseline_files', {}):
                        protect(Path(dependency), f'baseline dependency of {p.name}')
            elif kinds[p] == 'evidence':
                # Historical transcripts and saved plans are evidence, not live
                # dependency roots. Native recovery state is authoritative.
                for config in p.glob('**/.omc/state/team/*/config.json'):
                    pending.extend(metadata_files(config.parent))
                for journal in p.glob('**/state/pair-ledger/journal.json'):
                    pending.extend(metadata_files(journal.parent))
                pending.extend(p.glob('**/spec.json'))
            else:
                pending.extend(metadata_files(p))
        for path in pending:
            text = path.read_bytes().decode('utf-8', errors='ignore')
            for unit in kinds:
                if str(unit) in text:
                    protect(unit, f'reference in {path}')
        pending = []
    retained = [{'path': str(p), 'kind': kinds[p], 'reasons': sorted(reasons)} for p, reasons in sorted(keep.items())]
    archived = [{'path': str(p), 'kind': kinds[p]} for p in sorted(kinds) if p not in keep]
    return {'schema': 1, 'canonical_source': str(source.resolve()), 'managed_root': str(root),
            'active_runtime': str(active_root) if active_root else None, 'previous_runtime': previous,
            'installation_transactions': [str(p) for p in latest], 'retained': retained, 'archive': archived,
            'retired_sessions': retired}


def digest_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def tree_manifest(root: Path) -> dict:
    result = {}
    def visit(path: Path, relative: str):
        s = path.lstat()
        entry = {'mode': stat.S_IMODE(s.st_mode), 'mtime': int(s.st_mtime)}
        if stat.S_ISLNK(s.st_mode):
            entry.update(type='link', target=os.readlink(path))
        elif stat.S_ISDIR(s.st_mode):
            entry.update(type='directory')
        elif stat.S_ISREG(s.st_mode):
            entry.update(type='file', sha256=digest_file(path), size=s.st_size)
        else:
            raise ValueError(f'Cannot archive special file: {path}')
        result[relative] = entry
        if entry['type'] == 'directory':
            for child in sorted(path.iterdir()):
                visit(child, relative + '/' + child.name)
    visit(root, 'tree')
    return result


def verify_archive(path: Path, expected: dict) -> None:
    actual = {}
    with tarfile.open(path, 'r:gz') as archive:
        for item in archive:
            if item.name in actual or item.name not in expected:
                raise ValueError('Unexpected/duplicate archived path')
            entry = {'mode': item.mode & 0o7777, 'mtime': int(item.mtime)}
            if item.isdir():
                entry.update(type='directory')
            elif item.issym():
                entry.update(type='link', target=item.linkname)
            elif item.isfile():
                handle = archive.extractfile(item)
                h = hashlib.sha256()
                for block in iter(lambda: handle.read(1024 * 1024), b''):
                    h.update(block)
                entry.update(type='file', sha256=h.hexdigest(), size=item.size)
            else:
                raise ValueError('Unsupported archive member')
            actual[item.name] = entry
    if actual != expected:
        raise ValueError('Archive verification failed; original preserved')


def archive_tree(home: Path, path: Path, kind: str) -> dict:
    release.no_symlinks(path)
    directory = base(home) / 'archive'
    release.no_symlinks(directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    before = tree_manifest(path)
    identity = hashlib.sha256(release.encoded({'path': str(path), 'tree': before})).hexdigest()
    bundle = directory / (identity + '.tar.gz')
    metadata = directory / (identity + '.json')
    release.no_symlinks(bundle)
    if not bundle.exists():
        temporary = directory / (identity + '.' + uuid.uuid4().hex + '.partial')
        try:
            with tarfile.open(temporary, 'w:gz', compresslevel=6, dereference=False) as archive:
                # recursive=False stores hard-linked regular files as independent
                # bytes, so restore never relies on external or earlier entries.
                archive.dereference = False
                for name, entry in before.items():
                    p = path.joinpath(*Path(name).parts[1:])
                    info = archive.gettarinfo(str(p), arcname=name)
                    if entry['type'] == 'file':
                        info.type = tarfile.REGTYPE
                        info.linkname = ''
                        info.size = entry['size']
                        with p.open('rb') as f:
                            archive.addfile(info, f)
                    else:
                        archive.addfile(info)
            temporary.chmod(0o600)
            verify_archive(temporary, before)
            with temporary.open('rb') as f:
                os.fsync(f.fileno())
            temporary.replace(bundle)
        finally:
            temporary.unlink(missing_ok=True)
    verify_archive(bundle, before)
    record = {'id': identity, 'kind': kind, 'original_path': str(path), 'archive': str(bundle),
              'archive_sha256': digest_file(bundle), 'archived_at': release.now(), 'tree': before,
              'original_bytes': sum(v.get('size', 0) for v in before.values()), 'compressed_bytes': bundle.stat().st_size}
    release.atomic_file(metadata, release.encoded(record), 0o600)
    index = directory / 'index.json'
    entries = release.object_at(index) if index.exists() else {}
    entries[identity] = {k: v for k, v in record.items() if k != 'tree'}
    # Durable evidence and index precede removal; rerun safely resumes after a crash.
    release.atomic_file(index, release.encoded(entries), 0o600)
    if tree_manifest(path) != before:
        raise ValueError('Source changed during archival; original preserved')
    shutil.rmtree(path)
    return entries[identity]


def maintain(home: Path, source: Path, *, apply: bool = False) -> dict:
    with storage_lock(home):
        if not apply:
            return plan(home, source)
        layout = release.production_layout()
        with release.maintenance_lock(layout.marker):
            if layout.marker.exists():
                raise ValueError('Unresolved installation marker; retention refused')
            blockers = release.runtime_blockers(layout, source, release.inspect_runtime())
            if blockers:
                raise ValueError('Retention refused: ' + '; '.join(blockers))
            canonical_source(home, source, register=True)
            result = plan(home, source)
            # Persist the positive terminal proof before archiving its runtime.
            # Original session records and project evidence remain untouched.
            release.atomic_file(base(home) / 'archive/retired-sessions.json', release.encoded(result['retired_sessions']), 0o600)
            archived = []
            for item in result['archive']:
                print(f"Archiving {item['kind']}: {item['path']}", file=sys.stderr, flush=True)
                archived.append(archive_tree(home, Path(item['path']), item['kind']))
            result = plan(home, source)
            result['archived_this_run'] = archived
            release.atomic_file(base(home) / 'inventory.json', release.encoded(result), 0o600)
            release.atomic_file(base(home) / 'active.json', release.encoded({k: result[k] for k in (
                'canonical_source', 'active_runtime', 'previous_runtime', 'installation_transactions')}), 0o600)
            return result


def restore(home: Path, identity: str) -> dict:
    """Restore exactly to the recorded path; no overwrites or lifecycle activation."""
    if len(identity) != 64 or any(c not in '0123456789abcdef' for c in identity):
        raise ValueError('Invalid archive identity')
    with storage_lock(home):
        layout = release.production_layout()
        with release.maintenance_lock(layout.marker):
            if layout.marker.exists() or release.runtime_blockers(layout, Path.cwd(), release.inspect_runtime()):
                raise ValueError('Runtime must be stopped before archive restoration')
            record = release.object_at(base(home) / 'archive' / (identity + '.json'))
            target = Path(record['original_path'])
            release.no_symlinks(target)
            if target.exists():
                raise ValueError('Original path already exists; refusing to overwrite')
            bundle = Path(record['archive'])
            if digest_file(bundle) != record['archive_sha256']:
                raise ValueError('Archive checksum mismatch')
            verify_archive(bundle, record['tree'])
            stage = target.parent / ('.restore-' + uuid.uuid4().hex)
            stage.mkdir(parents=True, mode=0o700)
            try:
                with tarfile.open(bundle) as archive:
                    for member in archive:
                        parts = Path(member.name).parts
                        if not parts or parts[0] != 'tree' or '..' in parts or Path(member.name).is_absolute():
                            raise ValueError('Unsafe archive path')
                        out = stage.joinpath(*parts)
                        if member.isdir():
                            out.mkdir(parents=True, exist_ok=True)
                        elif member.isfile():
                            out.parent.mkdir(parents=True, exist_ok=True)
                            release.no_symlinks(out)
                            with out.open('xb') as f:
                                shutil.copyfileobj(archive.extractfile(member), f)
                        elif member.issym():
                            out.parent.mkdir(parents=True, exist_ok=True)
                            release.no_symlinks(out.parent)
                            out.symlink_to(member.linkname)
                        else:
                            raise ValueError('Unsafe archive member')
                        if not member.issym():
                            out.chmod(member.mode & 0o7777)
                for name, entry in reversed(list(record['tree'].items())):
                    out = stage / name
                    os.utime(out, (entry['mtime'], entry['mtime']), follow_symlinks=False)
                if tree_manifest(stage / 'tree') != record['tree']:
                    raise ValueError('Restored tree does not match archived evidence')
                (stage / 'tree').rename(target)
            finally:
                shutil.rmtree(stage)
            return {'restored': str(target), 'archive_id': identity, 'activated': False}
