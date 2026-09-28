#!/usr/bin/env python3
"""
governor_hook.py — Redline's rev-limiter: the resource limit for unattended Claude Code runs.

Wired as a PreToolUse hook on every tool ("*"). Before each tool call it re-meters the session
transcript and stops the session (continue:false) the moment a ceiling is crossed. Fails CLOSED:
any internal error stops the session.

  CTX    context size of the latest model call          (quadratic-cost killer)
  ITE    cumulative input-token-equivalents              (cache-weighted spend)
  USD    live dollar estimate: ITE x calibrated $/ITE per model family
  CALLS  total tool calls
  STALL  tool calls since the yield fingerprint last changed
         investigate mode: Casefile event count (GOV_CASE_DIR/events.jsonl, written only through
                           the validated casefile-agent wrapper)
         fix mode:         worktree progress (GOV_YIELD_GIT: HEAD + diff + untracked names)

Protection of the governor's own files is NOT done here. Investigate sessions cannot reach them
(--restricted, dontAsk, Bash limited to the casefile wrapper); fix sessions are guarded by
Redline's Cage (rule 4). Bash output flooding is handled natively by Claude Code, which spools
oversized output to a file and returns a preview.

Environment (set by night_run.py):
  GOV_STATE_DIR  state dir                                 default ~/.governor
  GOV_USD_MAX    per-run dollar ceiling (enables USD)
  GOV_CTX_MAX    default 90000
  GOV_ITE_MAX    default 1500000
  GOV_CALLS_MAX  default 120
  GOV_STALL_MAX  default 25 (needs GOV_CASE_DIR or GOV_YIELD_GIT)
  GOV_CASE_DIR   Casefile case dir (investigate yield)
  GOV_YIELD_GIT  git worktree path (fix yield)

ITE weights relative to base input price: input 1, cache write 1.25 (5m) / 2.0 (1h),
cache read 0.1, output 5.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import subprocess
import sys
import time
from typing import Callable, NoReturn

W_IN, W_CW5, W_CW1H, W_CR, W_OUT = 1.0, 1.25, 2.0, 0.1, 5.0
# $ per ITE = base input price per token (Anthropic first-party, cached 2026-06-24). Unknown
# families take the most expensive known rate so an unrecognized model is over-, not under-,
# charged. Sonnet stays at 4.6's $3 (Sonnet 5 is $2) for the same reason. The harness overwrites
# these with rates calibrated from the CLI's authoritative total_cost_usd.
DEFAULT_USD_PER_ITE = {"haiku": 1e-6, "sonnet": 3e-6, "opus": 5e-6,
                       "fable": 10e-6, "mythos": 10e-6, "*": 10e-6}


def model_family(model: str | None) -> str:
    m = (model or "").lower()
    for fam in ("haiku", "sonnet", "opus", "fable", "mythos"):
        if fam in m:
            return fam
    return "*"


def usd_rates(state_dir: str) -> dict[str, float]:
    rates = dict(DEFAULT_USD_PER_ITE)
    try:
        with open(os.path.join(state_dir, "calibration.json")) as fh:
            rates.update({k: float(v) for k, v in json.load(fh).items()})
    except FileNotFoundError:
        pass
    return rates


def env_int(name: str, default: int) -> int:
    return int(os.environ.get(name) or default)


CFG = {
    "state_dir": os.path.expanduser(os.environ.get("GOV_STATE_DIR", "~/.governor")),
    "usd_max": float(os.environ["GOV_USD_MAX"]) if os.environ.get("GOV_USD_MAX") else None,
    "ctx_max": env_int("GOV_CTX_MAX", 90000),
    "ite_max": env_int("GOV_ITE_MAX", 1500000),
    "calls_max": env_int("GOV_CALLS_MAX", 120),
    "stall_max": env_int("GOV_STALL_MAX", 25),
    "case_dir": os.environ.get("GOV_CASE_DIR") or None,
    "yield_git": os.environ.get("GOV_YIELD_GIT") or None,
}


def emit(obj: dict) -> NoReturn:
    sys.stdout.write(json.dumps(obj))
    sys.stdout.flush()
    sys.exit(0)


def kill(reason: str, event_log: Callable[..., None] | None = None) -> NoReturn:
    reason = f"GOVERNOR KILL: {reason}"
    if event_log:
        event_log(kind="kill", reason=reason)
    emit({
        "continue": False,
        "stopReason": reason,
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        },
    })


def meter_transcript(path: str | os.PathLike) -> tuple[int, int, int, dict[str, float]]:
    """Return (last_ctx, cumulative_ite, n_model_calls, ite_by_family).
    Dedupes by message.id: parallel tool calls repeat the same message and usage on several lines."""
    seen: dict[str, dict] = {}
    fam_of: dict[str, str] = {}
    order: list[str] = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue  # a line still being written by the CLI
            msg = rec.get("message") if isinstance(rec, dict) else None
            if not isinstance(msg, dict):
                continue
            if isinstance(msg.get("message"), dict):  # SDK-nested variant
                msg = msg["message"]
            usage = msg.get("usage")
            if not isinstance(usage, dict):
                continue
            mid = msg.get("id") or rec.get("uuid") or f"line{len(order)}"
            if mid not in seen:
                order.append(mid)
            seen[mid] = usage  # last write wins (streamed partials → final)
            fam_of[mid] = model_family(msg.get("model"))
    last_ctx, ite = 0, 0.0
    by_fam: dict[str, float] = {}
    for mid in order:
        u = seen[mid]
        inp = u.get("input_tokens", 0) or 0
        cr = u.get("cache_read_input_tokens", 0) or 0
        cw = u.get("cache_creation_input_tokens", 0) or 0
        out = u.get("output_tokens", 0) or 0
        cw1h = (u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens", 0) or 0
        cw5 = max(cw - cw1h, 0)
        m_ite = inp * W_IN + cw5 * W_CW5 + cw1h * W_CW1H + cr * W_CR + out * W_OUT
        ite += m_ite
        by_fam[fam_of[mid]] = by_fam.get(fam_of[mid], 0.0) + m_ite
        last_ctx = inp + cr + cw
    return last_ctx, int(ite), len(order), by_fam


def casefile_events(case_dir: str) -> int:
    """Number of events in the Casefile log. Only the validated casefile-agent wrapper can append,
    so every line is a well-formed, hash-chained event."""
    try:
        with open(os.path.join(case_dir, "events.jsonl"), "rb") as fh:
            return sum(1 for line in fh if line.strip())
    except FileNotFoundError:
        return 0


def git_progress(worktree: str) -> str:
    """Fingerprint of work in a git worktree: HEAD, tracked diff, and untracked file names."""
    h = hashlib.sha1()
    for args in (["rev-parse", "HEAD"], ["diff", "HEAD", "--no-ext-diff"],
                 ["ls-files", "--others", "--exclude-standard"]):
        p = subprocess.run(["git", "-C", worktree, *args], capture_output=True, check=True)
        h.update(p.stdout)
    return h.hexdigest()


def yield_fingerprint() -> str | None:
    if CFG["case_dir"]:
        return str(casefile_events(CFG["case_dir"]))
    if CFG["yield_git"]:
        return git_progress(CFG["yield_git"])
    return None


def main() -> None:
    payload = json.loads(sys.stdin.read())
    sid = str(payload.get("session_id") or "nosession")
    tool = payload.get("tool_name") or ""
    transcript = payload.get("transcript_path")

    os.makedirs(CFG["state_dir"], exist_ok=True)
    state_path = os.path.join(CFG["state_dir"], f"session-{sid}.json")
    log_path = os.path.join(CFG["state_dir"], "events.jsonl")

    def event_log(**kw: object) -> None:
        kw.update(ts=time.time(), sid=sid, tool=tool)
        with open(log_path, "a") as fh:
            fh.write(json.dumps(kw) + "\n")

    # Parallel tool calls fire their hooks concurrently: serialize on a per-session lock so every
    # call is counted exactly once. Held until process exit.
    lock_fh = open(state_path + ".lock", "a")
    fcntl.flock(lock_fh, fcntl.LOCK_EX)
    try:
        with open(state_path) as fh:
            st = json.load(fh)
    except FileNotFoundError:
        st = {"calls": 0, "since_yield": 0, "yield_fp": yield_fingerprint(), "transcript": transcript}

    st["calls"] += 1
    if not transcript or not os.path.exists(transcript):
        kill("no transcript to meter (fail closed)", event_log)
    ctx, ite, _, by_fam = meter_transcript(transcript)
    rates = usd_rates(CFG["state_dir"])
    usd = sum(v * rates.get(f, rates["*"]) for f, v in by_fam.items())

    fp = yield_fingerprint()
    if fp is not None:
        if fp != st["yield_fp"]:
            st["yield_fp"], st["since_yield"] = fp, 0
        else:
            st["since_yield"] += 1

    with open(state_path, "w") as fh:
        json.dump(st, fh)

    stall_on = fp is not None
    vitals = (f"usd={usd:.4f}/{CFG['usd_max']} ctx={ctx}/{CFG['ctx_max']} "
              f"ite={ite}/{CFG['ite_max']} calls={st['calls']}/{CFG['calls_max']}"
              + (f" stall={st['since_yield']}/{CFG['stall_max']}" if stall_on else ""))
    event_log(kind="meter", usd=round(usd, 5), ctx=ctx, ite=ite, calls=st["calls"],
              since_yield=st["since_yield"] if stall_on else None, transcript=transcript)

    if CFG["usd_max"] is not None and usd > CFG["usd_max"]:
        kill(f"dollar ceiling — {vitals}", event_log)
    if ctx > CFG["ctx_max"]:
        kill(f"context ceiling — {vitals}", event_log)
    if ite > CFG["ite_max"]:
        kill(f"spend ceiling — {vitals}", event_log)
    if st["calls"] > CFG["calls_max"]:
        kill(f"tool-call ceiling — {vitals}", event_log)
    if stall_on and st["since_yield"] > CFG["stall_max"]:
        kill(f"stall: no progress in {st['since_yield']} tool calls — {vitals}", event_log)
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException as exc:  # fail closed: a broken meter must stop the session, not wave it through
        kill(f"governor internal error ({type(exc).__name__}: {exc}) — fail closed")
