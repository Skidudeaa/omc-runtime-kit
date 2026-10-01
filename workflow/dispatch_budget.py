#!/usr/bin/env python3
"""Lead-managed dispatch continuation and advisory raw Codex traffic.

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
TOKEN_POLICY = "advisory-v2"
DISPATCH_POLICY = "lead-managed"
CONTINUATION_TEAMS = 2
CONTINUATION_WORKERS = 2
# The session Conductor grants a recovery launch just before it asks native to
# replace a verified-dead provider or relaunch after a startup/owner failure.
RECOVERY_GRANT_TTL = timedelta(minutes=15)
RECOVERY_KINDS = {"recovery", "relaunch"}


def ordinary(entries: list[dict]) -> list[dict]:
    """Launches charged to default allowances; Conductor recoveries are not."""
    return [x for x in entries if not x.get("recovery")]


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


def timestamp(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("budget timestamp requires a timezone")
    return result


def session_limits(state: dict) -> dict:
    limits = {"teams": MAX_TEAMS, "worker_launches": MAX_WORKERS_TOTAL,
              "raw_tokens": MAX_RAW_TOKENS}
    for extension in state.get("extensions", []):
        for key in limits:
            limits[key] = max(limits[key], extension["limits"].get(key, limits[key]))
    for review in state.get("reviews", []):
        allowance = review.get("dispatch_allowance", {})
        for key in ("teams", "worker_launches"):
            limits[key] = max(limits[key], allowance.get(key, 0))
    # Preserve explicit user ceilings, including legacy owner extensions.
    for key, ceiling in explicit_dispatch_limits(state).items():
        limits[key] = min(limits[key], ceiling)
    return limits


def explicit_dispatch_limits(state: dict) -> dict:
    limits = {}
    # Older releases called owner extensions absolute ceilings. Preserve that
    # contract; a lead decision cannot silently reinterpret a prior user budget.
    for extension in state.get("extensions", []):
        for key in ("teams", "worker_launches"):
            if key in extension["limits"]:
                limits[key] = max(limits.get(key, 0), extension["limits"][key])
    limits.update(state.get("hard_dispatch_limits", {}))
    return limits


def set_limit(path: Path, *, limits: dict, reason: str, codex_home: Path | None = None) -> dict:
    """Record a real user-imposed ceiling, separately from default allowances."""
    if os.environ.get("OMC_PAIR_ACTIVE") == "1" or os.environ.get("OMC_TEAM_WORKER"):
        raise ValueError("explicit limits must be set from an owner terminal outside OMC")
    if not reason.strip() or not limits or set(limits) - {"teams", "worker_launches"} or \
            any(type(value) is not int or value <= 0 for value in limits.values()):
        raise ValueError("explicit limits need positive teams/worker-launches and a reason")
    if path.is_symlink():
        raise ValueError("budget path must not be a symlink")
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = load(path)
        used = {"teams": len(state["launches"]), "worker_launches": len(state["worker_attempts"])}
        if any(value < used[key] for key, value in limits.items()):
            raise ValueError("explicit limit cannot be below already-consumed launches")
        state.setdefault("hard_dispatch_limits", {}).update(limits)
        state.setdefault("limit_changes", []).append({"at": utcnow().isoformat(), "limits": limits,
                                                      "reason": reason.strip()})
        atomic_write(path, state)
        path.with_suffix(".status.json").unlink(missing_ok=True)
        return snapshot(state, codex_home)


def budget_states(state: dict) -> list[dict]:
    # Include old sessions: a worker started before the rolling window can still
    # generate traffic inside it. Count by response timestamp, not session age.
    states = [state]
    for sibling in Path(state["host_budget_dir"]).glob("omc-pair-*.json"):
        if sibling.name.endswith(".status.json"):
            continue
        other = load(sibling)
        if other["session"] != state["session"]:
            states.append(other)
    return states


def traffic(states: list[dict], codex_home: Path | None = None) -> dict:
    """Read matched worker logs once, independent of local-vs-UTC folder dates.

    Deduplicate provider response IDs across files and sessions. Guardian traffic
    is included, as before. Cached input is reported separately but stays in raw.
    """
    home = codex_home or Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    owners: dict[str, list[dict]] = {}
    for state in states:
        for launch in state["launches"]:
            owners.setdefault(launch["team"], []).append(state)
    rows, sessions = {}, {s["session"]: set() for s in states}
    if not owners:
        return {"responses": rows, "sessions": sessions}
    # A UTC date may be filed on either adjacent local date (including UTC+14).
    day = min(timestamp(s["started_at"]).date() for s in states) - timedelta(days=1)
    end = utcnow().date() + timedelta(days=1)
    while day <= end:
        folder = home / "sessions" / day.strftime("%Y/%m/%d")
        for file in sorted(folder.glob("*.jsonl")):
            with file.open() as handle:
                header = handle.readline()
                if not header:
                    continue
                try:
                    first = json.loads(header)
                except ValueError:
                    if not header.endswith("\n"):
                        continue  # writer has not finished its first record
                    raise ValueError(f"cannot read Codex usage record: {file}") from None
                meta = first.get("payload", {}) if first.get("type") == "session_meta" else {}
                cwd = str(meta.get("cwd", ""))
                matched = [s for team, candidates in owners.items()
                           if worker_cwd(cwd, Path("/"), {team}) for s in candidates]
                if not matched:
                    continue
                begun = timestamp(meta["timestamp"])
                matched = [s for s in matched if begun >= timestamp(s["started_at"])]
                if not matched:
                    continue
                # Team names can be reused. Prefer this checkout, then the most
                # recent owning session; never charge a later launch to an old session.
                same_project = [s for s in matched if Path(cwd).is_relative_to(Path(s["project"]))]
                matched = same_project or matched  # linked external baselines use their registered team
                latest = max(timestamp(s["started_at"]) for s in matched)
                identities = {s["session"] for s in matched if timestamp(s["started_at"]) == latest}
                for identity in identities:
                    sessions[identity].add(str(file))
                for line in handle:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        if not line.endswith("\n") and not handle.read(1):
                            break  # active append; retain all complete records
                        raise ValueError(f"cannot read Codex usage record: {file}") from None
                    if row.get("type") != "token_usage_record":
                        continue
                    payload = row.get("payload", {})
                    response = payload.get("response_id")
                    usage = payload.get("usage") or {}
                    count = usage.get("total_tokens")
                    if not isinstance(response, str) or type(count) is not int or count < 0:
                        continue
                    at = timestamp(row.get("timestamp") or meta["timestamp"])
                    if response in rows:
                        rows[response]["sessions"].update(identities)
                        continue
                    rows[response] = {"at": at, "sessions": identities, "raw_tokens": count,
                                      "cached_input_tokens": usage.get("cached_input_tokens", 0),
                                      "output_tokens": usage.get("output_tokens", 0)}
        day += timedelta(days=1)
    return {"responses": rows, "sessions": sessions}


def usage(state: dict, codex_home: Path | None = None) -> dict:
    return session_usage(state, traffic([state], codex_home))


def session_usage(state: dict, data: dict) -> dict:
    rows = [r for r in data["responses"].values() if state["session"] in r["sessions"]]
    return {key: sum(r[key] for r in rows) for key in
            ("raw_tokens", "cached_input_tokens", "output_tokens")} | {
        "calls": len(rows), "worker_sessions": len(data["sessions"][state["session"]]),
        "source": "Codex token_usage_record"}


def snapshot(state: dict, codex_home: Path | None = None) -> dict:
    states = budget_states(state)
    data = traffic(states, codex_home)
    spent = session_usage(state, data)
    now = utcnow()
    cutoff = now - timedelta(days=7)
    host_total = sum(r["raw_tokens"] for r in data["responses"].values() if cutoff <= r["at"] <= now)
    limits = session_limits(state)
    host_limit = MAX_HOST_SEVEN_DAY_RAW_TOKENS
    for other in states:
        for extension in other.get("extensions", []):
            if cutoff <= timestamp(extension["at"]) <= now:
                host_limit = max(host_limit, extension["limits"].get("host_raw_tokens", host_limit))
    launches = state["launches"]
    attempts = state["worker_attempts"]
    charged = {"teams": len(ordinary(launches)), "worker_launches": len(ordinary(attempts))}
    explicit = explicit_dispatch_limits(state)
    # Explicit owner ceilings bound every launch, recoveries included.
    dispatch_stops = [key for key, used in (("teams", len(launches)), ("worker_launches", len(attempts)))
                      if key in explicit and used >= explicit[key]]
    continuation = [key for key in ("teams", "worker_launches")
                    if charged[key] >= limits[key] and charged[key] < explicit.get(key, float("inf"))]
    reviewed_through = max((r["raw_tokens"] for r in state["reviews"]), default=0)
    pending_review = spent["raw_tokens"] - reviewed_through >= REVIEW_EVERY_TOKENS
    # Raw traffic includes cached input and cannot stand in for provider quota.
    # Keep the historical thresholds visible without using them to stop work.
    advisories = []
    if spent["raw_tokens"] >= limits["raw_tokens"]:
        advisories.append("session_raw_tokens")
    if host_total >= host_limit:
        advisories.append("host_seven_day_raw_tokens")
    return {"session": state["session"], "project": state["project"], **spent,
            "limits": {**limits, "host_raw_tokens": host_limit},
            "max_raw_tokens": limits["raw_tokens"],
            "remaining_raw_tokens": max(0, limits["raw_tokens"] - spent["raw_tokens"]),
            "host_seven_day_raw_tokens": host_total,
            "max_host_seven_day_raw_tokens": host_limit,
            "launches": launches, "worker_attempts": attempts,
            "recovery_launches": {"teams": len(launches) - charged["teams"],
                                  "worker_launches": len(attempts) - charged["worker_launches"]},
            "team_launches_remaining": max(0, limits["teams"] - charged["teams"]),
            "worker_launches_remaining": max(0, limits["worker_launches"] - charged["worker_launches"]),
            "lead_review_due": pending_review, "lead_review_required": False, "hard_limit_reached": False,
            "dispatch_policy": DISPATCH_POLICY, "explicit_dispatch_limits": explicit,
            "dispatch_stop_reasons": dispatch_stops,
            "continuation_required": bool(continuation), "continuation_reasons": continuation,
            "token_policy": TOKEN_POLICY, "advisory_reasons": advisories,
            "stop_reasons": [],
            "reviewed_through_raw_tokens": reviewed_through,
            "extensions": state.get("extensions", []),
            "last_review": state["reviews"][-1] if state["reviews"] else None}


def extend(path: Path, *, limits: dict, reason: str, codex_home: Path | None = None) -> dict:
    """Explicit owner operation; never called by reserve, decide, or a monitor.

    This is a cooperation boundary, like the existing runtime controls, not a
    security boundary against an agent deliberately stripping its environment.
    """
    if os.environ.get("OMC_PAIR_ACTIVE") == "1" or os.environ.get("OMC_TEAM_WORKER"):
        raise ValueError("budget extensions must be approved from an owner terminal outside OMC")
    allowed = {"teams", "worker_launches", "raw_tokens", "host_raw_tokens"}
    if not reason.strip() or not limits or set(limits) - allowed:
        raise ValueError("extension requires a reason and explicit new limits")
    if any(type(value) is not int or value <= 0 for value in limits.values()):
        raise ValueError("limits must be positive integers")
    if path.is_symlink():
        raise ValueError("budget path must not be a symlink")
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = load(path)
        before = snapshot(state, codex_home)
        if any(value < max(before["limits"][key], before["explicit_dispatch_limits"].get(key, 0))
               for key, value in limits.items()):
            raise ValueError("extension cannot lower a limit")
        if all(value == before["limits"][key] for key, value in limits.items()):
            raise ValueError("extension must raise at least one limit")
        state.setdefault("extensions", []).append({"at": utcnow().isoformat(), "limits": limits,
            "reason": reason.strip(), "raw_tokens_at_approval": before["raw_tokens"],
            "host_raw_tokens_at_approval": before["host_seven_day_raw_tokens"]})
        for key in explicit_dispatch_limits(state):
            if key in limits:
                state.setdefault("hard_dispatch_limits", {})[key] = limits[key]
        atomic_write(path, state)
        # Invalidate the hook cache; a grant does not acknowledge a lead review.
        path.with_suffix(".status.json").unlink(missing_ok=True)
        return snapshot(state, codex_home)


def take_grant(state: dict, team: str, slot: str, worker: str = "") -> dict | None:
    """Consume one unexpired Conductor grant for this team (and worker) launch."""
    now = utcnow()
    for grant in state.get("recovery_grants", []):
        if (grant["team"] == team and not grant.get(slot) and timestamp(grant["expires_at"]) > now
                and (slot == "team_used_at" or grant["worker"] == worker)
                and (slot == "worker_used_at" or grant["kind"] == "relaunch")):
            grant[slot] = now.isoformat()
            return grant
    return None


def grant_recovery(path: Path, *, kind: str, team: str, worker: str, reference: str, reason: str) -> dict:
    """Conductor-only: the next native launch for this team/worker is a recovery.

    `recovery` covers one replacement provider (native recover-worker); `relaunch`
    covers one new team and its first worker after a startup or runtime-owner failure.
    """
    if os.environ.get("OMC_TEAM_WORKER"):
        raise ValueError("recovery grants belong to the session supervisor, not a worker")
    if kind not in RECOVERY_KINDS or not team or not worker or not reference or not reason.strip():
        raise ValueError("recovery grant needs kind, team, worker, reference and reason")
    if path.is_symlink():
        raise ValueError("budget path must not be a symlink")
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = load(path)
        now = utcnow()
        grant = {"kind": kind, "team": team, "worker": worker, "reference": reference, "reason": reason.strip(),
                 "at": now.isoformat(), "expires_at": (now + RECOVERY_GRANT_TTL).isoformat()}
        state.setdefault("recovery_grants", []).append(grant)
        atomic_write(path, state)
        return grant


def run(path: Path, operation: str, *, team: str = "", workers: int = 0, worker: str = "",
        evidence: str = "", next_action: str = "", codex_home: Path | None = None) -> dict:
    if path.is_symlink():
        raise ValueError("budget path must not be a symlink")
    if operation == "status":
        return snapshot(load(path), codex_home)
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
            explicit = view["explicit_dispatch_limits"]
            if len(state["launches"]) + 1 > explicit.get("teams", float('inf')) or \
                    len(state["worker_attempts"]) + workers > explicit.get("worker_launches", float('inf')):
                raise ValueError("OMC explicit owner dispatch limit exhausted; an owner extension is required")
            grant = take_grant(state, team, "team_used_at") if workers == 1 else None
            if not grant and (view["team_launches_remaining"] < 1 or view["worker_launches_remaining"] < workers):
                raise ValueError("OMC lead continuation required; use `omc budget decide` with evidence and next action. Default launch allowances do not require owner approval.")
            state["launches"].append({"team": team, "workers": workers,
                                      "at": utcnow().isoformat(), "raw_tokens_at_launch": view["raw_tokens"],
                                      **({"recovery": grant["kind"], "reference": grant["reference"]} if grant else {})})
            atomic_write(path, state)
            view = snapshot(state, codex_home)
        elif operation == "reserve-worker":
            if not team or not worker or not any(x["team"] == team for x in state["launches"]):
                raise ValueError("worker launch requires a reserved team")
            names = {x["worker"] for x in state["worker_attempts"] if x["team"] == team}
            if worker not in names and len(names) >= MAX_WORKERS_PER_TEAM:
                raise ValueError("OMC team worker fanout budget exhausted")
            if len(state["worker_attempts"]) >= view["explicit_dispatch_limits"].get("worker_launches", float('inf')):
                raise ValueError("OMC explicit owner worker limit exhausted; an owner extension is required")
            grant = take_grant(state, team, "worker_used_at", worker)
            if not grant:
                if sum(x["team"] == team for x in ordinary(state["worker_attempts"])) >= MAX_WORKER_ATTEMPTS_PER_TEAM:
                    raise ValueError("OMC worker launch budget exhausted for this team's startup attempts; preserve current team state and diagnose the startup failure")
                if view["worker_launches_remaining"] < 1:
                    raise ValueError("OMC lead continuation required; use `omc budget decide` with evidence and next action")
            state["worker_attempts"].append({"team": team, "worker": worker,
                                             "at": utcnow().isoformat(), "raw_tokens_at_launch": view["raw_tokens"],
                                             **({"recovery": grant["kind"], "reference": grant["reference"]} if grant else {})})
            atomic_write(path, state)
            view = snapshot(state, codex_home)
        elif operation == "decide":
            if os.environ.get("OMC_TEAM_WORKER"):
                raise ValueError("budget continuation decisions belong to the lead, not a worker")
            if not evidence.strip() or not next_action.strip():
                raise ValueError("lead review needs evidence and next action")
            state["reviews"].append({"at": utcnow().isoformat(), "raw_tokens": view["raw_tokens"],
                                     "evidence": evidence.strip(), "next_action": next_action.strip(),
                                     "dispatch_allowance": {
                                         "teams": len(ordinary(state["launches"])) + CONTINUATION_TEAMS,
                                         "worker_launches": len(ordinary(state["worker_attempts"])) + CONTINUATION_WORKERS}})
            atomic_write(path, state)
            view = snapshot(state, codex_home)
        elif operation != "status":
            raise ValueError("unknown budget operation")
        if operation != "status":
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
