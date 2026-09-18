from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import launcher


class LauncherTests(unittest.TestCase):
    def test_a_diagnostics_and_mailbox_operations_are_not_launches(self):
        for args in (["--version"], ["doctor", "conflicts"], ["team", "api", "mailbox-list"],
                     ["team", "status", "test"], ["team", "shutdown", "test"]):
            with self.subTest(args=args):
                self.assertFalse(launcher.is_launch(args))

    def test_a_startup_and_worker_spawn_are_guarded(self):
        for args in ([], ["launch"], ["--effort", "high"], ["team", "2:codex", "task"],
                     ["team", "resume", "test"]):
            with self.subTest(args=args):
                self.assertTrue(launcher.is_launch(args))

    def test_detached_pair_panes_still_block_a(self):
        pane = launcher.release.Pane("omc-pair-test", "%1", 123, False, "claude", "/tmp")
        snapshot = launcher.release.RuntimeSnapshot((), (pane,))
        self.assertTrue(launcher.pair_blockers(snapshot))

    def test_orphan_b_runtime_still_blocks_a(self):
        process = launcher.release.Process(123, 1, "node /home/test/.local/share/omc-pair/candidate/bridge/runtime-cli.cjs")
        self.assertTrue(launcher.pair_blockers(launcher.release.RuntimeSnapshot((process,), ())))

    def test_a_refuses_live_b_without_starting_anything(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(launcher, "STATE", Path(directory)), \
             mock.patch.object(launcher.release, "inspect_runtime"), \
             mock.patch.object(launcher, "pair_blockers", return_value=["B still active"]), \
             mock.patch.object(launcher.subprocess, "run") as run, \
             mock.patch.dict(launcher.os.environ, {"OMC_PAIR_ACTIVE": ""}):
            with self.assertRaisesRegex(ValueError, "Finish B"):
                launcher.baseline([])
            run.assert_not_called()

    def test_b_refuses_existing_work_without_launch_or_mutation(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(launcher, "STATE", Path(directory)), \
             mock.patch.object(launcher.release, "inspect_runtime"), \
             mock.patch.object(launcher, "blockers_for_b", return_value=["existing A"]), \
             mock.patch.object(launcher.subprocess, "run") as run, \
             mock.patch.dict(launcher.os.environ, {"CLAUDECODE": "", "OMC_TEAM_WORKER": ""}):
            with self.assertRaisesRegex(ValueError, "B was not started"):
                launcher.launch_b([])
            run.assert_not_called()

    def test_b_disallows_resume_and_permission_overrides(self):
        for args in (["--resume", "session"], ["-c"], ["--dangerously-skip-permissions"],
                     ["--permission-mode=auto"], ["--model", "another-model"]):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "Do not resume A"):
                launcher.launch_b(args)

    def test_b_rejects_candidate_tampering_and_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bundle.js").write_text("original")
            manifest = {
                "root": directory, "files": {"bundle.js": hashlib.sha256(b"original").hexdigest()},
                "coordinator_sha256": hashlib.sha256(Path(launcher.__file__).with_name("coordinator.txt").read_bytes()).hexdigest(),
            }
            launcher.verify_candidate(manifest)
            (root / "bundle.js").write_text("changed")
            with self.assertRaisesRegex(ValueError, "changed after validation"):
                launcher.verify_candidate(manifest)
            manifest["files"] = {"../escape": "wrong"}
            with self.assertRaisesRegex(ValueError, "Invalid B manifest"):
                launcher.verify_candidate(manifest)

    def test_baseline_drift_requires_reconciliation_not_lock_acceptance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = root / "baseline.js"
            baseline.write_text("before")
            manifest = {
                "root": directory, "files": {},
                "baseline_files": {str(baseline): hashlib.sha256(b"before").hexdigest()},
                "coordinator_sha256": hashlib.sha256(Path(launcher.__file__).with_name("coordinator.txt").read_bytes()).hexdigest(),
            }
            launcher.verify_candidate(manifest)
            baseline.write_text("after")
            with self.assertRaisesRegex(ValueError, "A changed since B was staged"):
                launcher.verify_candidate(manifest)

    def test_correlation_and_lease_rules_are_in_coordinator_instructions(self):
        text = Path(launcher.__file__).with_name("coordinator.txt").read_text()
        for required in ("reply_to", "claim_version", "decision_ack", "15–30 seconds",
                         "leased_until", "do not renew", "get-summary is not sufficient",
                         "independent final review", "per-tool gate"):
            with self.subTest(required=required):
                self.assertIn(required, text)


if __name__ == "__main__":
    unittest.main()
