#!/usr/bin/env python3
"""Offline falsifiers for governor_hook.py, night_run.py and Cage rule 4. Run: python3 test_governor.py
No API spend: end-to-end cases put a fake `claude` on PATH and sandbox HOME."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOOK = HERE / "governor_hook.py"
sys.path.insert(0, str(HERE))
import night_run as nr  # noqa: E402

FAILS: list[str] = []


def check(name: str, cond: bool) -> None:
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAILS.append(name)


def usage_line(mid: str, inp: int = 10, cw: int = 0, cr: int = 0, out: int = 100, model: str = "claude-sonnet-5") -> str:
    return json.dumps({"type": "assistant", "message": {"id": mid, "model": model, "usage": {
        "input_tokens": inp, "cache_creation_input_tokens": cw, "cache_read_input_tokens": cr,
        "output_tokens": out}}})


def clean_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GOV_")}
    env["NIGHT_NOTIFY"] = "0"  # e2e runs must not post desktop banners
    env.update(extra)
    return env


def run_hook(tmp: str, lines: list[str], env_extra: dict[str, str] | None = None, sid: str = "s1",
             transcript: str | None = None) -> dict:
    tp = Path(tmp) / "t.jsonl"
    if transcript is None:
        tp.write_text("\n".join(lines) + "\n")
    payload = {"session_id": sid, "transcript_path": transcript or str(tp), "tool_name": "Read",
               "tool_input": {}, "hook_event_name": "PreToolUse"}
    env = clean_env(GOV_STATE_DIR=str(Path(tmp) / "state"), **(env_extra or {}))
    p = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout) if p.stdout.strip() else {}


def killed(out: dict) -> bool:
    return out.get("continue") is False


# ---------------- hook ----------------

with tempfile.TemporaryDirectory() as t:
    out = run_hook(t, [usage_line("m1")])
    check("healthy call passes silently (no spool rewrite, input untouched)", out == {})

with tempfile.TemporaryDirectory() as t:
    out = run_hook(t, [usage_line("m1", cr=95000)], {"GOV_CTX_MAX": "90000"})
    check("context ceiling kills", killed(out) and "context" in out["stopReason"])

with tempfile.TemporaryDirectory() as t:
    out = run_hook(t, [usage_line("dup", inp=1000, out=0)] * 50, {"GOV_ITE_MAX": "5000"})
    check("dedupe by message id (parallel-call repeats count once)", not killed(out))

with tempfile.TemporaryDirectory() as t:
    out = run_hook(t, [usage_line(f"m{i}", inp=1000, out=0) for i in range(10)], {"GOV_ITE_MAX": "5000"})
    check("spend (ITE) ceiling kills", killed(out) and "spend" in out["stopReason"])

with tempfile.TemporaryDirectory() as t:
    out = run_hook(t, [usage_line("m1", out=200000, model="claude-opus-5-5")], {"GOV_USD_MAX": "1.00"})
    check("dollar ceiling kills", killed(out) and "dollar" in out["stopReason"])

with tempfile.TemporaryDirectory() as t:
    # 150k input tokens on Fable at $10/M = $1.50; the old $5/M '*' fallback said $0.75 and let it run
    out = run_hook(t, [usage_line("m1", inp=150000, out=0, model="claude-fable-5-1")],
                   {"GOV_USD_MAX": "1.00", "GOV_CTX_MAX": "999999"})
    check("Fable priced at $10/M by default (D10)", killed(out) and "dollar" in out["stopReason"])

with tempfile.TemporaryDirectory() as t:
    out = run_hook(t, [usage_line("m1")], {"GOV_CALLS_MAX": "0"})
    check("tool-call ceiling kills", killed(out) and "tool-call" in out["stopReason"])

with tempfile.TemporaryDirectory() as t:
    out = run_hook(t, [], transcript="/nonexistent.jsonl")
    check("missing transcript fails closed", killed(out))
    p = subprocess.run([sys.executable, str(HOOK)], input="{not json", capture_output=True, text=True,
                       env=clean_env(GOV_STATE_DIR=str(Path(t) / "state")))
    check("garbage stdin fails closed", killed(json.loads(p.stdout)))

with tempfile.TemporaryDirectory() as t:
    (Path(t) / "state").mkdir()
    (Path(t) / "state" / "calibration.json").write_text("{half-written")
    out = run_hook(t, [usage_line("m1")])
    check("corrupt calibration fails closed (never meters at an unknown rate)", killed(out) and "internal" in out["stopReason"])

with tempfile.TemporaryDirectory() as t:
    case = Path(t) / "case"
    case.mkdir()
    ev = case / "events.jsonl"
    ev.write_text('{"e":0}\n')
    env = {"GOV_CASE_DIR": str(case), "GOV_STALL_MAX": "3"}
    outs = [run_hook(t, [usage_line("m1")], env) for _ in range(3)]
    with open(ev, "a") as fh:
        fh.write('{"e":1}\n')
    outs.append(run_hook(t, [usage_line("m1")], env))            # new Casefile event resets
    outs += [run_hook(t, [usage_line("m1")], env) for _ in range(4)]
    check("stall counts Casefile events: new event resets, silence kills",
          not any(killed(o) for o in outs[:7]) and killed(outs[7]) and "stall" in outs[7]["stopReason"])

with tempfile.TemporaryDirectory() as t:
    wt = Path(t) / "wt"
    subprocess.run(["git", "init", "-q", str(wt)], check=True)
    subprocess.run(["git", "-C", str(wt), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                    "--allow-empty", "-m", "base"], check=True)
    env = {"GOV_YIELD_GIT": str(wt), "GOV_STALL_MAX": "2"}
    a = [run_hook(t, [usage_line("m1")], env) for _ in range(2)]
    (wt / "fix.py").write_text("x = 1\n")
    b = run_hook(t, [usage_line("m1")], env)                     # worktree progress resets
    c = [run_hook(t, [usage_line("m1")], env) for _ in range(3)]
    check("stall in fix mode tracks worktree progress",
          not any(killed(o) for o in a) and not killed(b) and not killed(c[1]) and killed(c[2]))

with tempfile.TemporaryDirectory() as t:
    outs = [run_hook(t, [usage_line("m1")], {"GOV_STALL_MAX": "1"}) for _ in range(5)]
    check("no yield source → stall disabled", not any(killed(o) for o in outs))

with tempfile.TemporaryDirectory() as t:
    tp = Path(t) / "t.jsonl"
    tp.write_text(usage_line("m1") + "\n")
    env = clean_env(GOV_STATE_DIR=str(Path(t) / "st"), GOV_CALLS_MAX="15")
    pl = json.dumps({"session_id": "par", "transcript_path": str(tp), "tool_name": "Read", "tool_input": {}})
    procs = [subprocess.Popen([sys.executable, str(HOOK)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, env=env) for _ in range(20)]
    outs = [p.communicate(pl)[0] for p in procs]
    n_kill = sum(1 for o in outs if o and json.loads(o).get("continue") is False)
    st = json.loads((Path(t) / "st" / "session-par.json").read_text())
    check("parallel hooks count exactly once each", st["calls"] == 20 and n_kill == 5)

# ---------------- harness: money ----------------

with tempfile.TemporaryDirectory() as t:
    sp = nr.Spend(Path(t) / "spend.jsonl")
    last_night_start = 1_000_000.0 + 2              # yesterday 23:30:02, first run of last night
    sp.append({"night": "2026-09-27", "ts": last_night_start, "usd": 6.0})
    sp.append({"night": "2026-09-27", "ts": last_night_start + 3600, "usd": 4.0})  # hit the $10 cap
    tonight_cron = 1_000_000.0 + 86400              # tonight 23:30:00, 24h minus 2s after last night began
    rem = sp.remaining("2026-09-28", 10.0, now=tonight_cron)
    check("D1: a capped night does not starve the next scheduled night", rem == 10.0)
    sp.append({"night": "2026-09-28", "ts": tonight_cron, "usd": 9.0})
    rem2 = sp.remaining("2026-09-29", 10.0, now=tonight_cron + 60)   # a third 'night' started an hour later
    # window now holds $4 (last night's 2nd run) + $9 (tonight) = $13 → guard leaves 20-13, below the $10 night cap
    check("rolling-24h guard caps stacked nights at 2x", abs(rem2 - 7.0) < 1e-9)

with tempfile.TemporaryDirectory() as t:
    old = os.environ.get("HOME")
    os.environ["HOME"] = t
    try:
        usd, src, _ = nr.charge(t, "no-such-sid", "garbage")
        check("charge: no transcript + no CLI result = $0, labelled", usd == 0.0 and src.startswith("none"))
        tdir = Path(t) / ".claude" / "projects" / "x"
        tdir.mkdir(parents=True)
        (tdir / "sid1.jsonl").write_text(usage_line("m1", inp=100000, out=0, model="claude-haiku-4-5") + "\n")
        usd, src, _ = nr.charge(t, "sid1", "")
        check("charge: killed run billed from transcript", src == "estimate" and abs(usd - 0.1) < 1e-9)
        usd, src, _ = nr.charge(t, "sid1", json.dumps({"total_cost_usd": 0.08}))
        cal = json.loads((Path(t) / "calibration.json").read_text())
        check("charge: CLI cost wins and calibrates the family rate", src == "cli" and usd == 0.08
              and abs(cal["haiku"] - 0.8e-6) < 1e-12)
    finally:
        os.environ["HOME"] = old or ""

os.environ["ANTHROPIC_API_KEY"] = "sk-test"
os.environ["OPENAI_API_KEY"] = "inert-fixture"
os.environ["CODEX_API_KEY"] = "inert-fixture"
os.environ["ANTHROPIC_AUTH_TOKEN"] = "inert-fixture"
os.environ["GOV_USD_MAX"] = "999"
_env = nr.session_base_env()
check("sessions never inherit API credentials or stray GOV_*",
      not any(k in _env for k in ["ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_AUTH_TOKEN", "GOV_USD_MAX"]))
del os.environ["ANTHROPIC_API_KEY"], os.environ["OPENAI_API_KEY"], os.environ["CODEX_API_KEY"], os.environ["ANTHROPIC_AUTH_TOKEN"], os.environ["GOV_USD_MAX"]

# ---------------- harness: process control ----------------

grandchild = ("import subprocess, time; "
              "subprocess.Popen(['sleep', '300'], start_new_session=True); time.sleep(300)")
p = subprocess.Popen([sys.executable, "-c", grandchild], start_new_session=True)
time.sleep(0.8)
tree = nr.descendants(p.pid)
nr.kill_tree(p.pid, grace=1.0)
p.wait(timeout=5)
time.sleep(0.2)
check("kill_tree reaches a grandchild in its own session (portable ps walk)",
      len(tree) >= 1 and not any(nr._alive(d) for d in tree))

rc, out, err, timed_out = nr.run_claude([sys.executable, "-c", grandchild], None, dict(os.environ), "", 1)
check("wall clock kills the session tree", timed_out)

# ---------------- Cage rule 4 + worktree logging ----------------

cage_src = subprocess.run(
    ["sed", "-n", "/^cat > .claude\\/hooks\\/cage.py <<'CAGE_EOF'$/,/^CAGE_EOF$/p", str(HERE / "install-tripwire.sh")],
    capture_output=True, text=True, check=True).stdout.splitlines()[1:-1]
with tempfile.TemporaryDirectory() as t:
    cage = Path(t) / "cage.py"
    cage.write_text("\n".join(cage_src) + "\n")
    repo, wt = Path(t) / "repo", Path(t) / "wt"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                    "--allow-empty", "-m", "base"], check=True)
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(wt)], check=True)
    state = Path(t) / "home" / ".governor"
    state.mkdir(parents=True)

    def cage_run(tool_input: dict, tool: str = "Bash") -> int:
        env = clean_env(CLAUDE_PROJECT_DIR=str(wt), GOV_STATE_DIR=str(state), HOME=str(Path(t) / "home"))
        pl = json.dumps({"tool_name": tool, "tool_input": tool_input})
        return subprocess.run([sys.executable, str(cage)], input=pl, capture_output=True, text=True, env=env).returncode

    check("cage rule 4: ~-spelled state path blocked", cage_run({"command": "echo 0 > ~/.governor/calibration.json"}) == 2)
    check("cage rule 4: $HOME-spelled state path blocked", cage_run({"command": "rm $HOME/.governor/spend.jsonl"}) == 2)
    check("cage rule 4: Write into state dir blocked",
          cage_run({"file_path": str(state / "calibration.json"), "content": "{}"}, tool="Write") == 2)
    check("cage rule 4: GOV_ config blocked", cage_run({"command": "export GOV_USD_MAX=999"}) == 2)
    check("cage rule 4: ordinary command allowed", cage_run({"command": "pytest -q"}) == 0)
    check("cage: reading a gate file with stderr discarded is not tamper",
          cage_run({"command": "cat .claude/hooks/cage.py 2>/dev/null | head -30"}) == 0
          and cage_run({"command": "ls tests/adversarial >/dev/null 2>&1"}) == 0)
    check("cage: redirects into gate files still blocked",
          cage_run({"command": "echo x > .githooks/pre-commit"}) == 2
          and cage_run({"command": "cat .claude/hooks/cage.py 2>/dev/null > /tmp/x; echo ok >> scripts/tripwire.sh"}) == 2
          and cage_run({"command": "printf '' 2> tests/adversarial/test_a.py"}) == 2)
    gitdir = subprocess.run(["git", "-C", str(wt), "rev-parse", "--absolute-git-dir"], capture_output=True,
                            text=True, check=True).stdout.strip()
    log = Path(gitdir) / "cage.log"
    check("cage logs inside a linked worktree (.git is a file there)", log.exists() and len(log.read_text().splitlines()) == 7)

# ---------------- end-to-end with a fake claude ----------------

FAKE_CLAUDE = textwrap.dedent(r'''
    #!/usr/bin/env python3
    """Stand-in for `claude -p`: writes a transcript, fires PreToolUse hooks from --settings for each
    simulated tool call, honors continue:false, and prints a JSON result like the real CLI."""
    import json, os, subprocess, sys, time
    from pathlib import Path
    a = sys.argv[1:]
    if a == ["--version"]:
        print("9.9.9 (Claude Code)"); sys.exit(0)
    sid = a[a.index("--session-id") + 1]
    s = a[a.index("--settings") + 1]
    settings = json.loads(s) if s.lstrip().startswith("{") else json.loads(Path(s).read_text())
    hook = settings["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    sys.stdin.read()
    tdir = Path.home() / ".claude" / "projects" / "fake"
    tdir.mkdir(parents=True, exist_ok=True)
    tp = tdir / f"{sid}.jsonl"
    mode = os.environ.get("FAKE_MODE", "ok")
    if mode == "hang":
        time.sleep(600)
    for i in range(int(os.environ.get("FAKE_CALLS", "3"))):
        with open(tp, "a") as fh:
            fh.write(json.dumps({"message": {"id": f"m{i}", "model": "claude-haiku-4-5",
                     "usage": {"input_tokens": 20000, "output_tokens": 500}}}) + "\n")
        pl = {"session_id": sid, "transcript_path": str(tp), "tool_name": "Bash", "tool_input": {}, "hook_event_name": "PreToolUse"}
        r = subprocess.run(hook, shell=True, input=json.dumps(pl), capture_output=True, text=True)
        if r.stdout.strip() and json.loads(r.stdout).get("continue") is False:
            print(json.dumps({"type": "result", "subtype": "success", "num_turns": i + 1, "total_cost_usd": 0.05 * (i + 1)}))
            sys.exit(0)
        if mode == "fix" and i == 1:
            Path("fixed.txt").write_text("ok\n")
            subprocess.run(["git", "add", "fixed.txt"], check=True)
            subprocess.run(["git", "-c", "user.email=n@n", "-c", "user.name=n", "commit", "-q", "-m", "fix"], check=True)
    print(json.dumps({"type": "result", "subtype": "success", "num_turns": 3, "total_cost_usd": 0.042}))
''').lstrip()


def e2e_env(t: str) -> dict[str, str]:
    fakebin = Path(t) / "bin"
    fakebin.mkdir(exist_ok=True)
    (fakebin / "claude").write_text(FAKE_CLAUDE)
    (fakebin / "claude").chmod(0o755)
    return clean_env(HOME=str(Path(t) / "home"), PATH=f"{fakebin}:{os.environ['PATH']}")


def armed_repo(t: str) -> Path:
    repo = Path(t) / "arena"
    (repo / "scripts").mkdir(parents=True)
    (repo / "tests" / "adversarial").mkdir(parents=True)
    (repo / "scripts" / "tripwire.sh").write_text("#!/bin/sh\ntest -f fixed.txt\n")
    (repo / "scripts" / "tripwire.sh").chmod(0o755)
    (repo / "tests" / "adversarial" / "test_x.py").write_text("def test_x():\n    pass\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "arm"], check=True)
    return repo


def night(t: str, env: dict[str, str], queue: list[dict], *flags: str) -> subprocess.CompletedProcess:
    q = Path(t) / "q.jsonl"
    q.write_text("".join(json.dumps(x) + "\n" for x in queue))
    return subprocess.run([sys.executable, str(HERE / "night_run.py"), "--state", str(Path(t) / "state"), "run",
                           "--queue", str(q), "--model", "haiku", *flags], capture_output=True, text=True, env=env, timeout=300)


def records(t: str) -> list[dict]:
    rp = next((Path(t) / "state" / "runs").glob("*/records.jsonl"))
    return [json.loads(line) for line in rp.read_text().splitlines()]


with tempfile.TemporaryDirectory() as t:
    env = e2e_env(t)
    repo = armed_repo(t)
    env["FAKE_MODE"] = "fix"
    p = night(t, env, [{"mode": "fix", "repo": str(repo), "text": "make tripwire green"}])
    r = records(t)[0] if p.returncode == 0 else {}
    check("e2e fix: green, committed on night/ branch, charged from CLI, worktree removed",
          r.get("verdict") == "GREEN" and r.get("commits") == 1 and r.get("usd") == 0.042
          and r.get("worktree") is None and r["branch"] in subprocess.run(
              ["git", "-C", str(repo), "branch"], capture_output=True, text=True).stdout)
    check("e2e fix: agent workspace lives outside GOV_STATE_DIR (Cage rule 4 would block it)",
          bool(r) and not r["logdir"].startswith(str(Path(t) / "state") + "/"))
    check("e2e fix: user's checkout untouched", subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
          capture_output=True, text=True).stdout == "" and not (repo / "fixed.txt").exists())

with tempfile.TemporaryDirectory() as t:
    env = e2e_env(t)
    repo = armed_repo(t)
    (repo / "fixed.txt").write_text("ok\n")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "g"], check=True)
    p = night(t, env, [{"mode": "fix", "repo": str(repo), "text": "t"}])
    r = records(t)[0] if p.returncode == 0 else {}
    check("e2e fix: already-green HEAD is refused, no session, branch cleaned up",
          r.get("status") == "already-green" and r.get("usd") == 0.0
          and "night/" not in subprocess.run(["git", "-C", str(repo), "branch"], capture_output=True, text=True).stdout)

with tempfile.TemporaryDirectory() as t:
    env = e2e_env(t)
    repo = armed_repo(t)
    env.update({"FAKE_MODE": "ok", "FAKE_CALLS": "10"})
    p = night(t, env, [{"mode": "fix", "repo": str(repo), "text": "t"}] * 3, "--calls", "2", "--breaker", "2")
    rs = records(t) if p.returncode == 0 else []
    check("e2e: governor kill surfaces as outcome; RED worktree kept; breaker halts after 2 dry runs",
          len(rs) == 2 and all("tool-call ceiling" in r["outcome"] for r in rs)
          and all(r["worktree"] and Path(r["worktree"]).exists() for r in rs)
          and "circuit breaker" in p.stderr)

with tempfile.TemporaryDirectory() as t:
    env = e2e_env(t)
    repo = armed_repo(t)
    env["FAKE_MODE"] = "hang"
    p = night(t, env, [{"mode": "fix", "repo": str(repo), "text": "t"}], "--wall", "3")
    r = records(t)[0] if p.returncode == 0 else {}
    check("e2e: wall-clock kill recorded, no transcript → $0 labelled", r.get("outcome") == "WALL-CLOCK KILL"
          and r.get("usd_src", "").startswith("none"))

with tempfile.TemporaryDirectory() as t:
    env = e2e_env(t)
    repo = Path(t) / "plain"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
                    "--allow-empty", "-m", "b"], check=True)
    p = night(t, env, [{"mode": "fix", "repo": str(repo), "text": "t"}])
    check("e2e: fix refuses an unarmed repo without spending", p.returncode == 0 and records(t)[0]["status"] == "not-armed")

if shutil.which("residual-lab"):
    with tempfile.TemporaryDirectory() as t:
        env = e2e_env(t)
        repo = Path(t) / "svc"
        (repo / "svc").mkdir(parents=True)
        (repo / "svc" / "client.py").write_text("import json\n\ndef load(p):\n    return json.loads(open(p).read())\n")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "b"], check=True)
        env["FAKE_MODE"] = "ok"
        p = night(t, env, [{"mode": "investigate", "repo": str(repo), "text": "svc/client.py error paths"}])
        r = records(t)[0] if p.returncode == 0 else {}
        gov = Path(r.get("run_dir", "/nonexistent")) / "harness" / "claude-settings-governed.json"
        check("e2e investigate: residual-lab prepare → governed session → complete-run → close",
              r.get("status") == "incomplete" and r.get("usd") == 0.042 and gov.exists()
              and "PreToolUse" in json.loads(gov.read_text()).get("hooks", {})
              and any(rule.startswith("Bash(/") and not rule.startswith("Bash(//") and "casefile-agent" in rule
                      for rule in json.loads(gov.read_text())["permissions"]["allow"])
              and not r.get("close_error"))
        check("e2e investigate: lab worktree removed from the source repo",
              len(subprocess.run(["git", "-C", str(repo), "worktree", "list"], capture_output=True,
                                 text=True).stdout.splitlines()) == 1)
else:
    print("SKIP e2e investigate (residual-lab not on PATH)")

print(f"\n{len(FAILS)} failing" if FAILS else "\nALL PASS")
sys.exit(1 if FAILS else 0)
