"""Conductor transitions against an on-disk fake of the native team state (N1-N6).

The fake world writes the same receipts the native runtime writes (config.json,
tasks/task-1.json, launch-attempts/<id>/{provider-started,admission,exit}.json,
recovery/owner-epochs). The Conductor and the journal's native adapter both read
them, so each transition is exercised through the real Ledger and Journal.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import uuid

import conductor
from conductor import Conductor, Journal, slugify
from pair_runtime import GateError, Ledger, PROFILES
from process_observer import observe

THREAD = "0199a2b4-1111-7222-8333-444455556666"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=Test", "-c", "user.email=t@example.test",
                           "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def write(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value) if not isinstance(value, str) else value)


def read(path: Path):
    return json.loads(path.read_text())


def rollout(path: Path, cwd: str, thread: str = THREAD, commands: int = 3, filler: int = 0) -> Path:
    stamp = datetime.now(timezone.utc).isoformat()
    records = [{"timestamp": stamp, "type": "session_meta", "payload": {"id": thread, "cwd": cwd}},
               {"timestamp": stamp, "type": "response_item", "payload": {"type": "message", "role": "user",
                "content": [{"type": "input_text", "text": "brief"}]}},
               {"timestamp": stamp, "type": "response_item", "payload": {"type": "message", "role": "assistant",
                "content": [{"type": "output_text", "text": "Plan: make answer 42 in main.py" + " pad" * filler}]}}]
    for n in range(commands):
        records.append({"timestamp": stamp, "type": "event_msg", "payload": {"type": "item_completed", "item": {
            "type": "CommandExecution", "command": ["bash", "-lc", f"python3 accept.py # run {n}"], "cwd": cwd,
            "exit_code": 1, "aggregated_output": "AssertionError" + " x" * filler}}})
    records.append({"timestamp": stamp, "type": "event_msg", "payload": {"type": "task_complete",
                    "last_agent_message": "Edited main.py; acceptance next"}})
    records.append({"timestamp": stamp, "type": "token_usage_record", "payload": {"total": 1}})
    write(path, "\n".join(json.dumps(r) for r in records) + "\n")
    return path


class World:
    """Native team state on disk plus the process table."""

    def __init__(self, root: Path, repo: Path):
        self.root, self.repo = root, repo
        self.alive: set[int] = set()
        self.files: dict[int, list[str]] = {}
        self.next_pid = 1000
        self.calls: list[tuple[str, dict]] = []
        self.shutdowns: list[str] = []
        self.recover_reply = None  # callable(args) -> envelope, overrides success
        self.owner_pid: dict[str, int] = {}

    def pid(self) -> int:
        self.next_pid += 1
        return self.next_pid

    def ts(self, team: str) -> Path:
        return self.root / "teams" / team

    def task_path(self, team: str) -> Path:
        return self.ts(team) / "tasks" / "task-1.json"

    def task(self, team: str) -> dict:
        return read(self.task_path(team))

    def save_task(self, team: str, task: dict) -> None:
        write(self.task_path(team), task)

    def current(self, team: str) -> str:
        return read(self.ts(team) / "workers/worker-1/launch-attempts/current.json")["attempt_id"]

    def la(self, team: str, attempt: str | None = None) -> Path:
        return self.ts(team) / "workers/worker-1/launch-attempts" / (attempt or self.current(team))

    def provider(self, team: str) -> int:
        return read(self.la(team) / "provider-started.json")["pid"]

    def start_attempt(self, team: str, created_at: datetime | None = None) -> str:
        attempt = uuid.uuid4().hex[:12]
        pid = self.pid()
        self.alive.add(pid)
        write(self.la(team, attempt) / "provider-started.json", {
            "attempt_id": attempt, "pid": pid, "process_start_identity": f"darwin:{pid}:0",
            "created_at": (created_at or datetime.now(timezone.utc)).isoformat(), "team_name": team, "worker_name": "worker-1"})
        write(self.ts(team) / "workers/worker-1/launch-attempts/current.json", {"attempt_id": attempt})
        return attempt

    def create_team(self, team: str) -> None:
        worktree = self.root / "worktrees" / team
        git(self.repo, "worktree", "add", "--detach", "-q", str(worktree), "HEAD")
        owner = self.pid()
        self.alive.add(owner)
        self.owner_pid[team] = owner
        write(self.ts(team) / "recovery/owner-epochs/1.json", {"epoch": 1, "pid": owner, "process_started_at": f"darwin:{owner}:0"})
        write(self.ts(team) / "config.json", {"name": team, "lifecycle_state": "active",
                                              "workers": [{"name": "worker-1", "working_dir": str(worktree)}]})
        self.save_task(team, {"id": "1", "status": "pending", "version": 1})
        self.start_attempt(team)

    def worktree(self, team: str) -> Path:
        return Path(read(self.ts(team) / "config.json")["workers"][0]["working_dir"])

    def admit(self, team: str, outcome: str = "admitted") -> None:
        write(self.la(team) / "admission.json", {"schema_version": 1, "attempt_id": self.current(team), "outcome": outcome,
                                                  "evidence": "worker_status", "provider_pid": self.provider(team)})

    def die(self, team: str, code: int = 101, ended: datetime | None = None, scrollback: str = "thread 'main' panicked") -> None:
        la = self.la(team)
        self.alive.discard(self.provider(team))
        write(la / "scrollback.txt", scrollback)
        write(la / "exit.json", {"schema_version": 1, "attempt_id": la.name, "pid": self.provider(team), "exit_code": code,
                                 "signal": None, "ended_at": (ended or datetime.now(timezone.utc)).isoformat(),
                                 "rust_panic": code == 101, "scrollback_path": str(la / "scrollback.txt")})

    def claim_token(self, team: str) -> str:
        return self.task(team)["claim"]["token"]

    def checkpoints(self, team: str, token: str) -> Path:
        return self.ts(team) / "checkpoints/task-1" / hashlib.sha256(token.encode()).hexdigest()

    def recovery_checkpoint(self, team: str) -> dict | None:
        """selectTaskRecoveryCheckpoint: highest sequence matching this claim token and version."""
        task = self.task(team)
        claim = task.get("claim") or {}
        if not claim.get("token"):
            return None
        found = [read(p) for p in self.checkpoints(team, claim["token"]).glob("*.json") if p.stem.isdigit()]
        found = [c for c in found if c["task_version"] == task["version"] and c["claim_token"] == claim["token"]]
        return max(found, key=lambda c: c["sequence"]) if found else None

    def adopt(self, team: str, request_id: str) -> None:
        task = self.task(team)
        task.update(status="in_progress", owner="worker-1", version=task["version"] + 1, recovery_reservation=None,
                    claim={"owner": "worker-1", "token": uuid.uuid4().hex, "launch_attempt_id": self.current(team),
                           "leased_until": (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()},
                    recovery_adoption={"request_id": request_id, "replacement_worker": "worker-1",
                                       "adopted_at": datetime.now(timezone.utc).isoformat()})
        self.save_task(team, task)


class FakeNativeOps:
    def __init__(self, world: World):
        self.w = world

    def reap(self):
        pass

    def team_root(self, workspace, team):
        return self.w.ts(team)

    def launch(self, workspace, text, profile, role, log):
        team = slugify(text)
        self.w.calls.append(("launch", {"team": team, "profile": profile, "role": role, "text": text}))
        self.w.create_team(team)
        return self.w.pid()

    def launch_exit(self, pid):
        return None

    def api(self, op, args, cwd, timeout=60, env=None):
        self.w.calls.append((op, args))
        team = args.get("team_name")
        if op == "send-message":
            return {"ok": True, "data": {"notification_outcome": "notified"}}
        if op == "write-task-checkpoint":
            task = self.w.task(team)
            claim = task.get("claim") or {}
            if (env or {}).get("OMC_TEAM_WORKER") != f"{team}/{args['worker']}":
                return {"ok": False, "error": {"code": "worker_auth_required"}}
            if (task.get("status") != "in_progress" or task["version"] != args["task_version"]
                    or claim.get("owner") != args["worker"] or claim.get("token") != args["claim_token"]):
                return {"ok": False, "error": {"code": "claim_conflict"}}
            path = self.w.checkpoints(team, args["claim_token"]) / f"{args['sequence']}.json"
            if path.exists() or len(json.dumps(args["resume_payload"])) > 64 * 1024:
                return {"ok": False, "error": {"code": "publication_conflict"}}
            write(path, {"sequence": args["sequence"], "task_version": args["task_version"],
                         "claim_token": args["claim_token"], "resume_payload": args["resume_payload"]})
            return {"ok": True, "data": {"path": str(path)}}
        if op == "renew-task-claim":
            task = self.w.task(team)
            if task["claim"]["token"] != args["claim_token"] or task["claim"].get("launch_attempt_id") != args["launch_attempt_id"]:
                return {"ok": False, "error": {"code": "launch_attempt_mismatch"}}
            task["claim"]["leased_until"] = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
            self.w.save_task(team, task)
            return {"ok": True, "data": {"task_id": "1"}}
        if op == "recover-worker":
            if self.w.recover_reply:
                return self.w.recover_reply(args)
            prompt = args["launch_prompt"]
            assert len(prompt["prompt"]) <= 16000
            if self.w.task(team).get("claim") and not self.w.recovery_checkpoint(team):
                return {"ok": False, "error": {"code": "recovery_checkpoint_missing"}}
            self.w.start_attempt(team)
            self.w.admit(team)
            task = self.w.task(team)
            task.update(status="pending", owner=None, claim=None, version=task["version"] + 1,
                        recovery_reservation={"request_id": args["request_id"], "replacement_worker": args["worker"]})
            self.w.save_task(team, task)
            return {"ok": True, "data": {"result": {"outcome": "recovered", "newPaneId": "%9", "recoveryId": "r"},
                                         "launch_prompt_mode": prompt["mode"]}}
        if op == "read-recovery-result":
            return {"ok": False, "error": {"code": "recovery_result_not_found"}}
        raise AssertionError("unexpected native op " + op)

    def shutdown(self, team, cwd, force=False):
        self.w.shutdowns.append(team)
        return {"exit": 0, "output": ""}

    def shutdown_completed(self, team_root, log, project):
        self.w.shutdowns.append(team_root.name)

    def spawn_check(self, work_id, revision, log):
        self.w.calls.append(("check", {"work_id": work_id}))
        return self.w.pid()


class FakeHost:
    def __init__(self, world: World):
        self.w = world

    def alive(self, pid, identity):
        return pid in self.w.alive

    def descendants(self, pid):
        return [pid]

    def open_files(self, pids):
        return [f for pid in pids for f in self.w.files.get(pid, [])]


class FakeLedgerNative:
    """pair_runtime.Native as the journal sees it, backed by the same files."""

    def __init__(self, world: World):
        self.w = world

    def preflight(self, workspace):
        return {"codex_trust": "trusted"}

    def bindable(self, b):
        pass

    def task(self, b):
        return self.w.task(b["team"])

    def scaffolding(self, b):
        return {}

    def process(self, b):
        return {"pid": self.w.provider(b["team"]), "started": "fixture", "launch_attempt": self.w.current(b["team"]),
                "effort": PROFILES[b["profile"]]}

    def stopped(self, process):
        return process["pid"] not in self.w.alive

    def startup_failure(self, b):
        return {"pid": self.w.provider(b["team"]), "started": "terminated", "launch_attempt": self.w.current(b["team"]), "effort": None}

    def orphan_proof(self, b):
        if self.w.owner_pid[b["team"]] in self.w.alive:
            raise GateError("runtime owner is still alive; use recover-worker")
        return {"owner": {"epoch": 1, "pid": self.w.owner_pid[b["team"]]},
                "process": {"pid": self.w.provider(b["team"]), "started": "x", "launch_attempt": self.w.current(b["team"])}}

    def api(self, op, args, cwd=None, timeout=45):
        team = args["team_name"]
        task = self.w.task(team)
        if op == "claim-task":
            task.update(status="in_progress", owner=args["worker"], version=task["version"] + 1,
                        claim={"owner": args["worker"], "token": uuid.uuid4().hex, "launch_attempt_id": self.w.current(team),
                               "leased_until": (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()})
        else:
            task.update(status=args.get("to", "pending"), claim=None, version=task["version"] + 1)
        self.w.save_task(team, task)
        return {"ok": True}


class FakeLead:
    def __init__(self):
        self.pane_alive, self.exists, self.relaunched, self.typed = True, True, [], []
        self.session_id = "lead-uuid"

    def session_exists(self):
        return self.exists

    def alive(self):
        return self.pane_alive

    def relaunch(self, notice):
        self.relaunched.append(notice)
        self.pane_alive = True
        return "%77"

    def type(self, text):
        if not self.pane_alive:
            return False
        self.typed.append(text)
        return True


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        (self.repo / ".gitignore").write_text("__pycache__/\n.omc/\n")
        (self.repo / "main.py").write_text("answer = 0\n")
        (self.repo / "accept.py").write_text("from main import answer\nassert answer == 42, answer\n")
        git(self.root, "init", "-q", str(self.repo))
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "fixture")
        env = {k: v for k, v in os.environ.items() if k not in {"OMC_CAGE_LEDGER_INDEX", "OMC_CODEX_WORKER_PROFILE"}}
        env.update(OMC_TEAM_WORKER="", OMC_TEAM_LEADER_CWD=str(self.repo))
        self.env = mock.patch.dict(os.environ, env, clear=True)
        self.env.start()
        self.observer = observe(self.repo, journal=self.root / "observer-journal")
        self.observer.__enter__()
        self.world = World(self.root, self.repo)
        self.ledger = Ledger(self.root / "project/.omc/state/pair-ledger", FakeLedgerNative(self.world))
        self.j = Journal(self.ledger)
        self.now = datetime.now(timezone.utc)
        self.logs: list[dict] = []
        self.lead = FakeLead()
        self.c = Conductor(self.j, FakeNativeOps(self.world), FakeHost(self.world), self.lead, Path("/R"),
                           self.root / "sessions", log=self.logs.append, clock=lambda: self.now, sync_calls=True)

    def tearDown(self):
        self.observer.__exit__(None, None, None)
        self.env.stop()
        self.ledger.db.close()
        self.temp.cleanup()

    def add(self, **extra):
        args = {"work_id": "fix-answer", "workspace": str(self.repo), "scope": ["main.py"],
                "acceptance_files": ["accept.py"], "acceptance_argv": [sys.executable, "-B", "accept.py"],
                "brief": "Return the requested answer", "rollback": "restore main.py", "external_effects": [], **extra}
        return conductor.work_add(self.j, args, run_preflight=lambda workspace, a: {"red": True, "checks": [{"output": "red"}]})

    def tick(self, seconds: float = 5):
        self.now += timedelta(seconds=seconds)
        self.c.tick()
        errors = [r for r in self.logs if r.get("event") in {"handle_error", "tick_error"}]
        self.assertEqual(errors, [])

    def step(self):
        return self.ledger.read("fix-answer")

    def team(self):
        return self.j.attempt("fix-answer")["team"]

    def ops(self, name):
        return [args for op, args in self.world.calls if op == name]

    def as_worker(self, op, **extra):
        s = self.step()
        b = s["binding"]
        with mock.patch.dict(os.environ, {"OMC_TEAM_WORKER": f"{b['team']}/{b['worker']}"}):
            return self.ledger.execute(op, {"work_id": "fix-answer", "revision": s["revision"], **extra})

    def bound(self):
        self.add()
        self.tick()
        self.world.admit(self.team())
        self.tick()
        self.assertEqual(self.step()["phase"], "bound")

    def working(self, with_rollout=True):
        self.bound()
        if with_rollout:
            team = self.team()
            path = rollout(self.root / "sessions/2026/10/01/rollout-a.jsonl", str(self.world.worktree(team)))
            self.world.files[self.world.provider(team)] = [str(path)]
        claimed = self.as_worker("claim", expected_version=1)
        self.assertEqual(claimed["phase"], "working")
        self.tick()


class LaunchAndBind(Base):
    def test_admission_gates_deterministic_bind(self):
        self.add()
        self.tick()
        launch = self.ops("launch")[0]
        self.assertEqual((launch["profile"], launch["role"]), ("omc-pair", "executor"))
        self.assertTrue(launch["team"].startswith("fix-answer-"))
        self.tick()
        self.assertEqual(self.step()["phase"], "registered", "no binding before admission")
        team = self.team()
        self.world.admit(team, "admitted_active")
        self.tick()
        s = self.step()
        b = s["binding"]
        self.assertEqual((s["phase"], s["attempt"], b["team"], b["task"], b["worker"]), ("bound", 1, team, "1", "worker-1"))
        self.assertEqual(b["team_state_root"], str(self.world.ts(team)))
        self.assertEqual(b["workspace"], str(self.world.worktree(team)))
        att = self.j.attempt("fix-answer")
        self.assertEqual((att["launch_attempt_id"], att["admission"]), (self.world.current(team), "admitted_active"))
        self.assertEqual(att["provider_pid"], self.world.provider(team))
        bind = [a for a in self.ops("send-message") if a["to_worker"] == "worker-1"]
        self.assertEqual(len(bind), 1)
        self.assertIn("work_id fix-answer", bind[0]["body"])
        self.tick()
        self.assertEqual(len([a for a in self.ops("send-message") if a["to_worker"] == "worker-1"]), 1, "bind message once")

    def test_startup_failure_admission_never_binds_and_relaunches(self):
        self.add()
        self.tick()
        first = self.team()
        self.world.admit(first, "startup_provider_dead")
        self.tick()
        self.assertEqual((self.step()["phase"], self.step()["attempt"]), ("registered", 0))
        self.assertEqual(self.world.shutdowns, [first])
        self.tick(61)
        self.assertNotEqual(self.team(), first)

    def test_thread_capture_from_open_rollout_and_session_meta_fallback(self):
        self.bound()
        team = self.team()
        path = rollout(self.root / "elsewhere/rollout-x.jsonl", str(self.world.worktree(team)))
        self.world.files[self.world.provider(team)] = [str(path)]
        self.tick()
        att = self.j.attempt("fix-answer")
        self.assertEqual((att["thread_id"], att["rollout_path"], att["method"]), (THREAD, str(path), "open_fd"))
        found = conductor.capture_thread(FakeHost(World(self.root, self.repo)), 1, str(self.world.worktree(team)),
                                         (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat(), self.root / "elsewhere")
        self.assertEqual((found["thread_id"], found["method"]), (THREAD, "session_meta"))


class LeadNotices(Base):
    def test_mod_notice_waits_for_native_queue_ack_without_typing(self):
        import mod_transport
        self.working()
        self.lead.typed.clear()
        root = self.root / "mod-session"
        with mock.patch.dict(os.environ, {"OMC_MOD_SESSION": str(root)}):
            self.assertFalse(self.c.notify_lead(self.step(), "ready:mod", "acceptance PASSED"))
            self.assertFalse(self.j.sent("ready:mod"))
            self.assertEqual(self.lead.typed, [])
            notice = mod_transport.pending(root)[0]
            mod_transport.acknowledge(root, [notice["id"]])
            self.assertTrue(self.c.notify_lead(self.step(), "ready:mod", "acceptance PASSED"))
            self.assertTrue(self.j.sent("ready:mod"))
            self.assertEqual(self.lead.typed, [])

    def test_bound_step_notice_reaches_lead_pane_and_mailbox_copy(self):
        """Live proof regression: a mailbox-only notice was never seen by the Claude lead."""
        self.working()
        step = self.step()
        self.assertTrue(self.c.notify_lead(step, "ready:x", "work fix-answer step_ready; acceptance PASSED"))
        self.assertTrue(any("acceptance PASSED" in text for text in self.lead.typed), self.lead.typed)
        copies = [a for a in self.ops("send-message") if a["to_worker"] == conductor.LEADER]
        self.assertTrue(any("acceptance PASSED" in a["body"] for a in copies))
        typed = len(self.lead.typed)
        self.assertTrue(self.c.notify_lead(step, "ready:x", "again"))
        self.assertEqual(len(self.lead.typed), typed, "one notice per key")

    def test_dead_lead_pane_retries_instead_of_marking_sent(self):
        self.working()
        self.lead.pane_alive = False
        self.assertFalse(self.c.notify_lead(self.step(), "ready:y", "pending notice"))
        self.assertFalse(self.j.sent("ready:y"))


class DeathAndRecovery(Base):
    def kill(self, code=101, after=30):
        self.world.die(self.team(), code, ended=self.now + timedelta(seconds=after))

    def test_death_resumes_same_thread_on_same_step_then_adopts(self):
        self.working()
        team = self.team()
        (self.world.worktree(team) / "main.py").write_text("answer = 41\n")
        self.kill()
        self.tick()
        self.assertEqual(self.j.attempt("fix-answer")["status"], "recovering")
        self.tick()
        recover = self.ops("recover-worker")
        self.assertEqual(len(recover), 1)
        prompt = recover[0]["launch_prompt"]
        self.assertEqual((prompt["mode"], prompt["thread_id"]), ("resume", THREAD))
        self.assertIn("panicked", prompt["prompt"])
        self.assertLessEqual(len(prompt["prompt"]), 16000)
        self.assertEqual(self.j.attempt("fix-answer")["status"], "recovered")
        self.tick()
        self.assertEqual(self.step()["attempt"], 1, "journal adopt waits for task.recovery_adoption")
        self.world.adopt(team, recover[0]["request_id"])
        self.tick()
        s = self.step()
        self.assertEqual((s["attempt"], s["phase"], s["binding"]["team"]), (2, "working", team))
        att = self.j.attempt("fix-answer")
        self.assertEqual((att["status"], att["continuity"], att["provider_pid"]), ("live", "resume", self.world.provider(team)))
        self.assertEqual((self.world.worktree(team) / "main.py").read_text(), "answer = 41\n")
        self.assertEqual(self.world.shutdowns, [], "a team with a live claim is never shut down")

    def test_crash_recoveries_do_not_consume_explicit_attempt_budget(self):
        self.add(attempt_limit=1)
        self.tick()
        self.world.admit(self.team())
        self.tick()
        self.as_worker("claim", expected_version=1)
        team = self.team()
        for n in (1, 2):
            self.tick()
            self.world.die(team, ended=self.now + timedelta(minutes=5))
            self.tick()
            self.tick()
            self.world.adopt(team, self.ops("recover-worker")[-1]["request_id"])
            self.tick()
            s = self.step()
            self.assertEqual((s["attempt"], s["crash_recoveries"], s["phase"]), (1 + n, n, "working"))
            self.assertEqual((s["history"][-1]["crash"], s["history"][-1]["continuity"]), (True, "fresh_cold"))
        with self.assertRaisesRegex(GateError, "budget exhausted"):
            self.ledger.require_attempt({**s, "crash_recoveries": 0})

    def test_startup_failed_rebind_does_not_consume_explicit_attempt_budget(self):
        self.add(attempt_limit=1)
        self.tick()
        first = self.team()
        self.world.admit(first)
        self.tick()
        self.world.alive.discard(self.world.provider(first))
        self.tick()
        s = self.step()
        self.assertEqual((s["phase"], s["crash_recoveries"], s["failure"]["before_claim"]), ("failed", 1, True))
        self.tick()
        second = self.team()
        self.assertNotEqual(second, first)
        self.world.admit(second)
        self.tick()
        s = self.step()
        self.assertEqual((s["phase"], s["attempt"], s["binding"]["team"]), ("bound", 2, second))
        self.assertEqual(self.as_worker("claim", expected_version=1)["phase"], "working")

    def recover_once(self, team):
        self.tick()
        self.world.die(team, ended=self.now + timedelta(minutes=5))
        self.tick()
        self.tick()
        if self.j.item("fix-answer").get("blocked"):
            return False
        self.world.adopt(team, self.ops("recover-worker")[-1]["request_id"])
        self.tick()
        return True

    def test_fourth_crash_within_window_blocks_until_lead_retry(self):
        self.working(with_rollout=False)
        team = self.team()
        self.assertTrue(all(self.recover_once(team) for _ in range(conductor.CRASH_RECOVERY_LIMIT)))
        self.assertFalse(self.recover_once(team))
        self.assertEqual(self.j.item("fix-answer")["blocked"], "crash_loop")
        self.assertEqual(len(self.ops("recover-worker")), conductor.CRASH_RECOVERY_LIMIT)
        self.assertTrue(any("recovery stopped" in a["body"] for a in self.ops("send-message") if a["to_worker"] == "leader-fixed"))
        with mock.patch.object(conductor, "utcnow", lambda: self.now):
            conductor.work_decide(self.j, {"work_id": "fix-answer", "decision": "retry", "reason": "fixed env"})
        self.tick()
        self.assertEqual(len(self.ops("recover-worker")), conductor.CRASH_RECOVERY_LIMIT + 1)

    def test_recoveries_and_startup_relaunches_write_budget_grants(self):
        import dispatch_budget
        budget = self.root / "budget.json"
        dispatch_budget.create(budget, self.repo, "omc-pair-test")
        self.c.budget_file = budget
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(self.root / "codex")}):
            self.add()
            self.tick()
            first = self.team()
            self.world.admit(first)
            self.tick()
            self.world.alive.discard(self.world.provider(first))
            self.tick()
            self.tick()
            second = self.team()
            self.world.admit(second)
            self.tick()
            self.as_worker("claim", expected_version=1)
            self.tick()
            self.world.die(second)
            self.tick()
        grants = dispatch_budget.load(budget)["recovery_grants"]
        self.assertEqual([(g["kind"], g["team"]) for g in grants], [("relaunch", second), ("recovery", second)])
        self.assertEqual(grants[1]["reference"], self.ops("recover-worker")[0]["request_id"])
        self.assertNotIn("exempt_relaunch", self.j.item("fix-answer"))

    def test_conductor_checkpoint_makes_a_worker_killed_before_its_first_checkpoint_recoverable(self):
        self.working()
        team = self.team()
        token = self.world.claim_token(team)
        existing = self.world.checkpoints(team, token)
        write(existing / "3.json", {"sequence": 3, "task_version": 0, "claim_token": token, "resume_payload": {}})
        task = self.world.task(team)
        task["claim"]["leased_until"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        self.world.save_task(team, task)
        version = task["version"]
        self.world.die(team)
        self.tick()
        published = self.ops("write-task-checkpoint")
        self.assertEqual(len(published), 1)
        self.assertEqual((published[0]["sequence"], published[0]["task_version"], published[0]["claim_token"]),
                         (4, version, token))
        payload = published[0]["resume_payload"]
        self.assertEqual((payload["source"], payload["thread_id"], payload["exit_class"]), ("conductor", THREAD, "rust_panic"))
        self.assertEqual(payload["worktree"], str(self.world.worktree(team)))
        self.tick()
        self.assertEqual(self.j.attempt("fix-answer")["status"], "recovered", "expired lease does not block recovery")

    def test_without_checkpoint_native_refuses_recovery_and_the_item_blocks(self):
        self.working()
        with mock.patch.object(self.c, "publish_checkpoint"):
            self.world.die(self.team())
            self.tick()
            self.tick()
        self.assertEqual(self.j.item("fix-answer")["blocked"], "recovery_failed")
        self.assertEqual(self.j.attempt("fix-answer")["recovery"]["error"]["code"], "recovery_checkpoint_missing")

    def test_checkpoint_refusal_falls_through_to_recovery_error_handling(self):
        self.working()
        team = self.team()
        task = self.world.task(team)
        task["version"] += 7  # The Conductor reads this; native sees a different claim below.
        self.world.save_task(team, task)
        original = self.c.native.api

        def conflicting(op, args, cwd, timeout=60, env=None):
            if op == "write-task-checkpoint":
                self.world.calls.append((op, args))
                return {"ok": False, "error": {"code": "claim_conflict"}}
            return original(op, args, cwd, timeout, env)
        with mock.patch.object(self.c.native, "api", side_effect=conflicting):
            self.world.die(team)
            self.tick()
            self.tick()
        self.assertTrue(any(r.get("event") == "checkpoint_refused" for r in self.logs))
        self.assertEqual(self.j.item("fix-answer")["blocked"], "recovery_failed")

    def test_stale_adoption_from_previous_generation_is_ignored(self):
        self.working()
        team = self.team()
        task = self.world.task(team)
        task["recovery_adoption"] = {"request_id": "old", "replacement_worker": "worker-1", "adopted_at": "2020-01-01T00:00:00+00:00"}
        self.world.save_task(team, task)
        self.kill()
        self.tick()
        self.tick()
        task = self.world.task(team)
        task.update(status="in_progress", claim={"owner": "worker-1", "token": "t", "leased_until": "2099-01-01T00:00:00+00:00"},
                    recovery_adoption={"request_id": "old", "replacement_worker": "worker-1", "adopted_at": "2020-01-01T00:00:00+00:00"})
        self.world.save_task(team, task)
        self.tick()
        self.assertEqual(self.j.attempt("fix-answer")["status"], "recovered")

    def test_repeated_death_within_poison_window_goes_cold_with_distilled_tail(self):
        self.working()
        team = self.team()
        self.kill()
        self.tick()
        self.tick()
        self.world.adopt(team, self.ops("recover-worker")[0]["request_id"])
        path = self.j.attempt("fix-answer")["rollout_path"]
        self.world.files[self.world.provider(team)] = [path]
        self.tick()
        self.assertEqual(self.j.attempt("fix-answer")["status"], "live")
        self.kill(after=60)
        self.tick()
        second = self.ops("recover-worker")[1]["launch_prompt"]
        self.assertEqual(second["mode"], "fresh")
        self.assertNotIn("thread_id", second)
        self.assertIn("poison-pill", second["prompt"])
        self.assertIn("python3 accept.py # run 2", second["prompt"])
        self.assertIn("Edited main.py", second["prompt"])
        self.assertLessEqual(len(second["prompt"]), 16000)
        self.assertEqual(self.j.attempt("fix-answer")["continuity_next"], "fresh_distilled")

    def test_missing_rollout_takes_cold_path(self):
        self.working(with_rollout=False)
        self.kill()
        self.tick()
        prompt = self.ops("recover-worker")[0]["launch_prompt"]
        self.assertEqual(prompt["mode"], "fresh")
        self.assertIn("no usable rollout", prompt["prompt"])
        self.assertEqual(self.j.attempts("fix-answer")[0]["continuity_next"], "fresh_cold")
        self.tick()
        self.world.adopt(self.team(), self.ops("recover-worker")[0]["request_id"])
        self.tick()
        self.assertEqual(self.j.attempt("fix-answer")["continuity"], "fresh_cold")

    def test_distilled_tail_is_bounded(self):
        path = rollout(self.root / "big.jsonl", "/w", commands=40, filler=3000)
        text = conductor.distill(path, 16000)
        self.assertLessEqual(len(text), 16000)
        self.assertIn(THREAD, text)
        with self.assertRaises(conductor.RolloutError):
            write(self.root / "bad.jsonl", "not json\n")
            conductor.distill(self.root / "bad.jsonl")

    def test_transient_recovery_refusal_retries_then_blocks(self):
        self.working()
        self.world.recover_reply = lambda args: {"ok": False, "error": {"code": "team_mutation_busy"}}
        self.kill()
        self.tick()
        self.assertEqual(self.j.attempt("fix-answer")["status"], "recovering")
        for _ in range(2 * conductor.RECOVERY_RETRIES + 1):
            self.tick(31)
        self.assertEqual(len(self.ops("recover-worker")), conductor.RECOVERY_RETRIES + 1)
        self.assertEqual(len({a["request_id"] for a in self.ops("recover-worker")}), conductor.RECOVERY_RETRIES + 1)
        self.assertEqual(self.j.item("fix-answer")["blocked"], "recovery_failed")
        self.assertEqual(self.world.shutdowns, [])

    def test_restart_reads_durable_final_outcome(self):
        self.working()
        self.kill()
        self.c.sync_calls = False
        with mock.patch.object(self.c, "call_async"):
            self.tick()
        att = self.j.attempt("fix-answer")
        self.assertEqual(att["status"], "recovering")
        native = self.c.native
        result = {"outcome": "recovered", "newPaneId": "%3", "recoveryId": "r"}
        with mock.patch.object(native, "api", side_effect=lambda op, args, cwd, timeout=60:
                               {"ok": True, "data": {"outcome": {"kind": "final", "result": result}}}):
            self.tick()
        self.assertEqual(self.j.attempt("fix-answer")["status"], "recovered")

    def test_dead_owner_retires_orphan_and_rebinds_in_same_journal(self):
        self.working()
        first = self.team()
        (self.world.worktree(first) / "main.py").write_text("answer = 40\n")
        self.world.alive.discard(self.world.owner_pid[first])
        self.kill()
        self.tick()
        s = self.step()
        self.assertEqual((s["phase"], s["failure"]["class"]), ("failed", "environment"))
        self.assertIn("orphan", s["failure"])
        self.assertEqual(self.ops("recover-worker"), [])
        self.tick()
        second = self.team()
        self.assertNotEqual(second, first)
        self.world.admit(second)
        self.tick()
        s = self.step()
        self.assertEqual((s["phase"], s["attempt"], s["binding"]["team"]), ("bound", 2, second))
        self.assertIn("runtime owner died", s["binding"]["recovery"])
        self.assertEqual((self.world.worktree(second) / "main.py").read_text(), "answer = 40\n", "partial edits carried")
        self.assertEqual(len(list(self.ledger.root.glob("steps.sqlite3"))), 1)


class Renewal(Base):
    def lease(self, minutes):
        team = self.team()
        task = self.world.task(team)
        task["claim"]["leased_until"] = (self.now + timedelta(minutes=minutes)).isoformat()
        self.world.save_task(team, task)

    def test_renews_only_live_active_current_claim(self):
        self.working()
        self.lease(12)
        self.tick()
        self.assertEqual(self.ops("renew-task-claim"), [], "not yet near expiry")
        self.lease(3)
        self.tick()
        renew = self.ops("renew-task-claim")
        self.assertEqual(len(renew), 1)
        self.assertEqual(renew[0]["launch_attempt_id"], self.world.current(self.team()))

    def test_never_renews_inactive_dead_or_replaced(self):
        self.working()
        self.lease(3)
        self.now += timedelta(minutes=20)
        self.lease(3)
        self.tick()
        self.assertEqual(self.ops("renew-task-claim"), [], "no activity in the lease window")
        self.assertTrue(any("not renewed" in a["body"] for a in self.ops("send-message") if a["to_worker"] == "leader-fixed"))
        self.now -= timedelta(minutes=20)
        team = self.team()
        task = self.world.task(team)
        task["claim"]["launch_attempt_id"] = "someone-else"
        self.world.save_task(team, task)
        self.lease(3)
        self.tick()
        self.assertEqual(self.ops("renew-task-claim"), [], "claim of another launch attempt")
        self.kill = lambda: self.world.die(team)
        self.kill()
        self.tick()
        self.assertEqual(self.ops("renew-task-claim"), [], "dead provider")


class LeadContinuity(Base):
    def test_lead_pane_death_resumes_while_work_is_live(self):
        self.add()
        self.tick()
        self.lead.pane_alive = False
        self.assertEqual(self.c.supervise_lead(), "relaunched")
        self.assertIn("work status", self.lead.relaunched[0])
        self.assertIn("launched", self.lead.relaunched[0])
        conductor.work_cancel(self.j, {"work_id": "fix-answer", "reason": "done"})
        self.lead.pane_alive = False
        self.assertEqual(self.c.supervise_lead(), "exit")
        self.lead.exists = False
        self.assertEqual(self.c.supervise_lead(), "gone")

    def test_lead_resume_script_uses_session_id(self):
        script = self.root / "resume.sh"
        script.write_text("#!/bin/bash\n")
        lead = conductor.Lead("sess", "%1", "abc", script)
        with mock.patch("conductor.subprocess.run", return_value=mock.Mock(returncode=0, stdout="%5\n", stderr="")) as run:
            self.assertEqual(lead.relaunch("notice"), "%5")
        argv = run.call_args_list[0].args[0]
        self.assertEqual(argv[-2:], [str(script), "notice"])
        self.assertEqual(argv[:4], ["tmux", "new-window", "-t", "sess"])


class Preflight(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.repo = Path(self.temp.name).resolve() / "repo"
        self.repo.mkdir()
        (self.repo / "main.py").write_text("answer = 0\n")
        git(self.repo.parent, "init", "-q", str(self.repo))

    def tearDown(self):
        self.temp.cleanup()

    def check(self, source, **extra):
        (self.repo / "accept.py").write_text(source)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "c", "--allow-empty")
        args = {"acceptance_files": ["accept.py"], "acceptance_argv": [sys.executable, "-B", "accept.py"],
                "brief": "b", "scope": ["main.py"], **extra}
        return conductor.preflight(self.repo, args)

    def test_red_acceptance_passes_with_output(self):
        result = self.check("from main import answer\nassert answer == 42, 'still red'\n")
        self.assertTrue(result["red"])
        self.assertIn("still red", result["checks"][0]["output"])
        self.assertEqual(subprocess.run(["git", "-C", str(self.repo), "worktree", "list"], capture_output=True,
                                        text=True).stdout.count("\n"), 1, "throwaway worktree removed")

    def test_empty_falsifier_files_is_a_field_error_before_worktree_or_checks(self):
        args = {"acceptance_files": [], "acceptance_argv": ["npm", "test", "--silent"],
                "falsifiers": [{"name": "heading-boundary", "invariant": "Changes avoid heading lines",
                                "files": [], "argv": ["npm", "test", "--silent"]}]}
        with mock.patch.object(conductor, "git") as git_call, \
             mock.patch.object(conductor.tripwire, "run_checks") as checks:
            with self.assertRaisesRegex(ValueError, r"falsifiers\[0\]\.files.*\[\] is invalid even for npm test"):
                conductor.preflight(self.repo, args)
            git_call.assert_not_called()
            checks.assert_not_called()

    def test_corrected_falsifier_is_executed_and_its_failure_is_preserved(self):
        result = self.check("raise SystemExit(1)\n", falsifiers=[{
            "name": "heading-boundary", "invariant": "Changes avoid heading lines",
            "files": ["accept.py"], "argv": [sys.executable, "-B", "accept.py"]}])
        self.assertEqual([r["name"] for r in result["checks"]], ["acceptance", "heading-boundary"])
        self.assertEqual([r["returncode"] for r in result["checks"]], [1, 1])

    def test_missing_symbol_in_scope_is_an_honest_red(self):
        self.assertTrue(self.check("from main import compute\n")["red"])
        self.assertTrue(self.check("import main.sub\n", scope=["main"])["red"])

    def test_rejections(self):
        with self.assertRaisesRegex(GateError, "already passes"):
            self.check("assert True\n")
        self.assertFalse(self.check("assert True\n", acceptance_passes_reason="regression guard")["red"])
        with self.assertRaisesRegex(GateError, "cannot run"):
            self.check("import settings_backend_missing\n")
        with self.assertRaisesRegex(GateError, "cannot run"):
            self.check("print('ERROR collecting tests/test_x.py')\nraise SystemExit(1)\n")
        with self.assertRaisesRegex(GateError, "not clamped"):
            self.check("raise SystemExit(1)\n", timeout_seconds=3601)
        with self.assertRaisesRegex(GateError, "timed out"):
            self.check("import time\ntime.sleep(5)\n", timeout_seconds=1)
        with self.assertRaisesRegex(GateError, "do not exist"):
            conductor.preflight(self.repo, {"acceptance_files": ["nope.py"], "acceptance_argv": ["true"], "brief": "b"})

    def test_long_check_beyond_window_is_unverified_not_blocking(self):
        (self.repo / "accept.py").write_text("import time\ntime.sleep(5)\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "c")
        result = conductor.preflight(self.repo, {"acceptance_files": ["accept.py"], "brief": "b", "timeout_seconds": 3600,
                                                 "acceptance_argv": [sys.executable, "-B", "accept.py"]}, window=1)
        self.assertIsNone(result["red"])
        self.assertIn("preflight window", result["checks"][0]["unverified"])


class WorkVerbs(Base):
    def test_work_verbs_end_to_end(self):
        added = conductor.work_add(self.j, {"work_id": "fix-answer", "workspace": str(self.repo), "scope": ["main.py"],
                                            "execution_mode": "consult-first", "acceptance_files": ["accept.py"],
                                            "acceptance_argv": [sys.executable, "-B", "accept.py"], "brief": "answer",
                                            "rollback": "restore", "external_effects": []})
        self.assertEqual((added["phase"], added["preflight"]["red"]), ("queued", True))
        self.assertIn("AssertionError", added["preflight"]["acceptance_output"])
        with self.assertRaisesRegex(GateError, "not clamped"):
            conductor.work_add(self.j, {"work_id": "other", "workspace": str(self.repo), "scope": ["x.py"],
                                        "acceptance_files": ["accept.py"], "acceptance_argv": ["true"], "brief": "b",
                                        "rollback": "r", "external_effects": [], "timeout_seconds": 3700})
        self.tick()
        self.world.admit(self.team())
        self.tick()
        self.assertEqual(self.as_worker("claim", expected_version=1)["phase"], "claimed")
        self.as_worker("request", kind="consult", evidence="acceptance expects 42 but brief says 43")
        rows = conductor.work_rows(self.j, FakeHost(self.world))
        self.assertEqual((rows[0]["phase"], rows[0]["pending"], rows[0]["worker"]), ("awaiting_lead", "consult", "alive"))
        self.assertIn("work_id", conductor.render_table(rows))
        self.tick()
        notices = [a["body"] for a in self.ops("send-message") if a["to_worker"] == "leader-fixed"]
        self.assertTrue(any("consult" in n and "work decide" in n for n in notices))
        decided = conductor.work_decide(self.j, {"work_id": "fix-answer", "decision": "continue", "reason": "r",
                                                 "next_action": "n", "expected_proof": "p"})
        self.assertEqual(decided["phase"], "awaiting_ack")
        self.tick()
        self.assertTrue(any("Durable decision" in a["body"] for a in self.ops("send-message") if a["to_worker"] == "worker-1"))
        self.as_worker("ack", decision_id=self.step()["decision"]["id"])
        worker = Path(self.step()["binding"]["workspace"])
        (worker / "main.py").write_text("answer = 43\n")
        (self.repo / "accept.py").write_text("from main import answer\nassert answer == 43, answer\n")
        git(self.repo, "commit", "-qam", "correct acceptance")
        amended = conductor.work_amend(self.j, {"work_id": "fix-answer", "reason": "brief says 43",
                                                "evidence": "worker consult", "rollback": "restore"})
        s = self.step()
        self.assertEqual((amended["phase"], s["attempt"], s["binding"]["team"]), ("working", 1, self.team()))
        self.assertEqual((worker / "main.py").read_text(), "answer = 43\n", "worker edits kept")
        self.assertIn("43", (worker / "accept.py").read_text())
        self.assertEqual(self.world.shutdowns, [])
        self.assertEqual(conductor.work_cancel(self.j, {"work_id": "fix-answer", "reason": "stop"})["phase"], "cancelled")
        self.tick()
        self.assertEqual(self.world.shutdowns, [self.team()])
        with self.assertRaises(GateError):
            conductor.work_cancel(self.j, {"work_id": "fix-answer", "reason": "again"})

    def test_work_main_uses_session_journal(self):
        journal = self.root / "session/.omc/state/pair-ledger"
        import io
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"OMC_PAIR_JOURNAL": str(journal)}), mock.patch("sys.stdout", new=out):
            self.assertEqual(conductor.work_main(["status", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), {"ok": True, "data": []})
        self.assertTrue((journal / "steps.sqlite3").is_file())


class LeadInstructions(unittest.TestCase):
    def test_lead_documents_use_the_five_verbs_without_lifecycle_mechanics(self):
        here = Path(conductor.__file__).resolve().parent
        # Managed leads receive STEP_PROTOCOL.md by path (launcher, explicit
        # managed/hill mode); coordinator.txt is the default direct-build doctrine
        # and must route Conductor work there instead of teaching it.
        protocol = (here / "STEP_PROTOCOL.md").read_text()
        for verb in ("add", "status", "decide", "amend", "cancel"):
            self.assertIn(verb, protocol)
        self.assertIn("--workflow managed", (here / "coordinator.txt").read_text())
        for name in ("coordinator.txt", "STEP_PROTOCOL.md"):
            text = (here / name).read_text()
            for stale in ("Claims expire after 15 minutes", "lead calls `step bind`", "launch native teams asynchronously",
                          "Checkpoints and heartbeats do not renew", "stop the old team through native shutdown"):
                self.assertNotIn(stale, text, name)


if __name__ == "__main__":
    unittest.main()
