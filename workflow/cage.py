#!/usr/bin/env python3
"""Early tool feedback for managed OMC sessions, backed by the step contract.

Deliberately not a shell sandbox: encoded programs and stdin transports can evade
syntax inspection. The ledger rechecks integrity and proof at completion.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import sys
import time

import tripwire


WRITE_TOOLS = {'Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'apply_patch'}
MUTATORS = {'rm', 'mv', 'cp', 'ln', 'sed', 'perl', 'patch', 'truncate', 'tee', 'chmod',
            'unlink', 'shred', 'touch', 'install', 'rsync', 'python', 'python3', 'node', 'ruby'}


def deny(reason):
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                   'permissionDecisionReason': 'OMC tripwire: ' + reason}}


def targets(tool, payload):
    result = [payload[k] for k in ('file_path', 'notebook_path') if isinstance(payload.get(k), str)]
    if tool == 'MultiEdit':
        result += [e['file_path'] for e in payload.get('edits', []) if isinstance(e, dict) and isinstance(e.get('file_path'), str)]
    if tool == 'apply_patch':
        patch = payload.get('command', payload.get('patch', ''))
        result += re.findall(r'^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$', patch, re.M)
    return result


def evaluate(data, steps, runtime, worker=False, journal_paths=()):
    tool, payload = data.get('tool_name'), data.get('tool_input') or {}
    if not isinstance(payload, dict):
        return deny('unrecognized tool input; preserve the contract and inspect the call')
    cwd = Path(payload.get('workdir') or payload.get('cwd') or data.get('cwd') or os.getcwd()).resolve()
    protected = {runtime, *(Path(p).resolve() for p in journal_paths)}
    correctable = set()
    scopes = []
    for step in steps:
        if step['phase'] == 'completed':
            continue
        contract = step['contract']
        roots = {Path(contract['workspace']).resolve()}
        if step.get('binding'):
            roots.add(Path(step['binding']['workspace']).resolve())
        for root in roots:
            for name in {**contract['acceptance_hashes'], **contract.get('tripwire', {}).get('protected_hashes', {})}:
                correcting = (not worker and root == Path(contract['workspace']).resolve()
                              and step['phase'] == 'failed' and step.get('attempt') == 1
                              and step.get('failure', {}).get('class') == 'ambiguity'
                              and not step.get('amendments') and name in contract['acceptance_hashes'])
                if correcting:
                    correctable.add((root / name).resolve())
                else:
                    protected.add((root / name).resolve())
            scopes.append((root, step))

    def is_protected(name):
        path = (cwd / name).resolve()
        if path in correctable and path not in protected:
            return False
        if path.is_relative_to(runtime) or any(path == p or p.is_relative_to(path) or (p.is_dir() and path.is_relative_to(p)) for p in protected):
            return True
        for root, _ in scopes:
            if path.is_relative_to(root) and str(path.relative_to(root)).startswith('tests/adversarial/') and path.exists():
                return True
            if path.is_relative_to(root) and tripwire.infrastructure(str(path.relative_to(root))):
                return True
            # Ledger, launch and Git lifecycle state have their own APIs.
            if path.is_relative_to(root) and '.git' in path.relative_to(root).parts:
                return True
        return False

    if tool in WRITE_TOOLS:
        for name in targets(tool, payload):
            if is_protected(name):
                return deny('fixed acceptance or gate input is immutable; fix the implementation or use the audited ambiguity review')
        return {}
    if tool != 'Bash':
        return {}
    cmd = payload.get('command', payload.get('cmd', ''))
    try:
        lexer = shlex.shlex(cmd, posix=True, punctuation_chars=';&|<>')
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return deny('cannot inspect malformed shell quoting')
    # Keep quoted arguments. A quoted --no-verify is still a real Git option.
    for i, token in enumerate(tokens):
        if token.startswith(('TRIPWIRE_OVERRIDE=', 'TRIPWIRE_RUNNER=', 'GIT_CONFIG_', 'GIT_DIR=')):
            return deny('environment overrides cannot waive acceptance')
        if Path(token).name == 'git':
            tail = tokens[i+1:]
            # Commit messages are data, not flags.
            flags, skip = [], False
            for value in tail:
                if value in {';', '&&', '||', '|'}:
                    break
                if skip:
                    skip = False
                    continue
                if value in {'-m', '--message', '-F', '--file'}:
                    skip = True
                    continue
                flags.append(value)
            if any(v == '--no-verify' or re.fullmatch(r'-[a-zA-Z]*n[a-zA-Z]*', v)
                   or (('core.hooksPath' in v or v.startswith('alias.')) and not any(x in flags for x in ('--get', '--get-all', '--list')))
                   for v in flags):
                return deny('commit/gate bypass is forbidden; preserve the verification path')
            if 'commit' in flags:
                if worker:
                    return deny('workers hand back the checked diff; integration commits belong to the lead')
    interpreters = {'python', 'python3', 'node', 'ruby'}
    mutators = MUTATORS - interpreters
    if 'sed' in tokens and not any(t == '-i' or t.startswith('-i') and not t.startswith('--') for t in tokens):
        mutators = mutators - {'sed'}
    mutates = any(Path(t).name in mutators or t in {'>', '>>', 'restore', 'checkout', 'reset'} for t in tokens)
    mutates = mutates or (any(Path(t).name in interpreters for t in tokens)
                          and bool(re.search(r'write|unlink|remove|rename|rmtree|open\([^)]*,\s*[\"\'][wax]', cmd)))
    if mutates:
        for token in tokens:
            if is_protected(token):
                return deny('shell call targets a fixed acceptance or gate input')
        # Literal interpreter programs may contain paths inside one token.
        for path in protected or any(p.is_relative_to(path) for p in protected):
            if str(path) in cmd or any(str(path.relative_to(root)) in cmd for root, _ in scopes if path.is_relative_to(root)):
                return deny('interpreter/shell call mentions a fixed input while mutating files')
    return {}


def main():
    if os.environ.get('OMC_PAIR_ACTIVE') != '1':
        print('{}')
        return 0
    data = {}
    ledger = None
    try:
        data = json.load(sys.stdin)
        # Use OMC's native state resolver, not an invented .git directory layout.
        from pair_runtime import Native
        leader = Path(os.environ.get('OMC_TEAM_LEADER_CWD') or os.environ.get('OMC_CAGE_LEADER') or data['cwd'])
        ledger = Native(leader).team_root('pair-ledger').parent.parent / 'pair-ledger'
        ledgers = {ledger}
        index = os.environ.get('OMC_CAGE_LEDGER_INDEX')
        if index and Path(index).exists():
            if Path(index).is_symlink():
                raise ValueError('linked cage journal index')
            for line in Path(index).read_text().splitlines():
                path = Path(json.loads(line))
                if not path.is_absolute() or path.is_symlink():
                    raise ValueError('invalid cage journal path')
                ledgers.add(path)
        steps = []
        for journal in sorted(ledgers):
            dbfile = journal / 'steps.sqlite3'
            if dbfile.exists():
                with sqlite3.connect(dbfile.as_uri() + '?mode=ro', uri=True, timeout=2) as db:
                    steps += [json.loads(row[0]) for row in db.execute('SELECT body FROM steps')]
        result = evaluate(data, steps, Path(__file__).resolve().parent, bool(os.environ.get('OMC_TEAM_WORKER')),
                          journal_paths=[*ledgers, *([index] if index else [])])
        if result:
            ledger.mkdir(parents=True, exist_ok=True)
            record = {'at': time.time(), 'tool': data.get('tool_name'),
                      'input_sha256': hashlib.sha256(json.dumps(data.get('tool_input'), sort_keys=True).encode()).hexdigest(),
                      'reason': result['hookSpecificOutput']['permissionDecisionReason'],
                      'work_ids': sorted(s['work_id'] for s in steps)}
            fd = os.open(ledger / 'cage.jsonl', os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
            try:
                os.write(fd, (json.dumps(record) + '\n').encode())
            finally:
                os.close(fd)
    except Exception as error:
        result = deny('cage could not read its contract (' + type(error).__name__ + '); inspect the OMC runtime before mutating it')
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
