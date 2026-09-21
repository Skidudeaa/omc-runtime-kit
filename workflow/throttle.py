#!/usr/bin/env python3
"""External check-in timer for an omc-pair (B) session.

Hyper-focus removes an agent's ability to judge whether the next attempt is
worth it, so the stop decision is moved outside the agent: this process watches
durable team state and injects a `throttle_checkin` mailbox message when

  * a worker consult/step_ready has waited too long for a leader decision,
  * a blocked worker's claim lease is close to expiry with no decision, or
  * a working worker has gone quiet with no message for too long.

It never edits task lifecycle, never resends uncertain messages, and never
kills anything. It exits when the B tmux session it belongs to disappears.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sqlite3
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pair_runtime import process_identity

LEADER = "leader-fixed"
SENDER = "omc-pair-throttle"
LEADER_WAIT = timedelta(minutes=10)
WORKER_QUIET = timedelta(minutes=25)
LEASE_WARNING = timedelta(minutes=3)
REPEAT_EVERY = timedelta(minutes=5)
POLL_SECONDS = 30
REQUEST_KINDS = {"consult", "step_ready"}


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def read_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def body_json(message: dict) -> dict:
    try:
        value = json.loads(message.get("body", ""))
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


@dataclass
class Finding:
    kind: str            # leader_pending | lease_warning | worker_quiet
    team: str
    recipient: str
    key: str             # dedupe/rate-limit key
    detail: dict = field(default_factory=dict)


def ledger_steps(team_root: Path) -> list[dict]:
    database = team_root.parent.parent / "pair-ledger/steps.sqlite3"
    if not database.is_file():
        return []
    connection = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        return [json.loads(row[0]) for row in connection.execute("SELECT body FROM steps")
                if json.loads(row[0]).get("binding", {}).get("team") == team_root.name]
    finally:
        connection.close()


def evaluate_steps(team_root: Path, now: datetime, steps: list[dict]) -> list[Finding]:
    findings = []
    for step in steps:
        phase = step["phase"]
        if phase in {"completed", "failed"}:
            continue
        binding = step["binding"]
        task = read_json(team_root / "tasks" / ("task-" + binding["task"] + ".json")) or {}
        lease = parse_ts((task.get("claim") or {}).get("leased_until"))
        detail = {"work_id": step["work_id"], "revision": step["revision"], "phase": phase,
                  "worker": binding["worker"], "task_id": binding["task"], "attempt": step["attempt"]}
        reason = None
        since = parse_ts(step.get("updated_at")) or now
        age = now - since
        if step.get("pending") and age >= timedelta(minutes=2):
            reason = "transition_pending" if step["pending"]["operation"] != "check" else "acceptance_running_or_interrupted"
        elif phase == "awaiting_lead" and now - parse_ts(step["request"]["at"]) >= LEADER_WAIT:
            reason = "awaiting_lead"
        elif phase == "awaiting_ack" and now - parse_ts(step["decision"]["at"]) >= timedelta(minutes=3):
            reason = "awaiting_ack"
        elif phase == "held" and age >= LEADER_WAIT:
            reason = "held"
        elif phase == "working" and step.get("activity") and process_identity(step["activity"]["pid"]) == step["activity"]["started"]:
            if now > parse_ts(step["activity"]["expected_until"]):
                reason = "command_overdue"
        elif phase in {"working", "claimed"} and age >= WORKER_QUIET:
            # No thinking stream inference: a quiet live process can be busy or stalled.
            reason = "progress_unknown"
        if reason:
            findings.append(Finding("step_attention", team_root.name, LEADER,
                                    f"step:{step['work_id']}:{reason}:{step['revision']}", {**detail, "reason": reason}))
        if lease and lease - now <= LEASE_WARNING:
            findings.append(Finding("step_attention", team_root.name, LEADER,
                                    f"step-lease:{step['work_id']}:{lease.isoformat()}",
                                    {**detail, "reason": "claim_expired" if lease <= now else "claim_expiring", "leased_until": lease.isoformat()}))
    return findings


def evaluate(team_root: Path, now: datetime) -> list[Finding]:
    """Pure inspection of one team's durable state. No side effects."""
    config = read_json(team_root / "config.json") or {}
    team = str(config.get("name") or team_root.name)
    steps = ledger_steps(team_root)
    findings = evaluate_steps(team_root, now, steps)
    enrolled = {step["binding"]["worker"] for step in steps}

    mailboxes: dict[str, list[dict]] = {}
    for path in (team_root / "mailbox").glob("*.json"):
        data = read_json(path) or {}
        mailboxes[path.stem] = [m for m in data.get("messages", []) if isinstance(m, dict)]
    leader_inbox = mailboxes.get(LEADER, [])

    # Decisions the leader has actually sent, keyed by the request they answer.
    answered: set[str] = set()
    for worker, messages in mailboxes.items():
        if worker == LEADER:
            continue
        for m in messages:
            if m.get("from_worker") == LEADER:
                reply_to = body_json(m).get("reply_to")
                if isinstance(reply_to, str):
                    answered.add(reply_to)

    tasks: dict[str, dict] = {}
    for path in (team_root / "tasks").glob("task-*.json"):
        task = read_json(path)
        if task and isinstance(task.get("id"), str):
            tasks[task["id"]] = task

    workers = [w for w in config.get("workers", []) if isinstance(w, dict) and isinstance(w.get("name"), str)]
    last_message_from: dict[str, datetime] = {}
    for m in leader_inbox:
        sender = m.get("from_worker")
        created = parse_ts(m.get("created_at"))
        if isinstance(sender, str) and created and created > last_message_from.get(sender, datetime.min.replace(tzinfo=timezone.utc)):
            last_message_from[sender] = created

    # 1. Unanswered consult/step_ready -> leader check-in; 2. lease near expiry.
    pending_workers: set[str] = set()
    for m in leader_inbox:
        body = body_json(m)
        if body.get("kind") not in REQUEST_KINDS:
            continue
        message_id = m.get("message_id")
        created = parse_ts(m.get("created_at"))
        sender = m.get("from_worker")
        if sender in enrolled or not isinstance(message_id, str) or not created or not isinstance(sender, str) or message_id in answered:
            continue
        task_id = str(body.get("task_id", ""))
        task = tasks.get(task_id, {})
        if task.get("status") in ("completed", "failed"):
            continue  # request superseded by a lifecycle transition
        pending_workers.add(sender)
        waited = now - created
        detail = {"request_message_id": message_id, "request_kind": body.get("kind"), "worker": sender,
                  "task_id": task_id, "step_id": body.get("step_id"), "waited_minutes": round(waited.total_seconds() / 60, 1)}
        if waited >= LEADER_WAIT:
            findings.append(Finding("leader_pending", team, LEADER, f"pending:{message_id}", detail))
        lease = parse_ts((task.get("claim") or {}).get("leased_until"))
        if lease is not None and lease - now <= LEASE_WARNING:
            findings.append(Finding("lease_warning", team, LEADER, f"lease:{task_id}:{lease.isoformat()}",
                                    {**detail, "leased_until": lease.isoformat(), "minutes_left": round((lease - now).total_seconds() / 60, 1)}))

    # 3. Working worker with no message for too long.
    for w in workers:
        name = w["name"]
        if name in pending_workers or name in enrolled:
            continue
        status = read_json(team_root / "workers" / name / "status.json") or {}
        if status.get("state") != "working":
            continue
        last = last_message_from.get(name) or parse_ts(status.get("updated_at"))
        if last is None:
            continue
        quiet = now - last
        if quiet >= WORKER_QUIET:
            findings.append(Finding("worker_quiet", team, name, f"quiet:{name}:{status.get('current_task_id')}",
                                    {"worker": name, "task_id": status.get("current_task_id"),
                                     "quiet_minutes": round(quiet.total_seconds() / 60, 1)}))
    return findings


def render(finding: Finding) -> str:
    d = finding.detail
    if finding.kind == "step_attention":
        text = (f"Step {d['work_id']} attempt {d['attempt']} needs attention: {d['reason']}. "
                "Read step status and native claim state before acting. Resolve the recorded request, acknowledgement, "
                "or transition; do not infer a dead or stalled worker from silence. A native pending intent must be reconciled, not replayed.")
    elif finding.kind == "leader_pending":
        text = (f"Worker {d['worker']} has waited {d['waited_minutes']} min on its {d['request_kind']} "
                f"(task {d['task_id']}, step {d['step_id']}, message {d['request_message_id']}). "
                "Stop your current thread at the next tool boundary and send a correlated decision or an explicit hold. "
                "Use the recorded budget and evidence; do not leave useful work waiting on repeated private experiments.")
    elif finding.kind == "lease_warning":
        text = (f"Lease for task {d['task_id']} (worker {d['worker']}) expires at {d['leased_until']} "
                f"({d['minutes_left']} min). Its {d['request_kind']} {d['request_message_id']} is still unanswered. "
                "Decide now or tell the worker to checkpoint and release; do not let it expire silently.")
    else:
        text = (f"No message from you for {d['quiet_minutes']} min while working on task {d['task_id']}. "
                "At your next safe boundary send progress (evidence, hypothesis, attempts used and any explicit budget) "
                "or consult if the thread is not converging. An announced long-running command may continue; say so.")
    return json.dumps({"kind": "throttle_checkin", "trigger": finding.kind, **d, "text": text})


def lead_alive(session: str, self_window: str = "throttle") -> bool:
    """True while the B session has a live pane other than the throttle's own window.

    Keying on the session alone is wrong: the throttle's own window keeps the
    session alive after the lead exits, so it would never stop and would block A.
    """
    result = subprocess.run(["tmux", "list-panes", "-t", session, "-s", "-F", "#{window_name}\t#{pane_dead}"],
                            capture_output=True, text=True)
    if result.returncode != 0:
        return False
    for line in result.stdout.splitlines():
        window, _, dead = line.partition("\t")
        if window != self_window and dead.strip() != "1":
            return True
    return False


def team_belongs_to_session(team_root: Path, session: str) -> bool:
    config = read_json(team_root / "config.json") or {}
    tmux_session = str(config.get("tmux_session") or "")
    return tmux_session.split(":", 1)[0] == session


def send(runtime: Path, project: Path, finding: Finding, log) -> None:
    payload = {"team_name": finding.team, "from_worker": SENDER, "to_worker": finding.recipient, "body": render(finding)}
    result = subprocess.run([str(runtime), "team", "api", "send-message", "--input", json.dumps(payload), "--json"],
                            cwd=project, capture_output=True, text=True, timeout=60)
    outcome: dict = {"ok": False}
    try:
        parsed = json.loads(result.stdout)
        outcome = {"ok": parsed.get("ok"), "notification": (parsed.get("data") or {}).get("notification_outcome")}
    except ValueError:
        outcome["stderr"] = result.stderr[-300:]
    log({"event": "sent", "trigger": finding.kind, "team": finding.team, "to": finding.recipient, "key": finding.key, **outcome})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, help="B tmux session name this throttle belongs to")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path, help="B omc runtime (bin/omc-pair-runtime)")
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--poll-seconds", type=int, default=POLL_SECONDS)
    args = parser.parse_args()
    args.log.parent.mkdir(parents=True, exist_ok=True)

    def log(record: dict) -> None:
        with args.log.open("a") as handle:
            handle.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), **record}) + "\n")

    from pair_runtime import Native
    native = Native(args.project, args.runtime.parent.parent)
    team_dir = native.team_root("pair-ledger").parent

    log({"event": "start", "session": args.session, "project": str(args.project), "pid": os.getpid()})
    last_sent: dict[str, datetime] = {}
    while True:
        if not lead_alive(args.session):
            log({"event": "exit", "reason": "lead_pane_gone"})
            # Take the now-empty session down with us so it cannot block A.
            subprocess.run(["tmux", "kill-session", "-t", args.session], capture_output=True)
            return 0
        now = datetime.now(timezone.utc)
        if team_dir.is_dir():
            for team_root in sorted(p for p in team_dir.iterdir() if p.is_dir()):
                if not team_belongs_to_session(team_root, args.session):
                    continue
                try:
                    findings = evaluate(team_root, now)
                except (OSError, ValueError, sqlite3.Error) as error:
                    log({"event": "inspect_error", "team": team_root.name, "error": str(error)})
                    continue
                for finding in findings:
                    previous = last_sent.get(finding.key)
                    if previous and now - previous < REPEAT_EVERY:
                        continue
                    try:
                        send(args.runtime, args.project, finding, log)
                    except (OSError, subprocess.SubprocessError) as error:
                        log({"event": "send_error", "key": finding.key, "error": str(error)})
                    last_sent[finding.key] = now
        time.sleep(args.poll_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
