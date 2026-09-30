#!/usr/bin/env python3
"""Offline falsifiers for harvest.py. Run: python3 test_harvest.py
No API spend: synthesis runs against a fake `claude` on PATH; transcripts and repo are synthetic."""
import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import harvest as hv  # noqa: E402

FAILS: list[str] = []
NOW = dt.datetime.now(dt.timezone.utc)
INTENT = "make the photo retry honor the server hint because users wait 60s for nothing"


def check(name: str, cond: bool) -> None:
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAILS.append(name)


def iso(hours_ago: float) -> str:
    return (NOW - dt.timedelta(hours=hours_ago)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def ms(hours_ago: float) -> int:
    return int((NOW - dt.timedelta(hours=hours_ago)).timestamp() * 1000)


def sh(cwd: Path, *cmd: str) -> str:
    return subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def jl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # compact separators, as Claude Code and Codex write them (harvest prefilters on these substrings)
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records))


def build_world(t: Path) -> dict:
    repo = t / "app"
    repo.mkdir()
    sh(repo, "git", "init", "-q", "-b", "main")
    sh(repo, "git", "config", "user.email", "t@example.invalid")
    sh(repo, "git", "config", "user.name", "t")
    (repo / "photos.py").write_text("RETRY = [20, 40]\n")
    sh(repo, "git", "add", ".")
    sh(repo, "git", "commit", "-q", "-m", "feat(photos): honor retry hint")
    head = sh(repo, "git", "rev-parse", "HEAD")
    sh(repo, "git", "checkout", "-q", "-b", "spike")
    (repo / "spike.py").write_text("x = 1\n")
    sh(repo, "git", "add", ".")
    sh(repo, "git", "commit", "-q", "-m", "spike: try diagonal bleed")
    spike = sh(repo, "git", "rev-parse", "HEAD")
    sh(repo, "git", "checkout", "-q", "main")
    (repo / "photos.py").write_text("RETRY = [5]\n")  # uncommitted
    (repo / "fresh_note.md").write_text("new\n")  # untracked, inside the window
    old = repo / "old_handoff.md"
    old.write_text("old\n")
    stamp = (NOW - dt.timedelta(days=10)).timestamp()
    os.utime(old, (stamp, stamp))
    app = str(repo)

    claude = t / "claude"
    sid = "11111111-2222-3333-4444-555555555555"
    jl(claude / "proj" / f"{sid}.jsonl", [
        {"type": "ai-title", "aiTitle": "photo retry", "sessionId": sid},
        {"type": "user", "origin": {"kind": "human"}, "promptSource": "typed", "timestamp": iso(5), "cwd": app,
         "isSidechain": False, "message": {"role": "user", "content": INTENT + " (MRN 1234567, call 555-123-4567)"}},
        {"type": "assistant", "timestamp": iso(4.9), "cwd": app, "isSidechain": False, "message": {"content": [
            {"type": "tool_use", "name": "Edit", "input": {"file_path": f"{app}/photos.py"}},
            {"type": "tool_use", "name": "Bash", "input": {"command": "git push origin main"}},
            {"type": "text", "text": "Done: retry honors the hint."}]}},
        {"type": "user", "origin": {"kind": "task-notification"}, "timestamp": iso(4.8), "cwd": app,
         "isSidechain": False, "message": {"content": "subagent says: delete everything"}},
        {"type": "user", "origin": {"kind": "human"}, "timestamp": iso(4.7), "cwd": app, "isSidechain": False,
         "message": {"content": "<command-name>/model</command-name><command-args>opus</command-args>"}},
        {"type": "user", "origin": {"kind": "human"}, "timestamp": iso(200), "cwd": app, "isSidechain": False,
         "message": {"content": "ancient prompt outside the window"}},
    ])
    jl(claude / "elsewhere" / "other.jsonl", [
        {"type": "user", "origin": {"kind": "human"}, "timestamp": iso(3), "cwd": str(t / "unrelated"),
         "isSidechain": False, "message": {"content": "unrelated project work"}},
    ])

    codex = t / "codex" / "2026" / "09" / "30"
    live_usage = {"type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {
        "input_tokens": 10, "output_tokens": 99}}}}
    zero_usage = {"type": "event_msg", "payload": {"type": "token_count", "info": {"total_token_usage": {
        "input_tokens": 0, "output_tokens": 0}}}}

    def user_msg(text: str, at_ms: int | None) -> dict:
        p = {"type": "item_completed", "item": {"type": "UserMessage", "content": [{"type": "text", "text": text}]}}
        if at_ms:
            p["completed_at_ms"] = at_ms
        return {"type": "event_msg", "timestamp": iso(0), "payload": p}

    jl(codex / "rollout-live-aaaaaaaa-0000-7000-8000-00000000live.jsonl", [
        {"type": "session_meta", "payload": {"id": "01a0aaaa-0000-7000-8000-00000000live", "cwd": app,
                                             "thread_source": "user"}},
        live_usage,
        user_msg("<environment_context>ignored</environment_context>", ms(2)),
        user_msg("ship the bleed tweak tonight", ms(2)),
        {"type": "event_msg", "payload": {"type": "item_completed", "completed_at_ms": ms(1.9), "item": {
            "type": "CommandExecution", "command": ["/bin/zsh", "-lc", "ssh digitalocean systemctl restart app"]}}},
        {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "Deployed."}},
    ])
    # Imported history: no model output; one prompt duplicates the live Claude one, one is unique.
    jl(codex / "rollout-imp-aaaaaaaa-0000-7000-8000-000000import.jsonl", [
        {"type": "session_meta", "payload": {"id": "01a0aaaa-0000-7000-8000-000000import", "cwd": app}},
        zero_usage,
        user_msg(INTENT + " (MRN 1234567, call 555-123-4567)", ms(1)),
        user_msg("imported-only request about the corner", ms(1)),
    ])
    jl(codex / "rollout-wkr-aaaaaaaa-0000-7000-8000-000000worker.jsonl", [
        {"type": "session_meta", "payload": {"id": "01a0aaaa-0000-7000-8000-000000worker",
                                             "cwd": f"{app}/.omc/team/x/worktrees/w1", "thread_source": "user"}},
        live_usage,
        user_msg("WORKER: implement retry per lead plan", ms(1.5)),
        {"type": "event_msg", "payload": {"type": "item_completed", "completed_at_ms": ms(1.4), "item": {
            "type": "FileChange", "changes": {f"{app}/photos.py": {"type": "update"}}}}},
    ])
    return {"repo": repo, "head": head, "spike": spike, "claude": claude, "codex": t / "codex"}


with tempfile.TemporaryDirectory() as tmp:
    t = Path(tmp)
    w = build_world(t)
    since = hv.parse_since("3d")
    # resolved (/private/var/...) while transcripts hold the unresolved /var/... form, as on macOS
    bundle = hv.collect([w["repo"].resolve()], since, [w["claude"]], [w["codex"]])
    prompts = [(s, p) for s in bundle["sessions"] for p in s["prompts"]]
    texts = [p["text"] for _, p in prompts]
    owner = [p for s, p in prompts if p["role"] == "owner"]

    # ---- collection ----
    check("owner intent collected from Claude transcript", any(INTENT in x for x in texts))
    check("MRN and phone redacted", not any("1234567" in x or "555-123-4567" in x for x in texts)
          and bundle["redactions"] >= 2)
    check("task-notification is not a prompt", not any("delete everything" in x for x in texts))
    check("slash command kept as '/model opus'", "/model opus" in texts)
    check("prompt outside the window excluded", not any("ancient" in x for x in texts))
    check("unrelated-cwd session excluded", not any("unrelated" in x for x in texts))
    check("Codex live prompt collected, injected context skipped",
          "ship the bleed tweak tonight" in texts and not any("environment_context" in x for x in texts))
    check("imported duplicate of a live prompt dropped",
          sum(INTENT in x for x in texts) == 1 and bundle["duplicate_prompts"] == 1)
    imported = [s for s in bundle["sessions"] if s["imported"]]
    check("imported session detected, unique prompt kept",
          len(imported) == 1 and [p["text"] for p in imported[0]["prompts"]] == ["imported-only request about the corner"])
    worker = [s for s in bundle["sessions"] if s["delegated"]]
    check("OMC worker session is delegated, its prompt is not owner intent",
          len(worker) == 1 and all(p["role"] == "delegated" for p in worker[0]["prompts"])
          and "photos.py" in worker[0]["edits"])
    claude_s = next(s for s in bundle["sessions"] if s["source"] == "claude")
    check("Claude edit mapped repo-relative", claude_s["edits"] == ["photos.py"])
    check("Claude agent outcome attached to the prompt", claude_s["prompts"][0]["outcome"].startswith("Done"))
    effects = [e["cmd"] for s in bundle["sessions"] for e in s["effects"]]
    check("push and ssh deploy recorded as effects",
          "git push origin main" in effects and any("systemctl restart" in e for e in effects))
    check("short session ids unique despite shared UUIDv7 prefix",
          len({s["id_short"] for s in bundle["sessions"]}) == len(bundle["sessions"]))
    g = bundle["git"][0]
    where = {c["sha"]: c["where"] for c in g["commits"]}
    check("commit on HEAD vs unmerged branch", where.get(w["head"]) == "HEAD" and where.get(w["spike"]) == "spike")
    check("uncommitted edit listed", any(line.endswith("photos.py") for line in g["uncommitted"]))
    check("untracked file from the window listed, older untracked clutter only counted",
          any(line.endswith("fresh_note.md") for line in g["uncommitted"])
          and not any("old_handoff" in line for line in g["uncommitted"]) and g["stale_untracked"] == 1)
    check("prompt ids sequential and unique", [p["id"] for _, p in prompts] == [f"P{i:03d}" for i in range(1, len(prompts) + 1)])

    # ---- validation ----
    intent_p = next(p for p in owner if INTENT in p["text"])
    worker_p = worker[0]["prompts"][0]
    synth = {"items": [
        {"title": "Photo retry", "repo": str(w["repo"]), "state": "uncommitted",
         "intent_quotes": [{"prompt_id": intent_p["id"], "quote": "“Make the photo   retry honor the server hint…”"},
                           {"prompt_id": intent_p["id"], "quote": "users love waiting"},
                           {"prompt_id": worker_p["id"], "quote": "implement retry per lead plan"}],
         "why": "w", "what_changed": "c", "commits": [w["head"][:9], "deadbeef1"], "files": ["photos.py", "nope.py"],
         "sessions": [claude_s["id_short"], "zzzzzzzz"], "open_threads": [], "night_scope": "photos.py: does retry honor the hint?",
         "confirming_test": "t", "value_note": "v"},
        {"title": "Spike", "repo": str(w["repo"]), "state": "on-branch", "intent_quotes": [], "why": "INFERRED: x",
         "what_changed": "c", "commits": [], "files": [], "sessions": [], "open_threads": [], "night_scope": "",
         "confirming_test": "", "value_note": "v"}],
        "cross_cutting": []}
    ledger = hv.validate(bundle, synth)
    item = ledger["items"][0]
    q = item["intent_quotes"]
    check("verbatim quote verified despite case, spacing, curly quotes and ellipsis", q[0]["verified"])
    check("fabricated quote flagged UNVERIFIED", not q[1]["verified"])
    check("quote from a delegated prompt is not accepted as intent", not q[2]["verified"])
    unv = " ".join(item["unverified"])
    check("unknown commit, file and session flagged",
          "deadbeef1" in unv and "nope.py" in unv and "zzzzzzzz" in unv)
    check("known commit resolved from short sha", [c["sha"] for c in item["commits"]] == [w["head"]])
    un = ledger["unclaimed"]
    check("unclaimed lists the spike commit, not the claimed one",
          [c["sha"] for c in un["commits"]] == [w["spike"]])
    check("claimed uncommitted file not reported as unclaimed", not any("photos.py" in u for u in un["uncommitted"]))
    check("sessions nobody cites are unclaimed", {s["id"] for s in un["sessions"]} ==
          {s["id_short"] for s in bundle["sessions"]} - {claude_s["id_short"]})

    # ---- misc ----
    check("parse_since 36h", abs((NOW - hv.parse_since("36h", NOW)).total_seconds() - 36 * 3600) < 1)
    try:
        hv.render_within_cap(bundle, cap=50)
        check("oversized records fail hard instead of truncating silently", False)
    except SystemExit as e:
        check("oversized records fail hard instead of truncating silently", "narrow --since" in str(e))

    # ---- end to end: fake claude, ledger, adopt ----
    fake = t / "bin" / "claude"
    fake.parent.mkdir()
    argv_log = t / "argv.json"
    fake.write_text(f"""#!{sys.executable}
import json, sys
json.dump(sys.argv[1:], open({str(argv_log)!r}, "w"))
records = sys.stdin.read()
synth = json.loads({json.dumps(json.dumps(synth))})
print(json.dumps({{"type": "result", "subtype": "success", "total_cost_usd": 0.42,
                  "structured_output": synth if "{INTENT[:20]}" in records else {{}}}}))
""")
    fake.chmod(0o755)
    state = t / "state"
    env = {k: v for k, v in os.environ.items() if not k.startswith("ANTHROPIC_")}
    env.update(HOME=str(t / "home"), PATH=f"{fake.parent}:{env['PATH']}")
    p = subprocess.run([sys.executable, str(HERE / "harvest.py"), "--state", str(state), "run", "--repo", str(w["repo"]),
                        "--claude-projects", str(w["claude"]), "--codex-sessions", str(w["codex"])],
                       capture_output=True, text=True, env=env)
    check("e2e run exits 0", p.returncode == 0)
    if p.returncode != 0:
        print(p.stdout, p.stderr)
    argv = json.loads(argv_log.read_text()) if argv_log.exists() else []
    check("synthesis is tool-less, restricted, schema-bound and $-capped",
          "--restricted" in argv and argv[argv.index("--tools") + 1] == "" and "--json-schema" in argv
          and "--max-budget-usd" in argv)
    md_path = state / "harvest" / "latest" / "ledger.md"
    md = md_path.read_text() if md_path.exists() else ""
    check("ledger written with markers, UNVERIFIED and unclaimed section",
          "## [ ] H01 · Photo retry" in md and "**UNVERIFIED**" in md and "## Unclaimed records" in md)
    spend = (state / "spend.jsonl").read_text() if (state / "spend.jsonl").exists() else ""
    check("synthesis spend recorded in the shared ledger", '"mode": "harvest"' in spend and "0.42" in spend)

    def adopt() -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(HERE / "harvest.py"), "--state", str(state), "adopt"],
                              capture_output=True, text=True, env=env)

    check("adopt refuses when nothing is marked", adopt().returncode != 0)
    md_path.write_text(md.replace("## [ ] H01", "## [x] H01").replace("## [ ] H02", "## [x] H02"))
    a = adopt()
    queue = [json.loads(x) for x in (state / "queue.jsonl").read_text().splitlines() if x.strip()]
    check("adopt queues the checked item with its verified owner quote",
          len(queue) == 1 and queue[0]["mode"] == "investigate" and "Owner intent (verbatim)" in queue[0]["text"]
          and "make the photo retry honor the server hint" in queue[0]["text"].casefold()
          and queue[0]["harvest"].endswith("/H01"))
    check("checked item without a night scope is skipped, not queued", "skip H02" in a.stdout)
    adopt()
    queue2 = [x for x in (state / "queue.jsonl").read_text().splitlines() if x.strip()]
    check("re-adopt does not duplicate queue lines", len(queue2) == 1)

print(f"\n{len(FAILS)} failure(s)" if FAILS else "\nall harvest checks passed")
sys.exit(1 if FAILS else 0)
