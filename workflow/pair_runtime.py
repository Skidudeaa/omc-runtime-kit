#!/usr/bin/env python3
"""B workflow gate. Native OMC owns leases; this journal owns logical steps.

This is a cooperation boundary, not a sandbox against a malicious agent. Direct
Node calls and arbitrary edits bypass it. All B lifecycle commands use this gate.
"""
from __future__ import annotations

import argparse
import codex_cage
import tempfile
import tripwire
import process_observer
from workspace_preflight import require_workspace_trust, is_team_start
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import signal
import subprocess
import sys
import time
import uuid
from host_runtime import executable, linux_descendants
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

HERE = Path(__file__).resolve().parent
NODE = executable("node")
PROFILES = {"omc-pair": "medium", "omc-routine": "high", "omc-deep": "xhigh", "omc-review": "xhigh"}
IMPLEMENTATION_PROFILES = {"omc-pair", "omc-routine", "omc-deep"}
EFFORT_RANK = {"medium": 1, "high": 2, "xhigh": 3}
CLASSES = {"ambiguity", "context", "environment", "reasoning"}
ABIDE_TIMEOUT_SECONDS = 180
MAX_ACCEPTANCE_SECONDS = 3600
# Phases in which a bound worker holds (or may reclaim) its native claim.
LIVE_PHASES = {"claimed", "working", "awaiting_lead", "awaiting_ack", "held", "accepted", "released"}


def journal_root(native) -> Path:
    """One journal per session: OMC_PAIR_JOURNAL, else the legacy leader-derived path."""
    configured = os.environ.get("OMC_PAIR_JOURNAL")
    if configured:
        path = Path(configured)
        require(path.is_absolute() and path.name == "pair-ledger" and path.parent.name == "state",
                "OMC_PAIR_JOURNAL must be an absolute state/pair-ledger path")
        return path
    return native.team_root("pair-ledger").parent.parent / "pair-ledger"


def native_start_identity(pid):
    """The provider start identity in native's own format, without the platform prefix."""
    if sys.platform == "linux":
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
        except OSError:
            return None
        fields = stat[stat.rfind(")") + 2:].split()
        return fields[19] if len(fields) > 19 else None
    try:
        raw = subprocess.run(["/usr/sbin/sysctl", "-b", f"kern.proc.pid.{pid}"], capture_output=True, timeout=5).stdout
        if len(raw) >= 16:
            seconds = int.from_bytes(raw[:8], "little")
            if 946684800 <= seconds <= time.time() + 86400:
                return str(seconds)
    except (OSError, subprocess.SubprocessError):
        pass
    result = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True,
                            env={**os.environ, "LC_ALL": "C", "LANG": "C"})
    try:
        return str(int(time.mktime(time.strptime(result.stdout.strip(), "%a %b %d %H:%M:%S %Y"))))
    except ValueError:
        return None


def identity_alive(pid, recorded) -> bool:
    """True unless the recorded process is proven gone (exited or pid reused).

    Accepts native receipts (`linux:T`, bare Linux ticks, `darwin:S:U`). An
    unreadable or unknown format never proves death.
    """
    try:
        pid = int(pid)
        os.kill(pid, 0)
    except (TypeError, ValueError):
        return False
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    value = str(recorded or "")
    match = re.fullmatch(r"(?:linux:)?(\d+)", value) if sys.platform == "linux" else re.fullmatch(r"darwin:(\d+):\d+", value)
    if not match:
        return True
    observed = native_start_identity(pid)
    if observed is None:
        return True
    if sys.platform == "linux":
        return observed == match.group(1)
    return abs(int(observed) - int(match.group(1))) <= 1


def reasoning_escalation(previous: str, selected: str, failure_class: str) -> bool:
    return failure_class == "reasoning" and EFFORT_RANK[PROFILES[selected]] > EFFORT_RANK[PROFILES[previous]]



class GateError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise GateError(message)


def validate_review_result(value, commit):
    require(isinstance(value, dict) and set(value) == {'kind', 'reviewedCommit', 'verdict', 'summary'}, 'structured review result required')
    require(value['kind'] == 'omc-code-review' and value['reviewedCommit'] == commit, 'review result commit mismatch')
    require(value['verdict'] in {'approved', 'rejected'} and isinstance(value['summary'], str) and value['summary'].strip(), 'review verdict and summary required')
    return value


def abide_review_report(root, base, commit, task):
    """Abide's act/flag verdicts on base..commit, each with the rule text and source it quotes.

    Advisory reviewer input, never a gate. If Abide cannot produce a result, the returned
    report carries "error" so the reviewer knows the rules were not checked.
    """
    node, hook = codex_cage.abide_install(root)
    report = {'base': base, 'commit': commit}
    with tempfile.NamedTemporaryFile(suffix='.patch') as patch:
        patch.write(git(root, 'diff', '--no-color', base, commit))
        patch.flush()
        try:
            result = subprocess.run([str(node), str(hook.with_name('bin.js')), 'check', '--diff', patch.name,
                                     '--task', task, '--json'], cwd=root, capture_output=True, text=True,
                                    timeout=ABIDE_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            return {**report, 'error': f'abide check exceeded {ABIDE_TIMEOUT_SECONDS}s'}
    # Exit 1 means an act-band verdict, which is a finding rather than a failure.
    if result.returncode not in (0, 1) or not result.stdout.lstrip().startswith('{'):
        return {**report, 'error': (result.stderr or result.stdout).strip()[-2000:]}
    data = json.loads(result.stdout)
    rules = {}
    for rubric in (Path.home() / '.abide/global.json', root / '.abide/rubric.json'):
        if rubric.is_file():
            rules.update({rule['id']: rule for rule in json.loads(rubric.read_text())['rules']})
    findings = [{'phase': section['phase'], 'files': section['files'], 'rule': verdict['ruleId'],
                 'band': verdict['band'], 'probability': verdict['probability'],
                 'text': rules.get(verdict['ruleId'], {}).get('text'), 'source': rules.get(verdict['ruleId'], {}).get('source')}
                for section in data['sections'] for verdict in section['verdicts'] if verdict['band'] in ('act', 'flag')]
    return {**report, 'spendUsd': data['spendUsd'], 'findings': findings}


def stamp():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(value).hexdigest()


def run(argv, cwd, **kwargs):
    return subprocess.run(argv, cwd=cwd, check=True, capture_output=True, **kwargs)


def git(cwd, *args):
    return run(["git", *args], cwd).stdout


def safe_paths(paths):
    require(isinstance(paths, list) and paths, "nonempty relative file list required")
    require(all(isinstance(p, str) and p and not Path(p).is_absolute()
                and not {"..", ".git", ".omc"}.intersection(Path(p).parts) for p in paths),
            "paths must be repository-relative, excluding .git and .omc")
    require(all(str(Path(p)) != "." for p in paths), "name explicit files or directories")
    return sorted({str(Path(p)) for p in paths})


def file_hash(root, relative):
    path = root / relative
    require(path.resolve().is_relative_to(root.resolve()), "file escapes workspace")
    require(path.is_file() and not path.is_symlink(), f"missing or linked acceptance file: {relative}")
    return digest(path.read_bytes())


def process_identity(pid):
    if sys.platform == "linux" and not os.environ.get("OMC_TEAM_WORKER"):
        return process_observer.identity(pid)
    observed = process_observer.request("identity", pid=pid)
    if observed is not None:
        return observed["data"]
    if sys.platform == "linux":
        return process_observer.identity(pid)
    result = subprocess.run(["ps", "-p", str(pid), "-o", "lstart="], capture_output=True, text=True)
    require(result.returncode in (0, 1), "process identity unavailable")
    return result.stdout.strip() if result.returncode == 0 else None


def caller_identity():
    observed = process_observer.request("caller")
    return observed["data"] if observed is not None else {"pid": os.getpid(), "started": process_identity(os.getpid())}


def descendant(pid, ancestor):
    observed = process_observer.request("descendant", pid=pid, root=ancestor)
    if observed is not None:
        return observed["data"]
    for _ in range(64):
        if pid == ancestor:
            return True
        if pid <= 1:
            return False
        result = subprocess.run(["ps", "-p", str(pid), "-o", "ppid="], capture_output=True, text=True)
        if result.returncode:
            return False
        pid = int(result.stdout.strip())
    return False


def changed_files(root):
    values = git(root, "diff", "HEAD", "--name-only", "-z") + git(root, "ls-files", "--others", "--exclude-standard", "-z")
    return {os.fsdecode(n) for n in values.split(b"\0") if n and Path(os.fsdecode(n)).parts[0] not in {".omc", ".git"}}


def tree_hash(root):
    """Actual contents, HEAD and modes, including nonignored untracked files."""
    gitlinks = {}
    for entry in git(root, "ls-files", "--stage", "-z").split(b"\0"):
        if not entry:
            continue
        metadata, name = entry.split(b"\t", 1)
        mode, oid, stage = metadata.split()
        if mode == b"160000":
            require(stage == b"0", f"unmerged gitlink: {os.fsdecode(name)}")
            gitlinks[os.fsdecode(name)] = oid
    names = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split(b"\0")
    hashes = []
    for name in sorted(set(n for n in names if n)):
        relative = os.fsdecode(name)
        if Path(relative).parts[0] in {".omc", ".git"}:
            continue
        p = root / relative
        if p.is_symlink():
            value = b"link:" + os.fsencode(os.readlink(p))
        elif p.is_file():
            value = str(p.stat().st_mode).encode() + b":" + p.read_bytes()
        elif not p.exists():
            value = b"deleted"
        elif relative in gitlinks and p.is_dir():
            if (p / ".git").exists():
                require(Path(os.fsdecode(git(p, "rev-parse", "--show-toplevel")).strip()).resolve() == p.resolve(),
                        f"gitlink does not own its checkout: {relative}")
                value = b"checkout:" + tree_hash(p).encode()
            else:
                require(not any(p.iterdir()), f"gitlink has files without checkout metadata: {relative}")
                value = b"uninitialized"
        else:
            raise GateError(f"unsupported acceptance input: {relative}")
        if relative in gitlinks:
            value = b"gitlink:" + gitlinks[relative] + b":" + value
        hashes.append([relative, digest(value)])
    return digest(git(root, "rev-parse", "HEAD") + json.dumps(hashes).encode())


class Native:
    def __init__(self, leader, candidate=HERE):
        self.leader = Path(leader).resolve()
        self.candidate = Path(candidate)

    def team_root(self, team, leader=None):
        """Native team state root. Teams launched from another workspace carry their own leader."""
        if isinstance(team, dict):
            if team.get("team_state_root"):
                return Path(team["team_state_root"])
            leader, team = team.get("leader"), team["team"]
        require(bool(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,29}", team)), "invalid team name")
        leader = Path(leader or self.leader)
        script = "const {teamStateRoot}=await import(process.argv[1]);process.stdout.write(teamStateRoot(process.argv[2],process.argv[3]));"
        return Path(run([NODE, "--input-type=module", "-e", script,
                         (self.candidate / "dist/team/state-paths.js").as_uri(), str(leader), team],
                        leader, text=True).stdout).resolve()

    def api(self, op, args, cwd=None, timeout=45):
        result = run([NODE, str(self.candidate / "bridge/cli.cjs"), "team", "api", op,
                      "--input", json.dumps(args), "--json"], Path(cwd or self.leader), text=True, timeout=timeout)
        value = json.loads(result.stdout)
        require(value.get("ok") is True, f"native {op}: {value.get('error')}")
        data = value["data"]
        require(data.get("ok") is not False, f"native {op}: {data}")
        return data

    def preflight(self, workspace):
        return {**require_workspace_trust(workspace), **process_observer.require_ready()}

    def task(self, binding):
        return self.api("read-task", {"team_name": binding["team"], "task_id": binding["task"]},
                        cwd=binding.get("leader"))["task"]

    def bindable(self, binding) -> None:
        config = json.loads((self.team_root(binding) / "config.json").read_text())
        require(config.get("lifecycle_state") not in {"shutting_down", "stopped"},
                "team is shutting down or stopped; preserve its recovery evidence")

        if binding.get('kind') == 'review':
            worker = next((w for w in config['workers'] if w['name'] == binding['worker']), {})
            require(worker.get('role') == 'code-reviewer', 'review binding requires a code-reviewer worker')
            task = self.task(binding)
            require(task.get('role') == 'code-reviewer' and task.get('requires_code_change') is False, 'review task must be code-reviewer with requires_code_change=false')

    def cleanup_required(self, team: str, journal=None) -> dict:
        """Inspect bindings while serializing with in-flight bind commits."""
        root = self.team_root(team)
        path = Path(journal) / "steps.sqlite3" if journal else root.parent.parent / "pair-ledger/steps.sqlite3"
        if not path.exists():
            return {"preserve": False, "steps": []}
        require(not any(p.is_symlink() for p in (path, *path.parents)), "ledger path is symlinked")
        # No data is written. Wait for in-flight bind; its lifecycle check runs
        # in the same transaction. The native stopped fence rejects later binds.
        db = sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=15, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            steps = [json.loads(row[0]) for row in db.execute("SELECT body FROM steps")]
            bound = [s for s in steps if s.get("binding", {}).get("team") == team]
            config = json.loads((root / "config.json").read_text()) if bound else {}
            held = [s["work_id"] for s in bound
                    if config.get("lifecycle_state") != "stopped" or s["phase"] not in {"failed", "completed"}]
            return {"preserve": bool(held), "steps": held}
        finally:
            db.close()

    def startup_failure(self, binding):
        directory = self.team_root(binding) / "workers" / binding["worker"] / "launch-attempts"
        require(directory.is_dir(), "native startup evidence is missing; preserve the original journal and stop for recovery review; do not rename/reset it or invent a replacement claim")
        pointer = directory / "current.json"
        if pointer.is_file():
            attempt = json.loads(pointer.read_text())["attempt_id"]
        else:
            # Native retirement removes current.json before the lead records
            # the failure. Accept only an unambiguous, retired launch; never
            # infer the newest attempt from timestamps or fabricate a pointer.
            attempts = [p for p in directory.iterdir() if p.is_dir()]
            require(len(attempts) == 1, "retired launch is ambiguous; preserve native evidence")
            attempt = attempts[0].name
            retired = json.loads((attempts[0] / "decision.json.retired").read_text())
            require(retired.get("attempt_id") == attempt and retired.get("team_name") == binding["team"]
                    and retired.get("worker_name") == binding["worker"], "retired launch identity mismatch")
        require(bool(re.fullmatch(r"[A-Za-z0-9_-]+", attempt)), "invalid launch attempt")
        started = json.loads((directory / attempt / "provider-started.json").read_text())
        # Native writes `.terminal` for observed exits and `.termination-complete`
        # for forced stops; either proves cleanup only for this exact launch.
        receipts = [json.loads(p.read_text()) for suffix in ("terminal", "termination-complete")
                    for p in [directory / attempt / f"provider-started.json.{suffix}"] if p.is_file()]
        identity = ("attempt_id", "nonce", "team_name", "worker_name", "pid", "process_start_identity")
        matching = [r for r in receipts if r.get("cleanup_verified") is True and r.get("attempt_id") == attempt
                    and all(r.get(k) == started.get(k) for k in identity if k in started)]
        require(bool(matching) and process_identity(int(started["pid"])) is None, "startup process termination is not proven")
        return {"pid": started["pid"], "started": "terminated-launch:" + attempt, "launch_attempt": attempt, "effort": None, "terminal": matching[0]}

    def scaffolding(self, binding):
        backup = self.team_root(binding) / "workers" / binding["worker"] / "worktree-root-agents.json"
        if not backup.is_file():
            return {}
        data = json.loads(backup.read_text())
        require(Path(data["worktreePath"]).resolve() == Path(binding["workspace"]), "native worktree overlay belongs to a different workspace")
        expected = digest(data["installedContent"].encode())
        require(file_hash(Path(binding["workspace"]), "AGENTS.md") == expected, "native worktree overlay changed")
        return {"AGENTS.md": expected}

    def process(self, binding):
        directory = self.team_root(binding) / "workers" / binding["worker"] / "launch-attempts"
        current = json.loads((directory / "current.json").read_text())
        attempt = current["attempt_id"]
        require(bool(re.fullmatch(r"[A-Za-z0-9_-]+", attempt)), "invalid launch attempt")
        started = json.loads((directory / attempt / "provider-started.json").read_text())
        root = int(started["pid"])
        if sys.platform == "darwin":
            # Native provider-started identifies the containment supervisor,
            # not necessarily the actual Codex child. The kit shim works in
            # seatbelt, where setuid /bin/ps is unavailable.
            helper = Path.home() / ".local/omc-worker-bin/ps"
            inspection = ([str(helper), "--omc-ancestors", str(os.getpid()), str(root)]
                          if os.environ.get("OMC_TEAM_WORKER") else [str(helper), "--omc-descendants", str(root)])
            processes = json.loads(run(inspection, self.leader, text=True).stdout)
        else:
            observed = process_observer.request("descendants", root=root)
            processes = observed["data"] if observed is not None else [{**row, "started": process_identity(row["pid"])}
                         for row in linux_descendants(root)]
        matches = []
        for process in processes:
            argv = process["argv"]
            if not argv or Path(argv[0]).name != "codex":
                continue
            efforts = re.findall(r'model_reasoning_effort=["\x27]?(medium|high|xhigh|max)\b', " ".join(argv))
            if efforts == [PROFILES[binding["profile"]]]:
                matches.append(process)
        require(len(matches) == 1, "effective worker effort unavailable, ambiguous or mismatched")
        process = matches[0]
        return {"pid": process["pid"], "started": process["started"], "launch_attempt": attempt,
                "supervisor_pid": root, "effort": PROFILES[binding["profile"]]}

    def stopped(self, process):
        if process.get("native_identity"):
            return not identity_alive(process["pid"], process["started"])
        return process_identity(process["pid"]) != process["started"]

    def orphan_proof(self, binding):
        """Prove both the runtime owner and this binding's provider are gone, by process identity."""
        root = self.team_root(binding)
        epochs = root / "recovery/owner-epochs"
        numbers = sorted((int(p.stem) for p in epochs.glob("*.json") if re.fullmatch(r"[1-9]\d*", p.stem)), reverse=True)
        require(numbers, "runtime owner identity is unavailable; cannot prove the owner is dead")
        owner = json.loads((epochs / f"{numbers[0]}.json").read_text())
        require(isinstance(owner.get("pid"), int) and owner.get("process_started_at"), "invalid runtime owner record")
        require(not identity_alive(owner["pid"], owner["process_started_at"]), "runtime owner is still alive; use recover-worker")
        directory = root / "workers" / binding["worker"] / "launch-attempts"
        attempt = json.loads((directory / "current.json").read_text())["attempt_id"]
        require(bool(re.fullmatch(r"[A-Za-z0-9_-]+", attempt)), "invalid launch attempt")
        started = json.loads((directory / attempt / "provider-started.json").read_text())
        require(not identity_alive(started.get("pid"), started.get("process_start_identity")), "worker provider is still alive")
        return {"owner": {k: owner.get(k) for k in ("epoch", "pid", "process_started_at")},
                "process": {"pid": started["pid"], "started": started["process_start_identity"], "native_identity": True,
                            "launch_attempt": attempt, "effort": None}}

    def closed_attempt(self, s):
        """Verify the exact failed task and launch, including archived shutdowns."""
        b, process = s['binding'], s['process']
        require(self.stopped(process), 'old worker is still live')
        root = self.team_root(b)
        roots = [root] if root.exists() else sorted((root.parent.parent / 'team-archive').glob(b['team'] + '-*'))
        proofs = []
        for folder in roots:
            def read(relative):
                path = folder / relative
                require(not any(p.is_symlink() for p in (path, *path.parents)), 'closure evidence is symlinked')
                return json.loads(path.read_text())
            if folder != root:
                archived = read('archived.json')
                require(archived.get('team') == b['team'] and archived.get('source') == str(root),
                        'archive belongs to a different team root')
            config = read('config.json')
            task = read(f'tasks/task-{b["task"]}.json')
            require(config.get('lifecycle_state') == 'stopped', 'native shutdown is not complete')
            require(task.get('id') == b['task'] and task.get('owner') == b['worker']
                    and task.get('status') == 'failed' and not task.get('claim'), 'native failed claim is not closed')
            terminal = json.loads(task.get('error', '{}'))
            require(terminal.get('work_id') == s['work_id'] and terminal.get('attempt') == s['attempt']
                    and terminal.get('evidence') == s['checkpoint'], 'native terminal evidence differs')
            attempt = process.get('launch_attempt', '')
            require(bool(re.fullmatch(r'[A-Za-z0-9_-]+', attempt)), 'missing launch identity')
            relative = f'workers/{b["worker"]}/launch-attempts/{attempt}/provider-started.json'
            started = read(relative)
            require(started.get('attempt_id') == attempt and started.get('team_name') == b['team']
                    and started.get('worker_name') == b['worker']
                    and started.get('pid') == process.get('supervisor_pid'), 'launch identity differs')
            receipts = [read(relative + '.' + suffix) for suffix in ('terminal', 'termination-complete')
                        if (folder / (relative + '.' + suffix)).exists()]
            keys = ('attempt_id', 'nonce', 'team_name', 'worker_name', 'pid', 'process_start_identity')
            matching = [r for r in receipts if r.get('cleanup_verified') is True
                        and all(r.get(k) == started.get(k) for k in keys)]
            require(matching and process_identity(started['pid']) != started.get('process_start_identity'),
                    'provider termination is not proven')
            proofs.append({'root': str(folder), 'task': task, 'termination': matching[0]})
        require(proofs, 'native closure evidence is missing; preserve the journal')
        return proofs


class Ledger:
    def __init__(self, root, native):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        # A lead may register work in a separate baseline clone. Remember the
        # journal through native resolution instead of guessing it from hook cwd.
        index = os.environ.get('OMC_CAGE_LEDGER_INDEX')
        if index and not os.environ.get('OMC_TEAM_WORKER'):
            index_path = Path(index)
            require(index_path.is_absolute() and not index_path.is_symlink(), 'invalid cage journal index')
            index_path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps(str(self.root.resolve())) + '\n'
            prior = index_path.read_text().splitlines() if index_path.exists() else []
            if line.strip() not in prior:
                fd = os.open(index_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
                try:
                    os.write(fd, line.encode())
                finally:
                    os.close(fd)
        self.native = native
        self.db = sqlite3.connect(self.root / "steps.sqlite3", timeout=10, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS steps (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, work_id TEXT, revision INTEGER, at TEXT, operation TEXT, body TEXT);
        CREATE TABLE IF NOT EXISTS bindings (team TEXT, task TEXT, work_id TEXT, PRIMARY KEY(team,task));
        CREATE INDEX IF NOT EXISTS events_work_seq ON events(work_id, seq);
        """)

    @contextmanager
    def transaction(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def read(self, work_id):
        row = self.db.execute("SELECT body FROM steps WHERE id=?", (work_id,)).fetchone()
        require(row is not None, "unknown work_id")
        return json.loads(row[0])

    def all(self):
        return [json.loads(row[0]) for row in self.db.execute("SELECT body FROM steps ORDER BY id")]

    def save(self, s, op):
        s["revision"] += 1
        s["updated_at"] = stamp()
        body = json.dumps(s, sort_keys=True)
        self.db.execute("INSERT INTO steps VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,body=excluded.body",
                        (s["work_id"], s["revision"], body))
        self.db.execute("INSERT INTO events(work_id,revision,at,operation,body) VALUES(?,?,?,?,?)",
                        (s["work_id"], s["revision"], s["updated_at"], op, body))
        return s

    def actor(self, s=None, leader=False):
        identity = os.environ.get("OMC_TEAM_WORKER", "")
        if leader:
            require(not identity, "leader operation cannot be performed by a worker")
        else:
            b = s["binding"]
            require(identity == f'{b["team"]}/{b["worker"]}', "operation requires the bound worker identity")

    def current(self, s):
        task = self.native.task(s["binding"])
        claim = task.get("claim") or {}
        require(task["status"] == "in_progress" and claim.get("owner") == s["binding"]["worker"], "native claim not active")
        require(digest(claim.get("token", "").encode()) == s.get("claim", {}).get("token_hash"), "stale claim generation; reconcile/reclaim first")
        require(datetime.fromisoformat(claim["leased_until"].replace("Z", "+00:00")) > datetime.now(timezone.utc), "native claim expired; use recovery")
        return task

    def require_attempt(self, s):
        # Historical trials keep their original budget. New mandates carry an
        # explicit limit or no numerical cap; every retry still needs a lead decision.
        limit = s['contract'].get('attempt_limit', 2)
        # A provider crash or dead runtime owner is not a failed attempt at the work:
        # those generations stay in history but do not consume the budget.
        used = s['attempt'] - s.get('crash_recoveries', 0)
        require(limit is None or used < limit, 'attempt budget exhausted')

    def workspace(self, s):
        return Path(s.get("binding", {}).get("workspace", s["contract"]["workspace"]))

    def contract_ok(self, s):
        root = self.workspace(s)
        if s['contract'].get('kind') == 'review':
            require(git(root, 'rev-parse', 'HEAD').decode().strip() == s['contract']['reviewed_commit'], 'review commit changed')
        require(all(any(p == scope or p.startswith(scope + "/") for scope in s["contract"]["scope"])
                    for p in (changed_files(root) | {os.fsdecode(n) for n in git(root, "diff", s["contract"]["baseline"], "HEAD", "--name-only", "-z").split(b"\0") if n}) - set(s.get("scaffolding", {}))), "workspace changes exceed registered scope")
        require(all(file_hash(root, p) == h for p,h in s.get("scaffolding", {}).items()), "native worktree scaffolding changed")
        require(all(file_hash(root, p) == h for p, h in s["contract"]["acceptance_hashes"].items()),
                "fixed acceptance changed; restore it before checking or completing")

        try:
            tripwire.verify(root, s['contract'].get('tripwire'))
        except (OSError, ValueError) as error:
            raise GateError(str(error)) from error

    def checkpoint(self, s, label):
        root = self.workspace(s)
        folder = self.root / "evidence" / s["work_id"] / uuid.uuid4().hex
        folder.mkdir(parents=True)
        (folder / "tracked.patch").write_bytes(git(root, "diff", "HEAD", "--binary"))
        (folder / "status.txt").write_bytes(git(root, "status", "--porcelain=v1"))
        # Preserve new source files too; git diff alone drops these.
        for name in git(root, "ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
            if not name:
                continue
            p = root / os.fsdecode(name)
            if Path(os.fsdecode(name)).parts[0] in {".omc", ".git"}:
                continue
            require(p.is_file() and not p.is_symlink(), "checkpoint cannot retain nonregular untracked file")
            dest = folder / "untracked" / os.fsdecode(name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(p.read_bytes())
        (folder / "record.json").write_text(json.dumps({"label": label, "step": s,
            "head": git(root, 'rev-parse', 'HEAD').decode().strip()}, indent=2))
        return str(folder)

    def amend_contract(self, s, args):
        self.actor(leader=True)
        require(s['contract'].get('kind') != 'review', 'read-only reviews do not amend implementation acceptance')
        require(s['phase'] == 'failed', 'contract correction requires a failed, closed attempt')
        require(s.get('failure', {}).get('class') == 'ambiguity', 'amendment requires an acceptance ambiguity')
        require(args.get('reason') and args.get('rollback'), 'reviewed correction reason and rollback required')
        old = s['contract']
        checkpoint = Path(s['checkpoint'])
        require(checkpoint.resolve().is_relative_to((self.root / 'evidence' / s['work_id']).resolve()),
                'checkpoint is outside this journal')
        require(not any(p.is_symlink() for p in (checkpoint, *checkpoint.parents))
                and not any(p.is_symlink() for p in checkpoint.rglob('*')), 'checkpoint is symlinked')
        record = json.loads((checkpoint / 'record.json').read_text())
        require(record.get('label') == 'fail' and record.get('step', {}).get('contract') == old
                and record['step'].get('binding') == s['binding']
                and record['step'].get('attempt') == s['attempt'], 'failure checkpoint differs')
        require(record.get('head'), 'checkpoint has no saved HEAD; preserve historical evidence')
        implemented = (old.get('execution_mode') == 'autonomous'
                       or bool((checkpoint / 'tracked.patch').read_bytes()) or record['head'] != old['baseline'])
        for path in (checkpoint / 'untracked').rglob('*'):
            if path.is_file():
                name = str(path.relative_to(checkpoint / 'untracked'))
                implemented |= digest(path.read_bytes()) != s.get('scaffolding', {}).get(name)
        # Prior execution authority requires independent correction review.
        for row in self.db.execute('SELECT body FROM events WHERE work_id=?', (s['work_id'],)):
            past = json.loads(row[0])
            if (past.get('decision') or {}).get('decision') in {'continue', 'revise', 'finish'} or past.get('proof'):
                implemented = True
        closure = self.native.closed_attempt(s)
        root = Path(args.get('workspace') or old['workspace']).resolve(strict=True)
        require(git(root, 'rev-parse', '--show-toplevel').decode().strip() == str(root), 'workspace must be Git root')
        require(git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir').decode().strip() == old['repository'],
                'corrected baseline is outside the original repository')
        require(not changed_files(root), 'commit the correction on a clean baseline first')
        baseline = git(root, 'rev-parse', 'HEAD').decode().strip()
        require(args.get('baseline') == baseline, 'reviewed baseline differs from HEAD')
        git(root, 'merge-base', '--is-ancestor', old['baseline'], baseline)
        changes = {os.fsdecode(p) for p in git(root, 'diff', '--name-only', '-z', old['baseline'], baseline).split(b'\0') if p}
        require(changes and changes <= set(old['acceptance_hashes']), 'correction must change only pinned acceptance files')
        hashes = {p: file_hash(root, p) for p in old['acceptance_hashes']}
        for path, expected in old['acceptance_hashes'].items():
            require(digest(git(root, 'show', old['baseline'] + ':' + path)) == expected, 'original acceptance provenance differs')
        review_evidence = None
        if implemented or s.get('amendments') or s['attempt'] != 1:
            require(args.get('review_work_id'), 'implemented or repeated correction requires independent review_work_id')
            review = self.read(args['review_work_id'])
            require(review['phase'] == 'completed' and review['contract'].get('kind') == 'review', 'correction review is not completed')
            require(review['contract']['repository'] == old['repository'] and review['contract']['reviewed_commit'] == baseline,
                    'correction review must cover the exact corrected baseline in this repository')
            result = validate_review_result(review.get('review_result'), baseline)
            require(result['verdict'] == 'approved' and (review.get('proof') or {}).get('ok') is True,
                    'correction review did not approve')
            require(review['proof'].get('review_result_digest') == digest(json.dumps(result, sort_keys=True).encode()),
                    'correction review verdict changed')
            require(review['binding']['team'] != s['binding']['team'] and review['process'] != s['process'],
                    'correction requires an independent reviewer launch')
            require(args.get('evidence'), 'correction needs the concrete false-positive or missing-behavior evidence')
            review_evidence = {k: review[k] for k in ('work_id', 'revision', 'binding', 'process', 'proof', 'review_result')}
        amendment = {'at': stamp(), 'reason': args['reason'], 'evidence': args.get('evidence'), 'previous_contract': old,
                     'checkpoint': str(checkpoint), 'closure': closure, 'baseline': baseline, 'review': review_evidence}
        s['amendments'] = [*s.get('amendments', []), amendment]
        s['contract'] = {**old, 'workspace': str(root), 'baseline': baseline, 'acceptance_hashes': hashes, 'rollback': args['rollback']}
        if old.get('tripwire'):
            updated = dict(old['tripwire'])
            updated['protected_hashes'] = {**updated['protected_hashes'], **hashes}
            tripwire.verify(root, updated)
            snapshot = self.root / 'evidence' / s['work_id'] / ('contract-' + uuid.uuid4().hex)
            for name in updated['protected_hashes']:
                target = snapshot / 'inputs' / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((root / name).read_bytes())
            updated['snapshot'] = str(snapshot)
            s['contract']['tripwire'] = updated
            (snapshot / 'contract.json').write_text(json.dumps(s['contract'], indent=2) + '\n')
        s.update(proof=None, request=None, decision=None)
        # Keep failed phase, binding, failure, attempt and every event. Normal
        # replacement binding consumes the next attempt under the retained limit.

    def amend_live(self, s, args):
        """Acceptance-only correction under a live claim: same worker, claim and attempt.

        The corrected commit must descend from the registered baseline and change only
        pinned acceptance files. The bound worktree moves to it, keeping the worker's edits.
        """
        self.actor(leader=True)
        require(s['contract'].get('kind') != 'review', 'read-only reviews do not amend implementation acceptance')
        require(s['phase'] in LIVE_PHASES, 'live amendment requires a bound, claimed worker; use amend-contract after failure')
        require(args.get('reason') and args.get('evidence'), 'amendment reason and concrete evidence required')
        old = s['contract']
        root = Path(args.get('workspace') or old['workspace']).resolve(strict=True)
        require(git(root, 'rev-parse', '--show-toplevel').decode().strip() == str(root), 'workspace must be Git root')
        require(git(root, 'rev-parse', '--path-format=absolute', '--git-common-dir').decode().strip() == old['repository'],
                'corrected baseline is outside the original repository')
        baseline = git(root, 'rev-parse', 'HEAD').decode().strip()
        require(args.get('baseline') == baseline, 'reviewed baseline differs from HEAD')
        git(root, 'merge-base', '--is-ancestor', old['baseline'], baseline)
        changes = {os.fsdecode(p) for p in git(root, 'diff', '--name-only', '-z', old['baseline'], baseline).split(b'\0') if p}
        require(changes and changes <= set(old['acceptance_hashes']), 'correction must change only pinned acceptance files')
        for path, expected in old['acceptance_hashes'].items():
            require(digest(git(root, 'show', old['baseline'] + ':' + path)) == expected, 'original acceptance provenance differs')
        review_evidence = None
        if args.get('review_work_id'):
            review = self.read(args['review_work_id'])
            require(review['phase'] == 'completed' and review['contract'].get('kind') == 'review'
                    and review['contract']['reviewed_commit'] == baseline, 'correction review must cover the corrected baseline')
            result = validate_review_result(review.get('review_result'), baseline)
            require(result['verdict'] == 'approved', 'correction review did not approve')
            review_evidence = {k: review[k] for k in ('work_id', 'revision', 'binding', 'review_result')}
        worker = Path(s['binding']['workspace'])
        require(git(worker, 'rev-parse', 'HEAD').decode().strip() == old['baseline'], 'worker HEAD moved; amend after failure instead')
        checkpoint = self.checkpoint(s, 'amend-live')
        # Keep the worker's edits: move HEAD/index to the correction, then take only
        # the corrected acceptance bytes into its worktree.
        git(worker, 'reset', '-q', '--mixed', baseline)
        git(worker, 'checkout', baseline, '--', *sorted(changes))
        hashes = {p: file_hash(root, p) for p in old['acceptance_hashes']}
        require(all(file_hash(worker, p) == h for p, h in hashes.items()), 'corrected acceptance did not reach the worker')
        s['amendments'] = [*s.get('amendments', []), {'at': stamp(), 'live': True, 'reason': args['reason'],
            'evidence': args['evidence'], 'previous_contract': old, 'checkpoint': checkpoint, 'baseline': baseline,
            'review': review_evidence, 'preflight': args.get('preflight')}]
        s['contract'] = {**old, 'workspace': str(root), 'baseline': baseline, 'acceptance_hashes': hashes,
                         'rollback': args.get('rollback') or old['rollback']}
        if old.get('tripwire'):
            updated = dict(old['tripwire'])
            updated['protected_hashes'] = {**updated['protected_hashes'], **hashes}
            tripwire.verify(root, updated)
            snapshot = self.root / 'evidence' / s['work_id'] / ('contract-' + uuid.uuid4().hex)
            for name in updated['protected_hashes']:
                target = snapshot / 'inputs' / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((root / name).read_bytes())
            updated['snapshot'] = str(snapshot)
            s['contract']['tripwire'] = updated
            (snapshot / 'contract.json').write_text(json.dumps(s['contract'], indent=2) + '\n')
        s.update(proof=None, needs_retry=False)

    def register(self, args):
        self.actor(leader=True)
        work_id = args["work_id"]
        require(bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", work_id)), "invalid work_id")
        root = Path(args["workspace"]).resolve(strict=True)
        require(git(root, "rev-parse", "--show-toplevel").decode().strip() == str(root), "workspace must be Git root")
        self.native.preflight(root)
        kind = args.get('kind', 'implementation')
        require(kind in {'implementation', 'review'}, 'unsupported step kind')
        reviewing = kind == 'review'
        if reviewing:
            require(not args.get('scope') and not args.get('acceptance_files') and not args.get('acceptance_argv') and not args.get('falsifiers'), 'review is read-only; do not provide fake acceptance or writable scope')
            require(args.get('reviewed_commit') == git(root, 'rev-parse', 'HEAD').decode().strip(), 'review requires the exact checked-out commit')
            scope, files, argv = [], [], []
        else:
            scope = safe_paths(args['scope'])
            files = safe_paths(args['acceptance_files'])
            argv = args['acceptance_argv']
            require(isinstance(argv, list) and argv and all(isinstance(a, str) and a for a in argv), 'acceptance_argv must be a nonempty argv array')
        require(not changed_files(root), "register from a clean isolated baseline")
        require(args.get("brief") and args.get("rollback"), "brief and rollback procedure required")
        require(args.get("external_effects") == [], "this gate supports repository-only reversible steps; external effects require a separate workflow")
        contract = {k: args[k] for k in ("brief", "rollback", "external_effects")}
        mode = args.get('execution_mode', 'autonomous')
        require(mode in {'autonomous', 'consult-first'}, 'unsupported execution_mode')
        limit = args.get('attempt_limit')
        require(limit is None or (type(limit) is int and limit >= 1), 'attempt_limit must be a positive integer or null')
        objective = args.get('objective', args['brief'])
        require(isinstance(objective, str) and bool(objective.strip()), 'objective must be nonempty text')
        contract.update(execution_mode=mode, attempt_limit=limit, objective=objective)
        contract.update(kind=kind, acceptance_argv=argv)
        contract.update(workspace=str(root), scope=scope, baseline=git(root, "rev-parse", "HEAD").decode().strip(),
                        repository=git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip(),
                        acceptance_hashes={p: file_hash(root, p) for p in files}, timeout_seconds=int(args.get("timeout_seconds", 300)))
        require(1 <= contract["timeout_seconds"] <= MAX_ACCEPTANCE_SECONDS,
                f"acceptance timeout must be 1..{MAX_ACCEPTANCE_SECONDS} seconds; {contract['timeout_seconds']} is not clamped")
        abide_report = None
        if reviewing:
            contract['reviewed_commit'] = args['reviewed_commit']
            if codex_cage.abide_install(root) is not None:
                base = args.get('review_base')
                require(isinstance(base, str) and bool(re.fullmatch(r'[0-9a-f]{40}', base)),
                        'Abide is enabled for this repository; review_base must be the full SHA the reviewed change is based on')
                require(subprocess.run(['git', 'merge-base', '--is-ancestor', base, args['reviewed_commit']], cwd=root).returncode == 0,
                        'review_base must be an ancestor of reviewed_commit')
                abide_report = abide_review_report(root, base, args['reviewed_commit'], objective)
        else:
            contract['tripwire'] = tripwire.prepare(root, files, argv, args.get('falsifiers', []), args['brief'])
            skip_reason = args.get('harness_probe_skip_reason')
            require(skip_reason is None or (isinstance(skip_reason, str) and skip_reason.strip()),
                    'harness_probe_skip_reason must explain why baseline setup cannot pass')
            if skip_reason:
                contract['harness_probe_skip_reason'] = skip_reason
            else:
                for check in contract['tripwire']['checks']:
                    tripwire.probe_pytest_harness(check, root)
            require(not changed_files(root), 'acceptance harness probe changed the registration workspace')
        import koth
        with koth.scope_catalog(), self.transaction():
            koth.register_ordinary_journal(self.root)
            koth.reserved_scope(contract["repository"], scope)
            require(not self.db.execute("SELECT 1 FROM steps WHERE id=?", (work_id,)).fetchone(), "work_id already exists; resume its journal")
            for other in self.all():
                if (other["phase"] == "completed" or other.get("cancelled")
                        or other["contract"]["repository"] != contract["repository"]):
                    continue
                require(not any(a == b or a.startswith(b + "/") or b.startswith(a + "/") for a in scope for b in other["contract"]["scope"]), "scope overlaps existing logical work; resume that work_id")
            snapshot = self.root / 'evidence' / work_id / ('contract-' + uuid.uuid4().hex)
            snapshot.mkdir(parents=True)
            for name in contract.get('tripwire', {}).get('protected_hashes', {}):
                target = snapshot / 'inputs' / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((root / name).read_bytes())
            if abide_report is not None:
                (snapshot / 'abide-check.json').write_text(json.dumps(abide_report, indent=2) + '\n')
                contract['abide_report'] = str(snapshot / 'abide-check.json')
            (snapshot / 'contract.json').write_text(json.dumps(contract, indent=2) + '\n')
            contract['snapshot'] = str(snapshot)
            if 'tripwire' in contract:
                contract['tripwire']['snapshot'] = str(snapshot)
            s = {"work_id": work_id, "revision": 0, "contract": contract, "phase": "registered", "attempt": 0, "history": []}
            return self.save(s, "register")

    def execute(self, op, args):
        if op == "register":
            return self.register(args)
        if op == "status":
            return self.read(args["work_id"]) if args.get("work_id") else self.all()
        native_intent = None
        check = False
        with self.transaction():
            s = self.read(args["work_id"])
            require(args.get("revision") == s["revision"], f'stale revision; read status (current {s["revision"]})')
            require(not s.get("pending") or op in {"reconcile", "cancel-check"}, "native transition/check uncertain; reconcile before proceeding")
            if op == 'amend-contract':
                self.amend_contract(s, args)
            elif op == "bind":
                self.actor(leader=True)
                require(s["phase"] in {"registered", "failed"}, "step already bound or completed")
                require(not s.get("cancelled"), "step was cancelled")
                self.require_attempt(s)
                if s["phase"] == "failed":
                    require(s.get("process") and self.native.stopped(s["process"]), "old worker still live or identity unknown")
                    require(args.get("recovery"), "rollback or retained-partial-change evidence required")
                    s["history"].append({k: s.get(k) for k in ("binding", "claim", "process", "failure", "checkpoint", "attempt")})
                profile = args["profile"]
                require(profile in ({'omc-review'} if s['contract'].get('kind') == 'review' else IMPLEMENTATION_PROFILES), 'profile must match review or implementation kind')
                if s["attempt"] and profile != s["binding"]["profile"]:
                    require(reasoning_escalation(s["binding"]["profile"], profile, s["failure"]["class"]), "only reasoning failures justify raising effort")
                workspace = Path(args["workspace"]).resolve(strict=True)
                self.native.preflight(Path(s["contract"]["workspace"]))
                self.native.preflight(workspace)
                require(git(workspace, "rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip() == s["contract"]["repository"], "binding is outside registered repository")
                require(git(workspace, "rev-parse", "HEAD").decode().strip() == s["contract"]["baseline"], "binding baseline differs from fixed contract")
                b = {k: args[k] for k in ("team", "task", "worker", "profile")}
                # The Conductor launches each team from its registration workspace.
                b.update({k: str(Path(args[k]).resolve(strict=True)) for k in ("leader", "team_state_root") if args.get(k)})
                require(bool(re.fullmatch(r"worker-\d+", b["worker"])), "invalid worker")
                b.update(kind=s["contract"].get("kind", "implementation"), workspace=str(workspace), exception_reason=args.get("exception_reason"), recovery=args.get("recovery"))
                self.native.bindable(b)
                task = self.native.task(b)
                require(task["status"] == "pending" and not task.get("claim"), "native task is already claimed or terminal")
                self.db.execute("INSERT INTO bindings VALUES(?,?,?)", (b["team"], b["task"], s["work_id"]))
                s.update(scaffolding=self.native.scaffolding(b), binding=b, phase="bound", attempt=s["attempt"] + 1, claim=None, proof=None, request=None, decision=None, needs_retry=False)
                self.contract_ok(s)
            elif op == "startup-failed":
                self.actor(leader=True)
                require(s["phase"] == "bound", "startup retirement requires an unclaimed binding")
                require(args.get("evidence"), "startup failure evidence required")
                observed = self.native.startup_failure(s["binding"])
                task = self.native.task(s["binding"])
                require(task["status"] == "pending" and not task.get("claim"), "native task has already advanced")
                s["process"] = observed
                s["failure"] = {"class": "environment", "evidence": args["evidence"], "before_claim": True}
                s["checkpoint"] = self.checkpoint(s, "startup-failed")
                # Died or never admitted before claiming: infrastructure, not a work attempt.
                s.update(phase="failed", crash_recoveries=s.get("crash_recoveries", 0) + 1)
            elif op == "retire-orphan":
                # The runtime owner died with the claim; native recovery is impossible.
                # Close the attempt in this journal so the same work_id can be rebound.
                self.actor(leader=True)
                require(s.get("binding") and s["phase"] in LIVE_PHASES | {"bound"}, "retire-orphan requires a bound, unfinished step")
                require(args.get("evidence"), "orphan evidence required")
                proof = self.native.orphan_proof(s["binding"])
                s["history"].append({k: s.get(k) for k in ("binding", "claim", "process", "attempt", "phase", "request", "decision")})
                s["process"] = proof["process"]
                s["failure"] = {"class": "environment", "evidence": args["evidence"], "orphan": proof["owner"]}
                s["checkpoint"] = self.checkpoint(s, "retire-orphan")
                s.update(phase="failed", pending=None, crash_recoveries=s.get("crash_recoveries", 0) + 1)
            elif op == "cancel":
                self.actor(leader=True)
                require(s["phase"] != "completed" and not s.get("cancelled"), "step is already completed or cancelled")
                require(args.get("reason"), "cancel reason required")
                if s.get("binding"):
                    s["checkpoint"] = self.checkpoint(s, "cancel")
                s["cancelled"] = {"reason": args["reason"], "at": stamp(), "phase": s["phase"]}
                s.update(phase="failed", failure={"class": "cancelled", "evidence": args["reason"]})
            elif op == "amend-live":
                self.amend_live(s, args)
            elif op == "adopt":
                self.actor(leader=True)
                require(s.get("binding") and s["phase"] != "completed", "no recoverable binding")
                # crash: the supervisor replaced a provider verified dead (stopped() below).
                crash = args.get("crash") is True
                if not crash:
                    self.require_attempt(s)
                require(s.get("process") and self.native.stopped(s["process"]), "old worker still live")
                require(args.get("recovery") and args.get("failure_class") in CLASSES, "recovery evidence and failure classification required")
                b = dict(s["binding"], worker=args["worker"], profile=args["profile"])
                b["exception_reason"] = args.get("exception_reason")
                require(b["profile"] in ({'omc-review'} if s['contract'].get('kind') == 'review' else IMPLEMENTATION_PROFILES), "profile must match review or implementation kind")
                if b["profile"] != s["binding"]["profile"]:
                    require(reasoning_escalation(s["binding"]["profile"], b["profile"], args["failure_class"]), "only reasoning failures justify raising effort")
                task = self.native.task(b)
                claim = task.get("claim") or {}
                adoption = task.get("recovery_adoption") or {}
                require(task["status"] == "in_progress" and claim.get("owner") == b["worker"] and adoption.get("replacement_worker") == b["worker"], "native authenticated recovery adoption required")
                observed = self.native.process(b)
                require(claim.get("launch_attempt_id") == observed["launch_attempt"], "recovery launch identity differs")
                s["history"].append({"attempt": s["attempt"], "binding": s["binding"], "claim": s.get("claim"), "checkpoint": s.get("checkpoint"), "recovery": args["recovery"], "failure_class": args["failure_class"],
                                     **({"crash": True, "continuity": args.get("continuity")} if crash else {})})
                if crash:
                    s["crash_recoveries"] = s.get("crash_recoveries", 0) + 1
                # A supervised crash replacement continues the same authority: an open
                # request, decision or proof survives. Otherwise a fresh decision is needed.
                keep = args.get("preserve") is True and s["phase"] in {"working", "awaiting_lead", "awaiting_ack", "held", "accepted"}
                s.update(binding=b, process=observed, attempt=s["attempt"] + 1,
                         claim={"version": task["version"], "token_hash": digest(claim["token"].encode())})
                if not keep:
                    s.update(phase="claimed", proof=None, request=None, decision=None, needs_retry=False)
                self.current(s)
                self.contract_ok(s)
            elif op == "claim":
                self.actor(s)
                require(s["phase"] in {"bound", "released"}, "claim already active or step terminal")
                require(isinstance(args.get("expected_version"), int) and args["expected_version"] >= 1, "expected_version is required")
                s["process"] = self.native.process(s["binding"])
                b = s["binding"]
                native_intent = {"operation": "claim-task", "args": {"team_name": b["team"], "task_id": b["task"], "worker": b["worker"], "expected_version": args["expected_version"]}}
            elif op == "reconcile":
                self.actor(leader=True)
                require(s.get("pending"), "nothing to reconcile")
                require(process_identity(s["pending"]["pid"]) != s["pending"]["started"], "original dispatcher is still live; wait for it")
                require(s["pending"]["operation"] != "check", "interrupted acceptance must be cancelled with cancel-check, then rerun")
                return self.reconcile_locked(s)
            elif op == "cancel-check":
                self.actor(leader=True)
                require(s.get("pending", {}).get("operation") == "check", "no interrupted check")
                require(process_identity(s["pending"]["pid"]) != s["pending"]["started"], "check runner still live")
                child = s["pending"].get("child")
                require(child is None or process_identity(child["pid"]) != child["started"], "acceptance process still live")
                s.update(pending=None, proof=None)
            else:
                require(s["phase"] not in {"registered", "bound", "released", "failed", "completed"}, "operation requires claimed step")
                task = self.current(s)
                if op == "request":
                    self.actor(s)
                    require(s["phase"] in {"claimed", "working", "held", "accepted"}, "a request or decision is already outstanding")
                    require(args["kind"] in {"consult", "step_ready"}, "invalid request kind")
                    require(args.get("evidence"), "request evidence required")
                    if s['contract'].get('kind') == 'review' and args['kind'] == 'step_ready':
                        s['review_result'] = validate_review_result(args.get('result'), s['contract']['reviewed_commit'])
                    s.update(phase="awaiting_lead", request={"id": uuid.uuid4().hex, "kind": args["kind"], "evidence": args["evidence"], "at": stamp()}, decision=None, proof=None)
                    s["checkpoint"] = self.checkpoint(s, args["kind"])
                elif op == "progress":
                    if not os.environ.get("OMC_TEAM_WORKER"):
                        self.actor(leader=True)
                        require(args.get("evidence") and args.get("next_action"), "direction assessment needs evidence and next_action")
                        require(not args.get("command_pid"), "only the worker can report its live command")
                        s["assessment"] = {"evidence": args["evidence"], "next_action": args["next_action"],
                                           "through_revision": s["revision"], "at": stamp()}
                        # Nonblocking lead review: preserve worker progress, activity,
                        # claim, attempt, phase and any outstanding decision.
                        op = "assess"
                    else:
                        self.actor(s)
                        require(args.get("evidence"), "progress evidence required")
                        s["progress"] = {"evidence": args["evidence"], "at": stamp()}
                        if args.get("next_action"):
                            s["progress"]["next_action"] = args["next_action"]
                        s["activity"] = None
                        if args.get("command_pid"):
                            pid = int(args["command_pid"])
                            resolved = process_observer.request("resolve", pid=pid)
                            if resolved is not None:
                                pid = resolved["data"]
                            seconds = int(args.get("expected_seconds", 300))
                            require(1 <= seconds <= 900 and descendant(pid, s["process"]["pid"]), "command must belong to the bound worker and have a bounded duration")
                            identity = process_identity(pid)
                            require(identity is not None, "reported command is not live")
                            s["activity"] = {"pid": pid, "started": identity, "expected_until": (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()}
                elif op == "check":
                    self.actor(leader=True)
                    require(s["phase"] == "awaiting_lead" and s["request"]["kind"] == "step_ready", "acceptance requires step_ready")
                    require(not s.get("needs_retry"), "failed check needs a classified revise before another acceptance run")
                    self.contract_ok(s)
                    s["check_tree"] = tree_hash(self.workspace(s))
                    s["pending"] = {"operation": "check", "id": uuid.uuid4().hex, "pid": os.getpid(), "started": process_identity(os.getpid())}
                    check = True
                elif op == "decide":
                    self.actor(leader=True)
                    require(s["phase"] == "awaiting_lead" and args["request_id"] == s["request"]["id"], "stale request")
                    choice = args["decision"]
                    require(choice in {"continue", "revise", "hold", "finish"}, "invalid decision")
                    require(all(args.get(k) for k in ("reason", "next_action", "expected_proof")), "decision needs reason, bounded action and expected proof")
                    if choice == "finish":
                        self.valid_proof(s)
                    if choice == "revise":
                        self.require_attempt(s)
                        require(args.get("failure_class") in CLASSES and args.get("recovery"), "retry needs failure classification and recovery evidence")
                        s["history"].append({"attempt": s["attempt"], "failure_class": args["failure_class"], "reason": args["reason"], "recovery": args["recovery"], "checkpoint": s["checkpoint"], "proof": s.get("proof")})
                        s["attempt"] += 1
                        s["proof"] = None
                        s["needs_retry"] = False
                    require(choice != "continue" or not s.get("needs_retry"), "failed acceptance requires classified revise or hold")
                    s.update(phase="awaiting_ack", decision={**{k: args[k] for k in ("decision", "reason", "next_action", "expected_proof", "request_id")}, "id": uuid.uuid4().hex, "at": stamp()})
                elif op == "ack":
                    self.actor(s)
                    require(s["phase"] == "awaiting_ack" and args["decision_id"] == s["decision"]["id"], "stale or duplicate decision acknowledgement")
                    s["decision"]["ack_at"] = stamp()
                    s["phase"] = {"hold": "held", "finish": "accepted"}.get(s["decision"]["decision"], "working")
                elif op in {"complete", "fail", "release"}:
                    self.actor(s)
                    if op == "complete":
                        require(s["phase"] == "accepted", "finish decision must be acknowledged before completion")
                        self.valid_proof(s)
                    if op == "fail":
                        require(args.get("failure_class") in CLASSES and args.get("evidence"), "failure classification and evidence required")
                        s["failure"] = {"class": args["failure_class"], "evidence": args["evidence"]}
                    s["checkpoint"] = self.checkpoint(s, op)
                    b = s["binding"]
                    params = {"team_name": b["team"], "task_id": b["task"], "claim_token": task["claim"]["token"]}
                    if op == "release":
                        params["worker"] = b["worker"]
                        native_intent = {"operation": "release-task-claim", "args": params}
                    else:
                        params.update({"from": "in_progress", "to": "completed" if op == "complete" else "failed"})
                        params["result" if op == "complete" else "error"] = json.dumps({"work_id": s["work_id"], "attempt": s["attempt"], "evidence": s["checkpoint"]})
                        if op == 'complete' and s['contract'].get('kind') == 'review':
                            params['result'] = json.dumps(validate_review_result(s.get('review_result'), s['contract']['reviewed_commit']))
                        elif op == "complete":
                            # Native broad-task completion parses this line from
                            # terminal result text. B forbids nested delegation;
                            # preserve its explicit skip justification rather
                            # than losing it inside a JSON-only checkpoint link.
                            params["result"] += "\nVerification: fixed independent acceptance passed; unchanged source and check hashes verified."
                            params["result"] += "\nSubagent skip reason: B worker protocol forbids nested subagents; the bounded implementation uses one bound worker and independent lead acceptance."
                        native_intent = {"operation": "transition-task-status", "args": params}
                else:
                    raise GateError(f"unknown step operation: {op}")
            if native_intent:
                s["pending"] = {**native_intent, "id": uuid.uuid4().hex, **caller_identity(), "before": self.native.task(s["binding"])}
            self.save(s, op + ("-intent" if native_intent or check else ""))
        if native_intent:
            # Intent is durable before dispatch. A crash/error leaves it pending.
            leader = s["binding"].get("leader")
            self.native.api(native_intent["operation"], native_intent["args"], **({"cwd": leader} if leader else {}))
            with self.transaction():
                s = self.read(s["work_id"])
                return self.reconcile_locked(s)
        if check:
            return self.check(s)
        return s

    def valid_proof(self, s):
        self.contract_ok(s)
        require((s.get("proof") or {}).get("ok") is True, "passing independent acceptance required")
        require(s["proof"]["tree"] == tree_hash(self.workspace(s)), "workspace changed after acceptance; request a new check")
        if s['contract'].get('kind') == 'review':
            result = validate_review_result(s.get('review_result'), s['contract']['reviewed_commit'])
            require(s['proof'].get('review_result_digest') == digest(json.dumps(result, sort_keys=True).encode()), 'review verdict changed after check')

    def reconcile_locked(self, s):
        pending = s["pending"]
        task = self.native.task(s["binding"])
        if task == pending.get("before"):
            s["pending"] = None
            return self.save(s, "native-no-change")
        if pending["operation"] == "claim-task":
            claim = task.get("claim") or {}
            # Only accept the one generation following the recorded expected version.
            require(task["status"] == "in_progress" and task["version"] == pending["args"]["expected_version"] + 1
                    and claim.get("owner") == s["binding"]["worker"], "uncertain claim; native readback does not match intent")
            # Only the initial registered dispatch grants immediate execution.
            # Released/recovered claim generations still need a fresh consultation.
            authorized = s['phase'] == 'bound' and s['contract'].get('execution_mode') == 'autonomous'
            s.update(claim={"version": task["version"], "token_hash": digest(claim["token"].encode())},
                     phase="working" if authorized else "claimed", request=None, decision=None, proof=None)
        else:
            status = "pending" if pending["operation"] == "release-task-claim" else pending["args"]["to"]
            require(task["status"] == status and not task.get("claim"), "uncertain transition; native readback does not match intent")
            s["phase"] = "released" if status == "pending" else status
        s["pending"] = None
        return self.save(s, "native-confirmed")

    def check(self, s):
        if s['contract'].get('kind') == 'review':
            # Mechanical integrity is distinct from the reviewer's judgment.
            result = validate_review_result(s.get('review_result'), s['contract']['reviewed_commit'])
            with self.transaction():
                latest = self.read(s['work_id'])
                require(latest['revision'] == s['revision'], 'step changed during review check')
                error = None
                try:
                    self.contract_ok(s)
                    require(tree_hash(self.workspace(s)) == s['check_tree'], 'review tree changed during check')
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    error = str(exc)
                output = Path(s['checkpoint']) / ('review-' + s['pending']['id'] + '.json')
                output.write_text(json.dumps({'result': result, 'integrity_error': error}, indent=2) + '\n')
                latest.update(proof={'ok': error is None, 'tree': s['check_tree'], 'unchanged': error is None,
                    'returncode': 0 if error is None else 125, 'output': str(output), 'at': stamp(),
                    'review_result_digest': digest(json.dumps(result, sort_keys=True).encode()), 'integrity_error': error},
                    pending=None, needs_retry=error is not None)
                return self.save(latest, 'review-integrity-result')
        folder = Path(s["checkpoint"])
        started = time.monotonic()
        checks = s['contract'].get('tripwire', {}).get('checks') or [{
            'name': 'acceptance', 'invariant': s['contract']['brief'], 'argv': s['contract']['acceptance_argv']}]

        def child_started(child):
            nonlocal s
            with self.transaction():
                latest = self.read(s["work_id"])
                require(latest['revision'] == s['revision'], 'step changed during acceptance')
                latest["pending"]["child"] = {"pid": child.pid, "started": process_identity(child.pid)}
                s = self.save(latest, "check-started")

        from koth_scorer import host_lock
        with host_lock():
            results = tripwire.run_checks(checks, self.workspace(s), folder, s['pending']['id'],
                                         s['contract']['timeout_seconds'], child_started,
                                         lambda: self.contract_ok(s), clean_environment=bool(s['contract'].get('tripwire')))
        with self.transaction():
            latest = self.read(s["work_id"])
            require(latest["revision"] == s["revision"], "step changed during acceptance")
            integrity_error = None
            try:
                unchanged = tree_hash(self.workspace(s)) == s["check_tree"]
                self.contract_ok(s)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                unchanged, integrity_error = False, str(error)
            rc = next((r['returncode'] for r in results if r['returncode']), 0)
            ok = rc == 0 and unchanged and len(results) == len(checks)
            latest.update(proof={"ok": ok, "returncode": rc, "tree": s["check_tree"], "unchanged": unchanged,
                                 "output": results[0]['output'], 'checks': results, 'integrity_error': integrity_error,
                                 "seconds": time.monotonic() - started, "at": stamp()}, pending=None, needs_retry=not ok)
            return self.save(latest, "check-result")

    def gate_native(self, op, args):
        row = self.db.execute("SELECT work_id FROM bindings WHERE team=? AND task=?", (args.get("team_name"), args.get("task_id"))).fetchone()
        require(row is not None, "B lifecycle requires step register/bind before claiming; use step status")
        s = self.read(row[0])
        if op == "claim-task":
            require(args.get("worker") == s["binding"]["worker"], "different worker cannot claim this binding")
            return self.execute("claim", {"work_id": s["work_id"], "revision": s["revision"], "expected_version": args.get("expected_version")})
        raise GateError("B completion/failure/release requires step complete/fail/release with revision; native task API remains the underlying authority")


def main():
    argv = sys.argv[1:]
    if argv == ["step", "help"]:
        print((HERE / "STEP_PROTOCOL.md").read_text())
        return 0
    if argv[:1] == ["work"]:
        import conductor
        return conductor.work_main(argv[1:])
    critical = len(argv) > 2 and argv[:2] == ["team", "api"] and argv[2] in {"claim-task", "transition-task-status", "release-task-claim"}
    if not critical and (not argv or argv[0] != "step"):
        if is_team_start(argv):
            try:
                require_workspace_trust(Path.cwd())
                process_observer.require_ready()
            except (OSError, ValueError) as error:
                print(json.dumps({"ok": False, "error": str(error)}))
                return 1
        os.execv(NODE, [NODE, str(HERE / "bridge/cli.cjs"), *argv])
    parser = argparse.ArgumentParser(description="Durable B step workflow; see STEP_PROTOCOL.md")
    parser.add_argument("family")
    parser.add_argument("operation")
    if critical:
        argv = ["step", argv[2], *argv[3:]]
    parser.add_argument("--input", default="{}")
    parser.add_argument("--json", action="store_true")
    parsed = parser.parse_args(argv)
    try:
        args = json.loads(parsed.input)
        if parsed.operation == "preflight":
            print(json.dumps({"ok": True, "data": Native(Path.cwd()).preflight(args.get("workspace", os.getcwd()))}))
            return 0
        if parsed.operation == "register":
            Native(Path.cwd()).preflight(args["workspace"])
        leader = Path(os.environ.get("OMC_TEAM_LEADER_CWD") or os.getcwd())
        native = Native(leader)
        if parsed.operation == "cleanup-check":
            journal = os.environ.get("OMC_PAIR_JOURNAL")
            print(json.dumps({"ok": True, "data": native.cleanup_required(args["team"], journal)}))
            return 0
        ledger = Ledger(journal_root(native), native)
        result = ledger.gate_native(parsed.operation, args) if critical else ledger.execute(parsed.operation, args)
        output = {"ok": True, "data": result}
        if not critical:
            # Optional cached evidence travels with ordinary step responses, outside the ledger.
            try:
                from typesafe_direction import read_context
                steps = result if isinstance(result, list) else [result]
                contexts = [c for step in steps if isinstance(step, dict) and step.get('work_id')
                            for c in [read_context(ledger.root, step)] if c and c.get('mode') == 'advise']
                if contexts:
                    output['evidence_context'] = contexts
            except Exception:
                pass
        print(json.dumps(output))
        return 0
    except (GateError, KeyError, OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
