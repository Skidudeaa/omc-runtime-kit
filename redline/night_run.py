#!/usr/bin/env python3
"""
night_run.py — Redline's unattended scheduler. One fresh `claude -p` session per queue item,
every session metered by governor_hook.py.

Modes (one per queue item, queue.jsonl lines {"mode","repo","text"}):
  investigate  residual-lab prepare → governed read-only session over a detached worktree at
               committed HEAD, all state through Casefile → residual-lab complete-run → close.
               Outcome = residual-lab's validated status (completed|incomplete|invalid|failed)
               and the Casefile verdict (clear-bounded|abstained).
  fix          tripwire-armed repo. Per-run worktree on branch night/<id>, Cage (project
               settings) + Governor. Outcome = scripts/tripwire.sh exit code on that worktree.
               Green work is committed on the branch; nothing is ever merged.

What the harness adds over a single session:
  NIGHT     per-night dollar ceiling (night id fixed at start) plus a rolling-24h guard at
            2x the ceiling. Killed and timed-out runs are charged from their transcript.
  PER-RUN   dollar ceiling = min(--run-usd, remaining) → CLI --max-budget-usd (primary, measured tighter)
            + Governor $ backstop at 1.25x
  WALL      wall-clock ceiling per run; the whole process tree is killed
  BREAKER   N consecutive dry runs (no Casefile events / failed-invalid lab / no fix progress)

Usage:
  night_run.py run   --queue Q.jsonl [--model sonnet] [--night-usd 10] [--run-usd 1.5] [--wall 1200]
  night_run.py probe                        # verify this claude honors the governed hook wiring
Report: <state>/runs/<night>/report.md, records.jsonl
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from types import FrameType
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import governor_hook as gh  # noqa: E402  (shared meter)

HOOK_CMD = f"python3 {HERE / 'governor_hook.py'}"
SUBSCRIPTION_GUARD_CMD = f"python3 {HERE.parent / 'workflow/subscription_guard.py'}"
FIX_TOOLS = "Bash,Read,Grep,Glob,Edit,Write"
CURRENT: dict[str, Any] = {"proc": None, "stop": None}
DRY_LAB_STATUSES = {"failed", "invalid"}
# Appended to the prompt of residual-lab <= 1.1.0 (1.1.1 carries the same instructions itself).
# Both clauses answer observed live failures: Bash denied for
# `cd X && wrapper ...`, and the session ending on "may I use Bash?" with no one to answer.
UNATTENDED_LAB_NOTE = """

UNATTENDED RUN — no human will answer questions or grant permissions; a question ends the run with no result.
Bash is permitted for exactly one thing: the Casefile wrapper, invoked as a single command whose first word is
`casefile-agent` (it is on PATH) or the full CASEFILE_AGENT path. No `cd`, no `&&`, `;`, pipes, heredocs, or
leading blank lines. The wrapper supplies CASE_DIR itself: where the doctrine shows `casefile <cmd> <case-dir> ...`,
write `casefile-agent <cmd> ...` and never pass the case dir. Examples:
  casefile-agent capture-artifact --kind source --from <LAB_WORKTREE>/<file>.py
  casefile-agent record --type expectation_asserted --payload <SCRATCH_DIR>/x1.json --artifact-ref A-<sha256>
  casefile-agent status --json
  casefile-agent finalize --verdict abstained --summary "..."
Write JSON payloads with the Write tool under SCRATCH_DIR and pass their paths. Use Read/Grep/Glob for everything
else. If a call is denied or rejected, read the error, correct the shape and retry; never ask.
"""


# ---------- process control ----------

def ps_children() -> dict[int, list[int]]:
    """ppid → [pid] for every process, via ps (Linux and macOS alike)."""
    out = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, check=True).stdout
    children: dict[int, list[int]] = {}
    for line in out.splitlines():
        pid, ppid = (int(x) for x in line.split())
        children.setdefault(ppid, []).append(pid)
    return children


def descendants(root: int) -> list[int]:
    children = ps_children()
    out: list[int] = []
    stack = [root]
    while stack:
        for c in children.get(stack.pop(), []):
            out.append(c)
            stack.append(c)
    return out


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def kill_tree(pid: int, grace: float = 3.0) -> None:
    """TERM the whole tree (claude gets to flush its transcript), then KILL survivors. Claude Code
    runs Bash tools in their own process groups, so killpg alone would leave orphans."""
    tree = [pid] + descendants(pid)
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for p in tree:
            try:
                os.kill(p, sig)
            except ProcessLookupError:
                pass
        if sig == signal.SIGTERM:
            deadline = time.time() + grace
            while time.time() < deadline and any(_alive(p) for p in tree):
                time.sleep(0.2)
            tree += [d for d in descendants(pid) if d not in tree]


def _stop(signum: int, _frame: FrameType | None) -> None:
    """SIGTERM/SIGINT/SIGHUP: kill the in-flight session tree (it would otherwise outlive us and keep
    spending), then let the loop charge it, write the report, and exit."""
    CURRENT["stop"] = signal.Signals(signum).name
    proc = CURRENT["proc"]
    if proc and proc.poll() is None:
        kill_tree(proc.pid)


def run_claude(cmd: list[str], cwd: str | Path | None, env: dict[str, str], prompt: str,
               wall: float) -> tuple[int, str, str, bool]:
    """Run one claude session. Returns (returncode, stdout, stderr, timed_out)."""
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, start_new_session=True)
    CURRENT["proc"] = proc
    timed_out = False
    try:
        out, err = proc.communicate(prompt, timeout=wall)
    except subprocess.TimeoutExpired:
        timed_out = True
        kill_tree(proc.pid)
        out, err = proc.communicate()
    CURRENT["proc"] = None
    return proc.returncode, out or "", err or "", timed_out


# ---------- money ----------

class Spend:
    """Append-only spend ledger, flock-protected so concurrent harnesses share one ceiling."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def _records(self) -> list[dict[str, Any]]:
        with open(self.path) as fh:
            fcntl.flock(fh, fcntl.LOCK_SH)
            return [json.loads(line) for line in fh if line.strip()]

    def spent_night(self, night: str) -> float:
        return sum(r["usd"] for r in self._records() if r.get("night") == night)

    def spent_window(self, seconds: float, now: float | None = None) -> float:
        cutoff = (now or time.time()) - seconds
        return sum(r["usd"] for r in self._records() if r["ts"] >= cutoff)

    def remaining(self, night: str, night_usd: float, now: float | None = None) -> float:
        """Per-night budget, bounded by a rolling-24h guard at 2x so back-to-back nights can't
        stack more than two nights of spend into one day."""
        return min(night_usd - self.spent_night(night),
                   2 * night_usd - self.spent_window(86400, now))

    def append(self, rec: dict[str, Any]) -> None:
        with open(self.path, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            fh.write(json.dumps(rec) + "\n")


def calibrate(state_dir: str, transcript: Path, total_usd: float) -> None:
    """Learn $/ITE per model family from the CLI's authoritative cost. EMA so one odd run can't swing
    it. The dominant family absorbs side-calls (e.g. a Haiku title call), which errs high."""
    _, ite, _, by_fam = gh.meter_transcript(transcript)
    if ite <= 0 or total_usd <= 0 or not by_fam:
        return
    fam = max(by_fam, key=lambda f: by_fam[f])
    observed = total_usd / ite
    path = Path(state_dir) / "calibration.json"
    cal = json.loads(path.read_text()) if path.exists() else {}
    prev = cal.get(fam)
    cal[fam] = observed if prev is None else 0.7 * prev + 0.3 * observed
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cal, indent=1))
    tmp.replace(path)  # the hook reads this concurrently; never expose a half-written file


def find_transcript(sid: str) -> Path | None:
    hits = list((Path.home() / ".claude" / "projects").glob(f"*/{sid}.jsonl"))
    return hits[0] if hits else None


def charge(state_dir: str, sid: str, stdout: str) -> tuple[float, str, dict[str, Any]]:
    """(usd, source, parsed_result). CLI total_cost_usd when the session exited cleanly, else a
    transcript estimate at the (conservative) calibrated rates."""
    try:
        result = json.loads(stdout)
    except json.JSONDecodeError:
        result = {}
    tpath = find_transcript(sid)
    if isinstance(result, dict) and result.get("total_cost_usd") is not None:
        usd = float(result["total_cost_usd"])
        if tpath:
            calibrate(state_dir, tpath, usd)
        return usd, "cli", result
    if not tpath:
        return 0.0, "none (no transcript: session never started)", result if isinstance(result, dict) else {}
    rates = gh.usd_rates(state_dir)
    _, _, _, by_fam = gh.meter_transcript(tpath)
    return sum(v * rates.get(f, rates["*"]) for f, v in by_fam.items()), "estimate", result


def last_kill_reason(state_dir: str, sid: str) -> str | None:
    reason = None
    log = Path(state_dir) / "events.jsonl"
    if log.exists():
        for line in log.read_text().splitlines():
            r = json.loads(line)
            if r.get("sid") == sid and r.get("kind") == "kill":
                reason = r["reason"]
    return reason


def cleanup_session_state(state_dir: str, sid: str) -> None:
    for suffix in (".json", ".json.lock"):
        Path(state_dir, f"session-{sid}{suffix}").unlink(missing_ok=True)


def session_base_env() -> dict[str, str]:
    """No inherited provider credentials, overrides or stray Governor settings."""
    return {k: v for k, v in os.environ.items()
            if not k.startswith(("GOV_", "OPENAI_", "ANTHROPIC_", "CLAUDE_CODE_USE_"))
            and k not in {"CODEX_API_KEY", "AWS_BEARER_TOKEN_BEDROCK"}}


def governor_env(args: argparse.Namespace, run_usd: float, **yield_src: str | Path) -> dict[str, str]:
    env = session_base_env()
    env.update({
        "GOV_STATE_DIR": args.state,
        "GOV_HOME": str(HERE),  # read by Cage rule 4 (fix mode)
        # Measured 2026-09-28 (Haiku, $0.03 cap, 3 runs/arm): the CLI's --max-budget-usd overshot by
        # $0.0036 mean, the hook's $ check by $0.0079 — the hook meters one model call behind. So the
        # CLI cap is the primary $ limit and the hook's $ check is a backstop above it; the hook's own
        # value is ctx / stall / tool-call / parallel-call enforcement, which the CLI lacks.
        "GOV_USD_MAX": f"{run_usd * 1.25:.4f}",
        "GOV_CTX_MAX": str(args.ctx),
        "GOV_CALLS_MAX": str(args.calls),
        "GOV_STALL_MAX": str(args.stall),
        # Deterministic prompt: no user/global CLAUDE.md (on a dev box it carries unrelated
        # harness instructions); each mode injects exactly the doctrine it needs.
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    })
    env.update({k: str(v) for k, v in yield_src.items()})
    return env


def hook_block() -> dict[str, Any]:
    return {"PreToolUse": [
        {"matcher": "*", "hooks": [{"type": "command", "command": HOOK_CMD, "timeout": 30}]},
        {"matcher": "Bash", "hooks": [{"type": "command", "command": SUBSCRIPTION_GUARD_CMD, "timeout": 5}]},
    ]}


def outcome_text(state_dir: str, sid: str, rc: int, timed_out: bool, result: dict[str, Any]) -> str:
    if CURRENT["stop"]:
        return f"STOPPED ({CURRENT['stop']})"
    if timed_out:
        return "WALL-CLOCK KILL"
    kill = last_kill_reason(state_dir, sid)
    if kill:
        return kill
    return result.get("subtype") or result.get("terminal_reason") or f"exit {rc}"


def model_flags(model: str | None) -> list[str]:
    return ["--model", model] if model else []


# ---------- investigate ----------

def lab_version(manifest: dict[str, Any]) -> tuple[int, ...]:
    return tuple(int(x) for x in str(manifest.get("tool_version", "0")).split("."))


def investigate(args: argparse.Namespace, item: dict[str, str], idx: int, run_usd: float) -> dict[str, Any]:
    t0 = time.time()
    rec = {"mode": "investigate", "repo": item["repo"], "text": item["text"], "idx": idx, "ts": t0}
    prep = subprocess.run(
        [args.residual_lab, "prepare", "--repo", item["repo"], "--scope", item["text"],
         "--data-classification", args.data_classification, "--state-root", str(Path(args.work_root) / "lab"),
         "--max-turns", str(args.calls + 5), *model_flags(args.model)],
        capture_output=True, text=True)
    m = re.search(r"^RUN_DIR=(.+)$", prep.stdout, re.M)
    if prep.returncode != 0 or not m:
        return {**rec, "usd": 0.0, "usd_src": "none", "secs": round(time.time() - t0, 1),
                "status": "prepare-failed", "verdict": None, "new_events": 0,
                "outcome": ("residual-lab prepare failed: " + (prep.stderr or prep.stdout).strip())[-300:]}
    run_dir = Path(m.group(1))
    man = json.loads((run_dir / "manifest.json").read_text())
    case_dir, worktree = Path(man["case_dir"]), Path(man["worktree"])
    artifacts = Path(man["artifacts"])

    settings = json.loads((run_dir / "claude-settings.json").read_text())
    settings["hooks"] = hook_block()
    legacy_lab = lab_version(man) < (1, 1, 1)
    if legacy_lab:
        # residual-lab <= 1.1.0 writes the wrapper rule as Bash(//abs/path *): '//' is Read/Edit
        # absolute-path syntax, Bash rules match the literal command prefix, so dontAsk denied every
        # casefile-agent call (observed live 2026-09-28; fixed in 1.1.1). Add the literal and bare forms.
        allow = settings["permissions"]["allow"]
        for rule in (f"Bash({man['casefile_agent']} *)", f"Bash({man['casefile_agent']}:*)",
                     "Bash(casefile-agent *)", "Bash(casefile-agent:*)"):
            if rule not in allow:
                allow.append(rule)
    settings["forceLoginMethod"] = "claudeai"
    governed = Path(man["harness"]) / "claude-settings-governed.json"
    governed.write_text(json.dumps(settings, indent=2))

    sid = str(uuid.uuid4())
    events_before = gh.casefile_events(str(case_dir))
    env = governor_env(args, run_usd, GOV_CASE_DIR=case_dir)
    env.update({"DISABLE_FEEDBACK_COMMAND": "1",
                "RESIDUAL_CASEFILE_AGENT": man["casefile_agent"], "RESIDUAL_CASE_DIR": str(case_dir),
                "PATH": f"{Path(man['casefile_agent']).parent}{os.pathsep}{os.environ.get('PATH', '')}"})
    # Same isolation as residual-lab's own launcher, minus --bare (skips hooks, so no Governor) and
    # --no-session-persistence (no transcript, so nothing to meter or charge). --restricted still
    # ignores user/project/local settings files and confines file tools to the worktree + run dir.
    cmd = ["claude", "--restricted", "-p",
           "--append-system-prompt-file", man["skill_snapshot"],
           "--permission-mode", "dontAsk",
           "--tools", "Read,Grep,Glob,Edit,Write,Bash",
           "--disallowedTools", "WebFetch", "WebSearch", "mcp__*", "Agent",
           "--add-dir", str(run_dir),
           "--settings", str(governed),
           "--strict-mcp-config",
           "--session-id", sid,
           "--max-turns", str(args.calls + 5),
           "--max-budget-usd", f"{run_usd:.4f}",  # primary $ limit (see governor_env)
           "--output-format", "json", *model_flags(args.model)]
    prompt = Path(man["prompt"]).read_text() + (UNATTENDED_LAB_NOTE if legacy_lab else "")
    rc, out, err, timed_out = run_claude(cmd, worktree, env, prompt, args.wall)
    (artifacts / ("claude-result.json" if rc == 0 else "claude-result.partial.json")).write_text(out)
    (artifacts / "claude-stderr.log").write_text(err)
    usd, usd_src, result = charge(args.state, sid, out)

    lab_exit = 137 if timed_out else rc
    done = subprocess.run([sys.executable, man["residual_lab_snapshot"], "complete-run", str(run_dir),
                           "--claude-exit", str(lab_exit)], capture_output=True, text=True)
    man = json.loads((run_dir / "manifest.json").read_text())
    new_events = gh.casefile_events(str(case_dir)) - events_before
    close = subprocess.run([args.residual_lab, "close", str(run_dir), "--discard-lab-changes"],
                           capture_output=True, text=True)
    cleanup_session_state(args.state, sid)
    return {**rec, "sid": sid, "run_dir": str(run_dir), "usd": round(usd, 5), "usd_src": usd_src,
            "secs": round(time.time() - t0, 1), "turns": result.get("num_turns"),
            "status": man.get("status") if man.get("status") != "closed" else man.get("preclose_status"),
            "verdict": man.get("investigation_status"), "new_events": new_events,
            "report": man.get("report") if Path(man.get("report", "")).is_file() else None,
            "complete_run": done.stdout.strip().splitlines()[:2],
            "close_error": close.stderr.strip() or None,
            "outcome": outcome_text(args.state, sid, rc, timed_out, result)}


# ---------- fix ----------

def git(repo: str | Path, *a: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=check)


def tripwire(worktree: Path, timeout: float) -> tuple[bool, str]:
    try:
        p = subprocess.run(["./scripts/tripwire.sh"], cwd=worktree, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "tripwire timed out"
    return p.returncode == 0, (p.stdout + p.stderr)[-2000:]


def cage_blocks(worktree: Path) -> int:
    gitdir = Path(git(worktree, "rev-parse", "--absolute-git-dir").stdout.strip())
    log = gitdir / "cage.log"
    return len(log.read_text().splitlines()) if log.exists() else 0


def fix_system_prompt(worktree: Path) -> str:
    parts = [(HERE / "charter.md").read_text()]
    repo_md = Path(worktree) / "CLAUDE.md"
    if repo_md.exists():  # carries the TRIPWIRE CONTRACT appended by install-tripwire.sh
        parts.append(repo_md.read_text())
    return "\n\n".join(parts)


def fix(args: argparse.Namespace, item: dict[str, str], idx: int, run_usd: float) -> dict[str, Any]:
    t0 = time.time()
    repo = Path(item["repo"]).resolve()
    rec = {"mode": "fix", "repo": str(repo), "text": item["text"], "idx": idx, "ts": t0}

    def early(status: str, why: str) -> dict[str, Any]:
        return {**rec, "usd": 0.0, "usd_src": "none", "secs": round(time.time() - t0, 1),
                "status": status, "verdict": None, "progress": False, "outcome": why}

    for required in ("scripts/tripwire.sh", "tests/adversarial"):
        if git(repo, "cat-file", "-e", f"HEAD:{required}", check=False).returncode != 0:
            return early("not-armed", f"{required} not committed at HEAD — run install-tripwire.sh and commit a falsifier")
    run_id = f"{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-{idx:02d}"
    branch = f"night/{run_id}"
    # Outside GOV_STATE_DIR: Cage rule 4 blocks every path under the Governor's state (observed live:
    # an Edit to the worktree's own src/ was refused while worktrees lived there).
    worktree = Path(args.work_root) / "fix" / run_id / "worktree"
    worktree.parent.mkdir(parents=True, exist_ok=True)
    base = git(repo, "rev-parse", "HEAD").stdout.strip()
    git(repo, "worktree", "add", "-b", branch, str(worktree), base)

    green, _ = tripwire(worktree, args.wall)
    if green:
        git(repo, "worktree", "remove", "--force", str(worktree))
        git(repo, "branch", "-D", branch)
        return early("already-green", "tripwire already exits 0 at HEAD — nothing to fix")

    blocks_before = cage_blocks(worktree)
    sid = str(uuid.uuid4())
    env = governor_env(args, run_usd, GOV_YIELD_GIT=worktree)
    settings = {"forceLoginMethod": "claudeai", "hooks": hook_block(),
                "permissions": {"allow": FIX_TOOLS.split(","),
                                "deny": ["WebFetch", "WebSearch", "Agent", "mcp__*"]}}
    prompt = (item["text"] + "\n\nDefinition of done: ./scripts/tripwire.sh exits 0 and the fix is committed "
              "on the current branch. tests/adversarial/ is append-only.")
    # --setting-sources project: the repo's committed .claude/settings.json supplies the Cage;
    # user settings (global hooks, plugins) stay out.
    cmd = ["claude", "-p", "--session-id", sid,
           "--setting-sources", "project",
           "--settings", json.dumps(settings),
           "--strict-mcp-config",
           "--permission-mode", "acceptEdits",
           "--tools", FIX_TOOLS,
           "--max-turns", str(args.calls + 5),
           "--max-budget-usd", f"{run_usd:.4f}",  # primary $ limit (see governor_env)
           "--append-system-prompt", fix_system_prompt(worktree),
           "--output-format", "json", *model_flags(args.model)]
    rc, out, err, timed_out = run_claude(cmd, worktree, env, prompt, args.wall)
    logdir = worktree.parent
    (logdir / "claude-result.json").write_text(out)
    (logdir / "claude-stderr.log").write_text(err)
    usd, usd_src, result = charge(args.state, sid, out)
    cleanup_session_state(args.state, sid)

    green, tail = tripwire(worktree, args.wall)
    dirty = bool(git(worktree, "status", "--porcelain").stdout.strip())
    commit_note = None
    if green and dirty:
        # preserve green-but-uncommitted work; the pre-commit gate re-runs the tripwire
        git(worktree, "add", "-A")
        c = git(worktree, "commit", "-q", "-m", f"night {run_id}: session work (tripwire green, left uncommitted by agent)", check=False)
        commit_note = "harness committed green work" if c.returncode == 0 else f"harness commit failed: {c.stderr.strip()[-200:]}"
    head = git(worktree, "rev-parse", "HEAD").stdout.strip()
    commits = int(git(worktree, "rev-list", "--count", f"{base}..HEAD").stdout.strip())
    progress = commits > 0 or bool(git(worktree, "status", "--porcelain").stdout.strip())
    stat = git(worktree, "diff", "--shortstat", base).stdout.strip()
    blocks = cage_blocks(worktree) - blocks_before
    # the per-worktree git dir (and its cage.log) is deleted with the worktree; keep the evidence
    cage_log = Path(git(worktree, "rev-parse", "--absolute-git-dir").stdout.strip()) / "cage.log"
    if cage_log.exists():
        shutil.copyfile(cage_log, logdir / "cage.log")
    if green and not git(worktree, "status", "--porcelain").stdout.strip():
        git(repo, "worktree", "remove", "--force", str(worktree))  # branch keeps the commits
        wt_note = None
    else:
        wt_note = str(worktree)  # RED or uncommittable: keep for inspection
    return {**rec, "sid": sid, "usd": round(usd, 5), "usd_src": usd_src, "secs": round(time.time() - t0, 1),
            "turns": result.get("num_turns"), "status": "green" if green else "red",
            "verdict": "GREEN" if green else "RED", "branch": branch, "base": base, "head": head,
            "commits": commits, "diffstat": stat, "cage_blocks": blocks, "progress": progress,
            "worktree": wt_note, "logdir": str(logdir), "commit_note": commit_note, "tripwire_tail": None if green else tail,
            "outcome": outcome_text(args.state, sid, rc, timed_out, result)}


# ---------- report ----------

def is_dry(rec: dict[str, Any]) -> bool:
    if rec["mode"] == "investigate":
        return rec["status"] in DRY_LAB_STATUSES or rec.get("new_events", 0) == 0
    return rec["status"] == "red" and not rec.get("progress")


def write_report(night_dir: Path, night: str, records: list[dict[str, Any]], queue_len: int,
                 halt: str | None, spend: Spend, night_usd: float) -> str:
    lines = [f"# Night report — {night}", "",
             f"Runs: {len(records)}/{queue_len} · spent tonight: ${sum(r['usd'] for r in records):.2f} "
             f"of ${night_usd:.2f} · last 24h (all harnesses): ${spend.spent_window(86400):.2f}",
             f"Halt: {halt or 'queue exhausted'}", "",
             "| # | mode | $ | status | verdict | secs | outcome | task |", "|---|---|---|---|---|---|---|---|"]
    for r in records:
        lines.append(f"| {r['idx']} | {r['mode']} | {r['usd']:.3f} | {r['status']} | {r.get('verdict') or '—'} | "
                     f"{r['secs']} | {str(r['outcome'])[:70]} | {r['text'][:60]} |")
    for r in records:
        lines += ["", f"## {r['idx']}. {r['mode']}: {r['text'][:100]}"]
        if r["mode"] == "investigate":
            lines.append(f"- run: {r.get('run_dir', '—')} · Casefile events +{r.get('new_events', 0)}")
            lines.append(f"- report: {r.get('report') or 'none (not finalized)'}")
            if r.get("close_error"):
                lines.append(f"- close: {r['close_error'][:200]}")
        else:
            if "branch" in r:
                lines.append(f"- branch: {r['branch']} · {r['commits']} commit(s) · {r['diffstat'] or 'no diff'}")
                lines.append(f"- cage blocks: {r['cage_blocks']} (log: {r['logdir']}/cage.log) · judge: git diff {r['base'][:10]}..{r['branch']} -- src/")
            for key in ("worktree", "commit_note"):
                if r.get(key):
                    lines.append(f"- {key}: {r[key]}")
            if r.get("tripwire_tail"):
                lines += ["- tripwire tail:", "```", r["tripwire_tail"].strip()[-800:], "```"]
    (night_dir / "report.md").write_text("\n".join(lines) + "\n")
    return "\n".join(lines)


def notify_done(records: list[dict[str, Any]], queue_len: int, halt: str | None) -> None:
    """macOS banner when a night ends, so the owner learns without checking. No-op elsewhere."""
    if sys.platform != "darwin" or not shutil.which("osascript") or os.environ.get("NIGHT_NOTIFY") == "0":
        return
    suspects = sum(1 for r in records if r.get("verdict") in ("abstained", "GREEN"))
    body = (f"{len(records)}/{queue_len} done, {suspects} to review, "
            f"${sum(r['usd'] for r in records):.2f}" + (f" (halted: {halt})" if halt else "") + " · night report")
    # text goes in as argv: quoting it into AppleScript source breaks on non-ASCII and quotes
    p = subprocess.run(["osascript", "-e", "on run argv", "-e",
                        'display notification (item 1 of argv) with title "Night finished"', "-e", "end run", body],
                       capture_output=True, text=True)
    if p.returncode != 0:
        print(f"notification failed: {p.stderr.strip()}", file=sys.stderr)


# ---------- entry points ----------

def run(args: argparse.Namespace) -> None:
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, _stop)
    args.state = str(Path(args.state).resolve())
    args.work_root = str(Path(args.work_root).resolve()) if args.work_root else args.state + "-work"
    for d in (args.state, args.work_root):
        Path(d).mkdir(parents=True, exist_ok=True)
    pidfile = Path(args.state) / "night.pid"
    pidfile.write_text(str(os.getpid()))
    queue = [json.loads(line) for line in Path(args.queue).read_text().splitlines() if line.strip()]
    night = dt.date.today().isoformat()  # fixed at start: a run that crosses midnight stays one night
    night_dir = Path(args.state) / "runs" / night
    night_dir.mkdir(parents=True, exist_ok=True)
    spend = Spend(Path(args.state) / "spend.jsonl")
    records_path = night_dir / "records.jsonl"
    records: list[dict[str, Any]] = []
    dry_streak, halt = 0, None
    try:
        for idx, item in enumerate(queue, 1):
            if CURRENT["stop"]:
                halt = f"stopped by {CURRENT['stop']}"
                break
            remaining = spend.remaining(night, args.night_usd)
            if remaining < args.min_run_usd:
                halt = f"night ceiling reached (${args.night_usd:.2f}; ${remaining:.2f} left)"
                break
            run_usd = min(args.run_usd, remaining)
            runner = investigate if item["mode"] == "investigate" else fix
            rec = runner(args, item, idx, run_usd)
            rec["night"] = night
            spend.append({"night": night, "ts": rec["ts"], "usd": rec["usd"], "idx": idx, "mode": rec["mode"]})
            with open(records_path, "a") as fh:
                fh.write(json.dumps(rec) + "\n")
            records.append(rec)
            print(f"[{idx}/{len(queue)}] {rec['mode']} ${rec['usd']:.3f} ({rec['usd_src']}) "
                  f"{rec['status']} {rec.get('verdict') or ''} {rec['secs']}s  {rec['outcome']}", flush=True)
            if CURRENT["stop"]:
                halt = f"stopped by {CURRENT['stop']}"
                break
            dry_streak = dry_streak + 1 if is_dry(rec) else 0
            if dry_streak >= args.breaker:
                halt = f"circuit breaker: {dry_streak} consecutive dry runs"
                break
    finally:
        print(write_report(night_dir, night, records, len(queue), halt, spend, args.night_usd))
        pidfile.unlink(missing_ok=True)
        notify_done(records, len(queue), halt)
    if halt:
        print(f"\nHALTED: {halt}", file=sys.stderr)


def probe(args: argparse.Namespace) -> None:
    """Live check (~1 cent on Haiku) that this claude version runs the Governor under both governed
    wirings: a hook with GOV_CALLS_MAX=0 must kill the first tool call. Writes <state>/probe.json."""
    version = subprocess.run(["claude", "--version"], capture_output=True, text=True, check=True).stdout.strip()
    state = Path(args.state).resolve()
    state.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict[str, Any]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["git", "init", "-q", tmp], check=True)
        Path(tmp, "probe.txt").write_text("probe\n")
        settings = json.dumps({"hooks": hook_block()})
        wirings = {
            "investigate": ["--restricted", "--tools", "Read", "--permission-mode", "dontAsk",
                            "--settings", settings],
            "fix": ["--setting-sources", "project", "--tools", "Read", "--permission-mode", "acceptEdits",
                    "--settings", settings],
        }
        for name, flags in wirings.items():
            sid = str(uuid.uuid4())
            env = session_base_env()
            env.update({"GOV_STATE_DIR": str(state), "GOV_CALLS_MAX": "0", "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1"})
            cmd = ["claude", "-p", "--session-id", sid, "--model", "haiku", "--strict-mcp-config",
                   "--settings", '{"forceLoginMethod":"claudeai"}',
                   "--max-turns", "3", "--output-format", "json", *flags]
            rc, out, err, _ = run_claude(cmd, tmp, env, "Use the Read tool to read probe.txt, then reply with its contents.", 180)
            usd, _, _ = charge(str(state), sid, out)
            killed = bool(last_kill_reason(str(state), sid))
            cleanup_session_state(str(state), sid)
            results[name] = {"hook_killed": killed, "exit": rc, "usd": round(usd, 5),
                             "stderr": err.strip()[-300:] or None}
            print(f"probe {name}: {'OK — hook fired and killed' if killed else 'FAIL — hook did not fire'} "
                  f"(exit {rc}, ${usd:.4f})")
    ok = all(r["hook_killed"] for r in results.values())
    (state / "probe.json").write_text(json.dumps({"claude_version": version, "ok": ok, "results": results,
                                                   "ts": time.time()}, indent=1))
    sys.exit(0 if ok else 1)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", default=os.path.expanduser("~/.governor"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--queue", required=True, help="JSONL: {mode: investigate|fix, repo, text}")
    r.add_argument("--model", default="sonnet")
    r.add_argument("--night-usd", type=float, default=10.0)
    r.add_argument("--run-usd", type=float, default=1.5)
    r.add_argument("--min-run-usd", type=float, default=0.25, help="don't start a run with less than this left")
    r.add_argument("--wall", type=int, default=1200, help="seconds per run")
    r.add_argument("--ctx", type=int, default=90000)
    r.add_argument("--calls", type=int, default=120)
    r.add_argument("--stall", type=int, default=25)
    r.add_argument("--breaker", type=int, default=3, help="halt after N consecutive dry runs")
    r.add_argument("--data-classification", default="PRIVATE_CODE_NO_PHI",
                   help="operator declaration passed to residual-lab (PHI_PRESENT_PROHIBITED is refused there)")
    r.add_argument("--work-root", help="agent workspaces (lab runs, fix worktrees); must be outside --state "
                   "(default: <state>-work)")
    r.add_argument("--residual-lab", default=shutil.which("residual-lab") or "residual-lab")
    r.set_defaults(handler=run)
    p = sub.add_parser("probe")
    p.set_defaults(handler=probe)
    args = ap.parse_args()
    args.handler(args)


if __name__ == "__main__":
    main()
