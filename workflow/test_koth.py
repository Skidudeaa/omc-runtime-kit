"""Small Git-backed checks for continuous promotion, replay and budget semantics."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import tempfile
import time
import sys
import unittest
from unittest import mock

import koth
import koth_git as kg
import koth_journal
import koth_scorer


class Adapter:
    def __init__(self):
        self.launched = []
        self.results = {}
        self.cooldowns = []

    def start(self, folder, **kwargs):
        folder.mkdir(parents=True, exist_ok=True)
        self.launched.append({"folder": folder, **kwargs})
        return {"job_id": folder.name}

    start_referee = start

    def poll(self, folder):
        return self.results.get(folder.name, {"done": False, "ok": False, "tokens": 0})

    def cancel(self, folder):
        return True

    def cooldown(self, runner):
        return 0

    def note_rate_limit(self, runner, result):
        self.cooldowns.append(runner)
        return time.time() + 60


class HillChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="redline-evidence-")
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        kg.git(self.repo, "init", "-q")
        (self.repo / "logic.py").write_text("def inner():\n    return 20\n\ndef outer():\n    return inner()\n")
        (self.repo / "smoke.py").write_text("print('ok')\n")
        (self.repo / "metric.py").write_text('print(\'{"cost":20}\')\n')
        kg.git(self.repo, "add", ".")
        kg.git(self.repo, "commit", "-qm", "fixture baseline")
        self.seed = kg.text(self.repo, "rev-parse", "HEAD")
        self.run = self.root / "hill"
        self.run.mkdir()
        self.contract = koth_scorer.prepare(self.repo, {
            "scope": ["logic.py"], "objective": "Reduce operation count",
            "metrics": [{"name": "cost", "direction": "min"}], "smoke_files": ["smoke.py"],
            "smoke_argv": ["python3", "smoke.py"], "metric_files": ["metric.py"],
            "metric_argv": ["python3", "metric.py"], "timeout_seconds": 5})
        self.journal = koth_journal.Journal(self.run / "journal.jsonl")
        self.journal.append("created", id="fixture", contract=self.contract, started_at=time.time(), slots=2,
                            max_launches=100, max_tokens=1000000, max_seconds=300, runner="codex", model="gpt-6-astra",
                            referee=True, token="fixture", champion_ref="refs/omc/koth/fixture/champion", notice_root=None)
        self.journal.append("score", commit=self.seed, score=self.score(20))
        champion = {"commit": self.seed, "tree": kg.text(self.repo, "rev-parse", "HEAD^{tree}"), "epoch": 0, "entrant": "seed"}
        self.journal.append("promotion", previous="0" * 40, champion=champion)
        kg.promote(self.contract, "refs/omc/koth/fixture/champion", self.seed, "0" * 40)
        self.journal.append("phase", phase="running", reason=None)
        self.engine = koth.Engine(self.run)
        self.adapter = Adapter()
        self.engine.runner = self.adapter
        self.sequence = 0

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def score(cost, eligible=True):
        return {"eligible": eligible, "metrics": {"cost": cost}, "raw": [{"cost": cost}], "infrastructure_error": False}

    def candidate(self, cost=None, *, epoch=None, state="queued", name=None):
        self.sequence += 1
        name = name or "c" + str(self.sequence).zfill(5)
        epoch = self.engine.s["epoch"] if epoch is None else epoch
        entry = {"id": name, "state": state, "baseline": self.seed, "spawn_epoch": epoch,
                 "slot": (self.sequence - 1) % self.engine.s["slots"], "attempt": self.sequence - 1,
                 "branch": "refs/heads/omc-koth-fixture-" + name,
                 "snapshot_ref": "refs/omc/koth/fixture/" + name,
                 "constraint": {"kind": "no_new_dependency", "imports": [], "statement": "Introduce no imports."},
                 "rival_receipt": {"champion": self.engine.s["champion"]["commit"], "epoch": epoch},
                 "completed_order": self.sequence}
        tree = kg.allocate(self.run, self.contract, entry)
        (tree / "logic.py").write_text(f"def alternative_{self.sequence}():\n    return {cost or self.sequence}\n")
        provider = {"structured": {"mechanism": f"direct expression {self.sequence}", "summary": "owned alternative"},
                    "observed_models": [], "result": "owned alternative", "tokens": 10, "usage_complete": True,
                    "ok": True, "done": True, "writers_stopped": True}
        capture = kg.capture(self.run, self.contract, entry, provider)
        entry.update(candidate=capture, provider=provider)
        self.engine.save_entry(entry)
        if cost is not None:
            self.engine.emit("score", commit=capture["commit"], score=self.score(cost))
        return copy.deepcopy(self.engine.s["entries"][name])

    def ref(self, entry, *, ok=True, winner="candidate", rate_limited=False):
        king = self.engine.s["champion"]
        name = "ref-" + entry["id"] + "-g" + str(king["epoch"])
        self.engine.emit("reserve", job_id=name, runner="claude", tokens=100)
        ref = {"id": name, "entry_id": entry["id"], "state": "running", "candidate_commit": entry["candidate"]["commit"],
               "champion_commit": king["commit"], "champion_epoch": king["epoch"]}
        self.engine.save_referee(ref)
        self.engine.save_entry(self.engine.s["entries"][entry["id"]], state="referee_wait")
        self.adapter.results[name] = {"done": True, "ok": ok, "tokens": 17, "usage_complete": True,
                                      "rate_limited": rate_limited,
                                      "structured": {"winner": winner, "reason": "smaller concrete mechanism"} if ok else None}
        return ref

    def test_provider_allowance_stops_as_budget_without_stability_loss(self):
        entry = self.candidate(None, state="running")
        self.engine.emit("reserve", job_id=entry["id"], runner="codex", tokens=100)
        self.adapter.results[entry["id"]] = {"done": True, "ok": False, "stop_reason": "token_limit",
                                            "tokens": 120, "usage_complete": True}
        self.engine.collect_workers()
        self.assertEqual(self.engine.s["phase"], "stopping")
        self.assertEqual(self.engine.s["reason"], "budget")
        self.assertEqual(self.engine.s["faults"], 0)
        self.assertEqual(self.engine.s["consecutive_losses"], 0)
        self.assertEqual(self.engine.s["spent_tokens"], 120)
        self.assertEqual(self.engine.s["champion"]["commit"], self.seed)
        self.engine.stop_all()
        self.assertEqual(self.engine.s["phase"], "budget_exhausted")

    def test_later_capture_rejection_waits_for_prior_measurement(self):
        earlier = self.candidate(None)
        later = self.candidate(None)
        self.engine.save_entry(later, rejection="entry rejected: outside source scope")
        self.engine.compare_ready()
        self.assertEqual(self.engine.s["completed"], 0)
        self.engine.emit("score", commit=earlier["candidate"]["commit"], score=self.score(5))
        self.engine.compare_ready()
        self.assertEqual(self.engine.s["champion"]["commit"], earlier["candidate"]["commit"])
        self.assertEqual(self.engine.s["completed"], 2)
        self.assertEqual(self.engine.s["consecutive_losses"], 0)

    def test_stale_loss_does_not_count_and_stale_win_promotes(self):
        first = self.candidate(10, epoch=0)
        self.engine.compare_ready()
        self.assertEqual(self.engine.s["champion"]["commit"], first["candidate"]["commit"])
        self.assertEqual(self.engine.s["epoch"], 1)
        self.candidate(15, epoch=0)
        self.engine.compare_ready()
        self.assertEqual(self.engine.s["consecutive_losses"], 0)
        late_winner = self.candidate(5, epoch=0)
        self.engine.compare_ready()
        self.assertEqual(self.engine.s["champion"]["commit"], late_winner["candidate"]["commit"])
        self.assertEqual(self.engine.s["epoch"], 2)
        self.assertEqual(self.engine.s["consecutive_losses"], 0)
        self.assertEqual(koth.read(self.run), self.engine.s)

    def test_disposable_untracked_files_do_not_change_capture_or_prevent_retirement(self):
        entry = self.candidate(10)
        tree = self.run / "candidates" / entry["id"] / "tree"
        fingerprint = kg.fingerprint(tree, self.contract["scope"])
        for name in (".serena/project.yml", "__pycache__/logic.pyc", "build/output.bin"):
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("disposable startup or command output")
        self.assertEqual(kg.fingerprint(tree, self.contract["scope"]), fingerprint)
        captured = kg.capture(self.run, self.contract, entry, entry["provider"])
        self.assertEqual(captured["tree"], entry["candidate"]["tree"])
        self.assertEqual(kg.text(self.repo, "diff", "--name-only", self.seed, captured["commit"]), "logic.py")
        entry["candidate"] = captured
        kg.retire(self.run, self.contract, entry)
        self.assertFalse(tree.exists())
        self.assertFalse((self.run / "candidates" / entry["id"] / "archive").exists())

    def test_tracked_metric_tampering_is_refused_and_retains_source(self):
        entry = self.candidate(10)
        tree = self.run / "candidates" / entry["id"] / "tree"
        (tree / "metric.py").write_text('print(\'{"cost":0}\')\n')
        with self.assertRaisesRegex(ValueError, "outside registered scope"):
            kg.capture(self.run, self.contract, entry, entry["provider"])
        with self.assertRaisesRegex(ValueError, "source changed after immutable capture"):
            kg.retire(self.run, self.contract, entry)
        self.assertTrue(tree.exists())

    def test_stability_requires_slots_plus_two_current_epoch_losses(self):
        winner = self.candidate(10)
        self.engine.compare_ready()
        for _ in range(6):
            self.candidate(30, epoch=0)
            self.engine.compare_ready()
        self.assertEqual(self.engine.s["consecutive_losses"], 0)
        threshold = self.engine.s["slots"] + 2
        for index in range(threshold):
            self.candidate(30, epoch=1)
            self.engine.compare_ready()
            self.assertEqual(self.engine.s["consecutive_losses"], index + 1)
            if index + 1 < threshold:
                self.assertEqual(self.engine.s["phase"], "running")
        self.assertEqual(self.engine.s["phase"], "stopping")
        self.assertEqual(self.engine.s["reason"], "stable")
        self.assertEqual(self.engine.s["champion"]["commit"], winner["candidate"]["commit"])

    def test_promotion_is_one_durable_event_before_ref_mutation_and_retirement(self):
        winner = self.candidate(10)
        before = len(self.journal.events())
        actual_promote = kg.promote

        def observe_promotion(*args):
            durable = koth.read(self.run)
            self.assertEqual(durable["champion"]["commit"], winner["candidate"]["commit"])
            self.assertEqual(durable["entries"][winner["id"]]["state"], "retiring")
            self.assertEqual(durable["completed"], 1)
            actual_promote(*args)

        with mock.patch.object(kg, "promote", side_effect=observe_promotion):
            self.engine.compare_ready()
        new = self.journal.events()[before:]
        self.assertEqual([e["kind"] for e in new if e["kind"] in {"decision", "promotion"}], ["promotion"])
        self.assertIn("decision", next(e["data"] for e in new if e["kind"] == "promotion"))
        self.engine.cleanup()
        self.assertEqual(self.engine.s["entries"][winner["id"]]["state"], "retired")
        self.assertFalse((self.run / "candidates" / winner["id"] / "tree").exists())
        self.assertEqual(kg.text(self.repo, "rev-parse", self.engine.s["champion_ref"]), winner["candidate"]["commit"])
        self.assertEqual(koth.read(self.run)["completed"], 1)

    def test_recovery_repairs_ref_from_durable_promotion_once(self):
        winner = self.candidate(10)
        with mock.patch.object(kg, "promote", side_effect=RuntimeError("simulated ref gap")):
            with self.assertRaisesRegex(RuntimeError, "ref gap"):
                self.engine.compare_ready()
        self.assertEqual(kg.text(self.repo, "rev-parse", self.engine.s["champion_ref"]), self.seed)
        resumed = koth.Engine(self.run)
        resumed.runner = self.adapter
        resumed.seed_or_recover()
        self.assertEqual(kg.text(self.repo, "rev-parse", resumed.s["champion_ref"]), winner["candidate"]["commit"])
        resumed.compare_ready()
        self.assertEqual(resumed.s["completed"], 1)
        self.assertEqual(resumed.s["epoch"], 1)

    def test_incomplete_usage_keeps_reserved_allowance_and_refunds_only_known_usage(self):
        self.engine.emit("reserve", job_id="unknown", runner="codex", tokens=100)
        self.engine.settle("unknown", {"tokens": 7, "usage_complete": False})
        self.assertEqual(self.engine.s["spent_tokens"], 100)
        self.engine.emit("reserve", job_id="known", runner="codex", tokens=100)
        self.engine.settle("known", {"tokens": 40, "usage_complete": True})
        self.assertEqual(self.engine.s["spent_tokens"], 140)
        self.assertEqual(self.engine.s["reported_tokens"], 47)
        budget = koth.summary(self.engine.s, self.run)["budget"]
        self.assertEqual((budget["charged_tokens"], budget["reported_tokens"]), (140, 47))
        self.assertFalse(self.engine.s["reservations"])
        self.assertEqual(koth.read(self.run)["spent_tokens"], 140)

    def test_old_referee_vote_cannot_promote_against_new_champion(self):
        tied = self.candidate(20, state="referee_wait", epoch=0)
        ref = self.ref(tied)
        winner = self.candidate(10, epoch=0)
        self.engine.compare_ready()
        with mock.patch.object(self.engine, "start_grade", side_effect=AssertionError("cached score must be reused")):
            self.engine.collect_referees()
            self.engine.compare_ready()
        self.assertEqual(self.engine.s["champion"]["commit"], winner["candidate"]["commit"])
        self.assertEqual(self.engine.s["referees"][ref["id"]]["discarded"], "champion changed")
        self.assertEqual(self.engine.s["consecutive_losses"], 0)
        self.assertEqual(self.engine.s["entries"][tied["id"]]["state"], "retiring")

    def test_stale_rate_limit_still_updates_shared_referee_cooldown(self):
        tied = self.candidate(20, state="referee_wait", epoch=0)
        self.ref(tied, ok=False, rate_limited=True)
        winner = self.candidate(10, epoch=0)
        self.engine.compare_ready()
        self.engine.collect_referees()
        self.engine.compare_ready()
        self.assertEqual(self.adapter.cooldowns, ["claude"])
        self.assertEqual(self.engine.s["champion"]["commit"], winner["candidate"]["commit"])
        self.assertEqual(self.engine.s["consecutive_losses"], 0)

    def test_receipts_enter_score_queue_in_completion_order(self):
        first = self.candidate(None, state="running")
        second = self.candidate(None, state="running")
        self.adapter.results[first["id"]] = {**first["provider"], "completed_at": 20.0}
        self.adapter.results[second["id"]] = {**second["provider"], "completed_at": 10.0}
        self.engine.collect_workers()
        entries = self.engine.s["entries"]
        self.assertEqual(entries[first["id"]]["state"], "queued")
        self.assertEqual(entries[second["id"]]["state"], "queued")
        self.assertLess(entries[second["id"]]["completed_order"], entries[first["id"]]["completed_order"])

    def test_failed_referee_retains_king_without_stability_evidence(self):
        tied = self.candidate(20, state="referee_wait")
        self.ref(tied, ok=False, rate_limited=True)
        self.engine.collect_referees()
        self.assertEqual(self.engine.s["champion"]["commit"], self.seed)
        self.assertEqual(self.engine.s["consecutive_losses"], 0)
        self.assertEqual(self.engine.s["phase"], "running")
        self.assertEqual(self.adapter.cooldowns, ["claude"])
        self.assertEqual(self.engine.s["entries"][tied["id"]]["state"], "retiring")

    def test_queue_does_not_consume_remote_slots_and_spawn_stamps_are_fixed(self):
        queued = self.candidate(None, epoch=0)
        self.engine.refill()
        self.assertEqual(len(self.adapter.launched), self.engine.s["slots"])
        launched = [e for e in self.engine.s["entries"].values() if e["state"] == "running"]
        self.assertEqual(len(launched), self.engine.s["slots"])
        self.assertTrue(all(e["spawn_epoch"] == 0 and e["baseline"] == self.seed for e in launched))
        self.engine.emit("score", commit=queued["candidate"]["commit"], score=self.score(10))
        self.engine.compare_ready()
        self.assertTrue(all(self.engine.s["entries"][e["id"]]["spawn_epoch"] == 0 for e in launched))
        self.assertEqual(self.engine.s["epoch"], 1)

    def test_cached_king_is_not_regraded_for_pending_candidate(self):
        queued = self.candidate(None)
        grades = []
        with mock.patch.object(self.engine, "start_grade", side_effect=lambda commit, name: grades.append((commit, name))), \
             mock.patch.object(self.engine, "refill"), mock.patch.object(self.engine, "start_referees"):
            self.engine.tick()
        self.assertEqual(grades, [(queued["candidate"]["commit"], queued["id"])])
        self.assertEqual(len(self.engine.s["scores"]), 1)

    def test_resume_uses_identical_runner_intent_after_dispatch_gap(self):
        save = self.engine.save_entry

        def crash_after_dispatch(entry, **fields):
            if fields.get("state") == "running":
                raise SystemExit("simulated engine disappearance")
            return save(entry, **fields)

        with mock.patch.object(self.engine, "save_entry", side_effect=crash_after_dispatch):
            with self.assertRaises(SystemExit):
                self.engine.refill()
        first = self.adapter.launched[0]
        resumed = koth.Engine(self.run)
        resumed.runner = self.adapter
        with mock.patch.object(resumed, "remaining_time", return_value=1):
            resumed.collect_workers()
        second = self.adapter.launched[1]
        self.assertEqual(first["prompt"], second["prompt"])
        self.assertEqual(first["token_allowance"], second["token_allowance"])
        self.assertEqual(first["timeout_seconds"], second["timeout_seconds"])
        self.assertEqual(resumed.s["launched"], 1)

    def test_stop_and_close_deliver_champion_without_moving_owner_checkout(self):
        winner = self.candidate(10)
        self.engine.compare_ready()
        self.engine.begin_stop("user")
        self.assertTrue(self.engine.stop_all())
        value = koth.control("close", {"run_dir": str(self.run)})
        self.assertEqual(value["phase"], "closed")
        delivery = Path(value["delivery"]["workspace"])
        self.assertEqual(kg.text(delivery, "rev-parse", "HEAD"), winner["candidate"]["commit"])
        self.assertEqual(kg.text(delivery, "status", "--porcelain"), "")
        self.assertEqual(kg.text(self.repo, "rev-parse", "HEAD"), self.seed)
        again = koth.control("close", {"run_dir": str(self.run)})
        self.assertEqual(again["delivery"], value["delivery"])
        self.assertEqual(koth.control("status", {"run_dir": str(self.run)})["phase"], "closed")

    def catalogue(self, *, include_hill):
        catalog = self.root / "catalog"
        patch = mock.patch.dict(os.environ, {"OMC_KOTH_HOME": str(catalog), "OMC_TEAM_WORKER": "",
                                            "OMC_PAIR_JOURNAL": "", "OMC_CAGE_LEDGER_INDEX": ""})
        patch.start()
        self.addCleanup(patch.stop)
        if include_hill:
            destination = catalog / "runs" / "fixture"
            destination.parent.mkdir(parents=True)
            self.run.rename(destination)
            self.run = destination
            self.journal = koth_journal.Journal(self.run / "journal.jsonl")
            self.engine = koth.Engine(self.run)
            self.engine.runner = self.adapter
        return catalog

    def ordinary_ledger(self):
        from pair_runtime import Ledger
        native = mock.Mock()
        native.preflight.return_value = {"codex_trust": "fixture"}
        ledger = Ledger(self.root / "ordinary", native)
        self.addCleanup(ledger.db.close)
        args = {"work_id": "ordinary-route", "workspace": str(self.repo), "scope": ["logic.py"],
                "acceptance_files": ["smoke.py"], "acceptance_argv": [sys.executable, "smoke.py"],
                "brief": "Reduce operation count", "rollback": "Restore logic.py from baseline", "external_effects": []}
        return ledger, args

    def test_ordinary_registration_waits_for_hill_close_then_scope_is_released(self):
        self.catalogue(include_hill=True)
        ledger, args = self.ordinary_ledger()
        with self.assertRaisesRegex(ValueError, "scope is reserved by hill fixture"):
            ledger.execute("register", args)
        self.assertEqual(ledger.all(), [])
        self.engine.begin_stop("user")
        self.assertTrue(self.engine.stop_all())
        koth.control("close", {"run_dir": str(self.run)})
        self.assertIsNone(koth.reserved_scope(self.contract["repository"], ["logic.py"]))
        row = ledger.execute("register", args)
        self.assertEqual(row["phase"], "registered")
        self.assertEqual(row["contract"]["scope"], ["logic.py"])

    def test_hill_control_refuses_existing_ordinary_sqlite_scope(self):
        self.catalogue(include_hill=False)
        ledger, args = self.ordinary_ledger()
        ledger.execute("register", args)
        spec = {key: self.contract[key] for key in ("scope", "objective", "metrics", "metric_files", "metric_argv",
                                                   "smoke_files", "smoke_argv", "timeout_seconds")}
        spec.update(id="second", workspace=str(self.repo), slots=2, max_launches=6, max_tokens=10000,
                    max_seconds=60, external_effects=[])
        with mock.patch("workspace_preflight.require_workspace_trust"), \
             self.assertRaisesRegex(ValueError, "scope is reserved by ordinary work ordinary-route"):
            koth.control("start", spec)
        self.assertFalse(koth.run_path(self.repo, "second").exists())
        # It is the ordinary SQLite body, not a stale index entry, that owns scope.
        row = ledger.read("ordinary-route")
        row["phase"] = "completed"
        ledger.db.execute("UPDATE steps SET body=? WHERE id=?", (json.dumps(row), "ordinary-route"))
        self.assertIsNone(koth.ordinary_scope_conflict(self.contract["repository"], ["logic.py"]))

    def test_public_status_escapes_incidental_identifier_but_replay_keeps_raw_value(self):
        raw = "incidental test_case.py"
        self.engine.emit("fault", source="fixture", error=raw)
        self.assertEqual(koth.read(self.run)["last_error"]["error"], raw)
        serialized = (self.run / "journal.jsonl").read_text()
        self.assertEqual(json.loads(serialized.splitlines()[-1])["data"]["error"], raw)
        public = koth.public_value(koth.summary(self.engine.s, self.run))
        self.assertNotIn("test", json.dumps(public).casefold())
        status = koth.control("status", {"run_dir": str(self.run)})
        self.assertNotIn("test", json.dumps(status).casefold())

    def test_public_packet_and_status_have_only_operator_vocabulary(self):
        self.engine.refill()
        packet = self.adapter.launched[0]["prompt"]
        self.assertNotRegex(packet.casefold(), r"test")
        self.assertNotRegex(json.dumps(koth.summary(self.engine.s, self.run)).casefold(), r"test")
        self.assertNotRegex((self.run / "journal.jsonl").read_text().casefold(), r"test")
        self.assertIn(self.seed, packet)
        self.assertIn("mechanism", packet.casefold())


if __name__ == "__main__":
    unittest.main()
