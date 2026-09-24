"""Budgets use actual per-response Codex records and survive repeated dispatch."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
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

    def test_usage_requires_lead_decision_before_more_dispatch(self):
        budget.run(self.file, "reserve", team="first", workers=2, codex_home=self.codex)
        self.add_usage()
        view = budget.run(self.file, "status", codex_home=self.codex)
        self.assertEqual((view["raw_tokens"], view["calls"], view["worker_sessions"]), (1_100_000, 1, 1))
        self.assertTrue(view["lead_review_required"])
        with self.assertRaisesRegex(ValueError, "lead review required"):
            budget.run(self.file, "reserve", team="second", workers=1, codex_home=self.codex)
        budget.run(self.file, "decide", evidence="Reviewed output and rejected repeated approach",
                   next_action="Try the discriminating fixture", codex_home=self.codex)
        self.assertFalse(budget.run(self.file, "reserve", team="second", workers=1,
                                    codex_home=self.codex)["lead_review_required"])

    def test_hard_caps_cannot_be_reset_by_decision(self):
        budget.run(self.file, "reserve", team="first", workers=2, codex_home=self.codex)
        self.add_usage(count=5_000_001)
        budget.run(self.file, "decide", evidence="Reviewed", next_action="continue", codex_home=self.codex)
        self.assertTrue(budget.run(self.file, "status", codex_home=self.codex)["hard_limit_reached"])
        with self.assertRaisesRegex(ValueError, "exhausted"):
            budget.run(self.file, "reserve", team="second", workers=1, codex_home=self.codex)
        self.assertTrue(cage.budget_lifecycle_command({"tool_name": "Bash", "tool_input":
            {"command": "/tmp/omc-pair-runtime step request --input '{}'"}}))
        self.assertFalse(cage.budget_lifecycle_command({"tool_name": "apply_patch", "tool_input": {}}))

    def test_launch_count_and_fanout_are_enforced(self):
        with self.assertRaisesRegex(ValueError, "at most 2"):
            budget.run(self.file, "reserve", team="too-many", workers=3, codex_home=self.codex)
        for team in ("one", "two", "three"):
            budget.run(self.file, "reserve", team=team, workers=1, codex_home=self.codex)
        with self.assertRaisesRegex(ValueError, "exhausted"):
            budget.run(self.file, "reserve", team="four", workers=1, codex_home=self.codex)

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
        with self.assertRaisesRegex(ValueError, "worker launch budget exhausted"):
            budget.run(self.file, "reserve-worker", team="second", worker="worker-1", codex_home=self.codex)

    def test_host_seven_day_cap_spans_sessions(self):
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
        with self.assertRaisesRegex(ValueError, "exhausted"):
            budget.run(self.file, "reserve", team="new", workers=1, codex_home=self.codex)


if __name__ == "__main__":
    unittest.main()
