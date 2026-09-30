from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import throttle

NOW = datetime(2026, 9, 18, 4, 0, tzinfo=timezone.utc)


def iso(delta: timedelta) -> str:
    return (NOW + delta).isoformat().replace("+00:00", "Z")


class ThrottleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "team-a"
        for sub in ("mailbox", "tasks", "workers/worker-1"):
            (self.root / sub).mkdir(parents=True)
        (self.root / "config.json").write_text(json.dumps({
            "name": "team-a", "tmux_session": "omc-pair-x:0", "leader_pane_id": "%1",
            "workers": [{"name": "worker-1", "pane_id": "%2"}],
        }))

    def tearDown(self):
        self.tmp.cleanup()

    def mail(self, box: str, messages: list[dict]) -> None:
        (self.root / "mailbox" / f"{box}.json").write_text(json.dumps({"worker": box, "messages": messages}))

    def task(self, task_id: str, status: str, lease: timedelta | None) -> None:
        task = {"id": task_id, "subject": "s", "status": status, "owner": "worker-1", "version": 2}
        if lease is not None:
            task["claim"] = {"owner": "worker-1", "token": "t", "leased_until": iso(lease)}
        (self.root / "tasks" / f"task-{task_id}.json").write_text(json.dumps(task))

    def consult(self, age: timedelta, message_id: str = "req-1", kind: str = "consult") -> dict:
        return {"message_id": message_id, "from_worker": "worker-1", "to_worker": "leader-fixed",
                "created_at": iso(-age), "body": json.dumps({"kind": kind, "task_id": "3", "step_id": "s1", "claim_version": 2})}

    def test_unanswered_consult_past_ten_minutes_pings_leader(self):
        self.task("3", "in_progress", timedelta(minutes=8))
        self.mail("leader-fixed", [self.consult(timedelta(minutes=11))])
        kinds = [f.kind for f in throttle.evaluate(self.root, NOW)]
        self.assertEqual(kinds, ["leader_pending"])

    def test_recent_consult_is_left_alone(self):
        self.task("3", "in_progress", timedelta(minutes=12))
        self.mail("leader-fixed", [self.consult(timedelta(minutes=4))])
        self.assertEqual(throttle.evaluate(self.root, NOW), [])

    def test_correlated_decision_clears_the_pending_request(self):
        self.task("3", "in_progress", timedelta(minutes=8))
        self.mail("leader-fixed", [self.consult(timedelta(minutes=30))])
        self.mail("worker-1", [{"message_id": "dec-1", "from_worker": "leader-fixed", "to_worker": "worker-1",
                                "created_at": iso(-timedelta(minutes=25)),
                                "body": json.dumps({"kind": "decision", "reply_to": "req-1", "decision": "continue"})}])
        self.assertEqual(throttle.evaluate(self.root, NOW), [])

    def test_uncorrelated_leader_text_does_not_count_as_a_decision(self):
        self.task("3", "in_progress", timedelta(minutes=8))
        self.mail("leader-fixed", [self.consult(timedelta(minutes=30))])
        self.mail("worker-1", [{"message_id": "x", "from_worker": "leader-fixed", "to_worker": "worker-1",
                                "created_at": iso(-timedelta(minutes=1)), "body": "keep going"}])
        self.assertEqual([f.kind for f in throttle.evaluate(self.root, NOW)], ["leader_pending"])

    def test_lease_near_expiry_with_pending_request_escalates_even_if_recent(self):
        self.task("3", "in_progress", timedelta(minutes=2))
        self.mail("leader-fixed", [self.consult(timedelta(minutes=3), kind="step_ready")])
        findings = throttle.evaluate(self.root, NOW)
        self.assertEqual([f.kind for f in findings], ["lease_warning"])
        self.assertEqual(findings[0].recipient, "leader-fixed")

    def test_completed_task_supersedes_stale_request(self):
        self.task("3", "completed", None)
        self.mail("leader-fixed", [self.consult(timedelta(minutes=40))])
        self.assertEqual(throttle.evaluate(self.root, NOW), [])

    def test_quiet_working_worker_is_pinged_but_blocked_worker_is_not(self):
        self.task("3", "in_progress", timedelta(minutes=10))
        self.mail("leader-fixed", [{"message_id": "p", "from_worker": "worker-1", "to_worker": "leader-fixed",
                                    "created_at": iso(-timedelta(minutes=26)),
                                    "body": json.dumps({"kind": "progress", "task_id": "3"})}])
        (self.root / "workers/worker-1/status.json").write_text(json.dumps(
            {"state": "working", "current_task_id": "3", "updated_at": iso(-timedelta(minutes=26))}))
        findings = throttle.evaluate(self.root, NOW)
        self.assertEqual([(f.kind, f.recipient) for f in findings], [("worker_quiet", "worker-1")])
        (self.root / "workers/worker-1/status.json").write_text(json.dumps(
            {"state": "blocked", "reason": "awaiting_leader_decision", "current_task_id": "3", "updated_at": iso(-timedelta(minutes=26))}))
        self.assertEqual(throttle.evaluate(self.root, NOW), [])

    def test_ledger_distinguishes_lead_ack_hold_and_uncertain_transition(self):
        base = {"work_id": "fix", "revision": 4, "attempt": 1, "updated_at": iso(-timedelta(minutes=30)),
                "binding": {"worker": "worker-1", "task": "3"},
                "request": {"at": iso(-timedelta(minutes=20))}, "decision": {"at": iso(-timedelta(minutes=10))}}
        for phase, reason in (("awaiting_lead", "awaiting_lead"), ("awaiting_ack", "awaiting_ack"),
                              ("held", "held"), ("working", "progress_unknown")):
            result = throttle.evaluate_steps(self.root, NOW, [{**base, "phase": phase}])
            self.assertEqual(result[0].detail["reason"], reason)
        pending = {**base, "phase": "working", "pending": {"operation": "claim-task"}}
        self.assertEqual(throttle.evaluate_steps(self.root, NOW, [pending])[0].detail["reason"], "transition_pending")

    def test_live_announced_command_is_not_called_stalled(self):
        from unittest import mock
        step = {"work_id": "fix", "revision": 2, "attempt": 1, "phase": "working", "updated_at": iso(-timedelta(minutes=30)),
                "binding": {"worker": "worker-1", "task": "3"},
                "activity": {"pid": 123, "started": "same", "expected_until": iso(timedelta(minutes=2))}}
        with mock.patch.object(throttle, "process_identity", return_value="same"):
            self.assertEqual(throttle.evaluate_steps(self.root, NOW, [step]), [])
            step["activity"]["expected_until"] = iso(-timedelta(minutes=1))
            self.assertEqual(throttle.evaluate_steps(self.root, NOW, [step])[0].detail["reason"], "command_overdue")

    def test_lead_alive_ignores_own_window_and_dead_panes(self):
        from unittest import mock
        def fake(stdout, rc=0):
            return mock.Mock(returncode=rc, stdout=stdout)
        with mock.patch.object(throttle.subprocess, "run", return_value=fake("0\t0\nthrottle\t0\n")):
            self.assertTrue(throttle.lead_alive("s"))
        with mock.patch.object(throttle.subprocess, "run", return_value=fake("throttle\t0\n")):
            self.assertFalse(throttle.lead_alive("s"), "only the throttle's own window left: lead is gone")
        with mock.patch.object(throttle.subprocess, "run", return_value=fake("0\t1\nthrottle\t0\n")):
            self.assertFalse(throttle.lead_alive("s"), "dead lead pane does not count")
        with mock.patch.object(throttle.subprocess, "run", return_value=fake("", rc=1)):
            self.assertFalse(throttle.lead_alive("s"))

    def test_session_scoping_and_rendered_message_shape(self):
        self.assertTrue(throttle.team_belongs_to_session(self.root, "omc-pair-x"))
        self.assertFalse(throttle.team_belongs_to_session(self.root, "omc-pair-y"))
        self.task("3", "in_progress", timedelta(minutes=8))
        self.mail("leader-fixed", [self.consult(timedelta(minutes=11))])
        body = json.loads(throttle.render(throttle.evaluate(self.root, NOW)[0]))
        self.assertEqual(body["kind"], "throttle_checkin")
        self.assertEqual(body["trigger"], "leader_pending")
        self.assertEqual(body["request_message_id"], "req-1")
        self.assertIn("recorded budget", body["text"])

    def test_linked_baseline_teams_are_discovered_from_session_ledger_index(self):
        project = Path(self.tmp.name) / "project"
        base = project / ".omc/baselines/review-1"
        team = base / ".omc/state/team/review-team"
        team.mkdir(parents=True)
        (team / "config.json").write_text(json.dumps({"tmux_session": "omc-pair-x:0"}))
        foreign = base / ".omc/state/team/other-session"
        foreign.mkdir(parents=True)
        (foreign / "config.json").write_text(json.dumps({"tmux_session": "omc-pair-y:0"}))
        index = project / "ledgers.jsonl"
        index.write_text(json.dumps(str(base / ".omc/state/pair-ledger")) + "\n")
        roots = throttle.team_roots(project / ".omc/state/team", index, "omc-pair-x")
        self.assertEqual(roots, [team.resolve()])

    def test_completed_team_needs_native_and_ledger_terminal_proof(self):
        config = json.loads((self.root / "config.json").read_text())
        config["lifecycle_state"] = "running"
        (self.root / "config.json").write_text(json.dumps(config))
        self.task("1", "completed", None)
        task_file = self.root / "tasks/task-1.json"
        task = json.loads(task_file.read_text())
        task["completed_at"] = iso(-timedelta(minutes=3))
        task_file.write_text(json.dumps(task))
        step = {"phase": "completed", "binding": {"team": "team-a", "task": "1"}}
        with mock.patch.object(throttle, "ledger_steps", return_value=[step]):
            self.assertTrue(throttle.completed_team_ready(self.root, NOW))
            task["completed_at"] = iso(-timedelta(seconds=30))
            task_file.write_text(json.dumps(task))
            self.assertFalse(throttle.completed_team_ready(self.root, NOW))
            self.assertTrue(throttle.completed_team_ready(self.root, NOW, grace=timedelta(0)))
            task["status"] = "in_progress"
            task_file.write_text(json.dumps(task))
            self.assertFalse(throttle.completed_team_ready(self.root, NOW, grace=timedelta(0)))
            task["status"] = "completed"
            task_file.write_text(json.dumps(task))
        with mock.patch.object(throttle, "ledger_steps", return_value=[{**step, "phase": "held"}]):
            self.assertFalse(throttle.completed_team_ready(self.root, NOW, grace=timedelta(0)))

    def test_terminal_shutdown_uses_native_gate_from_exact_baseline(self):
        project = Path(self.tmp.name) / "project"
        team = project / ".omc/state/team/terminal-team"
        team.mkdir(parents=True)
        (team / "config.json").write_text(json.dumps({"lifecycle_state": "running"}))
        logs = []
        ok_status = mock.Mock(returncode=0, stdout="team=terminal-team phase=completed\nleader_next_action=shutdown\n", stderr="")
        preserved = mock.Mock(returncode=1, stdout="", stderr="Team shutdown preserved: worktrees_preserved")
        with mock.patch.object(throttle.subprocess, "run", side_effect=[ok_status, preserved]) as run:
            throttle.shutdown_completed(Path("/runtime"), team, logs.append)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[1].args[0], ["/runtime", "team", "shutdown", "terminal-team"])
        self.assertEqual(run.call_args_list[1].kwargs["cwd"], project)
        self.assertIn("worktrees_preserved", logs[0]["output"])
        with mock.patch.object(throttle.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="phase=working", stderr="")) as run:
            throttle.shutdown_completed(Path("/runtime"), team, logs.append)
        self.assertEqual(run.call_count, 1)

    def budget_view(self, **changes):
        return {"session": "omc-pair-x", "limits": {"raw_tokens": 5_000_000, "host_raw_tokens": 20_000_000},
                "raw_tokens": 5_100_000, "max_raw_tokens": 5_000_000,
                "host_seven_day_raw_tokens": 5_100_000, "max_host_seven_day_raw_tokens": 20_000_000,
                "stop_reasons": ["session_raw_tokens"], "hard_limit_reached": True,
                "lead_review_due": True, "lead_review_required": False, "reviewed_through_raw_tokens": 0, **changes}

    def test_budget_never_wakes_completed_idle_or_blocked_workers(self):
        self.task("3", "completed", None)
        self.assertEqual(throttle.budget_findings(self.root, self.budget_view()), [])
        self.task("3", "in_progress", timedelta(minutes=8))
        for state in ("idle", "blocked", "completed"):
            (self.root / "workers/worker-1/status.json").write_text(json.dumps({"state": state}))
            findings = throttle.budget_findings(self.root, self.budget_view())
            self.assertEqual([f.recipient for f in findings], ["leader-fixed"])

    def test_budget_stop_key_does_not_change_as_spending_grows(self):
        self.task("3", "in_progress", timedelta(minutes=8))
        original = throttle.budget_findings(self.root, self.budget_view())
        later = throttle.budget_findings(self.root, self.budget_view(raw_tokens=7_100_000))
        self.assertEqual([f.key for f in original], [f.key for f in later])
        self.assertEqual([f.recipient for f in original], ["leader-fixed", "worker-1"])
        log = Path(self.tmp.name) / "throttle.jsonl"
        log.write_text("\n".join(json.dumps({"event": "sent", "trigger": f.kind, "team": f.team,
                                            "to": f.recipient, "key": f.key, "ok": True})
                                 for f in original) + "\n")
        self.assertEqual(throttle.sent_notice_ids(log),
                         {throttle.notice_id(f.kind, f.team, f.recipient, f.key) for f in later})

    def test_budget_review_notices_rearm_only_after_recorded_decision(self):
        self.task("3", "in_progress", timedelta(minutes=8))
        first = throttle.budget_findings(self.root, self.budget_view(hard_limit_reached=False))
        grown = throttle.budget_findings(self.root, self.budget_view(hard_limit_reached=False, raw_tokens=6_000_000))
        reviewed = throttle.budget_findings(self.root, self.budget_view(hard_limit_reached=False, reviewed_through_raw_tokens=5_000_000))
        self.assertEqual(first[0].key, grown[0].key)
        self.assertNotEqual(first[0].key, reviewed[0].key)
        self.assertEqual([f.recipient for f in first], ["leader-fixed"])

    def test_failed_budget_send_is_retryable_after_monitor_restart(self):
        log = Path(self.tmp.name) / "throttle.jsonl"
        log.write_text(json.dumps({"event": "sent", "trigger": "budget_stop", "key": "retry", "ok": False}))
        self.assertEqual(throttle.sent_notice_ids(log), set())

    def held_step(self):
        return {"work_id": "desk", "phase": "held", "revision": 14, "attempt": 2,
                "updated_at": iso(-timedelta(hours=2)),
                "binding": {"worker": "worker-1", "task": "3", "team": "team-a"}}

    def stop_team(self):
        path = self.root / "config.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "lifecycle_state": "stopped"}))

    def test_stopped_team_ignores_stale_hold_lease_mailbox_and_budget(self):
        self.stop_team()
        self.task("3", "in_progress", -timedelta(hours=1))
        self.mail("leader-fixed", [self.consult(timedelta(hours=2))])
        with mock.patch.object(throttle, "ledger_steps", return_value=[self.held_step()]):
            self.assertEqual(throttle.evaluate(self.root, NOW), [])
        self.assertEqual(throttle.budget_findings(self.root, self.budget_view()), [])

    def test_stopped_team_still_reports_uncertain_native_transition(self):
        self.stop_team()
        self.task("3", "in_progress", -timedelta(hours=1))
        step = {**self.held_step(), "pending": {"operation": "claim-task"}}
        with mock.patch.object(throttle, "ledger_steps", return_value=[step]):
            findings = throttle.evaluate(self.root, NOW)
        self.assertEqual([f.detail["reason"] for f in findings], ["transition_pending"])

    def test_hold_does_not_emit_expired_lease_alarm(self):
        self.task("3", "in_progress", -timedelta(hours=1))
        findings = throttle.evaluate_steps(self.root, NOW, [self.held_step()])
        self.assertEqual([f.detail["reason"] for f in findings], ["held"])

    def test_successful_notice_is_once_per_issue_even_after_restart(self):
        finding = throttle.evaluate_steps(self.root, NOW, [self.held_step()])[0]
        history = throttle.NoticeHistory(set())
        log = Path(self.tmp.name) / "notices.jsonl"
        def persist(*args):
            log.write_text(json.dumps({"event": "sent", "ok": True, "trigger": finding.kind,
                                       "team": finding.team, "to": finding.recipient, "key": finding.key}))
            return True
        with mock.patch.object(throttle, "send", side_effect=persist) as send:
            history.deliver(Path("/runtime"), self.root, finding, NOW, lambda r: None)
            history.deliver(Path("/runtime"), self.root, finding, NOW + timedelta(hours=1), lambda r: None)
            restarted = throttle.NoticeHistory(throttle.sent_notice_ids(log))
            restarted.deliver(Path("/runtime"), self.root, finding, NOW + timedelta(days=1), lambda r: None)
        self.assertEqual(send.call_count, 1)
        changed = throttle.evaluate_steps(self.root, NOW, [{**self.held_step(), "revision": 15}])[0]
        self.assertTrue(restarted.due(changed, NOW))

    def test_failed_delivery_retries_with_backoff(self):
        finding = throttle.evaluate_steps(self.root, NOW, [self.held_step()])[0]
        history = throttle.NoticeHistory(set())
        with mock.patch.object(throttle, "send", side_effect=[False, True]) as send:
            history.deliver(Path("/runtime"), self.root, finding, NOW, lambda r: None)
            self.assertFalse(history.due(finding, NOW + timedelta(seconds=30)))
            history.deliver(Path("/runtime"), self.root, finding, NOW + timedelta(minutes=5), lambda r: None)
            self.assertFalse(history.due(finding, NOW + timedelta(hours=1)))
        self.assertEqual(send.call_count, 2)

    def test_lease_warning_and_expiry_are_distinct_changes(self):
        self.task("3", "in_progress", timedelta(minutes=2))
        step = {**self.held_step(), "phase": "claimed", "updated_at": iso(timedelta(0))}
        warning = throttle.evaluate_steps(self.root, NOW, [step])[0]
        expired = throttle.evaluate_steps(self.root, NOW + timedelta(minutes=3), [step])[0]
        self.assertEqual(warning.detail["reason"], "claim_expiring")
        self.assertEqual(expired.detail["reason"], "claim_expired")
        self.assertNotEqual(warning.key, expired.key)

    def test_old_successful_lease_record_is_not_replayed_after_upgrade(self):
        self.task("3", "in_progress", -timedelta(hours=1))
        step = {**self.held_step(), "phase": "claimed", "updated_at": iso(timedelta(0))}
        finding = throttle.evaluate_steps(self.root, NOW, [step])[0]
        log = Path(self.tmp.name) / "notices.jsonl"
        log.write_text(json.dumps({"event": "sent", "ok": True, "trigger": finding.kind,
                                  "team": finding.team, "to": finding.recipient,
                                  "key": finding.key.rsplit(":", 1)[0], "at": NOW.isoformat()}))
        self.assertFalse(throttle.NoticeHistory(throttle.sent_notice_ids(log)).due(finding, NOW))

    def test_same_work_id_in_different_teams_does_not_hide_notice(self):
        self.assertNotEqual(throttle.notice_id("step_attention", "team-a", "leader-fixed", "same"),
                            throttle.notice_id("step_attention", "team-b", "leader-fixed", "same"))
        self.assertEqual(throttle.notice_id("budget_stop", "team-a", "leader-fixed", "same"),
                         throttle.notice_id("budget_stop", "team-b", "leader-fixed", "same"))


if __name__ == "__main__":
    unittest.main()
