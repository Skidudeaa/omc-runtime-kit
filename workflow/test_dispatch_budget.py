"""Budgets use actual per-response Codex records and survive repeated dispatch."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock
from pathlib import Path

import dispatch_budget as budget
import cage


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.file = self.root / "budget.json"
        self.codex = self.root / "codex"
        budget.create(self.file, self.root, "omc-pair-test")

    def add_usage(self, team="first", worker="worker-1", count=1_100_000):
        state = budget.load(self.file)
        today = datetime.now(timezone.utc)
        path = self.codex / "sessions" / today.strftime("%Y/%m/%d") / (team + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        cwd = self.root / ".omc" / "team" / team / "worktrees" / worker
        path.write_text("\n".join(json.dumps(row) for row in [
            {"type": "session_meta", "payload": {"cwd": str(cwd), "timestamp": state["started_at"]}},
            {"type": "token_usage_record", "payload": {"response_id": "r1", "usage": {"total_tokens": count}}},
            {"type": "token_usage_record", "payload": {"response_id": "r1", "usage": {"total_tokens": count}}},
        ]) + "\n")

    def test_usage_notice_does_not_block_team_or_worker_dispatch(self):
        budget.run(self.file, "reserve", team="first", workers=2, codex_home=self.codex)
        self.add_usage()
        view = budget.run(self.file, "status", codex_home=self.codex)
        self.assertEqual((view["raw_tokens"], view["calls"], view["worker_sessions"]), (1_100_000, 1, 1))
        self.assertTrue(view["lead_review_due"])
        self.assertFalse(view["lead_review_required"])
        budget.run(self.file, "reserve", team="second", workers=1, codex_home=self.codex)
        budget.run(self.file, "reserve-worker", team="second", worker="worker-1", codex_home=self.codex)
        view = budget.run(self.file, "decide", evidence="Reviewed output and rejected repeated approach",
                          next_action="Try the discriminating fixture", codex_home=self.codex)
        self.assertFalse(view["lead_review_due"])

    def test_session_raw_traffic_never_pauses_worker_tools(self):
        budget.run(self.file, "reserve", team="first", workers=2, codex_home=self.codex)
        self.add_usage(count=5_000_001)
        view = budget.run(self.file, "reserve", team="second", workers=1, codex_home=self.codex)
        self.assertFalse(view["hard_limit_reached"])
        self.assertTrue(view["lead_review_due"])
        self.assertEqual(view["advisory_reasons"], ["session_raw_tokens"])
        self.assertEqual(view["stop_reasons"], [])
        budget.run(self.file, "reserve-worker", team="second", worker="worker-1", codex_home=self.codex)
        budget.atomic_write(self.file.with_suffix('.status.json'), view)
        with mock.patch.dict(budget.os.environ, {"OMC_PAIR_BUDGET_FILE": str(self.file)}):
            self.assertIsNone(cage.budget_limit_state())

    def test_default_allowance_needs_lead_continuation_but_fanout_stays_enforced(self):
        with self.assertRaisesRegex(ValueError, "at most 2"):
            budget.run(self.file, "reserve", team="too-many", workers=3, codex_home=self.codex)
        for team in ("one", "two", "three"):
            budget.run(self.file, "reserve", team=team, workers=1, codex_home=self.codex)
        with self.assertRaisesRegex(ValueError, "lead continuation required"):
            budget.run(self.file, "reserve", team="four", workers=1, codex_home=self.codex)
        budget.run(self.file, "decide", evidence="Implementation, review and fix completed",
                   next_action="Independent re-review of the exact fixed commit", codex_home=self.codex)
        view = budget.run(self.file, "reserve", team="four", workers=1, codex_home=self.codex)
        self.assertEqual(len(view["launches"]), 4)
        self.assertEqual(view["extensions"], [])

    def test_repeated_fix_review_cycles_continue_without_owner_extensions(self):
        for index in range(12):
            team = f"phase-{index}"
            view = budget.run(self.file, "status", codex_home=self.codex)
            if view["continuation_required"]:
                budget.run(self.file, "decide", evidence=f"Phase {index} produced a new regression fixture",
                           next_action="Fix the demonstrated defect then independently re-review", codex_home=self.codex)
            budget.run(self.file, "reserve", team=team, workers=1, codex_home=self.codex)
            budget.run(self.file, "reserve-worker", team=team, worker="worker-1", codex_home=self.codex)
        view = budget.run(self.file, "status", codex_home=self.codex)
        self.assertEqual(len(view["launches"]), 12)
        self.assertEqual(len(view["worker_attempts"]), 12)
        self.assertEqual(view["extensions"], [])
        self.assertEqual(view["dispatch_policy"], "lead-managed")

    def test_continuation_below_explicit_ceiling_and_repeated_decisions(self):
        with mock.patch.dict(budget.os.environ, {}, clear=True):
            budget.set_limit(self.file, limits={"teams": 8}, reason="User ceiling", codex_home=self.codex)
        for index in range(3):
            budget.run(self.file, "reserve", team=f"team-{index}", workers=1, codex_home=self.codex)
        view = budget.run(self.file, "status", codex_home=self.codex)
        self.assertTrue(view["continuation_required"])
        self.assertEqual(view["dispatch_stop_reasons"], [])
        for _ in range(3):
            view = budget.run(self.file, "decide", evidence="Needs review", next_action="Review", codex_home=self.codex)
            self.assertEqual(view["limits"]["teams"], 5)
        with mock.patch.dict(budget.os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "cannot lower"):
                budget.extend(self.file, limits={"teams": 7}, reason="Lower ceiling", codex_home=self.codex)
            budget.extend(self.file, limits={"teams": 9}, reason="Owner raised ceiling", codex_home=self.codex)
        self.assertEqual(budget.explicit_dispatch_limits(budget.load(self.file)), {"teams": 9})

    def test_worker_cannot_authorize_continuation(self):
        with mock.patch.dict(budget.os.environ, {"OMC_TEAM_WORKER": "team/worker-1"}):
            with self.assertRaisesRegex(ValueError, "belong to the lead"):
                budget.run(self.file, "decide", evidence="done", next_action="more", codex_home=self.codex)

    def test_recovery_and_scale_up_consume_worker_attempts(self):
        budget.run(self.file, "reserve", team="first", workers=2, codex_home=self.codex)
        for worker in ("worker-1", "worker-2", "worker-1"):
            budget.run(self.file, "reserve-worker", team="first", worker=worker, codex_home=self.codex)
        self.assertEqual(budget.run(self.file, "status", codex_home=self.codex)["worker_launches_remaining"], 1)
        with self.assertRaisesRegex(ValueError, "fanout"):
            budget.run(self.file, "reserve-worker", team="first", worker="worker-3", codex_home=self.codex)
        with self.assertRaisesRegex(ValueError, "worker launch budget exhausted"):
            budget.run(self.file, "reserve-worker", team="first", worker="worker-2", codex_home=self.codex)
        budget.run(self.file, "reserve", team="second", workers=1, codex_home=self.codex)
        budget.run(self.file, "reserve-worker", team="second", worker="worker-1", codex_home=self.codex)
        with self.assertRaisesRegex(ValueError, "lead continuation required"):
            budget.run(self.file, "reserve-worker", team="second", worker="worker-1", codex_home=self.codex)

    def test_historical_host_traffic_does_not_block_a_new_project(self):
        for index in range(4):
            path = self.root / f"omc-pair-other-{index}.json"
            state = budget.create(path, self.root, f"omc-pair-other-{index}")
            state["launches"].append({"team": f"other-{index}", "workers": 1,
                                      "at": state["started_at"], "raw_tokens_at_launch": 0})
            budget.atomic_write(path, state)
            cwd = self.root / ".omc" / "team" / f"other-{index}" / "worktrees" / "worker-1"
            output = self.codex / "sessions" / datetime.now(timezone.utc).strftime("%Y/%m/%d") / f"other-{index}.jsonl"
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps({"type": "session_meta", "payload":
                {"cwd": str(cwd), "timestamp": state["started_at"]}}) + "\n" +
                json.dumps({"type": "token_usage_record", "payload":
                {"response_id": f"other-{index}", "usage": {"total_tokens": 5_000_000}}}) + "\n")
        view = budget.run(self.file, "status", codex_home=self.codex)
        self.assertEqual(view["host_seven_day_raw_tokens"], 20_000_000)
        self.assertFalse(view["hard_limit_reached"])
        self.assertFalse(view["lead_review_required"])
        self.assertEqual(view["advisory_reasons"], ["host_seven_day_raw_tokens"])
        budget.run(self.file, "reserve", team="new", workers=1, codex_home=self.codex)
        budget.run(self.file, "reserve-worker", team="new", worker="worker-1", codex_home=self.codex)

    def test_evening_logs_on_previous_local_date_are_counted(self):
        budget.run(self.file, "reserve", team="first", workers=1, codex_home=self.codex)
        self.add_usage(count=5_100_000)
        folder = self.codex / "sessions" / datetime.now(timezone.utc).strftime("%Y/%m/%d")
        yesterday = self.codex / "sessions" / (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y/%m/%d")
        yesterday.mkdir(parents=True)
        (folder / "first.jsonl").rename(yesterday / "first.jsonl")
        view = budget.snapshot(budget.load(self.file), self.codex)
        self.assertEqual(view["raw_tokens"], 5_100_000)
        self.assertEqual(view["host_seven_day_raw_tokens"], 5_100_000)
        self.assertEqual(view["advisory_reasons"], ["session_raw_tokens"])
        self.assertEqual(view["stop_reasons"], [])

    def test_worker_ignores_fresh_hard_stop_cache_from_old_runtime(self):
        budget.atomic_write(self.file.with_suffix('.status.json'), {
            "at": budget.utcnow().isoformat(), "hard_limit_reached": True,
            "lead_review_required": False})
        with mock.patch.dict(budget.os.environ, {"OMC_PAIR_BUDGET_FILE": str(self.file)}), \
                mock.patch.object(budget, 'traffic', return_value={
                    "responses": {}, "sessions": {"omc-pair-test": set()}}):
            self.assertIsNone(cage.budget_limit_state())

    def test_rolling_host_counts_recent_responses_from_old_sessions_only(self):
        now = datetime.now(timezone.utc)
        path = self.root / "omc-pair-old.json"
        state = budget.create(path, self.root, "omc-pair-old")
        state["started_at"] = (now - timedelta(days=10)).isoformat()
        state["launches"] = [{"team": "old", "workers": 1}]
        budget.atomic_write(path, state)
        output = self.codex / "sessions" / (now - timedelta(days=10)).strftime("%Y/%m/%d") / "old.jsonl"
        output.parent.mkdir(parents=True)
        rows = [{"type": "session_meta", "payload": {"cwd": str(self.root / ".omc/team/old/worktrees/worker-1"),
                                                        "timestamp": state["started_at"]}}]
        for response, age, count in (("expired", 8, 30_000_000), ("recent", 1, 2_000_000)):
            rows.append({"type": "token_usage_record", "timestamp": (now - timedelta(days=age)).isoformat(),
                         "payload": {"response_id": response, "usage": {"total_tokens": count}}})
        output.write_text("\n".join(json.dumps(row) for row in rows) + "\n")
        self.assertEqual(budget.snapshot(budget.load(self.file), self.codex)["host_seven_day_raw_tokens"], 2_000_000)
        self.assertEqual(budget.snapshot(state, self.codex)["raw_tokens"], 32_000_000)

    def test_partial_append_retains_usage_but_corrupt_complete_record_fails(self):
        budget.run(self.file, "reserve", team="first", workers=1, codex_home=self.codex)
        self.add_usage()
        path = next(self.codex.rglob("*.jsonl"))
        original = path.read_text()
        path.write_text(original + '{"type":')
        self.assertEqual(budget.snapshot(budget.load(self.file), self.codex)["raw_tokens"], 1_100_000)
        path.write_text(original + 'broken\n')
        with self.assertRaisesRegex(ValueError, "cannot read Codex usage"):
            budget.snapshot(budget.load(self.file), self.codex)

    def test_duplicate_files_and_session_attribution_do_not_double_host_usage(self):
        budget.run(self.file, "reserve", team="first", workers=1, codex_home=self.codex)
        self.add_usage()
        path = next(self.codex.rglob("*.jsonl"))
        path.with_name("duplicate.jsonl").write_bytes(path.read_bytes())
        other = budget.load(self.file)
        other["session"] = "omc-pair-duplicate"
        budget.atomic_write(self.root / "omc-pair-duplicate.json", other)
        view = budget.snapshot(budget.load(self.file), self.codex)
        self.assertEqual(view["raw_tokens"], 1_100_000)
        self.assertEqual(view["host_seven_day_raw_tokens"], 1_100_000)

    def test_owner_extension_preserves_counters_and_review_hold(self):
        for name in ("first", "second", "third"):
            budget.run(self.file, "reserve", team=name, workers=1, codex_home=self.codex)
            budget.run(self.file, "reserve-worker", team=name, worker="worker-1", codex_home=self.codex)
        self.add_usage(count=5_100_000)
        before = budget.load(self.file)
        with mock.patch.dict(budget.os.environ, {"OMC_PAIR_ACTIVE": "1"}):
            with self.assertRaisesRegex(ValueError, "owner terminal"):
                budget.extend(self.file, limits={"teams": 4}, reason="Approved final review", codex_home=self.codex)
        with mock.patch.dict(budget.os.environ, {}, clear=True):
            view = budget.extend(self.file, limits={"teams": 4, "worker_launches": 5, "raw_tokens": 8_000_000},
                                 reason="Owner approved one final review", codex_home=self.codex)
        after = budget.load(self.file)
        self.assertEqual(after["launches"], before["launches"])
        self.assertEqual(after["worker_attempts"], before["worker_attempts"])
        self.assertEqual(view["raw_tokens"], 5_100_000)
        self.assertFalse(view["hard_limit_reached"])
        self.assertTrue(view["lead_review_due"])
        self.assertFalse(view["lead_review_required"])
        self.assertEqual(view["team_launches_remaining"], 1)
        self.assertEqual(len(after["extensions"]), 1)
        budget.run(self.file, "decide", evidence="Reviewed corrected work", next_action="Final review", codex_home=self.codex)
        budget.run(self.file, "reserve", team="fourth", workers=1, codex_home=self.codex)
        with mock.patch.dict(budget.os.environ, {}, clear=True):
            budget.set_limit(self.file, limits={"teams": 4, "worker_launches": 5},
                             reason="User explicitly limits this objective", codex_home=self.codex)
        budget.run(self.file, "decide", evidence="Final review needs follow-up", next_action="Another review", codex_home=self.codex)
        self.assertEqual(budget.snapshot(budget.load(self.file), self.codex)["explicit_dispatch_limits"],
                         {"teams": 4, "worker_launches": 5})
        with self.assertRaisesRegex(ValueError, "exhausted"):
            budget.run(self.file, "reserve", team="fifth", workers=1, codex_home=self.codex)

    def test_legacy_owner_ceiling_cannot_be_overridden_by_lead(self):
        with mock.patch.dict(budget.os.environ, {}, clear=True):
            budget.extend(self.file, limits={"teams": 4, "worker_launches": 4},
                          reason="Permit previously blocked re-review", codex_home=self.codex)
        for index in range(4):
            budget.run(self.file, "reserve", team=f"old-{index}", workers=1, codex_home=self.codex)
            budget.run(self.file, "reserve-worker", team=f"old-{index}", worker="worker-1", codex_home=self.codex)
        budget.run(self.file, "decide", evidence="Fourth review identified a concrete defect",
                   next_action="Fix the defect", codex_home=self.codex)
        with self.assertRaisesRegex(ValueError, "explicit owner"):
            budget.run(self.file, "reserve", team="fifth", workers=1, codex_home=self.codex)
        view = budget.run(self.file, "status", codex_home=self.codex)
        self.assertEqual(len(view["extensions"]), 1)
        self.assertEqual(view["explicit_dispatch_limits"], {"teams": 4, "worker_launches": 4})

    def test_explicit_limit_requires_owner_and_cannot_be_cleared_by_lead(self):
        with mock.patch.dict(budget.os.environ, {"OMC_PAIR_ACTIVE": "1"}):
            with self.assertRaisesRegex(ValueError, "owner terminal"):
                budget.set_limit(self.file, limits={"worker_launches": 1}, reason="limit", codex_home=self.codex)
        with mock.patch.dict(budget.os.environ, {}, clear=True):
            budget.set_limit(self.file, limits={"worker_launches": 1}, reason="User permits only one worker", codex_home=self.codex)
        budget.run(self.file, "decide", evidence="Ready", next_action="Begin", codex_home=self.codex)
        with self.assertRaisesRegex(ValueError, "explicit owner"):
            budget.run(self.file, "reserve", team="two-workers", workers=2, codex_home=self.codex)

    def test_host_extension_is_shared_expires_and_does_not_clear_review(self):
        other_path = self.root / "omc-pair-owner.json"
        budget.create(other_path, self.root, "omc-pair-owner")
        with mock.patch.dict(budget.os.environ, {}, clear=True):
            budget.extend(other_path, limits={"host_raw_tokens": 25_000_000}, reason="Owner weekly grant", codex_home=self.codex)
        self.assertEqual(budget.snapshot(budget.load(self.file), self.codex)["max_host_seven_day_raw_tokens"], 25_000_000)
        other = budget.load(other_path)
        other["extensions"][0]["at"] = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
        budget.atomic_write(other_path, other)
        self.assertEqual(budget.snapshot(budget.load(self.file), self.codex)["max_host_seven_day_raw_tokens"], 20_000_000)

    def test_reused_team_name_does_not_charge_new_worker_to_old_session(self):
        now = datetime.now(timezone.utc)
        old = budget.load(self.file)
        old["started_at"] = (now - timedelta(days=1)).isoformat()
        old["launches"] = [{"team": "first"}]
        budget.atomic_write(self.file, old)
        newer_path = self.root / "omc-pair-newer.json"
        newer = budget.create(newer_path, self.root, "omc-pair-newer")
        newer["launches"] = [{"team": "first"}]
        budget.atomic_write(newer_path, newer)
        # Write a new worker log attributed to the newer launch.
        original_file = self.file
        self.file = newer_path
        self.add_usage(count=1234)
        self.file = original_file
        self.assertEqual(budget.snapshot(old, self.codex)["raw_tokens"], 0)
        self.assertEqual(budget.snapshot(newer, self.codex)["raw_tokens"], 1234)

    def test_status_does_not_create_cache_or_lock_files(self):
        before = set(self.root.iterdir())
        budget.run(self.file, "status", codex_home=self.codex)
        self.assertEqual(set(self.root.iterdir()), before)

    def grant(self, kind, team, reference="r1"):
        with mock.patch.dict(budget.os.environ, {"OMC_TEAM_WORKER": ""}):
            return budget.grant_recovery(self.file, kind=kind, team=team, worker="worker-1",
                                         reference=reference, reason="verified provider death")

    def test_conductor_recovery_grants_bypass_default_allowances_only(self):
        budget.run(self.file, "reserve", team="first", workers=1, codex_home=self.codex)
        for _ in range(3):
            budget.run(self.file, "reserve-worker", team="first", worker="worker-1", codex_home=self.codex)
        with self.assertRaisesRegex(ValueError, "worker launch budget exhausted"):
            budget.run(self.file, "reserve-worker", team="first", worker="worker-1", codex_home=self.codex)
        self.grant("recovery", "first")
        view = budget.run(self.file, "reserve-worker", team="first", worker="worker-1", codex_home=self.codex)
        self.assertEqual(view["worker_attempts"][-1]["recovery"], "recovery")
        self.assertEqual((view["recovery_launches"], view["worker_launches_remaining"]),
                         ({"teams": 0, "worker_launches": 1}, 1))
        with self.assertRaisesRegex(ValueError, "worker launch budget exhausted"):
            budget.run(self.file, "reserve-worker", team="first", worker="worker-1", codex_home=self.codex)
        for team in ("second", "third"):
            budget.run(self.file, "reserve", team=team, workers=1, codex_home=self.codex)
        with self.assertRaisesRegex(ValueError, "lead continuation required"):
            budget.run(self.file, "reserve", team="relaunch", workers=1, codex_home=self.codex)
        self.grant("recovery", "relaunch")
        with self.assertRaisesRegex(ValueError, "lead continuation required"):
            budget.run(self.file, "reserve", team="relaunch", workers=1, codex_home=self.codex)
        self.grant("relaunch", "relaunch")
        budget.run(self.file, "reserve", team="relaunch", workers=1, codex_home=self.codex)
        budget.run(self.file, "reserve-worker", team="relaunch", worker="worker-1", codex_home=self.codex)
        view = budget.run(self.file, "status", codex_home=self.codex)
        self.assertEqual(view["recovery_launches"], {"teams": 1, "worker_launches": 2})
        self.assertEqual((view["team_launches_remaining"], view["continuation_reasons"]), (0, ["teams"]))
        decided = budget.run(self.file, "decide", evidence="e", next_action="n", codex_home=self.codex)
        self.assertEqual(decided["limits"]["teams"], 3 + budget.CONTINUATION_TEAMS, "recoveries do not inflate grants")

    def test_recovery_grants_respect_owner_ceilings_expiry_and_worker_identity(self):
        budget.run(self.file, "reserve", team="first", workers=1, codex_home=self.codex)
        budget.run(self.file, "reserve-worker", team="first", worker="worker-1", codex_home=self.codex)
        with mock.patch.dict(budget.os.environ, {}, clear=True):
            budget.set_limit(self.file, limits={"worker_launches": 2}, reason="User ceiling", codex_home=self.codex)
        self.grant("recovery", "first")
        budget.run(self.file, "reserve-worker", team="first", worker="worker-1", codex_home=self.codex)
        self.grant("recovery", "first", "r2")
        with self.assertRaisesRegex(ValueError, "explicit owner"):
            budget.run(self.file, "reserve-worker", team="first", worker="worker-1", codex_home=self.codex)
        state = budget.load(self.file)
        state["hard_dispatch_limits"] = {}
        for grant in state["recovery_grants"]:
            grant["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        budget.atomic_write(self.file, state)
        for _ in range(2):
            budget.run(self.file, "reserve-worker", team="first", worker="worker-1", codex_home=self.codex)
        with self.assertRaisesRegex(ValueError, "worker launch budget exhausted"):
            budget.run(self.file, "reserve-worker", team="first", worker="worker-1", codex_home=self.codex)
        with mock.patch.dict(budget.os.environ, {"OMC_TEAM_WORKER": "first/worker-1"}):
            with self.assertRaisesRegex(ValueError, "supervisor"):
                budget.grant_recovery(self.file, kind="recovery", team="first", worker="worker-1",
                                      reference="x", reason="self-granted")

    def test_extension_rejects_implicit_or_lower_limits(self):
        with mock.patch.dict(budget.os.environ, {}, clear=True):
            for limits, reason in (({}, "reason"), ({"teams": 4}, ""), ({"teams": 2}, "reason"),
                                   ({"teams": True}, "reason"), ({"teams": 3}, "reason")):
                with self.assertRaises(ValueError):
                    budget.extend(self.file, limits=limits, reason=reason, codex_home=self.codex)



if __name__ == "__main__":
    unittest.main()
