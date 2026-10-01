#!/usr/bin/env python3
"""Evidence and liveness check-ins for an omc-pair session.

Watch durable team state and inject a `throttle_checkin` mailbox message when

  * a worker consult/step_ready has waited too long for a leader decision,
  * a blocked worker's claim lease is close to expiry with no decision, or
  * a working worker has gone quiet with no message for too long, or
  * recorded reports, failed checks or lead instructions repeat unchanged.

After every native task and bound step in a team is completed, shut that team
down through the native lifecycle gate. This preserves dirty worktrees and
recovery evidence while releasing idle Codex workers.

Repetition is a cue for judgment, not proof of wasted work. Time, complexity
and failed-attempt counts never establish loss of direction by themselves.

Successful notices are delivered once per issue identity, retained in the log
across restarts. A changed revision, lease stage or quiet period can notify again.
Stopped teams only surface uncertain native transitions; held work does not
generate lease alarms. Failed deliveries remain retryable with backoff.

It never edits task lifecycle or resends uncertain messages. It exits when the
B tmux session it belongs to disappears.
"""
from __future__ import annotations

import argparse
import fcntl
import threading
import hashlib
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
import dispatch_budget
import typesafe_direction

LEADER = "leader-fixed"
SENDER = "omc-pair-throttle"
LEADER_WAIT = timedelta(minutes=10)
WORKER_QUIET = timedelta(minutes=25)
LEASE_WARNING = timedelta(minutes=3)
REPEAT_EVERY = timedelta(minutes=5)
POLL_SECONDS = 30
COMPLETED_GRACE = timedelta(minutes=2)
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


def ledger_steps(team_root: Path, database: Path | None = None) -> list[dict]:
    database = database or team_root.parent.parent / "pair-ledger/steps.sqlite3"
    if not database.is_file():
        return []
    connection = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=2)
    try:
        steps = [json.loads(row[0]) for row in connection.execute("SELECT body FROM steps")]
        steps = [s for s in steps if s.get("binding", {}).get("team") == team_root.name]
        for step in steps:
            step["_recent"] = []
            through = (step.get("assessment") or {}).get("through_revision", 0)
            rows = connection.execute("""SELECT operation, revision, at, body FROM events
                WHERE work_id=? AND revision>? AND operation IN ('progress','decide','check-result')
                ORDER BY seq DESC LIMIT 12""", (step["work_id"], through))
            for operation, revision, at, body in rows:
                event = json.loads(body)
                if event.get("binding") != step.get("binding") or event.get("claim") != step.get("claim"):
                    continue  # Do not attribute an old owner/generation's activity to this worker.
                step["_recent"].append({"operation": operation, "revision": revision, "at": at,
                                        **{k: event.get(k) for k in ("progress", "decision", "proof")}})
            step["_recent"].reverse()
        return steps
    finally:
        connection.close()


def direction_review(team_root: Path, step: dict) -> Finding | None:
    """Surface observable repetition for the lead; never diagnose semantic drift."""
    recent = step.get("_recent", [])
    signals = []
    for operation, count, reason in (("progress", 3, "repeated_worker_report"),
                                     ("decide", 3, "repeated_lead_direction"),
                                     ("check-result", 2, "unchanged_failed_check")):
        events = [e for e in recent if e["operation"] == operation][-count:]
        if len(events) != count:
            continue
        signatures = []
        for event in events:
            if operation == "progress":
                signature = " ".join(str((event.get("progress") or {}).get("evidence", "")).split())
            elif operation == "decide":
                decision = event.get("decision") or {}
                signature = ([decision.get(k) for k in ("decision", "reason", "next_action", "expected_proof")]
                             if decision.get("decision") in {"continue", "revise"} else None)
            else:
                proof = event.get("proof") or {}
                signature = ([proof.get("tree"), proof.get("returncode"),
                              [(c.get("name"), c.get("returncode"), c.get("output_sha256")) for c in proof.get("checks", [])]]
                             if proof.get("ok") is False and proof.get("unchanged") is True and proof.get("tree")
                             and proof.get("checks") and all(c.get("output_sha256") for c in proof["checks"]) else None)
            signatures.append(signature)
        if signatures[0] and all(s == signatures[0] for s in signatures):
            signals.append({"reason": reason, "revisions": [e["revision"] for e in events],
                            "fingerprint": hashlib.sha256(json.dumps(signatures[0], sort_keys=True).encode()).hexdigest()})
    if not signals:
        return None
    def clip(value):
        return str(value or "")[:1200]
    trail = []
    for event in recent[-8:]:
        item = {k: event[k] for k in ("operation", "revision", "at")}
        if event["operation"] == "progress":
            item["evidence"] = clip((event.get("progress") or {}).get("evidence"))
        elif event["operation"] == "decide":
            item.update({k: clip((event.get("decision") or {}).get(k)) for k in ("reason", "next_action")})
        else:
            item.update({k: (event.get("proof") or {}).get(k) for k in ("ok", "returncode", "tree", "output")})
        trail.append(item)
    identity = [step.get("claim"), (step.get("assessment") or {}).get("through_revision"),
                [(s["reason"], s["fingerprint"]) for s in signals]]
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return Finding("direction_review", team_root.name, LEADER, f"direction:{step['work_id']}:{key}", {
        "work_id": step["work_id"], "revision": step["revision"], "worker": step["binding"]["worker"],
        "task_id": step["binding"]["task"], "objective": clip(step["contract"].get("objective", step["contract"]["brief"])),
        "assignment": clip(step["contract"]["brief"]), "signals": signals, "recent_evidence": trail,
        "journal": str(team_root.parent.parent / "pair-ledger/steps.sqlite3"), "automatic_pause": False})


def evaluate_steps(team_root: Path, now: datetime, steps: list[dict], *, stopped: bool = False) -> list[Finding]:
    findings = []
    for step in steps:
        phase = step["phase"]
        if phase in {"completed", "failed"}:
            continue
        # Stopped teams retain their ledger for recovery. Old holds and leases
        # are not fresh work; an uncertain native transition still needs attention.
        if stopped and not step.get("pending"):
            continue
        binding = step["binding"]
        task = read_json(team_root / "tasks" / ("task-" + binding["task"] + ".json")) or {}
        lease = parse_ts((task.get("claim") or {}).get("leased_until"))
        detail = {"work_id": step["work_id"], "revision": step["revision"], "phase": phase,
                  "worker": binding["worker"], "task_id": binding["task"], "attempt": step["attempt"]}
        reason = None
        since = parse_ts(step.get("updated_at")) or now
        age = now - since
        active_command = step.get("activity") and process_identity(step["activity"]["pid"]) == step["activity"]["started"]
        if step.get("pending") and age >= timedelta(minutes=2):
            reason = "transition_pending" if step["pending"]["operation"] != "check" else "acceptance_running_or_interrupted"
        elif phase == "awaiting_lead" and now - parse_ts(step["request"]["at"]) >= LEADER_WAIT:
            reason = "awaiting_lead"
        elif phase == "awaiting_ack" and now - parse_ts(step["decision"]["at"]) >= timedelta(minutes=3):
            reason = "awaiting_ack"
        elif phase == "held" and age >= LEADER_WAIT:
            reason = "held"
        elif phase == "working" and active_command:
            if now > parse_ts(step["activity"]["expected_until"]):
                reason = "command_overdue"
        elif phase in {"working", "claimed"} and age >= WORKER_QUIET:
            # No thinking stream inference: a quiet live process can be busy or stalled.
            reason = "progress_unknown"
        if reason:
            findings.append(Finding("step_attention", team_root.name, LEADER,
                                    f"step:{step['work_id']}:{reason}:{step['revision']}", {**detail, "reason": reason}))
        if not stopped and phase != "held" and lease and lease - now <= LEASE_WARNING:
            lease_reason = "claim_expired" if lease <= now else "claim_expiring"
            findings.append(Finding("step_attention", team_root.name, LEADER,
                                    f"step-lease:{step['work_id']}:{lease.isoformat()}:{lease_reason}",
                                    {**detail, "reason": lease_reason, "leased_until": lease.isoformat()}))
        # Lifecycle/lease issues take priority. An announced live command is
        # already an observable activity; do not re-label it as repetition.
        if phase in {"working", "awaiting_lead"} and not step.get("pending") and not active_command and (not lease or lease > now):
            review = direction_review(team_root, step)
            if review:
                findings.append(review)
    return findings


def evaluate(team_root: Path, now: datetime) -> list[Finding]:
    """Pure inspection of one team's durable state. No side effects."""
    config = read_json(team_root / "config.json") or {}
    team = str(config.get("name") or team_root.name)
    stopped = config.get("lifecycle_state") == "stopped"
    steps = ledger_steps(team_root)
    findings = evaluate_steps(team_root, now, steps, stopped=stopped)
    if stopped:
        return findings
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
            stage = "expired" if lease <= now else "expiring"
            findings.append(Finding("lease_warning", team, LEADER, f"lease:{task_id}:{lease.isoformat()}:{stage}",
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
            findings.append(Finding("worker_quiet", team, name, f"quiet:{name}:{status.get('current_task_id')}:{last.isoformat()}",
                                    {"worker": name, "task_id": status.get("current_task_id"),
                                     "quiet_minutes": round(quiet.total_seconds() / 60, 1)}))
    return findings


def budget_findings(team_root: Path, budget: dict) -> list[Finding]:
    """One notice per hold, only to workers with unfinished active tasks.

    Keys deliberately exclude growing token counts. Increasing spend must not
    generate a new wake to tell a stopped worker to remain stopped.
    """
    if (read_json(team_root / "config.json") or {}).get("lifecycle_state") == "stopped":
        return []
    tasks = [read_json(p) for p in (team_root / "tasks").glob("task-*.json")]
    unfinished = [t for t in tasks if t and t.get("status") not in {"completed", "failed", "cancelled"}]
    if not unfinished:
        return []
    hard = budget["hard_limit_reached"]
    if not hard and not budget.get("lead_review_due", budget.get("lead_review_required", False)):
        return []
    kind = "budget_stop" if hard else "budget_review"
    episode = (json.dumps(budget["limits"], sort_keys=True) if hard
               else str(budget["reviewed_through_raw_tokens"]))
    # A lead shared by multiple teams receives only one notice for this episode.
    key = f"{kind}:{budget['session']}:{episode}"
    detail = {k: budget[k] for k in ("raw_tokens", "max_raw_tokens", "host_seven_day_raw_tokens",
                                    "max_host_seven_day_raw_tokens", "stop_reasons")}
    findings = [Finding(kind, team_root.name, LEADER, key + ":leader", detail)]
    if hard:
        workers = {t.get("owner") for t in unfinished if t.get("status") == "in_progress" and t.get("owner")}
        for worker in sorted(workers):
            status = read_json(team_root / "workers" / worker / "status.json") or {}
            if status.get("state") in {"idle", "blocked", "completed", "done"}:
                continue
            findings.append(Finding(kind, team_root.name, worker,
                                    key + ":" + team_root.name + ":" + worker, detail))
    return findings


def notice_id(kind: str, team: str, recipient: str, key: str) -> str:
    # Budget notices deliberately share one leader notice across session teams.
    scope = "" if kind in {"budget_stop", "budget_review"} else team
    return json.dumps([kind, scope, recipient, key], separators=(",", ":"))


def sent_notice_ids(log_path: Path) -> set[str]:
    """Remember successful deliveries, including records from older monitors."""
    keys = set()
    if log_path.exists():
        for line in log_path.read_text().splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("event") == "sent" and row.get("ok") and row.get("key"):
                kind, key = row.get("trigger", ""), row["key"]
                if key.startswith("step-lease:") and not key.endswith((":claim_expired", ":claim_expiring")):
                    # Old records did not distinguish warning from expiry. Their
                    # embedded lease timestamp and send time recover that stage.
                    lease = parse_ts(key.split(":", 2)[2])
                    at = parse_ts(row.get("at"))
                    if lease and at:
                        key += ":claim_expired" if lease <= at else ":claim_expiring"
                keys.add(notice_id(kind, row.get("team", ""), row.get("to", LEADER), key))
    return keys


@dataclass
class NoticeHistory:
    sent: set[str]
    attempted: dict[str, datetime] = field(default_factory=dict)

    def due(self, finding: Finding, now: datetime) -> bool:
        identity = notice_id(finding.kind, finding.team, finding.recipient, finding.key)
        previous = self.attempted.get(identity)
        return identity not in self.sent and (previous is None or now - previous >= REPEAT_EVERY)

    def deliver(self, runtime: Path, project: Path, finding: Finding, now: datetime, log) -> None:
        if not self.due(finding, now):
            return
        identity = notice_id(finding.kind, finding.team, finding.recipient, finding.key)
        self.attempted[identity] = now
        if send(runtime, project, finding, log):
            self.sent.add(identity)


def render(finding: Finding) -> str:
    d = finding.detail
    if finding.kind == "typesafe_observation":
        return json.dumps({"kind": "workflow_observation", "trigger": finding.kind, **d,
            "automatic_pause": False, "acknowledgement_required": False,
            "text": "Optional TypeSafe observation on the cited records. It may be wrong or lack context. "
                    "Keep working; no reply, assessment, permission or extra check is required. "
                    "Use it only if the actual evidence changes the best route to the user's objective. "
                    "Useful long experiments and architectural departures may continue. "
                    "The lead's assumptions are as disposable as the worker's. Discard an irrelevant observation. "
                    "Any direction change uses the existing native decision path; this message grants no authority."})
    elif finding.kind == "budget_review":
        text = ("OMC worker traffic crossed another million raw tokens. At the next meaningful decision, inspect "
                "artifacts and repeated attempts and record `omc budget decide` with evidence and the next action. "
                "This notice is advisory: useful work and dispatch may continue without acknowledgement. "
                "Raw traffic does not measure the account's weighted weekly allowance.")
    elif finding.kind == "budget_stop":
        text = ("The session or host reached its hard raw-token budget. At the next safe boundary, "
                "checkpoint and pause the worker through the native step lifecycle. Do not launch or continue implementation. "
                "Preserve claims, worktrees, and evidence; report the state to the user.")
    elif finding.kind == "direction_review":
        text = ("Review direction against the objective and attached evidence, including your own instructions. "
                "These are repeated records, not a verdict that the work is wasted. Check whether the repetition is an intentional "
                "experiment, whether anything new was learned, and whether the current route still advances the objective. "
                "Continue a useful deep experiment; cut an irrelevant pursuit or change a contradicted approach. "
                "Record your evidence and next_action with leader step progress. That records an assessment only: "
                "to change or pause worker execution, use the existing correlated consult/decide/ack path. "
                "No worker was paused and no attempt was consumed by this notice.")
    elif finding.kind == "step_attention":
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


def observation_packets(team_root, now):
    """Read-only input for the optional observer, separate from required check-ins."""
    packets = []
    for step in ledger_steps(team_root):
        if step['phase'] not in {'working', 'awaiting_lead'} or step.get('pending'):
            continue
        activity = step.get('activity')
        if activity and process_identity(activity['pid']) == activity['started']:
            continue
        task = read_json(team_root / 'tasks' / ('task-' + step['binding']['task'] + '.json')) or {}
        if task.get('status') != 'in_progress':
            continue
        lease = parse_ts((task.get('claim') or {}).get('leased_until'))
        if lease and lease <= now:
            continue
        item = typesafe_direction.packet(team_root, step)
        if item:
            packets.append(item)
    return packets


def observation_finding(item):
    return Finding('typesafe_observation', Path(item['team_root']).name, LEADER,
                   'typesafe:' + item['key'], {k: item[k] for k in ('work_id', 'revision', 'signals', 'audit')})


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
        if window not in {self_window, "throttle", "conductor", "jev"} and dead.strip() != "1":
            return True
    return False


def team_belongs_to_session(team_root: Path, session: str) -> bool:
    config = read_json(team_root / "config.json") or {}
    tmux_session = str(config.get("tmux_session") or "")
    return tmux_session.split(":", 1)[0] == session


def team_roots(default_dir: Path, ledger_index: Path, session: str) -> list[Path]:
    """Discover linked baseline teams through the lead's existing cage index."""
    dirs = {default_dir}
    if ledger_index.exists():
        if ledger_index.is_symlink():
            raise ValueError("linked cage journal index")
        for line in ledger_index.read_text().splitlines():
            journal = Path(json.loads(line))
            if not journal.is_absolute():
                raise ValueError("invalid cage journal path")
            journal = journal.resolve()
            if (journal.name != "pair-ledger" or journal.parent.name != "state"
                    or journal.parent.parent.name != ".omc"):
                raise ValueError("invalid cage journal path")
            dirs.add(journal.parent / "team")
    return sorted(team for directory in dirs if directory.is_dir()
                  for team in directory.iterdir() if team.is_dir() and not team.is_symlink()
                  and team_belongs_to_session(team, session))


def completed_team_ready(team_root: Path, now: datetime, *, grace: timedelta = COMPLETED_GRACE,
                         database: Path | None = None) -> bool:
    """Require native and supervised terminal proof before automatic shutdown."""
    config = read_json(team_root / "config.json") or {}
    # Native writes active|shutting_down|stopped (or omits it); never "running".
    if not (team_root / "config.json").is_file() or config.get("lifecycle_state") in {"shutting_down", "stopped"}:
        return False
    tasks = [read_json(path) for path in (team_root / "tasks").glob("task-*.json")]
    if not tasks or any(not task or task.get("status") != "completed"
                        or not parse_ts(task.get("completed_at"))
                        or now - parse_ts(task["completed_at"]) < grace for task in tasks):
        return False
    steps = ledger_steps(team_root, database)
    task_ids = {str(task["id"]) for task in tasks}
    return (bool(steps) and {str((step.get("binding") or {}).get("task")) for step in steps} == task_ids
            and all(step.get("phase") == "completed" and not step.get("pending") for step in steps))


def shutdown_completed(runtime: Path, team_root: Path, log, project: Path | None = None) -> None:
    """Let native status and shutdown arbitrate termination and dirty-worktree preservation."""
    project = project or team_root.parents[3]  # <project>/.omc/state/team/<name>
    status = subprocess.run([str(runtime), "team", "status", team_root.name], cwd=project,
                            capture_output=True, text=True, timeout=60)
    lines = set(status.stdout.splitlines())
    if (status.returncode or f"team={team_root.name} phase=completed" not in lines
            or "leader_next_action=shutdown" not in lines):
        log({"event": "terminal_status_changed", "team": team_root.name,
             "exit": status.returncode, "output": status.stdout + status.stderr})
        return
    result = subprocess.run([str(runtime), "team", "shutdown", team_root.name], cwd=project,
                            capture_output=True, text=True, timeout=120)
    config = read_json(team_root / "config.json") or {}
    log({"event": "terminal_shutdown", "team": team_root.name, "exit": result.returncode,
         "lifecycle_state": config.get("lifecycle_state"), "output": result.stdout + result.stderr})


def send(runtime: Path, project: Path, finding: Finding, log) -> bool:
    payload = {"team_name": finding.team, "from_worker": SENDER, "to_worker": finding.recipient, "body": render(finding)}
    result = subprocess.run([str(runtime), "team", "api", "send-message", "--input", json.dumps(payload), "--json"],
                            cwd=project, capture_output=True, text=True,
                            timeout=2 if finding.kind == 'typesafe_observation' else 60)
    outcome: dict = {"ok": False}
    try:
        parsed = json.loads(result.stdout)
        outcome = {"ok": parsed.get("ok"), "notification": (parsed.get("data") or {}).get("notification_outcome")}
    except ValueError:
        outcome["stderr"] = result.stderr[-300:]
    log({"event": "sent", "trigger": finding.kind, "team": finding.team, "to": finding.recipient, "key": finding.key, **outcome})
    return result.returncode == 0 and outcome.get("ok") is True


def observe(args, log):
    """Independent fast evidence loop. It has no lifecycle, budget or worker authority.

    Also usable alongside an older frozen monitor. A session lock prevents duplicate
    inference/delivery if an integrated monitor and a companion overlap.
    """
    advisor = typesafe_direction.Advisor.configured(args.log.with_suffix('.typesafe.jsonl'), args.project)
    log({'event': 'typesafe_observer', 'mode': advisor.mode, 'available': not advisor.disabled,
         'context_version': typesafe_direction.CONTEXT_VERSION, 'poll_seconds': 2,
         'token_budget_per_hour': advisor.token_budget})
    if advisor.disabled:
        return
    lock_path = Path.home() / '.local/share/omc-pair/throttle' / (args.session + '.jev.lock')
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log({'event': 'typesafe_observer_already_running'})
            return
        from pair_runtime import Native
        default = Native(args.project, args.runtime.parent.parent).team_root('pair-ledger').parent.parent / 'pair-ledger'
        index = Path.home() / '.local/share/omc-pair/sessions' / (args.session + '.ledgers.jsonl')
        previous = None
        while lead_alive(args.session):
            try:
                roots = team_roots(default.parent / 'team', index, args.session)
                journals = typesafe_direction.evidence_journals(default, index)
                packets = typesafe_direction.collect_packets(roots, journals)
                identity = [(p['work_id'], p['snapshot'], typesafe_direction.fingerprint(p['state'])) for p in packets]
                if identity != previous:
                    log({'event': 'typesafe_inputs', 'eligible_work_items': len(packets),
                         'journals': len(journals), 'retrieved_records': sum(len(p['state']['retrieved']) for p in packets)})
                    previous = identity
                for item in advisor.poll(packets):
                    send(args.runtime, Path(item['team_root']).parents[3], observation_finding(item), log)
                if advisor.disabled:
                    log({'event': 'typesafe_observer_disabled'})
                    return
            except Exception as error:
                # Only the error class: selected evidence or credentials must not leak through exception text.
                log({'event': 'typesafe_observer_error', 'error': type(error).__name__})
            time.sleep(2)
        log({'event': 'typesafe_observer_exit', 'reason': 'lead_pane_gone'})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, help="B tmux session name this throttle belongs to")
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--runtime", required=True, type=Path, help="B omc runtime (bin/omc-pair-runtime)")
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--budget-file", type=Path)
    parser.add_argument("--observer-only", action="store_true", help="Run only Jev evidence observation alongside an existing monitor")
    parser.add_argument("--poll-seconds", type=int, default=POLL_SECONDS)
    args = parser.parse_args()
    args.log.parent.mkdir(parents=True, exist_ok=True)

    def log(record: dict) -> None:
        with args.log.open("a") as handle:
            handle.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), **record}) + "\n")

    if args.observer_only:
        observe(args, log)
        return 0
    threading.Thread(target=observe, args=(args, log), daemon=True).start()
    from pair_runtime import Native
    native = Native(args.project, args.runtime.parent.parent)
    team_dir = native.team_root("pair-ledger").parent
    ledger_index = Path.home() / ".local/share/omc-pair/sessions" / (args.session + ".ledgers.jsonl")

    log({"event": "start", "session": args.session, "project": str(args.project), "pid": os.getpid()})
    notices = NoticeHistory(sent_notice_ids(args.log))
    while True:
        lead_present = lead_alive(args.session)
        now = datetime.now(timezone.utc)
        try:
            roots = team_roots(team_dir, ledger_index, args.session)
        except (OSError, ValueError) as error:
            log({"event": "discovery_error", "error": str(error)})
            roots = []
        budget = None
        if args.budget_file:
            try:
                budget = dispatch_budget.snapshot(dispatch_budget.load(args.budget_file))
                dispatch_budget.atomic_write(args.budget_file.with_suffix(".status.json"),
                                             {"at": now.isoformat(), **budget})
                for team_root in roots:
                    for finding in budget_findings(team_root, budget):
                        notices.deliver(args.runtime, team_root.parents[3], finding, now, log)
            except (OSError, ValueError, TypeError) as error:
                log({"event": "budget_inspect_error", "error": str(error)})
        for team_root in roots:
            try:
                if completed_team_ready(team_root, now, grace=COMPLETED_GRACE if lead_present else timedelta(0)):
                    shutdown_completed(args.runtime, team_root, log)
                    continue
                if lead_present and not (budget and budget["hard_limit_reached"]):
                    findings = evaluate(team_root, now)
                    for finding in findings:
                        notices.deliver(args.runtime, team_root.parents[3], finding, now, log)
            except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
                log({"event": "inspect_error", "team": team_root.name, "error": str(error)})
        if not lead_present:
            log({"event": "exit", "reason": "lead_pane_gone"})
            # Take the now-empty session down with us so it cannot block A.
            subprocess.run(["tmux", "kill-session", "-t", args.session], capture_output=True)
            return 0
        time.sleep(args.poll_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
