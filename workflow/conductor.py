#!/usr/bin/env python3
"""OMC Conductor: one per session, owns every worker lifecycle transition.

The lead states intent with `work add|status|decide|amend|cancel`. The Conductor
launches a team from the step's registration workspace, binds it, renews live
claims, detects provider death, recovers the worker (resuming its Codex thread
when it can), retires orphans whose runtime owner died, routes consults and
checked step_ready results to the lead, delivers decisions, shuts down
completed teams and resumes the lead's Claude session if its pane dies while
work is live. Contracts: workflow/CONDUCTOR_INTERFACE.md (N1-N6, C1, C2).
"""
from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid

import pair_runtime
from pair_runtime import GateError, LIVE_PHASES, Ledger, MAX_ACCEPTANCE_SECONDS, git, identity_alive, require
import throttle
import tripwire
import mod_transport

POLL_SECONDS = 5
RENEW_BEFORE = timedelta(minutes=5)
LEASE_WINDOW = timedelta(minutes=15)
POISON_WINDOW = timedelta(minutes=2)
EXIT_EVIDENCE_GRACE = timedelta(seconds=20)
LAUNCH_TIMEOUT = timedelta(minutes=5)
ADOPTION_TIMEOUT = timedelta(minutes=10)
RECOVERY_TIMEOUT_MS = 180_000
# A step may be crash-recovered (resume, fresh, startup or owner relaunch) at most
# this many times per window; the next death blocks it for the lead.
CRASH_RECOVERY_LIMIT = 3
CRASH_LOOP_WINDOW = timedelta(minutes=30)
LAUNCH_FAILURE_LIMIT = 3
LEAD_RELAUNCH_LIMIT = 3
LEAD_RELAUNCH_WINDOW = timedelta(minutes=30)
DECISION_REMINDER = timedelta(minutes=5)
MAX_PROMPT = 16000
DISTILL_LIMIT = 12000
SENDER = "omc-conductor"
LEADER = "leader-fixed"
STARTUP_FAILURES = {"startup_provider_dead", "startup_evidence_missing"}
ADMITTED = {"admitted", "admitted_active"}
# Native refusals that a later attempt can clear; anything else blocks for the lead.
TRANSIENT_RECOVERY = {"team_mutation_busy", "worker_not_dead", "worker_liveness_unknown", "recovery_attempt_conflict",
                      "recovery_request_timeout", "commit_unknown", "timeout", "exception", "unparseable"}
RECOVERY_RETRIES = 5
RECOVERY_RETRY_DELAY = timedelta(seconds=30)
PREFLIGHT_WINDOW = 900
PROFILE_ROLES = {"implementation": "executor", "review": "code-reviewer"}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_ts(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def read_json(path: Path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def clip(text, limit: int) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[: max(0, limit - 15)] + "\n…[truncated]"


def tail(text, limit: int) -> str:
    text = str(text or "")
    return text if len(text) <= limit else "[…]" + text[-(limit - 3):]


def slugify(task: str) -> str:
    """Mirror native slugifyTask (src/cli/commands/team.ts): the team name it will choose."""
    compact = re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", task.lower())).strip("-")
    return compact[:30].strip("-") or "team-task"


# ---------------------------------------------------------------------------
# Rollouts (C2): Codex JSONL records {timestamp, type, payload}
# ---------------------------------------------------------------------------

class RolloutError(ValueError):
    pass


def rollout_meta(path: Path) -> dict | None:
    """session_meta payload, read from the first records only."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for _ in range(8):
                line = handle.readline()
                if not line:
                    break
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if record.get("type") == "session_meta" and isinstance(record.get("payload"), dict):
                    return {"timestamp": record.get("timestamp"), **record["payload"]}
    except OSError:
        return None
    return None


def _texts(content) -> list[str]:
    return [c.get("text", "") for c in content or [] if isinstance(c, dict) and c.get("text")]


def distill(path: Path, limit: int = DISTILL_LIMIT) -> str:
    """A bounded factual tail of a dead thread: plan, messages, commands, files."""
    meta = rollout_meta(path)
    if not meta or not meta.get("id"):
        raise RolloutError("rollout has no session_meta")
    messages, agent_messages = deque(maxlen=4), deque(maxlen=4)
    commands = deque(maxlen=12)
    files: dict[str, None] = {}
    plan, summary, corrupt = None, None, 0
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                record = json.loads(line)
            except ValueError:
                corrupt += 1
                continue
            payload = record.get("payload") if isinstance(record, dict) else None
            if not isinstance(payload, dict):
                continue
            kind, ptype = record.get("type"), payload.get("type")
            if kind == "response_item" and ptype == "message" and payload.get("role") == "assistant":
                text = "\n".join(_texts(payload.get("content")))
                if text.strip():
                    messages.append(text)
            elif kind == "response_item" and ptype == "function_call" and payload.get("name") == "update_plan":
                try:
                    plan = json.loads(payload.get("arguments") or "{}")
                except ValueError:
                    pass
            elif kind == "event_msg" and ptype == "task_complete" and payload.get("last_agent_message"):
                summary = payload["last_agent_message"]
            elif kind == "event_msg" and ptype == "item_completed" and isinstance(payload.get("item"), dict):
                item = payload["item"]
                if item.get("type") == "CommandExecution":
                    argv = item.get("command") or []
                    shown = argv[-1] if isinstance(argv, list) and len(argv) >= 3 and argv[-2] in ("-lc", "-c") else (
                        " ".join(argv) if isinstance(argv, list) else str(argv))
                    commands.append((shown, item.get("exit_code"), item.get("aggregated_output") or item.get("stdout") or ""))
                elif item.get("type") == "FileChange":
                    for name in (item.get("changes") or {}):
                        files[name] = None
                elif item.get("type") == "AgentMessage":
                    text = "\n".join(_texts(item.get("content")))
                    if text.strip():
                        agent_messages.append(text)
    if not messages:
        messages = agent_messages
    sections = [f"Thread {meta['id']} (cwd {meta.get('cwd')}); corrupt lines skipped: {corrupt}."]
    if summary:
        sections.append("## Last turn summary\n" + clip(summary, 1500))
    if isinstance(plan, dict) and isinstance(plan.get("plan"), list):
        lines = [f"- [{p.get('status', '?')}] {p.get('step', '')}" for p in plan["plan"] if isinstance(p, dict)]
        sections.append("## Last plan\n" + clip((plan.get("explanation") or "") + "\n" + "\n".join(lines), 2000))
    if messages:
        sections.append("## Recent assistant messages\n" + "\n---\n".join(clip(m, 1200) for m in messages))
    if commands:
        sections.append("## Recent commands\n" + "\n".join(
            f"$ {clip(cmd, 240)}\n  -> exit {code}: {tail(' '.join(str(out).split()), 200)}" for cmd, code, out in commands))
    if files:
        sections.append("## Files touched\n" + "\n".join(list(files)[-60:]))
    text = "\n\n".join(sections)
    while len(text) > limit and len(sections) > 1:
        # Drop the oldest optional material first; the header always stays.
        longest = max(range(1, len(sections)), key=lambda i: len(sections[i]))
        sections[longest] = clip(sections[longest], max(200, len(sections[longest]) // 2))
        text = "\n\n".join(sections)
    return clip(text, limit)


# ---------------------------------------------------------------------------
# Host process inspection (fakeable)
# ---------------------------------------------------------------------------

class Host:
    def alive(self, pid, identity) -> bool:
        return identity_alive(pid, identity)

    def descendants(self, pid: int) -> list[int]:
        try:
            output = subprocess.check_output(["ps", "-axo", "pid=,ppid="], text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return [pid]
        rows = [tuple(map(int, line.split())) for line in output.splitlines() if len(line.split()) == 2]
        owned = {pid}
        for _ in range(64):
            found = {child for child, parent in rows if parent in owned}
            if found <= owned:
                break
            owned |= found
        return sorted(owned)

    def open_files(self, pids: list[int]) -> list[str]:
        paths = []
        if sys.platform == "linux":
            for pid in pids:
                directory = Path(f"/proc/{pid}/fd")
                try:
                    entries = list(directory.iterdir())
                except OSError:
                    continue
                for entry in entries:
                    try:
                        paths.append(os.readlink(entry))
                    except OSError:
                        pass
            return paths
        try:
            result = subprocess.run(["lsof", "-n", "-P", "-Fn", "-p", ",".join(map(str, pids))],
                                    capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return []
        return [line[1:] for line in result.stdout.splitlines() if line.startswith("n/")]


def capture_thread(host: Host, pid: int, worktree: str, created_at: str, sessions: Path) -> dict | None:
    """C2: rollout open in the provider tree, else session_meta cwd + start-time match."""
    worktree_real = os.path.realpath(worktree)
    opened = [p for p in host.open_files(host.descendants(int(pid)))
              if re.fullmatch(r"rollout-.*\.jsonl", Path(p).name)]
    candidates = []
    for path in dict.fromkeys(opened):
        meta = rollout_meta(Path(path))
        if meta and meta.get("id"):
            candidates.append((meta.get("cwd") and os.path.realpath(meta["cwd"]) == worktree_real, path, meta))
    if candidates:
        candidates.sort(key=lambda c: (c[0], os.path.getmtime(c[1]) if os.path.exists(c[1]) else 0))
        _, path, meta = candidates[-1]
        return {"thread_id": meta["id"], "rollout_path": path, "method": "open_fd"}
    started = parse_ts(created_at)
    if not started or not sessions.is_dir():
        return None
    best = None
    for path in sessions.glob("**/rollout-*.jsonl"):
        try:
            if path.stat().st_mtime < started.timestamp() - 60:
                continue
        except OSError:
            continue
        meta = rollout_meta(path)
        when = parse_ts((meta or {}).get("timestamp"))
        if (meta and meta.get("id") and meta.get("cwd") and os.path.realpath(meta["cwd"]) == worktree_real
                and when and when >= started - timedelta(seconds=2)):
            if best is None or when > best[0]:
                best = (when, path, meta)
    if best:
        return {"thread_id": best[2]["id"], "rollout_path": str(best[1]), "method": "session_meta"}
    return None


# ---------------------------------------------------------------------------
# Native operations (fakeable)
# ---------------------------------------------------------------------------

class NativeOps:
    """The native surface the Conductor consumes: team launch, team api, shutdown."""

    def __init__(self, runtime: Path, candidate: Path):
        self.runtime = Path(runtime)
        self.candidate = Path(candidate)
        self.children: dict[int, subprocess.Popen] = {}
        self.exits: dict[int, int] = {}

    def reap(self) -> None:
        """Collect finished launch/check children so their pids stop looking alive."""
        for pid, child in list(self.children.items()):
            code = child.poll()
            if code is not None:
                self.exits[pid] = code
                del self.children[pid]

    def team_root(self, workspace: Path, team: str) -> Path:
        return pair_runtime.Native(workspace, self.candidate).team_root(team)

    def launch(self, workspace: Path, text: str, profile: str, role: str, log: Path) -> int:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("ab") as handle:
            child = subprocess.Popen([str(self.runtime), "team", f"1:codex:{role}", "--no-decompose", text],
                                     cwd=workspace, env={**os.environ, "OMC_CODEX_WORKER_PROFILE": profile},
                                     stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT,
                                     start_new_session=True)
        self.children[child.pid] = child
        return child.pid

    def launch_exit(self, pid: int):
        self.reap()
        return self.exits.get(pid)

    def api(self, op: str, args: dict, cwd, timeout: int = 60, env: dict | None = None) -> dict:
        """The raw native envelope: {ok, data|error}. Never raises for a native refusal."""
        try:
            result = subprocess.run([str(self.runtime), "team", "api", op, "--input", json.dumps(args), "--json"],
                                    cwd=cwd, capture_output=True, text=True, timeout=timeout,
                                    env={**os.environ, **env} if env else None)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": {"code": "timeout", "message": f"{op} exceeded {timeout}s"}}
        try:
            return json.loads(result.stdout)
        except ValueError:
            return {"ok": False, "error": {"code": "unparseable", "message": tail(result.stdout + result.stderr, 400)}}

    def shutdown(self, team: str, cwd, force: bool = False) -> dict:
        result = subprocess.run([str(self.runtime), "team", "shutdown", team, *(["--force"] if force else [])],
                                cwd=cwd, capture_output=True, text=True, timeout=180)
        return {"exit": result.returncode, "output": tail(result.stdout + result.stderr, 1500)}

    def shutdown_completed(self, team_root: Path, log, project) -> None:
        throttle.shutdown_completed(self.runtime, team_root, log, project=project)

    def spawn_check(self, work_id: str, revision: int, log: Path) -> int:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("ab") as handle:
            child = subprocess.Popen([str(self.runtime), "step", "check", "--input",
                                      json.dumps({"work_id": work_id, "revision": revision}), "--json"],
                                     stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT,
                                     start_new_session=True)
        self.children[child.pid] = child
        return child.pid


class Lead:
    """The lead pane and its resumable Claude session (C2)."""

    def __init__(self, session: str, pane: str | None, session_id: str | None, resume_script: Path | None):
        self.session, self.pane, self.session_id, self.resume_script = session, pane, session_id, resume_script

    def _panes(self) -> dict[str, bool] | None:
        result = subprocess.run(["tmux", "list-panes", "-s", "-t", self.session, "-F", "#{pane_id}\t#{pane_dead}"],
                                capture_output=True, text=True)
        if result.returncode:
            return None
        return {line.split("\t")[0]: line.split("\t")[1].strip() != "1" for line in result.stdout.splitlines() if "\t" in line}

    def session_exists(self) -> bool:
        return self._panes() is not None

    def alive(self) -> bool:
        if self.pane and not self.pane.startswith("%"):
            shown = subprocess.run(["tmux", "display-message", "-p", "-t", self.pane, "#{pane_id}"],
                                   capture_output=True, text=True)
            if shown.returncode == 0 and shown.stdout.strip().startswith("%"):
                self.pane = shown.stdout.strip()
        panes = self._panes() or {}
        return bool(self.pane) and panes.get(self.pane, False)

    def relaunch(self, notice: str) -> str:
        require(self.resume_script is not None and self.session_id, "lead resume is not configured")
        result = subprocess.run(["tmux", "new-window", "-t", self.session, "-n", "lead", "-P", "-F", "#{pane_id}",
                                 "/bin/bash", "--noprofile", "--norc", str(self.resume_script), notice],
                                capture_output=True, text=True)
        require(result.returncode == 0, "lead relaunch failed: " + result.stderr.strip())
        self.pane = result.stdout.strip()
        subprocess.run(["tmux", "select-window", "-t", self.pane], capture_output=True)
        return self.pane

    def type(self, text: str) -> bool:
        if not self.pane:
            return False
        sent = subprocess.run(["tmux", "send-keys", "-t", self.pane, "-l", " ".join(text.split())], capture_output=True)
        return sent.returncode == 0 and subprocess.run(["tmux", "send-keys", "-t", self.pane, "Enter"],
                                                       capture_output=True).returncode == 0

    def kill_session(self) -> None:
        subprocess.run(["tmux", "kill-session", "-t", self.session], capture_output=True)


# ---------------------------------------------------------------------------
# Journal (C1): additive tables beside the existing steps/events/bindings
# ---------------------------------------------------------------------------

class Journal:
    def __init__(self, ledger: Ledger):
        self.ledger = ledger
        self.db = ledger.db
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS attempts (work_id TEXT, seq INTEGER, body TEXT NOT NULL, PRIMARY KEY(work_id, seq));
        CREATE TABLE IF NOT EXISTS items (work_id TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS notices (key TEXT PRIMARY KEY, at TEXT, body TEXT);
        CREATE TABLE IF NOT EXISTS conductor_events (seq INTEGER PRIMARY KEY, at TEXT, work_id TEXT, kind TEXT, body TEXT);
        """)

    @property
    def root(self) -> Path:
        return self.ledger.root

    def item(self, work_id):
        row = self.db.execute("SELECT body FROM items WHERE work_id=?", (work_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_item(self, work_id, body):
        self.db.execute("INSERT INTO items VALUES(?,?) ON CONFLICT(work_id) DO UPDATE SET body=excluded.body",
                        (work_id, json.dumps(body, sort_keys=True)))

    def attempts(self, work_id) -> list[dict]:
        return [json.loads(r[0]) for r in self.db.execute("SELECT body FROM attempts WHERE work_id=? ORDER BY seq", (work_id,))]

    def attempt(self, work_id):
        row = self.db.execute("SELECT body FROM attempts WHERE work_id=? ORDER BY seq DESC LIMIT 1", (work_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_attempt(self, a):
        self.db.execute("INSERT INTO attempts VALUES(?,?,?) ON CONFLICT(work_id, seq) DO UPDATE SET body=excluded.body",
                        (a["work_id"], a["seq"], json.dumps(a, sort_keys=True)))

    def new_attempt(self, work_id, **fields) -> dict:
        previous = self.attempt(work_id)
        a = {"work_id": work_id, "seq": (previous["seq"] + 1) if previous else 1, "created_at": utcnow().isoformat(),
             "launch_attempt_id": None, "provider_pid": None, "process_start_identity": None, "thread_id": None,
             "rollout_path": None, "exit": None, "continuity": "initial", "admission": None, **fields}
        self.save_attempt(a)
        return a

    def sent(self, key) -> bool:
        return self.db.execute("SELECT 1 FROM notices WHERE key=?", (key,)).fetchone() is not None

    def mark_sent(self, key, body=None):
        self.db.execute("INSERT OR IGNORE INTO notices VALUES(?,?,?)", (key, utcnow().isoformat(), json.dumps(body)))

    def event(self, work_id, kind, **body):
        self.db.execute("INSERT INTO conductor_events(at,work_id,kind,body) VALUES(?,?,?,?)",
                        (utcnow().isoformat(), work_id, kind, json.dumps(body, sort_keys=True)))

    def events_since(self, at: str) -> list[dict]:
        return [{"at": r[0], "work_id": r[1], "kind": r[2], **json.loads(r[3])} for r in
                self.db.execute("SELECT at, work_id, kind, body FROM conductor_events WHERE at>? ORDER BY seq", (at,))]


# ---------------------------------------------------------------------------
# Native state readers
# ---------------------------------------------------------------------------

def launch_state(ts: Path, worker: str = "worker-1") -> dict:
    """Current launch attempt receipts under TS/workers/<worker>/launch-attempts/."""
    directory = ts / "workers" / worker / "launch-attempts"
    current = read_json(directory / "current.json") or {}
    attempt = current.get("attempt_id")
    if not attempt or not re.fullmatch(r"[A-Za-z0-9_-]+", str(attempt)):
        return {}
    la = directory / attempt
    return {"attempt_id": attempt, "dir": la, "started": read_json(la / "provider-started.json"),
            "admission": read_json(la / "admission.json"), "exit": read_json(la / "exit.json"),
            "terminal": read_json(la / "provider-started.json.terminal")}


def owner_record(ts: Path) -> dict | None:
    epochs = ts / "recovery/owner-epochs"
    numbers = sorted((int(p.stem) for p in epochs.glob("*.json") if re.fullmatch(r"[1-9]\d*", p.stem)), reverse=True)
    return read_json(epochs / f"{numbers[0]}.json") if numbers else None


def exit_class(exit: dict | None) -> str:
    if not exit:
        return "unknown"
    if exit.get("rust_panic") or exit.get("exit_code") == 101:
        return "rust_panic"
    if exit.get("signal"):
        return f"signal:{exit['signal']}"
    return f"exit:{exit.get('exit_code')}"


# ---------------------------------------------------------------------------
# The daemon
# ---------------------------------------------------------------------------

class Conductor:
    def __init__(self, journal: Journal, native: NativeOps, host: Host, lead: Lead | None, runtime: Path,
                 sessions: Path, log=None, clock=utcnow, budget_file: Path | None = None, sync_calls: bool = False):
        self.j, self.native, self.host, self.lead = journal, native, host, lead
        self.runtime, self.sessions, self.clock = Path(runtime), Path(sessions), clock
        self.log = log or (lambda record: None)
        self.budget_file = budget_file
        self.sync_calls = sync_calls
        self.calls: dict[str, dict] = {}
        self.retry_after: dict[str, datetime] = {}
        self.lead_seen = clock().isoformat()
        self.lead_relaunches: list[datetime] = []

    # ---- generic helpers -------------------------------------------------
    @property
    def ledger(self) -> Ledger:
        return self.j.ledger

    def execute(self, op: str, work_id: str, **args) -> dict:
        s = self.ledger.read(work_id)
        return self.ledger.execute(op, {"work_id": work_id, "revision": s["revision"], **args})

    def call_async(self, key: str, fn):
        """Long native calls (recover-worker waits up to minutes) must not stall other work."""
        if key in self.calls:
            return
        slot = {"done": False, "result": None}
        self.calls[key] = slot

        def run():
            try:
                slot["result"] = fn()
            except Exception as error:  # noqa: BLE001 - surfaced as a failed native call
                slot["result"] = {"ok": False, "error": {"code": "exception", "message": str(error)}}
            slot["done"] = True
        if self.sync_calls:
            run()
        else:
            threading.Thread(target=run, daemon=True).start()

    def call_result(self, key: str):
        slot = self.calls.get(key)
        if slot and slot["done"]:
            del self.calls[key]
            return slot["result"]
        return None

    def worker_message(self, step: dict, key: str, body: str) -> bool:
        if self.j.sent(key):
            return True
        b = step["binding"]
        reply = self.native.api("send-message", {"team_name": b["team"], "from_worker": LEADER,
                                                 "to_worker": b["worker"], "body": body}, b.get("leader"))
        if reply.get("ok"):
            self.j.mark_sent(key, {"to": b["worker"], "team": b["team"]})
            return True
        self.log({"event": "worker_message_failed", "key": key, "error": reply.get("error")})
        return False

    def notify_lead(self, step: dict | None, key: str, text: str) -> bool:
        """One concise notice per key, typed into the live lead pane.

        Nothing wakes a Claude lead for native mailbox mail, and the native team's
        leader pane is the Conductor's own pane (it launches the teams), so the
        mailbox alone left notices unread in the first live proof. The mailbox copy
        stays as the durable record; delivery succeeds only once the lead sees it.
        """
        if self.j.sent(key) or self.retry_after.get(key, self.clock()) > self.clock():
            return self.j.sent(key)
        mod_session = os.environ.get("OMC_MOD_SESSION")
        if mod_session:
            # Native queue delivery replaces terminal typing for mod sessions.
            # Keep retrying until Claude accepts and acknowledges the notice.
            accepted = mod_transport.publish(Path(mod_session), key, (step or {}).get("work_id"), text)
            if accepted:
                self.j.mark_sent(key, {"text": text, "transport": "claude-mod"})
                self.j.event((step or {}).get("work_id"), "lead_notice", text=clip(text, 400))
            return accepted
        binding = (step or {}).get("binding") or {}
        body = json.dumps({"kind": "conductor_notice", "work_id": (step or {}).get("work_id"), "text": text})
        if binding.get("team"):
            reply = self.native.api("send-message", {"team_name": binding["team"], "from_worker": SENDER,
                                                     "to_worker": LEADER, "body": body}, binding.get("leader"))
            if not reply.get("ok"):
                self.log({"event": "lead_mailbox_copy_failed", "key": key, "error": reply.get("error")})
        if self.lead is not None:
            ok = bool(self.lead.alive() and self.lead.type("[omc-conductor] " + text))
        else:
            ok = bool(binding.get("team")) and bool(reply.get("ok"))
        if ok:
            self.j.mark_sent(key, {"text": text})
            self.j.event((step or {}).get("work_id"), "lead_notice", text=clip(text, 400))
        else:
            self.retry_after[key] = self.clock() + timedelta(minutes=1)
        return ok

    def runtime_command(self) -> str:
        return str(self.runtime)

    def grant(self, kind: str, team: str, worker: str, reference: str, reason: str) -> None:
        """Mark the next native launch as a Conductor recovery: exempt from default allowances."""
        if not self.budget_file:
            return
        import dispatch_budget
        try:
            dispatch_budget.grant_recovery(self.budget_file, kind=kind, team=team, worker=worker,
                                           reference=reference, reason=reason)
        except (OSError, ValueError) as error:
            self.log({"event": "recovery_grant_failed", "team": team, "error": str(error)})

    def crash_loop(self, step: dict, item: dict, att: dict, evidence) -> bool:
        """Block after CRASH_RECOVERY_LIMIT crash recoveries of this step within the window."""
        wid, now = step["work_id"], self.clock()
        since = parse_ts(item.get("crash_window_start")) or datetime.min.replace(tzinfo=timezone.utc)
        recent = [a for a in self.j.attempts(wid) if a.get("died_at") and now - parse_ts(a["died_at"]) <= CRASH_LOOP_WINDOW
                  and parse_ts(a["died_at"]) >= since]
        if len(recent) <= CRASH_RECOVERY_LIMIT:
            return False
        item["blocked"] = "crash_loop"
        self.j.save_item(wid, item)
        self.j.event(wid, "crash_loop", deaths=len(recent))
        self.notify_lead(step, f"blocked:{wid}:crash:{att['seq']}",
                         f"work {wid}: {len(recent)} worker deaths in {CRASH_LOOP_WINDOW} after {CRASH_RECOVERY_LIMIT} "
                         f"automatic recoveries (last {att.get('exit_class') or att.get('admission')}); recovery stopped. "
                         f"Evidence: {evidence}. work decide retry resumes it; work cancel abandons.")
        return True

    def shutdown_async(self, team: str, cwd, reason: str) -> None:
        """Native shutdown can take minutes; never stall the loop on it."""
        def run():
            result = self.native.shutdown(team, cwd, force=True)
            self.log({"event": "shutdown", "team": team, "reason": reason, **result})
            return result
        self.call_async("shutdown:" + team, run)

    # ---- the loop --------------------------------------------------------
    def tick(self) -> None:
        self.native.reap()
        for step in self.ledger.all():
            item = self.j.item(step["work_id"])
            if item is None:
                continue  # Not Conductor-managed (pre-Conductor journal entries).
            try:
                self.handle(step, item)
            except (GateError, OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError) as error:
                self.log({"event": "handle_error", "work_id": step["work_id"], "error": str(error)})
        self.budget()

    def handle(self, step: dict, item: dict) -> None:
        wid, phase = step["work_id"], step["phase"]
        att = self.j.attempt(wid)
        if step.get("cancelled"):
            return self.after_cancel(step, item, att)
        if phase == "completed":
            return self.completed(step, item, att)
        if item.get("blocked"):
            return
        if step.get("pending"):
            return self.pending(step, item)
        if phase == "registered" or (phase == "failed" and item.get("relaunch")):
            return self.launching(step, item, att)
        if phase == "failed":
            failure = step.get("failure") or {}
            return self.notify_lead(step, f"failed:{wid}:{step['revision']}",
                                    f"work {wid} failed (attempt {step['attempt']}, {failure.get('class')}): "
                                    f"{clip(failure.get('evidence'), 400)}. Decide: work decide retry (relaunch) or work cancel.")
        if phase == "bound":
            return self.startup(step, item, att)
        if phase in LIVE_PHASES:
            return self.live(step, item, att)

    # ---- launch and bind -------------------------------------------------
    def team_name(self, step: dict, item: dict, att_seq: int) -> tuple[str, str, Path]:
        workspace = Path(step["contract"]["workspace"])
        wid = step["work_id"]
        for _ in range(16):
            nonce = uuid.uuid4().hex[:4]
            text = (f"{slugify(wid)[:20]}-{nonce} work_id {wid}. Read the OMC step brief for this work_id (step status) "
                    f"after binding: it holds the assignment, scope and fixed acceptance. Publish blocked/awaiting_step_binding "
                    f"status, wait for the supervisor's binding message, then claim and execute. Done = the fixed acceptance "
                    f"passes with pinned files unchanged and every change inside scope; then request step_ready with evidence. "
                    f"Do not commit. The supervisor renews your claim while you are alive; keep working.")
            if item.get("continuation"):
                text += f" This is replacement attempt {att_seq}: first read {item['continuation']} (your previous thread's tail)."
            name = slugify(text)
            root = self.native.team_root(workspace, name)
            if not root.exists():
                return name, text, root
        raise GateError("could not allocate a fresh team name")

    def launching(self, step: dict, item: dict, att: dict | None) -> None:
        wid = step["work_id"]
        now = self.clock()
        if att and att.get("status") == "launching":
            return self.bind_when_ready(step, item, att)
        if item.get("launch_failures", 0) >= LAUNCH_FAILURE_LIMIT:
            item["blocked"] = "launch_failed"
            self.j.save_item(wid, item)
            self.notify_lead(step, f"blocked:{wid}:launch", f"work {wid}: {LAUNCH_FAILURE_LIMIT} team launches failed; "
                             f"last log {item.get('last_launch_log')}. Fix the cause, then work decide retry.")
            return
        if self.retry_after.get("launch:" + wid, now) > now:
            return
        seq = (att["seq"] + 1) if att else 1
        name, text, root = self.team_name(step, item, seq)
        if item.get("exempt_relaunch"):
            self.grant("relaunch", name, "worker-1", f"{wid}-a{seq}", f"Conductor relaunch after {item['exempt_relaunch']}")
            item.pop("exempt_relaunch")
        log = self.j.root / "evidence" / wid / f"launch-{seq}-{name}.log"
        pid = self.native.launch(Path(step["contract"]["workspace"]), text, item["profile"], item["role"], log)
        self.j.new_attempt(wid, status="launching", team=name, team_state_root=str(root), launch_pid=pid,
                           launch_log=str(log), workspace=step["contract"]["workspace"],
                           continuity=item.pop("next_continuity", "initial"), continuation=item.get("continuation"))
        self.j.save_item(wid, item)
        self.j.event(wid, "launched", team=name, seq=seq)
        self.log({"event": "launched", "work_id": wid, "team": name})

    def launch_failed(self, step, item, att, reason):
        wid = step["work_id"]
        att.update(status="launch_failed", ended_at=self.clock().isoformat(), failure=reason)
        self.j.save_attempt(att)
        item["launch_failures"] = item.get("launch_failures", 0) + 1
        item["last_launch_log"] = att.get("launch_log")
        self.j.save_item(wid, item)
        self.retry_after["launch:" + wid] = self.clock() + timedelta(seconds=60)
        self.j.event(wid, "launch_failed", reason=reason, team=att.get("team"))

    def bind_when_ready(self, step: dict, item: dict, att: dict) -> None:
        wid = step["work_id"]
        ts = Path(att["team_state_root"])
        config = read_json(ts / "config.json") or {}
        task = read_json(ts / "tasks" / "task-1.json")
        worker = next((w for w in config.get("workers", []) if isinstance(w, dict) and w.get("name") == "worker-1"), None)
        age = self.clock() - parse_ts(att["created_at"])
        if not (config and task and worker and worker.get("working_dir")):
            code = self.native.launch_exit(att.get("launch_pid") or 0)
            if (code not in (None, 0)) or age > LAUNCH_TIMEOUT:
                self.launch_failed(step, item, att, f"team launch exit {code}; log tail: "
                                   + tail((Path(att["launch_log"]).read_text(errors="replace") if Path(att["launch_log"]).exists() else ""), 600))
            return
        # Bind only an admitted provider (N2). The worker publishes its awaiting-binding
        # status, which is admission evidence, so waiting here cannot deadlock startup.
        la = launch_state(ts)
        outcome = (la.get("admission") or {}).get("outcome")
        if outcome in STARTUP_FAILURES or (outcome not in ADMITTED and age > LAUNCH_TIMEOUT):
            self.launch_failed(step, item, att, f"admission {outcome or 'missing'}; exit {json.dumps(la.get('exit'))}")
            self.shutdown_async(att["team"], step["contract"]["workspace"], "unadmitted launch")
            return
        if outcome not in ADMITTED:
            return
        started = la.get("started") or {}
        workspace = Path(worker["working_dir"])
        carried = None
        if item.get("carry"):
            carried = self.carry(Path(item["carry"]), workspace)
        args = {"team": att["team"], "task": "1", "worker": "worker-1", "workspace": str(workspace),
                "profile": item["profile"], "leader": step["contract"]["workspace"], "team_state_root": str(ts)}
        if step["phase"] == "failed":
            args["recovery"] = item.get("recovery_text") or "supervised replacement after a closed attempt"
            if carried:
                args["recovery"] += f"; retained partial change re-applied: {carried}"
        bound = self.execute("bind", wid, **args)
        att.update(status="bound", worker="worker-1", task="1", bound_at=self.clock().isoformat(), worktree=str(workspace),
                   carried=carried, launch_attempt_id=la["attempt_id"], admission=outcome, provider_pid=started.get("pid"),
                   process_start_identity=started.get("process_start_identity"), provider_created_at=started.get("created_at"))
        self.j.save_attempt(att)
        for key in ("relaunch", "carry", "recovery_text", "continuation"):
            item.pop(key, None)
        item["launch_failures"] = 0
        self.j.save_item(wid, item)
        self.j.event(wid, "bound", team=att["team"], attempt=bound["attempt"])
        self.bind_message(bound, att)

    def carry(self, checkpoint: Path, workspace: Path) -> str | None:
        """Re-apply a dead attempt's checkpointed edits into the replacement worktree."""
        patch = checkpoint / "tracked.patch"
        applied = []
        if patch.is_file() and patch.stat().st_size:
            result = subprocess.run(["git", "apply", "--binary", str(patch)], cwd=workspace, capture_output=True, text=True)
            if result.returncode:
                return f"patch {patch} did not apply: {tail(result.stderr, 300)}"
            applied.append("tracked.patch")
        untracked = checkpoint / "untracked"
        if untracked.is_dir():
            for path in untracked.rglob("*"):
                if path.is_file():
                    target = workspace / path.relative_to(untracked)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)
                    applied.append(str(path.relative_to(untracked)))
        return ", ".join(applied) if applied else None

    def bind_message(self, step: dict, att: dict) -> None:
        b = step["binding"]
        extra = f" Your previous thread's tail: {att['continuation']}." if att.get("continuation") else ""
        self.worker_message(step, f"bind:{step['work_id']}:{b['team']}",
                            f"Binding is durable: work_id {step['work_id']}, revision {step['revision']}, task {b['task']}, "
                            f"profile {b['profile']}. Read `step status` for the brief, scope and fixed acceptance; claim; "
                            f"execute. Request step_ready with evidence when the fixed acceptance passes. The supervisor "
                            f"renews your claim while you are alive and routes requests; do not message leader-fixed.{extra}")

    # ---- startup (bound, unclaimed) ----------------------------------------
    def observe_launch(self, att: dict) -> dict:
        la = launch_state(Path(att["team_state_root"]), att.get("worker") or "worker-1")
        started = la.get("started") or {}
        changed = False
        if la.get("attempt_id") and la["attempt_id"] != att.get("launch_attempt_id") and att.get("status") in {"bound", "live", "recovered"}:
            att.update(launch_attempt_id=la["attempt_id"], provider_pid=started.get("pid"),
                       process_start_identity=started.get("process_start_identity"), provider_created_at=started.get("created_at"))
            changed = True
        elif started and att.get("launch_attempt_id") == la.get("attempt_id") and att.get("provider_pid") != started.get("pid"):
            att.update(provider_pid=started.get("pid"), process_start_identity=started.get("process_start_identity"),
                       provider_created_at=started.get("created_at"))
            changed = True
        outcome = (la.get("admission") or {}).get("outcome")
        if att.get("launch_attempt_id") == la.get("attempt_id") and outcome and att.get("admission") != outcome:
            att["admission"] = outcome
            changed = True
        if changed:
            self.j.save_attempt(att)
        return la

    def provider_alive(self, att: dict) -> bool | None:
        if not att.get("provider_pid"):
            return None
        return self.host.alive(att["provider_pid"], att.get("process_start_identity"))

    def thread(self, att: dict) -> None:
        """Record thread_id + rollout once; a resumed attempt re-verifies its rollout path."""
        if att.get("thread_id") and att.get("rollout_path") and att.get("rollout_verified", True):
            return
        if not att.get("provider_pid") or not att.get("worktree") or att.get("capture_tries", 0) >= 24:
            return
        found = capture_thread(self.host, att["provider_pid"], att["worktree"],
                               att.get("provider_created_at") or att["created_at"], self.sessions)
        att["capture_tries"] = att.get("capture_tries", 0) + 1
        if found and (not att.get("thread_id") or found["thread_id"] == att["thread_id"]):
            att.update(found, rollout_verified=True)
            self.j.event(att["work_id"], "thread_captured", thread_id=found["thread_id"], method=found["method"])
        self.j.save_attempt(att)

    def startup(self, step: dict, item: dict, att: dict | None) -> None:
        wid = step["work_id"]
        if not att:
            return
        la = self.observe_launch(att)
        b = step["binding"]
        self.bind_message(step, att)
        alive = self.provider_alive(att)
        failed = att.get("admission") in STARTUP_FAILURES or alive is False
        if not failed:
            self.thread(att)
            return
        evidence = (f"admission={att.get('admission')}; provider pid {att.get('provider_pid')} alive={alive}; "
                    f"exit={json.dumps(la.get('exit'))}")
        try:
            self.execute("startup-failed", wid, evidence=evidence)
        except GateError as error:
            # Native termination proof may lag the death by a few seconds.
            self.log({"event": "startup_failed_pending", "work_id": wid, "error": str(error)})
            return
        now = self.clock().isoformat()
        att.update(status="startup_failed", exit=la.get("exit"), ended_at=now, died_at=now)
        self.j.save_attempt(att)
        self.j.event(wid, "startup_failed", team=b["team"], admission=att.get("admission"))
        self.shutdown_async(b["team"], b.get("leader"), "startup failed before claim")
        if self.crash_loop(step, item, att, (la.get("dir") or "") and str(la["dir"])):
            return
        item.update(relaunch=True, next_continuity="fresh_cold", exempt_relaunch="startup failure",
                    recovery_text=f"startup failure before claim ({att.get('admission') or 'provider exited'}); nothing was claimed")
        self.j.save_item(wid, item)

    # ---- live claims ----------------------------------------------------
    def live(self, step: dict, item: dict, att: dict | None) -> None:
        if not att:
            return
        if att.get("status") == "recovering":
            return self.recovering(step, item, att)
        if att.get("status") == "recovered":
            return self.adopting(step, item, att)
        if att.get("status") == "bound":
            att["status"] = "live"
            self.j.save_attempt(att)
        la = self.observe_launch(att)
        alive = self.provider_alive(att)
        if alive is False or (att.get("status") == "dead"):
            return self.death(step, item, att, la)
        self.thread(att)
        self.renew(step, att)
        self.route(step, item)

    def activity(self, step: dict, att: dict) -> datetime | None:
        stamps = [parse_ts(step.get("updated_at"))]
        if att.get("rollout_path"):
            try:
                stamps.append(datetime.fromtimestamp(os.path.getmtime(att["rollout_path"]), timezone.utc))
            except OSError:
                pass
        status = read_json(Path(att["team_state_root"]) / "workers" / step["binding"]["worker"] / "status.json") or {}
        stamps.append(parse_ts(status.get("updated_at")))
        stamps = [s for s in stamps if s]
        return max(stamps) if stamps else None

    def renew(self, step: dict, att: dict) -> None:
        """N4: only for a live provider whose worker shows activity in the last lease window."""
        b = step["binding"]
        task = read_json(Path(att["team_state_root"]) / "tasks" / f"task-{b['task']}.json") or {}
        claim = task.get("claim") or {}
        lease = parse_ts(claim.get("leased_until"))
        now = self.clock()
        if (task.get("status") != "in_progress" or claim.get("owner") != b["worker"] or not lease
                or lease - now > RENEW_BEFORE or lease <= now):
            return
        attempt_id = att.get("launch_attempt_id")
        if not attempt_id or (claim.get("launch_attempt_id") and claim["launch_attempt_id"] != attempt_id):
            # The claim belongs to another launch (a replaced worker); never extend it.
            return
        active = self.activity(step, att)
        if not active or now - active > LEASE_WINDOW:
            self.notify_lead(step, f"idle:{step['work_id']}:{claim.get('leased_until')}",
                             f"work {step['work_id']}: worker alive but no activity for {LEASE_WINDOW}; its claim was not renewed "
                             f"and expires at {claim.get('leased_until')}.")
            return
        reply = self.native.api("renew-task-claim", {"team_name": b["team"], "task_id": b["task"], "worker": b["worker"],
                                                     "claim_token": claim.get("token"), "launch_attempt_id": attempt_id},
                                b.get("leader"))
        if reply.get("ok"):
            att["renewals"] = att.get("renewals", 0) + 1
            self.j.save_attempt(att)
        else:
            self.log({"event": "renew_refused", "work_id": step["work_id"], "error": reply.get("error")})

    # ---- routing requests and decisions -------------------------------------
    def route(self, step: dict, item: dict) -> None:
        wid, phase = step["work_id"], step["phase"]
        cmd = f"{self.runtime_command()} work decide --input '{{\"work_id\":\"{wid}\",\"decision\":\"continue|revise|hold|finish\",\"reason\":\"…\",\"next_action\":\"…\",\"expected_proof\":\"…\"}}'"
        if phase == "awaiting_lead":
            request = step["request"]
            if request["kind"] == "consult":
                self.notify_lead(step, f"consult:{request['id']}",
                                 f"work {wid} consult: {clip(request['evidence'], 700)}\nDecide: {cmd}")
            else:
                proof = step.get("proof")
                if proof and (parse_ts(proof.get("at")) or datetime.min.replace(tzinfo=timezone.utc)) >= parse_ts(request["at"]):
                    result = "PASSED" if proof.get("ok") else f"FAILED (exit {proof.get('returncode')})"
                    detail = "" if proof.get("ok") else "\n" + tail(Path(proof["output"]).read_text(errors="replace")
                                                                   if proof.get("output") and Path(proof["output"]).is_file() else "", 1500)
                    if proof.get("integrity_error"):
                        detail += f"\nintegrity: {proof['integrity_error']}"
                    self.notify_lead(step, f"ready:{request['id']}:{proof.get('at')}",
                                     f"work {wid} step_ready; acceptance {result}. Worker evidence: {clip(request['evidence'], 500)}"
                                     f"{detail}\nDecide (finish requires the pass): {cmd}")
                elif not step.get("needs_retry"):
                    self.start_check(step, item)
                else:
                    self.notify_lead(step, f"ready-retry:{request['id']}",
                                     f"work {wid} step_ready again after a failed check; record a classified revise or hold: {cmd}")
        elif phase == "awaiting_ack":
            decision = step["decision"]
            text = (f"Durable decision for work_id {wid}: {decision['decision']} (decision_id {decision['id']}). "
                    f"Reason: {clip(decision['reason'], 600)} Next: {clip(decision['next_action'], 600)} "
                    f"Expected proof: {clip(decision['expected_proof'], 300)}. Read step status, ack it, then act.")
            self.worker_message(step, f"decision:{decision['id']}", text)
            if self.clock() - parse_ts(decision["at"]) > DECISION_REMINDER:
                self.worker_message(step, f"decision-reminder:{decision['id']}", "Reminder: " + text)
        if phase in {"working", "awaiting_lead"}:
            self.direction(step)

    def start_check(self, step: dict, item: dict) -> None:
        wid = step["work_id"]
        check = item.get("check") or {}
        if check.get("request") == step["request"]["id"] and self.host.alive(check.get("pid"), None):
            return
        log = self.j.root / "evidence" / wid / f"check-{step['request']['id']}.log"
        pid = self.native.spawn_check(wid, step["revision"], log)
        item["check"] = {"request": step["request"]["id"], "pid": pid, "at": self.clock().isoformat(), "log": str(log)}
        self.j.save_item(wid, item)
        self.j.event(wid, "check_started", request=step["request"]["id"])

    def pending(self, step: dict, item: dict) -> None:
        """A check whose runner died leaves a pending intent; cancel it so it can rerun."""
        pending = step["pending"]
        if pending.get("operation") != "check":
            return
        if self.host.alive(pending.get("pid"), None) and pending.get("pid") != os.getpid():
            return
        child = pending.get("child")
        if child and self.host.alive(child.get("pid"), None):
            return
        try:
            self.execute("cancel-check", step["work_id"])
            self.j.event(step["work_id"], "check_cancelled", reason="runner exited")
        except GateError as error:
            self.log({"event": "cancel_check_refused", "work_id": step["work_id"], "error": str(error)})

    def direction(self, step: dict) -> None:
        ts = Path(step["binding"].get("team_state_root") or "")
        if not ts.name:
            return
        steps = [s for s in throttle.ledger_steps(ts, self.j.root / "steps.sqlite3") if s["work_id"] == step["work_id"]]
        finding = throttle.direction_review(ts, steps[0]) if steps else None
        if finding:
            self.notify_lead(step, finding.key, "Advisory (no worker paused): " + json.loads(throttle.render(finding))["text"]
                             + f" Signals: {json.dumps(finding.detail['signals'])[:600]}")

    # ---- death and recovery ---------------------------------------------
    def death(self, step: dict, item: dict, att: dict, la: dict) -> None:
        wid = step["work_id"]
        now = self.clock()
        if att.get("status") != "dead":
            att.update(status="dead", died_at=now.isoformat())
            self.j.save_attempt(att)
            self.j.event(wid, "worker_died", team=step["binding"]["team"], seq=att["seq"])
        exit = la.get("exit") if la.get("attempt_id") == att.get("launch_attempt_id") else None
        if not exit and now - parse_ts(att["died_at"]) < EXIT_EVIDENCE_GRACE:
            return  # N5 exit evidence is written before cleanup; give it a moment.
        if exit:
            exit = {**exit, "path": str(la["dir"] / "exit.json")}
        att.update(exit=exit, exit_class=exit_class(exit), ended_at=(exit or {}).get("ended_at") or att["died_at"])
        self.j.save_attempt(att)
        if self.crash_loop(step, item, att, (exit or {}).get("path")):
            return
        owner = owner_record(Path(att["team_state_root"]))
        if owner and not self.host.alive(owner.get("pid"), owner.get("process_started_at")):
            return self.orphan(step, item, att)
        self.publish_checkpoint(step, att)
        mode, prompt, reason = self.continuity(step, att, exit, la)
        launch_prompt = {"mode": mode, "prompt": prompt}
        if mode == "resume":
            launch_prompt["thread_id"] = att["thread_id"]
        att.update(status="recovering", recovery={"mode": mode, "reason": reason, "launch_prompt": launch_prompt,
                                                  "retries": 0})
        self.dispatch_recovery(step, att)
        self.j.event(wid, "recovery_requested", mode=mode, reason=reason, exit_class=att["exit_class"])

    def publish_checkpoint(self, step: dict, att: dict) -> None:
        """Native recovery requeues a claim only from a checkpoint of that exact claim
        (token + task version). A worker killed before its first checkpoint would be
        unrecoverable, so the Conductor publishes one as the worker; the highest
        sequence wins and carries the thread facts. Publishing checks owner, token
        and version, never the lease.
        """
        b = step["binding"]
        ts = Path(att["team_state_root"])
        task = read_json(ts / "tasks" / f"task-{b['task']}.json") or {}
        claim = task.get("claim") or {}
        if task.get("status") != "in_progress" or claim.get("owner") != b["worker"] or not claim.get("token"):
            self.log({"event": "checkpoint_skipped", "work_id": step["work_id"], "status": task.get("status")})
            return
        stem = b["task"] if str(b["task"]).startswith("task-") else f"task-{b['task']}"
        folder = ts / "checkpoints" / stem / hashlib.sha256(claim["token"].encode()).hexdigest()
        sequence = 1 + max((int(p.stem) for p in folder.glob("*.json") if p.stem.isdigit()), default=0)
        payload = {"source": "conductor", "reason": "provider death", "work_id": step["work_id"],
                   "exit_class": att.get("exit_class"), "thread_id": att.get("thread_id"),
                   "rollout_path": att.get("rollout_path"), "worktree": att.get("worktree"), "died_at": att.get("died_at")}
        payload = {k: clip(v, 4000) if isinstance(v, str) else v for k, v in payload.items()}
        reply = self.native.api("write-task-checkpoint", {
            "team_name": b["team"], "task_id": b["task"], "worker": b["worker"], "claim_token": claim["token"],
            "task_version": task.get("version"), "sequence": sequence, "resume_payload": payload},
            b.get("leader"), env={"OMC_TEAM_WORKER": f"{b['team']}/{b['worker']}"})
        if reply.get("ok"):
            att["checkpoint_sequence"] = sequence
            self.j.save_attempt(att)
            self.j.event(step["work_id"], "checkpoint_published", sequence=sequence)
        else:
            # Fall through: recover-worker reports a missing/stale checkpoint itself.
            self.log({"event": "checkpoint_refused", "work_id": step["work_id"], "error": reply.get("error")})

    def dispatch_recovery(self, step: dict, att: dict) -> None:
        """recover-worker (N6) while the runtime owner is alive; each dispatch has a fresh request id."""
        b, recovery = step["binding"], att["recovery"]
        request_id = f"{re.sub(r'[^A-Za-z0-9_-]', '-', step['work_id'])[:80]}-a{att['seq']}-{uuid.uuid4().hex[:8]}"
        recovery.update(request_id=request_id, requested_at=self.clock().isoformat(), retry_at=None)
        self.j.save_attempt(att)
        self.grant("recovery", b["team"], b["worker"], request_id,
                   f"Conductor {recovery['mode']} recovery after verified provider death ({att.get('exit_class')})")
        args = {"team_name": b["team"], "worker": b["worker"], "request_id": request_id,
                "timeout_ms": RECOVERY_TIMEOUT_MS, "launch_prompt": recovery["launch_prompt"]}
        self.call_async("recover:" + request_id,
                        lambda: self.native.api("recover-worker", args, b.get("leader"), timeout=RECOVERY_TIMEOUT_MS // 1000 + 60))

    def continuity(self, step: dict, att: dict, exit: dict | None, la: dict) -> tuple[str, str, str]:
        """resume the same thread; poison-pill guard falls back once to a distilled fresh start."""
        wid = step["work_id"]
        scrollback = ""
        if exit and exit.get("scrollback_path"):
            path = Path(exit["scrollback_path"])
            path = path if path.is_absolute() else la["dir"] / path.name
            if path.is_file():
                scrollback = tail(path.read_text(errors="replace"), 1500)
        facts = (f"OMC supervisor notice for work_id {wid}: your previous Codex process exited at "
                 f"{att.get('ended_at')} ({att.get('exit_class')}). The task claim was recovered under a new "
                 f"generation; the supervisor renews it while you are alive. Your worktree {att.get('worktree')} and "
                 f"its uncommitted edits are intact.\nLast captured terminal output:\n<<<\n{scrollback or '(none captured)'}\n>>>\n")
        nxt = (f"Next: run `{self.runtime_command()} step status --input '{{\"work_id\":\"{wid}\"}}' --json`, "
               f"then continue the assignment.")
        rollout = Path(att["rollout_path"]) if att.get("rollout_path") else None
        usable = bool(rollout and att.get("thread_id") and rollout.is_file() and (rollout_meta(rollout) or {}).get("id") == att["thread_id"])
        started = parse_ts(att.get("provider_created_at") or att.get("created_at"))
        ended = parse_ts(att.get("ended_at")) or self.clock()
        previous = next((a for a in reversed(self.j.attempts(wid)) if a["seq"] < att["seq"] and a.get("exit_class")), None)
        poison = (att.get("continuity") == "resume" and previous and previous.get("exit_class") == att.get("exit_class")
                  and started and ended - started <= POISON_WINDOW)
        if usable and not poison:
            return "resume", clip(facts + "This is your same thread, resumed. " + nxt
                                  + " Continue from your last action in this thread; do not restart from the brief.", MAX_PROMPT), "resume"
        if usable and poison:
            reason = f"poison-pill guard: resumed thread died again with {att.get('exit_class')} within {POISON_WINDOW}"
        elif not rollout or not att.get("thread_id"):
            reason = "thread not captured; cold start"
        elif not rollout.is_file():
            reason = f"rollout missing: {rollout}"
        else:
            reason = f"rollout unreadable or thread mismatch: {rollout}"
        try:
            if not rollout or not rollout.is_file():
                raise RolloutError(reason)
            distilled = distill(rollout, MAX_PROMPT - len(facts) - 600)
            mode_text = "fresh_distilled"
        except (RolloutError, OSError) as error:
            distilled, mode_text = f"(no usable rollout: {error})", "fresh_cold"
        att["continuity_next"] = mode_text
        self.j.save_attempt(att)
        prompt = (facts + f"This is a fresh thread ({reason}). Distilled tail of your previous thread:\n"
                  + distilled + "\n" + nxt + " Continue from the last recorded action rather than restarting.")
        return "fresh", clip(prompt, MAX_PROMPT), reason

    def recovering(self, step: dict, item: dict, att: dict) -> None:
        wid = step["work_id"]
        recovery = att["recovery"]
        key = "recover:" + recovery["request_id"]
        now = self.clock()
        if key in self.calls:
            reply = self.call_result(key)
            if reply is None:
                return
        elif recovery.get("retry_at"):
            if parse_ts(recovery["retry_at"]) <= now:
                self.dispatch_recovery(step, att)
            return
        else:
            # No call in flight (Conductor restarted): the native durable outcome decides.
            b = step["binding"]
            read = self.native.api("read-recovery-result", {"team_name": b["team"], "request_id": recovery["request_id"]},
                                   b.get("leader"))
            outcome = (read.get("data") or {}).get("outcome") or {}
            overdue = now - parse_ts(recovery["requested_at"]) > timedelta(milliseconds=RECOVERY_TIMEOUT_MS + 120_000)
            if read.get("ok") and outcome.get("kind") == "final":
                reply = {"ok": True, "data": {"result": outcome.get("result") or {}}}
            elif (read.get("error") or {}).get("code") == "recovery_result_not_found" or overdue:
                reply = {"ok": False, "error": {"code": "timeout", "message": "no durable recovery outcome"}}
            else:
                return  # Native recovery still pending.
        result = (reply.get("data") or {}).get("result") or {}
        if reply.get("ok") and result.get("outcome") in {"recovered", "already_running"}:
            mode = recovery["mode"]
            continuity = "resume" if mode == "resume" else att.get("continuity_next", "fresh_cold")
            att.update(status="replaced", recovery={**recovery, "result": {k: result.get(k) for k in ("outcome", "newPaneId", "recoveryId")}})
            self.j.save_attempt(att)
            self.j.new_attempt(wid, status="recovered", team=att["team"], team_state_root=att["team_state_root"],
                               worker=att.get("worker"), task=att.get("task"), worktree=att.get("worktree"),
                               workspace=att.get("workspace"), continuity=continuity,
                               thread_id=att["thread_id"] if mode == "resume" else None,
                               rollout_path=att.get("rollout_path") if mode == "resume" else None,
                               rollout_verified=mode != "resume",
                               recovered_from=att["seq"], recovery_request=recovery["request_id"])
            self.j.event(wid, "recovered", continuity=continuity, outcome=result.get("outcome"))
            return
        error = reply.get("error") or result.get("error") or result
        if result.get("outcome") == "commit_unknown":
            code = "commit_unknown"
        else:
            code = error.get("code") if isinstance(error, dict) else error
        owner = owner_record(Path(att["team_state_root"]))
        if owner and not self.host.alive(owner.get("pid"), owner.get("process_started_at")):
            return self.orphan(step, item, att)
        if code in TRANSIENT_RECOVERY and recovery.get("retries", 0) < RECOVERY_RETRIES:
            recovery.update(retries=recovery.get("retries", 0) + 1, retry_at=(now + RECOVERY_RETRY_DELAY).isoformat(),
                            last_error=error)
            self.j.save_attempt(att)
            self.j.event(wid, "recovery_retry", code=code, retries=recovery["retries"])
            return
        att.update(status="recovery_failed", recovery={**recovery, "error": error})
        self.j.save_attempt(att)
        item["blocked"] = "recovery_failed"
        self.j.save_item(wid, item)
        self.notify_lead(step, f"blocked:{wid}:recovery:{att['seq']}",
                         f"work {wid}: native recover-worker failed ({json.dumps(error)[:400]}) after {att.get('exit_class')}. "
                         f"Claim and worktree preserved. work decide retry tries again; work cancel abandons.")

    def adopting(self, step: dict, item: dict, att: dict) -> None:
        """Wait for the replacement to adopt the native reservation, then record it in the journal."""
        wid = step["work_id"]
        b = step["binding"]
        task = read_json(Path(att["team_state_root"]) / "tasks" / f"task-{b['task']}.json") or {}
        adoption = task.get("recovery_adoption") or {}
        adopted_at = parse_ts(adoption.get("adopted_at"))
        # An earlier generation's adoption stays on the task; only this recovery's counts.
        fresh = adoption.get("request_id") == att.get("recovery_request") or bool(
            adopted_at and adopted_at >= parse_ts(att["created_at"]) - timedelta(seconds=5))
        if not (task.get("status") == "in_progress" and (task.get("claim") or {}).get("owner") == b["worker"]
                and adoption.get("replacement_worker") == b["worker"] and fresh):
            if self.clock() - parse_ts(att["created_at"]) > ADOPTION_TIMEOUT:
                item["blocked"] = "adoption_timeout"
                self.j.save_item(wid, item)
                self.notify_lead(step, f"blocked:{wid}:adopt:{att['seq']}",
                                 f"work {wid}: replacement worker has not adopted its recovered claim in {ADOPTION_TIMEOUT}.")
            return
        previous = next((a for a in self.j.attempts(wid) if a["seq"] == att.get("recovered_from")), {})
        recovery = (f"supervised {att['continuity']} replacement after {previous.get('exit_class')}; "
                    f"exit evidence {(previous.get('exit') or {}).get('path')}")
        try:
            adopted = self.execute("adopt", wid, worker=b["worker"], profile=b["profile"], failure_class="environment",
                                   recovery=recovery, preserve=True, crash=True, continuity=att["continuity"])
        except GateError as error:
            self.log({"event": "adopt_pending", "work_id": wid, "error": str(error)})
            return
        la = launch_state(Path(att["team_state_root"]), b["worker"])
        started = la.get("started") or {}
        att.update(status="live", launch_attempt_id=la.get("attempt_id"), provider_pid=started.get("pid"),
                   process_start_identity=started.get("process_start_identity"), provider_created_at=started.get("created_at"),
                   admission=(la.get("admission") or {}).get("outcome"), adopted_at=self.clock().isoformat())
        self.j.save_attempt(att)
        self.j.event(wid, "adopted", attempt=adopted["attempt"], continuity=att["continuity"])

    def orphan(self, step: dict, item: dict, att: dict) -> None:
        """Owner verified dead: close in this journal, relaunch the same work_id with retained edits."""
        wid = step["work_id"]
        evidence = f"runtime owner dead (verified by process identity); worker {att.get('exit_class')}"
        try:
            retired = self.execute("retire-orphan", wid, evidence=evidence)
        except GateError as error:
            self.log({"event": "retire_orphan_refused", "work_id": wid, "error": str(error)})
            return
        att.update(status="orphaned", ended_at=att.get("ended_at") or self.clock().isoformat())
        self.j.save_attempt(att)
        continuation, mode = None, "fresh_cold"
        if att.get("rollout_path") and Path(att["rollout_path"]).is_file():
            try:
                text = distill(Path(att["rollout_path"]))
                path = self.j.root / "evidence" / wid / f"continuation-{att['seq']}.md"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
                continuation, mode = str(path), "fresh_distilled"
            except (RolloutError, OSError):
                pass
        item.update(relaunch=True, carry=retired["checkpoint"], next_continuity=mode, exempt_relaunch="runtime owner death",
                    recovery_text=f"runtime owner died; checkpoint {retired['checkpoint']}")
        if continuation:
            item["continuation"] = continuation
        self.j.save_item(wid, item)
        self.j.event(wid, "orphan_retired", continuity=mode)

    # ---- completion and cancellation -----------------------------------------
    def completed(self, step: dict, item: dict, att: dict | None) -> None:
        wid = step["work_id"]
        b = step.get("binding") or {}
        self.notify_lead(step, f"completed:{wid}", f"work {wid} completed (attempt {step['attempt']}); "
                         f"checked proof {(step.get('proof') or {}).get('output')}. Review and integrate when ready.")
        ts = Path(b.get("team_state_root") or "")
        last = parse_ts(item.get("shutdown_requested"))
        if ts.name and (not last or self.clock() - last > timedelta(minutes=2)) and throttle.completed_team_ready(
                ts, self.clock(), grace=timedelta(0), database=self.j.root / "steps.sqlite3"):
            self.native.shutdown_completed(ts, self.log, b.get("leader"))
            item["shutdown_requested"] = self.clock().isoformat()
            self.j.save_item(wid, item)

    def after_cancel(self, step: dict, item: dict, att: dict | None) -> None:
        """Cancel is explicit abandonment: stop the team (native shutdown still preserves the worktree)."""
        b = step.get("binding") or {}
        team, cwd = b.get("team"), b.get("leader")
        if att and att.get("status") == "launching":
            team, cwd = att["team"], step["contract"]["workspace"]
        if team and not item.get("cancel_shutdown"):
            self.shutdown_async(team, cwd, "work cancelled")
            item["cancel_shutdown"] = self.clock().isoformat()
            self.j.save_item(step["work_id"], item)
            self.j.event(step["work_id"], "cancelled", team=team)

    # ---- budget (advisory, unchanged policy) -----------------------------------
    def budget(self) -> None:
        if not self.budget_file:
            return
        try:
            import dispatch_budget
            snapshot = dispatch_budget.snapshot(dispatch_budget.load(self.budget_file))
            dispatch_budget.atomic_write(self.budget_file.with_suffix(".status.json"), {"at": self.clock().isoformat(), **snapshot})
        except (OSError, ValueError, TypeError) as error:
            self.log({"event": "budget_inspect_error", "error": str(error)})
            return
        for step in self.ledger.all():
            ts = Path((step.get("binding") or {}).get("team_state_root") or "")
            if not ts.name or step["phase"] == "completed":
                continue
            for finding in throttle.budget_findings(ts, snapshot):
                if finding.recipient == LEADER:
                    self.notify_lead(step, finding.key, json.loads(throttle.render(finding))["text"])
            break

    # ---- the lead ---------------------------------------------------------
    def live_work(self) -> bool:
        for step in self.ledger.all():
            item = self.j.item(step["work_id"])
            if item is None or step.get("cancelled") or step["phase"] == "completed":
                continue
            if step["phase"] != "failed" or item.get("relaunch"):
                return True
        return False

    def lead_summary(self) -> str:
        events = self.j.events_since(self.lead_seen)
        lines = [f"{e['at'][11:19]} {e['work_id'] or '-'} {e['kind']}" + (f" ({e.get('continuity') or e.get('team') or ''})")
                 for e in events if e["kind"] != "lead_notice"][-25:]
        return ("OMC Conductor: your previous lead pane exited while work was live; this resumes your session. "
                "Workers kept running. Since you left: " + ("; ".join(lines) or "no lifecycle changes")
                + f". Run `{self.runtime_command()} work status` before deciding anything.")

    def supervise_lead(self) -> str:
        """'ok', 'relaunched', 'exit' (nothing live and no lead) or 'gone' (session ended)."""
        if self.lead is None:
            return "ok"
        if not self.lead.session_exists():
            return "gone"
        if self.lead.alive():
            self.lead_seen = self.clock().isoformat()
            return "ok"
        if not self.live_work():
            return "exit"
        now = self.clock()
        self.lead_relaunches = [t for t in self.lead_relaunches if now - t < LEAD_RELAUNCH_WINDOW]
        if len(self.lead_relaunches) >= LEAD_RELAUNCH_LIMIT:
            return "ok"  # Workers continue; the user can reattach and restart the lead.
        try:
            pane = self.lead.relaunch(self.lead_summary())
        except (GateError, OSError) as error:
            self.log({"event": "lead_relaunch_failed", "error": str(error)})
            return "ok"
        self.lead_relaunches.append(now)
        self.j.event(None, "lead_resumed", pane=pane, session_id=self.lead.session_id)
        self.lead_seen = now.isoformat()
        return "relaunched"


# ---------------------------------------------------------------------------
# Acceptance preflight (§5)
# ---------------------------------------------------------------------------

COLLECTION_ERRORS = re.compile(r"ERROR collecting|errors? during collection|collected 0 items|no tests ran"
                               r"|file or directory not found|Interrupted:|^SyntaxError", re.MULTILINE)
MISSING_MODULE = re.compile(r"ModuleNotFoundError: No module named '([^']+)'")


def cannot_run(output: str, returncode: int, argv: list[str], scope: list[str]) -> bool:
    """A check that cannot exercise the behavior, as opposed to a legitimately red one.

    pytest usage/collection exits (2-5) and collection markers never prove anything.
    A missing module outside the registered scope is a broken harness; a missing
    symbol or module the worker is asked to create is an honest red.
    """
    if not returncode:
        return False
    joined = " ".join(argv)
    if "pytest" in joined and returncode in (2, 3, 4, 5):
        return True
    if COLLECTION_ERRORS.search(output):
        return True
    for module in MISSING_MODULE.findall(output):
        path = module.replace(".", "/")
        if not any(path == s.removesuffix(".py") or path.startswith(s.rstrip("/") + "/")
                   or s.startswith(path + "/") or s.removesuffix(".py") == path for s in scope):
            return True
    return False


def preflight(workspace: Path, args: dict, revision: str = "HEAD", window: int = PREFLIGHT_WINDOW) -> dict:
    """Run the fixed acceptance in a throwaway worktree with the clean check environment.

    Rejects missing files, timeouts over the maximum, collection/import errors,
    checks that time out, and an acceptance that already passes. Returns the red output.
    A check allowed more than `window` seconds that is still running then is reported
    as unverified rather than blocking the lead for up to an hour.
    """
    timeout = int(args.get("timeout_seconds", 300))
    require(1 <= timeout <= MAX_ACCEPTANCE_SECONDS,
            f"timeout_seconds {timeout} exceeds the {MAX_ACCEPTANCE_SECONDS}s maximum; it is not clamped")
    budget = min(timeout, window)
    files = args.get("acceptance_files") or []
    falsifiers = args.get("falsifiers", [])
    tripwire.validate_falsifiers(falsifiers)
    missing = [f for f in [*files, *(n for f in falsifiers if isinstance(f, dict) for n in f.get("files", []))]
               if not (workspace / f).is_file()]
    require(not missing, "acceptance files do not exist: " + ", ".join(missing))
    # Resolved: macOS temp lives under the /var symlink, which tripwire refuses.
    scratch = Path(tempfile.mkdtemp(prefix="omc-preflight-")).resolve()
    tree = scratch / "tree"
    git(workspace, "worktree", "add", "--detach", "-q", str(tree), revision)
    try:
        checks = tripwire.prepare(tree, files, args["acceptance_argv"], falsifiers, args.get("brief", ""))["checks"]
        results = []
        for check in checks:
            folder = scratch / check["name"]
            folder.mkdir()
            result = tripwire.run_checks([check], tree, folder, "preflight", budget, lambda child: None)[0]
            output = Path(result["output"]).read_text(errors="replace")
            results.append({"name": check["name"], "returncode": result["returncode"], "seconds": round(result["seconds"], 1),
                            "output": tail(output, 4000), "argv": check["argv"]})
        first = results[0]
        for r in results:
            if r["returncode"] == 124 and budget < timeout:
                r["unverified"] = f"still running after the {budget}s preflight window"
                continue
            require(r["returncode"] != 124, f"preflight: check {r['name']} timed out after {timeout}s:\n{r['output']}")
            require(not cannot_run(r["output"], r["returncode"], r["argv"], args.get("scope") or []),
                    f"preflight: check {r['name']} cannot run (collection/import error, exit {r['returncode']}):\n{r['output']}")
        if first.get("unverified"):
            return {"red": None, "checks": results}
        if first["returncode"] == 0:
            require(bool(args.get("acceptance_passes_reason")),
                    "preflight: the acceptance already passes on the baseline, so it cannot prove the change; "
                    "fix the check or supply acceptance_passes_reason")
        return {"red": first["returncode"] != 0, "checks": results}
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", str(tree)], cwd=workspace, capture_output=True)
        shutil.rmtree(scratch, ignore_errors=True)


# ---------------------------------------------------------------------------
# Lead surface: work add|status|decide|amend|cancel
# ---------------------------------------------------------------------------

def open_journal() -> Journal:
    leader = Path(os.environ.get("OMC_TEAM_LEADER_CWD") or os.getcwd())
    native = pair_runtime.Native(leader)
    return Journal(Ledger(pair_runtime.journal_root(native), native))


def default_profile(kind: str) -> str:
    if kind == "review":
        return "omc-review"
    return os.environ.get("OMC_CODEX_WORKER_PROFILE") or "omc-pair"


def work_add(j: Journal, args: dict, run_preflight=preflight) -> dict:
    kind = args.get("kind", "implementation")
    require(kind in PROFILE_ROLES, "unsupported kind")
    profile = args.pop("profile", None) or default_profile(kind)
    require(profile in ({"omc-review"} if kind == "review" else pair_runtime.IMPLEMENTATION_PROFILES),
            "profile must match review or implementation kind")
    workspace = Path(args["workspace"]).resolve(strict=True)
    checked = None
    if kind == "implementation":
        checked = run_preflight(workspace, args)
    passes_reason = args.pop("acceptance_passes_reason", None)
    step = j.ledger.execute("register", args)
    item = {"profile": profile, "role": PROFILE_ROLES[kind], "preflight": checked, "added_at": utcnow().isoformat()}
    if passes_reason:
        item["acceptance_passes_reason"] = passes_reason
    j.save_item(step["work_id"], item)
    j.event(step["work_id"], "added", profile=profile)
    return {"work_id": step["work_id"], "phase": "queued", "profile": profile,
            "preflight": checked and {"red": checked["red"], "acceptance_output": checked["checks"][0]["output"]}}


def lease_left(step: dict, att: dict | None) -> str:
    b = step.get("binding") or {}
    if not att or not b.get("team_state_root"):
        return "-"
    task = read_json(Path(b["team_state_root"]) / "tasks" / f"task-{b.get('task', '1')}.json") or {}
    lease = parse_ts((task.get("claim") or {}).get("leased_until"))
    if not lease:
        return "-"
    seconds = int((lease - utcnow()).total_seconds())
    return "expired" if seconds <= 0 else f"{seconds // 60}m"


def work_rows(j: Journal, host: Host | None = None) -> list[dict]:
    host = host or Host()
    rows = []
    for step in j.ledger.all():
        item = j.item(step["work_id"])
        if item is None:
            continue
        att = j.attempt(step["work_id"])
        phase = "cancelled" if step.get("cancelled") else step["phase"]
        if item.get("blocked"):
            phase += f"!{item['blocked']}"
        alive = "-"
        if att and att.get("provider_pid") and step["phase"] not in {"completed", "failed", "registered"}:
            alive = "alive" if host.alive(att["provider_pid"], att.get("process_start_identity")) else "dead"
        elif att and att.get("status") in {"launching", "recovering", "recovered"}:
            alive = att["status"]
        pending = "-"
        if step.get("pending"):
            pending = "check-running" if step["pending"].get("operation") == "check" else "native-pending"
        elif step["phase"] == "awaiting_lead":
            proof = step.get("proof")
            pending = step["request"]["kind"] + (f" ({'pass' if proof.get('ok') else 'FAIL'})" if proof else "")
        elif step["phase"] == "awaiting_ack":
            pending = "ack:" + step["decision"]["decision"]
        rows.append({"work_id": step["work_id"], "phase": phase, "attempt": step["attempt"],
                     "continuity": (att or {}).get("continuity", "-"), "worker": alive,
                     "lease": lease_left(step, att), "pending": pending})
    return rows


def render_table(rows: list[dict]) -> str:
    columns = ["work_id", "phase", "attempt", "worker", "continuity", "lease", "pending"]
    widths = {c: max([len(c)] + [len(str(r[c])) for r in rows]) for c in columns}
    lines = ["  ".join(c.ljust(widths[c]) for c in columns)]
    lines += ["  ".join(str(r[c]).ljust(widths[c]) for c in columns) for r in rows]
    return "\n".join(lines)


def work_decide(j: Journal, args: dict) -> dict:
    wid = args["work_id"]
    item = j.item(wid)
    require(item is not None, "unknown work_id (not added with work add)")
    step = j.ledger.read(wid)
    if args.get("decision") == "retry":
        # Clears a Conductor block or relaunches a failed attempt; the Conductor does the rest.
        require(item.get("blocked") or step["phase"] == "failed", "retry applies to a blocked or failed item")
        require(not step.get("cancelled"), "work was cancelled")
        if step["phase"] == "failed":
            item.update(relaunch=True, recovery_text=args.get("recovery") or args.get("reason") or "lead-directed retry")
            if step.get("checkpoint"):
                item["carry"] = step["checkpoint"]
        if item.get("blocked") in {"recovery_failed", "crash_loop"}:
            att = j.attempt(wid)
            if att and att.get("status") in {"recovery_failed", "dead"}:
                att["status"] = "dead"  # The next tick recovers it again.
                j.save_attempt(att)
            item["crash_window_start"] = utcnow().isoformat()
        item.pop("blocked", None)
        item["launch_failures"] = 0
        j.save_item(wid, item)
        j.event(wid, "lead_retry")
        return {"work_id": wid, "retry": True}
    require(step["phase"] == "awaiting_lead", f"no outstanding request (phase {step['phase']})")
    fields = {k: args[k] for k in ("decision", "reason", "next_action", "expected_proof", "failure_class", "recovery") if k in args}
    result = j.ledger.execute("decide", {"work_id": wid, "revision": step["revision"],
                                         "request_id": step["request"]["id"], **fields})
    return {"work_id": wid, "phase": result["phase"], "decision": result["decision"]["decision"]}


def work_amend(j: Journal, args: dict, run_preflight=preflight) -> dict:
    wid = args["work_id"]
    step = j.ledger.read(wid)
    root = Path(args.get("workspace") or step["contract"]["workspace"]).resolve(strict=True)
    baseline = args.get("baseline") or git(root, "rev-parse", "HEAD").decode().strip()
    contract = step["contract"]
    checks = {"timeout_seconds": contract["timeout_seconds"], "acceptance_argv": contract["acceptance_argv"],
              "acceptance_files": sorted(contract["acceptance_hashes"]), "brief": contract["brief"],
              "scope": contract["scope"], "acceptance_passes_reason": args.get("acceptance_passes_reason")}
    checked = run_preflight(root, checks, baseline)
    payload = {**{k: v for k, v in args.items() if k != "work_id"}, "baseline": baseline, "workspace": str(root)}
    if step["phase"] == "failed":
        result = j.ledger.execute("amend-contract", {"work_id": wid, "revision": step["revision"], **payload})
    else:
        result = j.ledger.execute("amend-live", {"work_id": wid, "revision": step["revision"], **payload,
                                                 "preflight": {"red": checked["red"]}})
        item = j.item(wid)
        if item is not None and result.get("binding"):
            j.event(wid, "amended_live", baseline=baseline)
    return {"work_id": wid, "phase": result["phase"], "baseline": result["contract"]["baseline"],
            "preflight_output": checked["checks"][0]["output"]}


def work_cancel(j: Journal, args: dict) -> dict:
    step = j.ledger.read(args["work_id"])
    result = j.ledger.execute("cancel", {"work_id": step["work_id"], "revision": step["revision"], "reason": args.get("reason")})
    return {"work_id": result["work_id"], "phase": "cancelled"}


def work_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="work", description="Lead verbs: add, status, decide, amend, cancel")
    parser.add_argument("verb", choices=("add", "status", "decide", "amend", "cancel", "help"))
    parser.add_argument("work_id", nargs="?")
    parser.add_argument("--input", default=None)
    parser.add_argument("--input-file", default=None)
    parser.add_argument("--json", action="store_true")
    parsed = parser.parse_args(argv)
    try:
        if parsed.verb == "help":
            print((Path(__file__).resolve().parent / "STEP_PROTOCOL.md").read_text())
            return 0
        args = json.loads(Path(parsed.input_file).read_text() if parsed.input_file else (parsed.input or "{}"))
        if parsed.work_id:
            args.setdefault("work_id", parsed.work_id)
        j = open_journal()
        if parsed.verb == "status":
            rows = work_rows(j)
            if args.get("work_id"):
                step = j.ledger.read(args["work_id"])
                detail = {"step": step, "attempts": j.attempts(args["work_id"]), "item": j.item(args["work_id"])}
                print(json.dumps({"ok": True, "data": detail}) if parsed.json else render_table(
                    [r for r in rows if r["work_id"] == args["work_id"]]) + "\n" + json.dumps(
                    {k: step.get(k) for k in ("request", "decision", "proof", "failure")}, indent=1)[:3000])
            else:
                print(json.dumps({"ok": True, "data": rows}) if parsed.json else render_table(rows))
            return 0
        handler = {"add": work_add, "decide": work_decide, "amend": work_amend, "cancel": work_cancel}[parsed.verb]
        print(json.dumps({"ok": True, "data": handler(j, args)}))
        return 0
    except (GateError, KeyError, OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        return 1


# ---------------------------------------------------------------------------
# Daemon entry point
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--budget-file", type=Path)
    parser.add_argument("--lead-pane")
    parser.add_argument("--lead-session-id")
    parser.add_argument("--lead-resume-script", type=Path)
    parser.add_argument("--poll-seconds", type=float, default=POLL_SECONDS)
    args = parser.parse_args()
    require(bool(os.environ.get("OMC_PAIR_JOURNAL")), "OMC_PAIR_JOURNAL is required")
    args.log.parent.mkdir(parents=True, exist_ok=True)

    def log(record: dict) -> None:
        with args.log.open("a") as handle:
            handle.write(json.dumps({"at": utcnow().isoformat(), **record}, default=str) + "\n")

    os.chdir(args.project)
    native_gate = pair_runtime.Native(args.project, args.runtime.parent.parent)
    journal = Journal(Ledger(pair_runtime.journal_root(native_gate), native_gate))
    lock = (journal.root / "conductor.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log({"event": "already_running"})
        return 0
    threading.Thread(target=throttle.observe, args=(argparse.Namespace(
        log=args.log, project=args.project, runtime=args.runtime, session=args.session), log), daemon=True).start()
    lead = Lead(args.session, args.lead_pane, args.lead_session_id, args.lead_resume_script)
    codex_home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    conductor = Conductor(journal, NativeOps(args.runtime, args.runtime.parent.parent), Host(), lead, args.runtime,
                          codex_home / "sessions", log=log, budget_file=args.budget_file)
    log({"event": "start", "session": args.session, "journal": str(journal.root), "pid": os.getpid(),
         "lead_session_id": args.lead_session_id})
    def terminated(*_):
        # Normal exit kills a lead-less, work-less session; a signal used to skip
        # that, leaving dead remain-on-exit worker panes holding the session open.
        orphan = lead.session_exists() and not lead.alive() and not conductor.live_work()
        log({"event": "exit", "reason": "sigterm_orphan_session" if orphan else "sigterm"})
        if orphan:
            lead.kill_session()
        sys.exit(0)

    signal.signal(signal.SIGTERM, terminated)
    while True:
        try:
            conductor.tick()
        except Exception as error:  # noqa: BLE001 - the daemon must outlive one bad tick
            log({"event": "tick_error", "error": f"{type(error).__name__}: {error}"})
        state = conductor.supervise_lead()
        if state == "gone":
            log({"event": "exit", "reason": "session_gone"})
            return 0
        if state == "exit":
            log({"event": "exit", "reason": "lead_pane_gone_no_live_work"})
            lead.kill_session()
            return 0
        time.sleep(args.poll_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
