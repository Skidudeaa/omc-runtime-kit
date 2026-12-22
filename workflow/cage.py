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
from datetime import datetime

import tripwire
import dispatch_budget
import mod_transport
from subscription_guard import refusal as subscription_refusal


WRITE_TOOLS = {'Edit', 'Write', 'MultiEdit', 'NotebookEdit', 'apply_patch'}
MUTATORS = {'rm', 'mv', 'cp', 'ln', 'sed', 'perl', 'patch', 'truncate', 'tee', 'chmod',
            'unlink', 'shred', 'touch', 'install', 'rsync', 'python', 'python3', 'node', 'ruby'}


def deny(reason):
    return {'hookSpecificOutput': {'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
                                   'permissionDecisionReason': 'OMC tripwire: ' + reason}}


def budget_lifecycle_command(data):
    """Allow only native status/checkpoint/hold traffic after the hard cap."""
    if data.get('tool_name') != 'Bash':
        return False
    command = (data.get('tool_input') or {}).get('command', '')
    try:
        words = shlex.split(command)
    except (TypeError, ValueError):
        return False
    if not words or Path(words[0]).name not in {'omc', 'omc-pair-runtime'}:
        return False
    args = words[1:]
    if len(args) >= 2 and args[0] == 'step' and args[1] in {'status', 'request', 'release', 'progress'}:
        return True
    return len(args) >= 3 and args[:2] == ['team', 'api'] and args[2] in {
        'send-message', 'read-task', 'read-worker-status', 'write-worker-status',
        'checkpoint-task', 'mailbox-list', 'update-worker-heartbeat'}


def budget_limit_state() -> str | None:
    path_text = os.environ.get('OMC_PAIR_BUDGET_FILE')
    if not path_text:
        return None
    path = Path(path_text)
    status = path.with_suffix('.status.json')
    try:
        saved = json.loads(status.read_text())
        if saved.get('token_policy') == dispatch_budget.TOKEN_POLICY and \
                time.time() - datetime.fromisoformat(saved['at']).timestamp() < 10:
            view = saved
        else:
            view = dispatch_budget.snapshot(dispatch_budget.load(path))
    except (OSError, ValueError, KeyError, TypeError):
        view = dispatch_budget.snapshot(dispatch_budget.load(path))
    if view['hard_limit_reached']:
        return 'hard'
    return None


def targets(tool, payload):
    result = [payload[k] for k in ('file_path', 'notebook_path') if isinstance(payload.get(k), str)]
    if tool == 'MultiEdit':
        result += [e['file_path'] for e in payload.get('edits', []) if isinstance(e, dict) and isinstance(e.get('file_path'), str)]
    if tool == 'apply_patch':
        patch = payload.get('command', payload.get('patch', ''))
        result += re.findall(r'^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$', patch, re.M)
    return result


def evaluate(data, steps, runtime, worker=False, journal_paths=()):
    subscription_reason = subscription_refusal(data)
    if subscription_reason:
        return deny(subscription_reason)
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

    def is_protected(name, base=cwd):
        path = (base / name).expanduser().resolve()
        if path in correctable and path not in protected:
            return False
        if path.is_relative_to(runtime) or any(path == p or p.is_relative_to(path) or (p.is_dir() and path.is_relative_to(p)) for p in protected):
            return True
        for root, step in scopes:
            if worker and step['contract'].get('kind') == 'review' and path.is_relative_to(root):
                return True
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
    # Inspect actual write operands. A redirect to a log does not make the
    # command's task description, read operands, or preceding cd a write target.
    for name, base in shell_write_targets(cmd, cwd):
        if is_protected(name, base):
            return deny('shell call writes a fixed acceptance, gate or journal input')

    return {}


def shell_write_targets(command, cwd, depth=0):
    if depth > 3:
        return []
    lexer = shlex.shlex(command, posix=True, punctuation_chars=';&|<>')
    lexer.whitespace_split = True
    tokens = list(lexer)
    variables, segments, segment = {}, [], []
    for token in tokens:
        if token in {';', '&&', '||', '|', '&'}:
            segments.append(segment)
            segment = []
        else:
            segment.append(token)
    segments.append(segment)
    targets = []
    def expand(value):
        return re.sub(r'\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))',
                      lambda m: variables.get(m[1] or m[2], m[0]), value)
    for segment in segments:
        words, index = [], 0
        while index < len(segment):
            token = segment[index]
            if token in {'>', '>>', '>|'} and index + 1 < len(segment):
                targets.append((expand(segment[index+1]), cwd))
                index += 2
                continue
            if token in {'>&', '<&'} and index + 1 < len(segment):
                index += 2  # file descriptor duplication
                continue
            match = re.fullmatch(r'([A-Za-z_]\w*)=(.*)', token, re.S)
            if match and not words:
                variables[match[1]] = expand(match[2])
            else:
                words.append(expand(token))
            index += 1
        if not words:
            continue
        program = Path(words[0]).name
        args = words[1:]
        if program == 'cd' and args:
            cwd = (cwd / args[0]).expanduser().resolve()
            continue
        if program == 'env':
            while args and ('=' in args[0] or args[0].startswith('-')):
                args = args[1:]
            if not args:
                continue
            program, args = Path(args[0]).name, args[1:]
        paths = [a for a in args if not a.startswith('-')]
        if program in {'rm','mv','truncate','tee','chmod','chattr','unlink','shred','touch'}:
            targets.extend((a, cwd) for a in paths)
        elif program in {'cp','ln','install','rsync'} and paths:
            targets.append((paths[-1], cwd))
        elif program in {'sed','perl'} and any(a.startswith('-i') for a in args):
            targets.extend((a, cwd) for a in paths)
        elif program == 'git':
            if '-C' in args and args.index('-C') + 1 < len(args):
                cwd = (cwd / args[args.index('-C')+1]).resolve()
            if 'reset' in args and '--hard' in args:
                targets.append(('.', cwd))
            elif any(a in args for a in ('restore','checkout','rm','mv')):
                targets.extend((a, cwd) for a in paths)
        elif program in {'sh','bash','zsh'} and '-c' in args:
            pos = args.index('-c') + 1
            if pos < len(args):
                targets.extend(shell_write_targets(args[pos], cwd, depth+1))
        elif re.fullmatch(r'python(?:3(?:\.\d+)?)?|node|ruby', program):
            # Common inline writes are recognizable; arbitrary programs are not.
            # Never interpret the natural-language arguments to the OMC CLI.
            code = ' '.join(args)
            if re.search(r'write|unlink|remove|rename|rmtree|UPDATE|DELETE|open\([^)]*,\s*[\"\'][wax]', code):
                targets.extend((m[1], cwd) for m in re.finditer(r"['\"]([^'\"]+)['\"]", code))
    return targets


def record_lead(data: dict, session: Path) -> None:
    """Record changes in the hook-reported lead settings, never prompts or tool inputs."""
    model, effort = data.get("model"), (data.get("effort") or {}).get("level")
    if data.get("agent_id") or not isinstance(model, str) or not model:
        return
    current = session / "lead.json"
    previous = json.loads(current.read_text()) if current.is_file() else {}
    if (previous.get("model"), previous.get("effort")) == (model, effort):
        return
    row = {"model": model, "effort": effort, "at": time.time(), "hook": data.get("hook_event_name")}
    mod_transport.write_json(current, row)
    with (session / "lead-events.jsonl").open("a") as stream:
        stream.write(json.dumps(row) + "\n")


def blocking_supervision_wait(data: dict, session: Path) -> bool:
    """Intercept foreground sleep and polling idioms only while this lead owes supervision."""
    if data.get("tool_name") != "Bash":
        return False
    payload = data.get("tool_input", {})
    cmd = payload.get("command", "")
    if payload.get("run_in_background") or not isinstance(cmd, str):
        return False
    sleeps = re.findall(r"(?:^|[\n;&|]|\bdo\b|\bthen\b)\s*(?:/bin/)?sleep\s+(\d+(?:\.\d+)?)([smhd]?)\b", cmd)
    loop = re.search(r"\b(?:for|until|while)\b", cmd)
    if not (sleeps and (loop or any(unit in ("m", "h", "d") or float(n) >= 30 for n, unit in sleeps))
            or loop and "omc-build/jobs" in cmd):
        return False
    for path in (Path.home() / ".local/share/omc-build/jobs").glob("*/job.json"):
        job = json.loads(path.read_text())
        if job.get("session") != str(session):
            continue
        attempt = job.get("attempt", 1)
        directory = (path.parent if attempt == 1 else path.parent / "attempts" / f"{attempt:04d}") / "runner"
        if any((directory / f"{name}.json").is_file() for name in ("result", "recovered", "launch-error")):
            continue
        launch = directory / "launch.json"
        if launch.is_file() and json.loads(launch.read_text()).get("lead_checkpoints"):
            return True
    return False


def opus_edit(data: dict, directory: Path) -> dict:
    """Check the frozen assignment before a restricted Claude file write."""
    from build_steering import owned_file, read
    folder = directory.parents[2] if directory.parent.parent.name == "attempts" else directory.parent
    job, launch = read(folder / "job.json"), read(directory / "launch.json")
    if launch["runner"] != "claude" or Path(job["workspace"]).resolve() != Path(launch["workspace"]):
        return deny("No matching Opus assignment")
    workspace = Path(launch["workspace"]).resolve(strict=True)
    target = Path(job["workspace"]) / data["tool_input"]["file_path"]
    try:
        relative = target.relative_to(Path(job["workspace"]))
    except ValueError:
        relative = target.relative_to(workspace)
    if target.resolve() != workspace / relative or target.exists() and target.stat().st_nlink > 1:
        return deny("Use the original owned file, without a link")
    if launch["read_only"]:
        digest = job.get("critique", {}).get("renders", {}).get(str(relative))
        if (data.get("tool_name") != "Read" or not digest or
                hashlib.sha256(target.read_bytes()).hexdigest() != digest):
            return deny("Only the supplied renders can be reviewed")
        if data.get("hook_event_name") == "PostToolUse":
            mod_transport.write_json(directory / "viewed" / (relative.name + ".json"), {"sha256": digest})
        return {}
    if data.get("tool_name") not in {"Edit", "Write"}:
        return deny("No writable Opus assignment")
    scratch = read(directory / "scratch.json")["path"]
    if not owned_file(str(relative), [*job["scope"], scratch]):
        return deny("Only the assigned files and private scratch directory are writable")
    return {}


def main():
    if sys.argv[1:2] == ["--opus-worker"]:
        try:
            result = opus_edit(json.load(sys.stdin), Path(sys.argv[2]))
        except (OSError, ValueError, IndexError, TypeError, KeyError, RuntimeError):
            result = deny("Could not validate the Opus worker write against its assignment")
        print(json.dumps(result))
        return 0
    if os.environ.get('OMC_PAIR_ACTIVE') != '1':
        print('{}')
        return 0
    data = {}
    ledger = None
    try:
        data = json.load(sys.stdin)
        if not os.environ.get('OMC_TEAM_WORKER') and os.environ.get('OMC_MOD_SESSION'):
            session = Path(os.environ['OMC_MOD_SESSION'])
            try:
                record_lead(data, session)
            except (OSError, ValueError, AttributeError):
                pass  # A telemetry failure must never waive or block a permission check.
            if data.get('hook_event_name') == 'Stop' or data.get('tool_name') == 'mcp__omc__build':
                print('{}')
                return 0
            if blocking_supervision_wait(data, session):
                print(json.dumps(deny('Astra requires live supervision. Use mcp__omc__build operation=wait with '
                                      'request={} or omc build wait. Use status and steer on a checkpoint.')))
                return 0
        if os.environ.get('OMC_TEAM_WORKER'):
            limit = budget_limit_state()
            if limit and not budget_lifecycle_command(data):
                reason = ('OMC raw-token budget reached' if limit == 'hard' else 'OMC lead budget review required')
                print(json.dumps(deny(reason + '; checkpoint and pause the native step')))
                return 0
        # Use OMC's native state resolver, not an invented .git directory layout.
        from pair_runtime import Native
        leader = Path(os.environ.get('OMC_TEAM_LEADER_CWD') or os.environ.get('OMC_CAGE_LEADER') or data['cwd'])
        ledger = Native(leader).team_root('pair-ledger').parent.parent / 'pair-ledger'
        ledgers = {ledger}
        if os.environ.get('OMC_PAIR_JOURNAL'):
            ledgers.add(Path(os.environ['OMC_PAIR_JOURNAL']))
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
