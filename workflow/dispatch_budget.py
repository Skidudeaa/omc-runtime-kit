#!/usr/bin/env python3
"""Durable, host-local dispatch and raw Codex traffic budget for one B session.

The account's weekly meter is not exposed in session records. This counts only
Codex token_usage_record entries from workers launched by this B session.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import sys
from datetime import datetime, timedelta, timezone

MAX_RAW_TOKENS = 5_000_000
MAX_HOST_SEVEN_DAY_RAW_TOKENS = 20_000_000
REVIEW_EVERY_TOKENS = 1_000_000
MAX_TEAMS = 3
MAX_WORKERS_TOTAL = 4
MAX_WORKERS_PER_TEAM = 2
MAX_WORKER_ATTEMPTS_PER_TEAM = 3


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def atomic_write(path: Path, value: dict) -> None:
    temporary = path.with_name(path.name + f".{os.getpid()}.tmp")
    with temporary.open("x") as handle:
        json.dump(value, handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def create(path: Path, project: Path, session: str) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    state = {"version": 1, "session": session, "project": str(project.resolve()),
             "started_at": utcnow().isoformat(), "host_budget_dir": str(path.parent.resolve()),
             "launches": [], "worker_attempts": [], "reviews": []}
    with path.open("x") as handle:
        json.dump(state, handle, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    return state


def load(path: Path) -> dict:
    state = json.loads(path.read_text())
    if state.get("version") != 1 or not isinstance(state.get("launches"), list) \
            or not isinstance(state.get("worker_attempts"), list):
        raise ValueError("invalid OMC dispatch budget record")
    return state


def worker_cwd(cwd: str, project: Path, teams: set[str]) -> bool:
    path = Path(cwd)
    # Workers may use a linked baseline. Match the native team/worktree segment
    # and the exact registered team name, not arbitrary Codex work in the repo.
    parts = path.parts
    for index in range(len(parts) - 4):
        if parts[index:index + 2] == (".omc", "team") and parts[index + 2] in teams \
                and parts[index + 3] == "worktrees" and parts[index + 4].startswith("worker-"):
            return True
    return False


def usage(state: dict, codex_home: Path | None = None) -> dict:
    teams = {item["team"] for item in state["launches"]}
    if not teams:
        return {"raw_tokens": 0, "calls": 0, "worker_sessions": 0, "source": "Codex token_usage_record"}
    home = codex_home or Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    start = datetime.fromisoformat(state["started_at"])
    day = start.date()
    end = utcnow().date()
    total = calls = sessions = 0
    seen_responses: set[str] = set()
    while day <= end:
        folder = home / "sessions" / f"{day.year:04d}" / f"{day.month:02d}" / f"{day.day:02d}"
        for file in folder.glob("*.jsonl"):
            try:
                with file.open() as handle:
                    first = json.loads(next(handle))
                    meta = first.get("payload", {}) if first.get("type") == "session_meta" else {}
                    if not worker_cwd(str(meta.get("cwd", "")), Path(state["project"]), teams):
                        continue
                    begun = datetime.fromisoformat(str(meta.get("timestamp", "")).replace("Z", "+00:00"))
                    if begun < start:
                        continue
                    sessions += 1
                    for line in handle:
                        row = json.loads(line)
                        if row.get("type") != "token_usage_record":
                            continue
                        payload = row.get("payload", {})
                        response = payload.get("response_id")
                        if not isinstance(response, str) or response in seen_responses:
                            continue
                        count = (payload.get("usage") or {}).get("total_tokens")
                        if type(count) is int and count >= 0:
                            seen_responses.add(response)
                            total += count
                            calls += 1
            except (OSError, StopIteration, ValueError, TypeError):
                # An active JSONL can end with a partial line. Do not conceal
                # unreadable history when making a new dispatch decision.
                if file.exists() and file.stat().st_size > 0:
                    raise ValueError(f"cannot read Codex usage record: {file}")
        day += timedelta(days=1)
    return {"raw_tokens": total, "calls": calls, "worker_sessions": sessions,
            "source": "Codex token_usage_record"}


def snapshot(state: dict, codex_home: Path | None = None) -> dict:
    spent = usage(state, codex_home)
    host_total = spent["raw_tokens"]
    cutoff = utcnow() - timedelta(days=7)
    for sibling in Path(state["host_budget_dir"]).glob("omc-pair-*.json"):
        if sibling.name.endswith(".status.json") or sibling.name == state["session"] + ".json":
            continue
        other = load(sibling)
        if datetime.fromisoformat(other["started_at"]) >= cutoff:
            host_total += usage(other, codex_home)["raw_tokens"]
    launches = state["launches"]
    attempts = state["worker_attempts"]
    reviewed_through = max((r["raw_tokens"] for r in state["reviews"]), default=0)
    pending_review = spent["raw_tokens"] >= REVIEW_EVERY_TOKENS and \
        spent["raw_tokens"] - reviewed_through >= REVIEW_EVERY_TOKENS
    return {"session": state["session"], "project": state["project"], **spent,
            "max_raw_tokens": MAX_RAW_TOKENS, "remaining_raw_tokens": max(0, MAX_RAW_TOKENS - spent["raw_tokens"]),
            "host_seven_day_raw_tokens": host_total,
            "max_host_seven_day_raw_tokens": MAX_HOST_SEVEN_DAY_RAW_TOKENS,
            "launches": launches, "worker_attempts": attempts,
            "team_launches_remaining": max(0, MAX_TEAMS - len(launches)),
            "worker_launches_remaining": max(0, MAX_WORKERS_TOTAL - len(attempts)),
            "lead_review_required": pending_review,
            "hard_limit_reached": spent["raw_tokens"] >= MAX_RAW_TOKENS or host_total >= MAX_HOST_SEVEN_DAY_RAW_TOKENS,
            "last_review": state["reviews"][-1] if state["reviews"] else None}


def run(path: Path, operation: str, *, team: str = "", workers: int = 0, worker: str = "",
        evidence: str = "", next_action: str = "", codex_home: Path | None = None) -> dict:
    if path.is_symlink():
        raise ValueError("budget path must not be a symlink")
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = load(path)
        view = snapshot(state, codex_home)
        if operation == "reserve":
            if not team or not team.replace("-", "").replace("_", "").isalnum():
                raise ValueError("invalid team name")
            if type(workers) is not int or workers < 1 or workers > MAX_WORKERS_PER_TEAM:
                raise ValueError(f"dispatch budget permits at most {MAX_WORKERS_PER_TEAM} workers per team")
            if any(x["team"] == team for x in state["launches"]):
                raise ValueError("team already reserved in this B session")
            if view["hard_limit_reached"] or view["team_launches_remaining"] < 1 \
                    or view["worker_launches_remaining"] < workers:
                raise ValueError("OMC dispatch budget exhausted; finish or inspect this session with `omc --budget`")
            if view["lead_review_required"]:
                raise ValueError("OMC lead review required before another launch; use `omc budget decide` with evidence and next action")
            state["launches"].append({"team": team, "workers": workers,
                                      "at": utcnow().isoformat(), "raw_tokens_at_launch": view["raw_tokens"]})
            atomic_write(path, state)
            view = snapshot(state, codex_home)
        elif operation == "reserve-worker":
            if not team or not worker or not any(x["team"] == team for x in state["launches"]):
                raise ValueError("worker launch requires a reserved team")
            names = {x["worker"] for x in state["worker_attempts"] if x["team"] == team}
            if worker not in names and len(names) >= MAX_WORKERS_PER_TEAM:
                raise ValueError("OMC team worker fanout budget exhausted")
            if view["hard_limit_reached"] or view["worker_launches_remaining"] < 1 \
                    or sum(x["team"] == team for x in state["worker_attempts"]) >= MAX_WORKER_ATTEMPTS_PER_TEAM:
                raise ValueError("OMC worker launch budget exhausted; preserve current team state")
            if view["lead_review_required"]:
                raise ValueError("OMC lead review required before another worker launch")
            state["worker_attempts"].append({"team": team, "worker": worker,
                                             "at": utcnow().isoformat(), "raw_tokens_at_launch": view["raw_tokens"]})
            atomic_write(path, state)
            view = snapshot(state, codex_home)
        elif operation == "decide":
            if not evidence.strip() or not next_action.strip():
                raise ValueError("lead review needs evidence and next action")
            state["reviews"].append({"at": utcnow().isoformat(), "raw_tokens": view["raw_tokens"],
                                     "evidence": evidence.strip(), "next_action": next_action.strip()})
            atomic_write(path, state)
            view = snapshot(state, codex_home)
        elif operation != "status":
            raise ValueError("unknown budget operation")
        atomic_write(path.with_suffix(".status.json"), {"at": utcnow().isoformat(), **view})
        return view


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("status", "reserve", "reserve-worker", "decide"))
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--team", default="")
    parser.add_argument("--workers", type=int, default=0)
    parser.add_argument("--worker", default="")
    parser.add_argument("--evidence", default="")
    parser.add_argument("--next-action", default="")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.file, args.operation, team=args.team, workers=args.workers, worker=args.worker,
                             evidence=args.evidence, next_action=args.next_action), indent=2))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"omc budget: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
