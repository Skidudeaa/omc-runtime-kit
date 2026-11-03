from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "runtime/release_manager.py"
SPEC = importlib.util.spec_from_file_location("omc_release_manager_tests", MODULE_PATH)
assert SPEC is not None and SPEC.loader is not None
release = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = release
SPEC.loader.exec_module(release)


class RuntimeInspectionTests(unittest.TestCase):
    def test_tmux_timeout_refuses_inspection_without_touching_sessions(self):
        ps = subprocess.CompletedProcess([], 0, stdout="123 1 tmux: server\n", stderr="")
        for socket in (None, "/tmp/omc-test.sock"):
            with self.subTest(socket=socket), \
                 patch.dict(os.environ, {"TMUX": socket + ",123,0" if socket else ""}), \
                 patch.object(release.shutil, "which", return_value="/usr/bin/tmux"), \
                 patch.object(release.Path, "exists", return_value=False), \
                 patch.object(release.subprocess, "run", side_effect=[
                     ps, subprocess.TimeoutExpired(["tmux", "list-panes"], 10)]) as run:
                with self.assertRaisesRegex(release.ReleaseError, "tmux server did not respond") as failed:
                    release.inspect_runtime()
                self.assertIn(socket or "default socket", str(failed.exception))
                self.assertIn("No sessions were stopped", str(failed.exception))
                self.assertEqual(run.call_count, 2)
                self.assertEqual(run.call_args.kwargs["stdin"], subprocess.DEVNULL)
                self.assertEqual(run.call_args.args[0][1], "list-panes")


class ReleaseManagerTests(unittest.TestCase):
    def test_checker_failure_preserves_only_allowlisted_diagnostics(self) -> None:
        from unittest import mock
        import subprocess
        reply = subprocess.CompletedProcess([], 1, stdout=b"", stderr=b"private debug output\nFAIL process identity mismatch\n")
        with mock.patch.object(release.subprocess, "run", return_value=reply):
            with self.assertRaisesRegex(release.ReleaseError, "FAIL process identity mismatch") as failed:
                self.manager._run_checker("propose", self.project, None, "test")
        self.assertNotIn("private debug", str(failed.exception))

    def setUp(self) -> None:
        test_root = MODULE_PATH.parents[1] / ".state/test-release-manager"
        test_root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=test_root)
        self.root = Path(self.temp.name)
        self.stage = self.root / "release"
        self.stage.mkdir()
        self.layout = release.Layout.for_tests(self.root / "installation")
        self.project = self.root / "project"
        self.project.mkdir()
        self.write(self.layout.npm / "package.json", release.encoded({"name": "oh-my-claude-sisyphus", "version": "5.4.0"}))
        self.write(self.layout.plugin / ".claude-plugin/plugin.json", release.encoded({"version": "5.4.0"}))
        self.npm_file = self.layout.npm / "dist/team/example.js"
        self.wrapper = self.layout.home / ".local/bin/codex"
        self.profile = self.layout.home / ".codex/omc-worker.config.toml"
        self.write(self.npm_file, b"old implementation\n", 0o644)
        self.write(self.wrapper, b"old wrapper\n", 0o755)
        self.write(self.layout.checker, b"old checker\n", 0o755)
        self.write(self.layout.lock, release.encoded(self.observed()), 0o600)
        self.write(self.stage / "payload/checker", b"new checker with transaction guard\n", 0o755)
        self.write(self.stage / "payload/module", b"new implementation\n", 0o644)
        self.write(self.stage / "payload/wrapper", b"new wrapper\n", 0o755)
        self.write(self.stage / "payload/profile", b'model = "gpt-6-astra"\n', 0o600)
        self.write(self.stage / "payload/helper", b"supporting immutable helper\n", 0o644)
        candidate = {"omc_version": "5.4.0", "files": {
            "module": release.sha256((self.stage / "payload/module").read_bytes()),
            "wrapper": release.sha256((self.stage / "payload/wrapper").read_bytes()),
            "checker": release.sha256((self.stage / "payload/checker").read_bytes()),
            "profile": release.sha256((self.stage / "payload/profile").read_bytes()),
        }}
        self.write(self.stage / "payload/lock.json", release.encoded(candidate), 0o600)
        self.manifest = self.stage / "release-manifest.json"
        self.manifest_data = {"schemaVersion": 1, "releaseId": "test-release", "omcVersion": "5.4.0", "artifacts": [
            {"source": "payload/module", "target": "npm", "path": "dist/team/example.js", "mode": 0o644},
            {"source": "payload/profile", "target": "profile:omc-worker", "mode": 0o600},
            {"source": "payload/wrapper", "target": "codex-wrapper", "mode": 0o755},
            {"source": "payload/checker", "target": "omc-check", "mode": 0o755},
            {"source": "payload/lock.json", "target": "runtime-lock", "mode": 0o600},
        ], "assets": ["payload/helper"]}
        self.save_manifest()
        self.snapshot = release.RuntimeSnapshot((), ())
        self.calls: list[str] = []
        self.fail_after_accept = False
        self.wrong_proposal = False
        self.manager = self.new_manager()
        # A stable lock inode is coordination metadata, not a release artifact.
        with release.maintenance_lock(self.layout.marker):
            pass

    def test_inflight_launch_blocks_activation_without_a_live_provider_yet(self) -> None:
        digest = self.prepare()
        before = self.installed()
        with release.maintenance_lock(self.layout.marker, shared=True):
            with self.assertRaises(BlockingIOError):
                self.manager.activate(digest)
        self.assertEqual(self.installed(), before)
        self.assertFalse(self.layout.marker.exists())

    def tearDown(self) -> None:
        self.temp.cleanup()

    @staticmethod
    def write(path: Path, data: bytes, mode: int = 0o644) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.chmod(mode)

    def save_manifest(self) -> None:
        self.manifest.write_bytes(release.encoded(self.manifest_data))

    def observed(self) -> dict[str, object]:
        return {"omc_version": "5.4.0", "files": {
            "module": release.sha256(self.npm_file.read_bytes()),
            "wrapper": release.sha256(self.wrapper.read_bytes()),
            "checker": release.sha256(self.layout.checker.read_bytes()),
            "profile": release.sha256(self.profile.read_bytes()) if self.profile.exists() else None,
        }}

    def checker(self, action: str, project: Path, candidate: Path | None, nonce: str) -> bytes:
        self.assertEqual(project, self.project)
        if nonce:
            self.assertEqual(release.object_at(self.layout.marker)["nonce"], nonce)
        self.calls.append(action)
        observed = self.observed()
        if action == "propose":
            return release.encoded({**observed, "unexpected": True} if self.wrong_proposal else observed)
        if action == "accept":
            assert candidate is not None
            self.assertEqual(release.object_at(candidate), observed)
            release.atomic_file(self.layout.lock, release.encoded(observed), 0o600)
            if self.fail_after_accept:
                self.fail_after_accept = False
                raise release.ReleaseError("simulated checker exit after accepting lock")
        else:
            self.assertEqual(release.object_at(self.layout.lock), observed)
        return b"checked\n"

    def new_manager(self, inspector: object | None = None) -> object:
        return release.ReleaseManager(self.stage, _test_layout=self.layout,
                                      _test_inspector=inspector or (lambda: self.snapshot), _test_checker=self.checker)

    def prepare(self) -> str:
        return self.manager.prepare(self.manifest, self.project)["planDigest"]

    def installed(self) -> dict[str, tuple[bytes, int]]:
        root = self.root / "installation"
        return {str(path.relative_to(root)): (path.read_bytes(), stat.S_IMODE(path.stat().st_mode))
                for path in root.rglob("*") if path.is_file()}

    @staticmethod
    def live_snapshot() -> object:
        return release.RuntimeSnapshot((release.Process(12345, 1, "claude"),),
                                       (release.Pane("omc-steward", "%1", 12345, False, "claude", "/repo"),))

    def test_prepare_plan_check_and_guard_refusal_preserve_live_installation(self) -> None:
        self.snapshot = self.live_snapshot()
        before = self.installed()
        digest = self.prepare()
        self.assertEqual(self.manager.plan()["planDigest"], digest)
        result = self.manager.check()
        self.assertTrue(result["ok"])
        self.assertFalse(result["activationAllowed"])
        with self.assertRaisesRegex(release.ReleaseError, "refused"):
            self.manager.activate(digest)
        self.assertEqual(self.installed(), before)
        self.assertFalse(self.layout.marker.exists())
        self.assertFalse(self.manager.receipt_path.exists())

    def test_activation_and_rollback_restore_exact_bytes_and_modes(self) -> None:
        before = self.installed()
        digest = self.prepare()
        self.assertEqual(self.manager.activate(digest)["state"], "active")
        self.assertEqual(self.wrapper.read_bytes(), b"new wrapper\n")
        self.assertEqual(stat.S_IMODE(self.profile.stat().st_mode), 0o600)
        self.assertTrue(self.manager.check()["activationAllowed"])
        self.assertEqual(self.manager.rollback(digest)["state"], "rolled-back")
        self.assertEqual(self.installed(), before)
        self.assertFalse(self.layout.marker.exists())
        self.assertEqual(self.calls.count("propose"), 2)
        self.assertEqual(self.calls.count("accept"), 2)
        audit = [json.loads(line) for line in self.manager.audit_path.read_text().splitlines()]
        self.assertTrue(any(item.get("operation") == "rollback" and item.get("ok") for item in audit))

    def test_registered_real_process_blocks_even_with_ancient_heartbeat(self) -> None:
        worker = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            root = self.project / ".omc/state/team/demo"
            self.write(root / "config.json", release.encoded({"workers": [{"name": "worker-1", "pid": worker.pid}]}))
            self.write(root / "workers/worker-1/heartbeat.json", release.encoded({"pid": worker.pid, "last_turn_at": "2001-01-01T00:00:00Z"}))
            self.snapshot = release.RuntimeSnapshot((release.Process(worker.pid, os.getpid(), "codex --model gpt-6-astra"),), ())
            digest = self.prepare()
            before = self.installed()
            self.assertIsNone(worker.poll())
            with self.assertRaisesRegex(release.ReleaseError, "Live registered worker"):
                self.manager.activate(digest)
            self.assertEqual(self.installed(), before)
        finally:
            worker.terminate()
            worker.wait(timeout=5)

    def test_unresolved_startup_blocks_until_matching_terminal_evidence(self) -> None:
        root = self.project / ".omc/state/team/demo"
        self.write(root / "config.json", release.encoded({"workers": [{"name": "worker-1"}]}))
        identity = {"schema_version": 1, "attempt_id": "attempt-1", "nonce": "nonce-1", "team_name": "demo", "worker_name": "worker-1",
                    "pane_id": "%1", "provider": "codex", "created_at": "2026-09-17T00:00:00Z"}
        self.write(root / "workers/worker-1/launch-attempts/current.json", release.encoded(identity))
        digest = self.prepare()
        with self.assertRaisesRegex(release.ReleaseError, "Unresolved team startup"):
            self.manager.activate(digest)
        self.write(root / "workers/worker-1/launch-attempts/attempt-1/provider-started.json.terminal", release.encoded({
            **identity, "kind": "worker_launch_provider_terminal", "cleanup_verified": True, "outcome": "exit",
            "pid": 987654, "process_start_identity": "12345", "process_group_id": 987654,
        }))
        self.assertTrue(self.manager.check()["activationAllowed"])

    def test_forced_shutdown_proof_matches_started_process_and_attempt(self) -> None:
        root = self.project / ".omc/state/team/demo"
        self.write(root / "config.json", release.encoded({"workers": [{"name": "worker-1"}]}))
        identity = {"schema_version": 1, "attempt_id": "attempt-1", "nonce": "nonce-1", "team_name": "demo", "worker_name": "worker-1",
                    "pane_id": "%1", "provider": "codex", "created_at": "2026-09-17T00:00:00Z"}
        launch = root / "workers/worker-1/launch-attempts"
        self.write(launch / "current.json", release.encoded(identity))
        started = {**identity, "kind": "worker_launch_provider_started", "pid": 876543, "process_start_identity": "ticks:12345", "process_group_id": 876543}
        self.write(launch / "attempt-1/provider-started.json", release.encoded(started))
        proof_path = launch / "attempt-1/provider-started.json.termination-complete"
        proof = {**started, "kind": "worker_launch_termination_complete", "cleanup_verified": True}
        self.write(proof_path, release.encoded(proof))
        self.prepare()
        self.assertTrue(self.manager.check()["activationAllowed"])
        for key, value in (("pid", 1111), ("process_group_id", 1111), ("process_start_identity", "ticks:999"), ("nonce", "wrong"), ("provider", "claude"), ("cleanup_verified", False)):
            with self.subTest(key=key):
                self.write(proof_path, release.encoded({**proof, key: value}))
                self.assertFalse(self.manager.check()["activationAllowed"])

    def test_quiet_leftover_omc_shell_is_not_live_work_but_unknown_children_are(self) -> None:
        pane = release.Pane("omc-team-old-run", "%72", 64986, False, "zsh", "/old/repo")
        shell = release.Process(64986, 5, "-zsh")
        self.snapshot = release.RuntimeSnapshot((shell,), (pane,))
        self.prepare()
        self.assertTrue(self.manager.check()["activationAllowed"])
        self.snapshot = release.RuntimeSnapshot((shell, release.Process(123456, 64986, "unknown-startup-command")), (pane,))
        self.assertFalse(self.manager.check()["activationAllowed"])
        self.snapshot = release.RuntimeSnapshot((), (pane,))
        self.assertFalse(self.manager.check()["activationAllowed"])

    def test_version_named_claude_in_omc_pane_remains_a_blocker(self) -> None:
        self.snapshot = release.RuntimeSnapshot((release.Process(9999, 5, "/Users/example/.local/share/claude/versions/2.1.274"),),
                                               (release.Pane("omc-work", "%1", 9999, False, "2.1.274", "/repo"),))
        self.prepare()
        self.assertFalse(self.manager.check()["activationAllowed"])

    def test_standalone_agents_do_not_own_omc_runtime(self) -> None:
        for command in ("claude", "codex", "/Users/example/.local/share/claude/versions/2.1.274"):
            pane = release.Pane("ordinary-work", "%1", 9999, False, "claude", str(self.project), command)
            snapshot = release.RuntimeSnapshot((release.Process(9999, 5, command),), (pane,))
            self.assertEqual(release.runtime_blockers(self.layout, self.project, snapshot, team_roots=set()), [])
        snapshot = release.RuntimeSnapshot((release.Process(9999, 5, "node /runtime/bridge/runtime-cli.cjs"),), ())
        self.assertTrue(release.runtime_blockers(self.layout, self.project, snapshot, team_roots=set()))

    def test_failed_runtime_inspection_is_not_permission_to_activate(self) -> None:
        def unavailable() -> object:
            raise OSError("ps unavailable")
        self.manager = self.new_manager(unavailable)
        digest = self.prepare()
        before = self.installed()
        self.assertFalse(self.manager.check()["activationAllowed"])
        with self.assertRaisesRegex(release.ReleaseError, "inspection unavailable"):
            self.manager.activate(digest)
        self.assertEqual(self.installed(), before)

    def test_new_live_session_after_checker_replacement_rolls_back_before_other_files(self) -> None:
        count = 0

        def inspector() -> object:
            nonlocal count
            count += 1
            if count >= 4:
                self.assertEqual(self.npm_file.read_bytes(), b"old implementation\n")
                return self.live_snapshot()
            return release.RuntimeSnapshot((), ())

        self.manager = self.new_manager(inspector)
        digest = self.prepare()
        before = self.installed()
        with self.assertRaisesRegex(release.ReleaseError, "all installation bytes restored"):
            self.manager.activate(digest)
        self.assertGreaterEqual(count, 4)
        self.assertEqual(self.installed(), before)
        self.assertTrue(release.object_at(self.manager.receipt_path)["compensated"])

    def test_replacement_failure_compensates_prior_files_and_new_profile(self) -> None:
        digest = self.prepare()
        before = self.installed()
        original = release.atomic_file
        failed = False

        def fail_once(path: Path, data: bytes, mode: int, created_dirs: list[Path] | None = None) -> None:
            nonlocal failed
            if path == self.wrapper and data == b"new wrapper\n" and not failed:
                failed = True
                raise OSError("simulated replace error")
            original(path, data, mode, created_dirs)

        with patch.object(release, "atomic_file", fail_once):
            with self.assertRaisesRegex(release.ReleaseError, "all installation bytes restored"):
                self.manager.activate(digest)
        self.assertEqual(self.installed(), before)
        self.assertFalse(self.profile.parent.exists())

    def test_wrong_expected_runtime_lock_compensates_without_accepting_it(self) -> None:
        digest = self.prepare()
        before = self.installed()
        self.wrong_proposal = True
        with self.assertRaisesRegex(release.ReleaseError, "differs from the reviewed exact candidate"):
            self.manager.activate(digest)
        self.assertNotIn("accept", self.calls)
        self.assertEqual(self.installed(), before)
        self.assertFalse(self.layout.marker.exists())

    def test_accept_failure_restores_original_lock_through_checker(self) -> None:
        digest = self.prepare()
        before = self.installed()
        self.fail_after_accept = True
        with self.assertRaisesRegex(release.ReleaseError, "all installation bytes restored"):
            self.manager.activate(digest)
        self.assertEqual(self.installed(), before)
        self.assertEqual(self.calls.count("accept"), 2)

    def test_concurrent_third_state_lock_drift_is_preserved_before_acceptance(self) -> None:
        digest = self.prepare()
        original_checker = self.manager.checker
        third_state = release.encoded({"omc_version": "5.4.0", "ownerEdit": "preserve"})

        def edit_lock_during_proposal(action: str, project: Path, candidate: Path | None, nonce: str) -> bytes:
            result = original_checker(action, project, candidate, nonce)
            if action == "propose":
                self.layout.lock.write_bytes(third_state)
            return result

        self.manager.checker = edit_lock_during_proposal
        with self.assertRaisesRegex(release.ReleaseError, "compensation needs review"):
            self.manager.activate(digest)
        self.assertEqual(self.layout.lock.read_bytes(), third_state)
        self.assertNotIn("accept", self.calls)
        self.assertEqual(self.wrapper.read_bytes(), b"old wrapper\n")
        self.assertEqual(release.object_at(self.manager.receipt_path)["state"], "recovery-required")
        self.assertTrue(self.layout.marker.exists())

    def test_rollback_refuses_live_sessions_and_later_user_drift(self) -> None:
        digest = self.prepare()
        self.manager.activate(digest)
        installed = self.installed()
        self.snapshot = self.live_snapshot()
        with self.assertRaisesRegex(release.ReleaseError, "refused"):
            self.manager.rollback(digest)
        self.assertEqual(self.installed(), installed)
        self.snapshot = release.RuntimeSnapshot((), ())
        self.wrapper.write_bytes(b"later user change\n")
        with self.assertRaisesRegex(release.ReleaseError, "drifted"):
            self.manager.rollback(digest)
        self.assertEqual(self.wrapper.read_bytes(), b"later user change\n")

    def test_rollback_failure_restores_active_release_and_lock(self) -> None:
        digest = self.prepare()
        self.manager.activate(digest)
        after = self.installed()
        self.fail_after_accept = True
        with self.assertRaisesRegex(release.ReleaseError, "all installation bytes restored"):
            self.manager.rollback(digest)
        self.assertEqual(self.installed(), after)
        self.assertEqual(release.object_at(self.manager.receipt_path)["state"], "active")

    def test_wrong_digest_staged_drift_and_installed_mode_drift_are_rejected(self) -> None:
        digest = self.prepare()
        before = self.installed()
        with self.assertRaisesRegex(release.ReleaseError, "reviewed digest"):
            self.manager.activate("0" * 64)
        source = self.stage / "payload/module"
        original = source.read_bytes()
        source.write_bytes(b"unreviewed source change")
        with self.assertRaisesRegex(release.ReleaseError, "Staged artifact drifted"):
            self.manager.activate(digest)
        self.assertEqual(self.installed(), before)
        source.write_bytes(original)
        self.wrapper.chmod(0o700)
        with self.assertRaisesRegex(release.ReleaseError, "Installed bytes/mode drifted"):
            self.manager.activate(digest)
        self.assertEqual(stat.S_IMODE(self.wrapper.stat().st_mode), 0o700)

    def test_staged_dependency_drift_invalidates_reviewed_plan(self) -> None:
        digest = self.prepare()
        (self.stage / "payload/helper").write_bytes(b"changed helper")
        with self.assertRaisesRegex(release.ReleaseError, "Staged dependency drifted"):
            self.manager.activate(digest)

    def test_unsupported_targets_and_path_traversal_are_rejected(self) -> None:
        for target, path in (("/etc/passwd", None), ("npm", "../../outside"), ("profile:evil", None), ("codex-wrapper", "extra")):
            with self.subTest(target=target, path=path):
                artifact = {"source": "payload/module", "target": target}
                if path is not None:
                    artifact["path"] = path
                self.manifest_data["artifacts"][0] = artifact
                self.save_manifest()
                with self.assertRaises(release.ReleaseError):
                    self.manager.prepare(self.manifest, self.project)

    def test_symlink_source_and_target_are_rejected(self) -> None:
        source = self.stage / "payload/module"
        source.unlink()
        source.symlink_to(self.npm_file)
        with self.assertRaisesRegex(release.ReleaseError, "Symlink"):
            self.prepare()
        source.unlink()
        source.write_bytes(b"new implementation\n")
        self.wrapper.unlink()
        self.wrapper.symlink_to(self.layout.checker)
        with self.assertRaisesRegex(release.ReleaseError, "Symlink"):
            self.prepare()
        self.assertTrue(self.wrapper.is_symlink())

    def test_version_mismatch_and_noncanonical_existing_lock_are_rejected(self) -> None:
        self.write(self.layout.npm / "package.json", release.encoded({"version": "5.5.0"}))
        with self.assertRaisesRegex(release.ReleaseError, "version drifted"):
            self.prepare()
        self.write(self.layout.npm / "package.json", release.encoded({"version": "5.4.0"}))
        self.layout.lock.write_text(json.dumps(self.observed()))
        with self.assertRaisesRegex(release.ReleaseError, "Existing runtime lock must be canonical"):
            self.prepare()

    def test_unowned_marker_never_expires_into_permission(self) -> None:
        digest = self.prepare()
        self.write(self.layout.marker, release.encoded({"nonce": "different", "pid": 99999999, "startedAt": "2001-01-01"}), 0o600)
        before = self.installed()
        with self.assertRaisesRegex(release.ReleaseError, "already active or unresolved"):
            self.manager.activate(digest)
        self.assertEqual(self.installed(), before)

    def test_injection_requires_explicit_test_layout(self) -> None:
        with self.assertRaisesRegex(release.ReleaseError, "requires Layout.for_tests"):
            release.ReleaseManager(self.stage, _test_inspector=lambda: self.snapshot)


if __name__ == "__main__":
    unittest.main()
