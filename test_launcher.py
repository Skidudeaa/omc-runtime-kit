from __future__ import annotations

import hashlib
import json
import subprocess
import shutil
import uuid
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import launcher


class LauncherTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("tmux"), "tmux required for isolated launch smoke test")
    def test_two_real_tmux_sessions_launch_and_reattach_without_models(self):
        real_run = subprocess.run
        socket = "omc-scope-test-" + uuid.uuid4().hex
        with tempfile.TemporaryDirectory(dir="/private/tmp") as directory:
            root = Path(directory).resolve()
            projects = [root / "first", root / "second", root / "third"]
            for project in projects:
                real_run(["git", "init", "-q", str(project)], check=True)
            agent = root / "inert-agent"
            agent.write_text("#!/bin/sh\nexec /bin/sleep 60\n")
            agent.chmod(0o700)
            current = [projects[0]]
            attached = []
            baseline_calls = []

            def run(args, **kwargs):
                if args[0] == str(launcher.BASELINE):
                    baseline_calls.append(args)
                    return subprocess.CompletedProcess(args, 0)
                if args == [str(launcher.HOME / ".local/bin/omc-check")]:
                    return subprocess.CompletedProcess(args, 0)
                if args[0] == "tmux":
                    if args[1] == "attach-session":
                        attached.append(args[-1])
                        return subprocess.CompletedProcess(args, 0)
                    if args[1] == "new-window":
                        args = [*args[:-1], "/bin/sleep 60"]
                    args = ["tmux", "-L", socket, *args[1:]]
                return real_run(args, **kwargs)

            def snapshot():
                result = real_run(["tmux", "-L", socket, "list-panes", "-a", "-F",
                                   "#{session_name}\t#{pane_id}\t#{pane_pid}\t#{pane_dead}\t#{pane_current_command}\t#{pane_current_path}"],
                                  capture_output=True, text=True)
                panes = []
                for line in result.stdout.splitlines():
                    name, pane, pid, dead, command, cwd = line.split("\t")
                    panes.append(launcher.release.Pane(name, pane, int(pid), dead == "1", command, cwd))
                return launcher.release.RuntimeSnapshot((), tuple(panes))

            try:
                with mock.patch.object(launcher, "STATE", root / "state"), \
                     mock.patch.object(launcher, "CLAUDE", agent), \
                     mock.patch.object(launcher.Path, "cwd", side_effect=lambda: current[0]), \
                     mock.patch.object(launcher.subprocess, "run", side_effect=run), \
                     mock.patch.object(launcher.release, "inspect_runtime", side_effect=snapshot), \
                     mock.patch.dict(launcher.os.environ, {"CLAUDECODE": "", "OMC_TEAM_WORKER": "", "OMC_PAIR_ACTIVE": ""}):
                    self.assertEqual(launcher.launch_b(["fixture one"]), 0)
                    first = attached[-1]
                    current[0] = projects[1]
                    self.assertEqual(launcher.launch_b(["fixture two"]), 0)
                    second = attached[-1]
                    self.assertNotEqual(first, second)
                    self.assertEqual({p.session for p in snapshot().panes}, {first, second})
                    current[0] = projects[0]
                    self.assertEqual(launcher.launch_b([]), 0)
                    self.assertEqual(attached[-1], first)
                    with self.assertRaisesRegex(ValueError, "already running"):
                        launcher.launch_b(["duplicate"])
                    with self.assertRaisesRegex(ValueError, "Finish B"):
                        launcher.baseline([])
                    self.assertFalse(baseline_calls)
                    current[0] = projects[2]
                    self.assertEqual(launcher.baseline([]), 0)
                    self.assertEqual(len(baseline_calls), 1)
            finally:
                real_run(["tmux", "-L", socket, "kill-server"], capture_output=True)

    def test_shared_upgrades_still_use_global_blockers(self):
        with mock.patch.object(launcher.release, "production_layout"), \
             mock.patch.object(launcher.release, "inspect_runtime") as inspect, \
             mock.patch.object(launcher.release, "runtime_blockers", return_value=["other project active"]) as blockers, \
             mock.patch.object(launcher.os, "execv") as execute:
            with self.assertRaisesRegex(ValueError, "Shared runtime maintenance"):
                launcher.baseline(["update"])
            inspect.assert_called_once()
            self.assertNotIn("team_roots", blockers.call_args.kwargs)
            execute.assert_not_called()

    def test_project_locks_allow_unrelated_projects_and_reject_shared_resources(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
             mock.patch.object(launcher, "HOME", Path(directory)):
            with launcher.project_lock(("repo-a", "state-a")):
                with launcher.project_lock(("repo-b", "state-b")):
                    pass
                for scope in [("repo-a", "state-b"), ("repo-b", "state-a")]:
                    with self.assertRaisesRegex(ValueError, "owns this repository"):
                        with launcher.project_lock(scope):
                            pass
            with launcher.project_lock(("repo-a", "state-a")):
                pass

    def test_release_marker_blocks_all_project_launches(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
             mock.patch.object(launcher, "HOME", Path(directory)):
            marker = Path(directory) / ".config/claude-omc/release-in-progress.json"
            marker.parent.mkdir(parents=True)
            marker.write_text("{}")
            with self.assertRaisesRegex(ValueError, "shared runtime release"):
                with launcher.project_lock(("repo-a", "state-a")):
                    pass

    def test_git_worktrees_and_symlinks_share_repository_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            repo = root / "repo"
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.test",
                            "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm", "fixture"], check=True)
            worktree = root / "worktree"
            subprocess.run(["git", "-C", str(repo), "worktree", "add", "--detach", "-q", str(worktree)], check=True)
            alias = root / "alias"
            alias.symlink_to(repo, target_is_directory=True)
            with mock.patch.object(launcher.profiles, "canonical_team_state_root", side_effect=lambda path, *args: path / ".omc/state/team/launch-scope"):
                self.assertEqual(launcher.project_scope(repo)[0], launcher.project_scope(worktree)[0])
                self.assertEqual(launcher.project_scope(repo), launcher.project_scope(alias))

    def test_snapshot_excludes_other_projects_but_retains_session_ownership_after_cd(self):
        pane = launcher.release.Pane("omc-pair-other", "%1", 123, False, "claude", "/other")
        snapshot = launcher.release.RuntimeSnapshot((), (pane,))
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
             mock.patch.object(launcher, "project_scope", return_value=("/other", "/other-state")):
            self.assertFalse(launcher.scoped_snapshot(snapshot, ("/here", "/here-state")).panes)
            record = Path(directory) / "sessions/omc-pair-other.json"
            record.parent.mkdir()
            record.write_text(json.dumps({"repository": "/here", "team_root": "/here-state"}))
            self.assertEqual(launcher.scoped_snapshot(snapshot, ("/here", "/here-state")).panes, (pane,))
            record.write_text(json.dumps({"repository": None, "team_root": "/here-state"}))
            with self.assertRaisesRegex(ValueError, "Invalid project ownership"):
                launcher.scoped_snapshot(snapshot, ("/here", "/here-state"))

    def test_orphan_runtime_is_scoped_by_actual_cwd(self):
        process = launcher.release.Process(123, 1, "node /candidate/bridge/runtime-cli.cjs")
        snapshot = launcher.release.RuntimeSnapshot((process,), ())
        with mock.patch.object(launcher.subprocess, "run", return_value=mock.Mock(stdout="p123\nn/other\n")), \
             mock.patch.object(launcher, "project_scope", return_value=("other", "other-state")):
            self.assertFalse(launcher.scoped_snapshot(snapshot, ("here", "here-state")).processes)
            self.assertEqual(launcher.scoped_snapshot(snapshot, ("other", "other-state")).processes, (process,))

    def test_unidentifiable_live_runtime_blocks_launch(self):
        process = launcher.release.Process(123, 1, "claude")
        with mock.patch.object(launcher.subprocess, "run", return_value=mock.Mock(stdout="")), \
             mock.patch.object(launcher.os, "kill"), self.assertRaisesRegex(ValueError, "Cannot establish project"):
            launcher.scoped_snapshot(launcher.release.RuntimeSnapshot((process,), ()), ("here", "state"))

    def test_pair_launch_and_reattach_are_project_scoped_and_release_lock_before_attach(self):
        for same_project in [False, True]:
            with self.subTest(same_project=same_project), tempfile.TemporaryDirectory() as directory, \
                 mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
                 mock.patch.object(launcher, "HOME", Path(directory)), \
                 mock.patch.object(launcher, "project_scope", side_effect=lambda path: (str(path), str(path) + "/state")), \
                 mock.patch.object(launcher, "start_b", return_value="new-session") as start, \
                 mock.patch.dict(launcher.os.environ, {"CLAUDECODE": "", "OMC_TEAM_WORKER": ""}):
                scope = launcher.project_scope(Path.cwd())
                pane = launcher.release.Pane("omc-pair-existing", "%1", 123, False, "claude", str(Path.cwd()) if same_project else "/other")
                snapshot = launcher.release.RuntimeSnapshot((), (pane,))
                def attach(args, **kwargs):
                    with launcher.project_lock(scope):
                        pass
                    self.assertEqual(args[-1], "omc-pair-existing" if same_project else "new-session")
                    return mock.Mock(returncode=0)
                with mock.patch.object(launcher.release, "inspect_runtime", return_value=snapshot), \
                     mock.patch.object(launcher.subprocess, "run", side_effect=attach):
                    self.assertEqual(launcher.launch_b([]), 0)
                self.assertEqual(start.call_count, 0 if same_project else 1)

    def test_check_rejects_shared_worker_runtime_failure(self):
        with mock.patch.object(launcher.sys, "argv", ["omc-pair", "--check"]), \
             mock.patch.object(launcher.release, "object_at", return_value={}), \
             mock.patch.object(launcher, "verify_candidate"), \
             mock.patch.object(launcher.subprocess, "run", return_value=mock.Mock(returncode=1)) as run:
            self.assertEqual(launcher.main(), 1)
            run.assert_called_once_with([str(launcher.HOME / ".local/bin/omc-check")])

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
             mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
             mock.patch.object(launcher.release, "inspect_runtime"), \
             mock.patch.object(launcher, "project_scope", return_value=("repo", "state")), \
             mock.patch.object(launcher, "scoped_snapshot"), \
             mock.patch.object(launcher, "blockers_for_b", return_value=[]), \
             mock.patch.object(launcher, "pair_blockers", return_value=["B still active"]), \
             mock.patch.object(launcher.subprocess, "run") as run, \
             mock.patch.dict(launcher.os.environ, {"OMC_PAIR_ACTIVE": ""}):
            with self.assertRaisesRegex(ValueError, "Finish B"):
                launcher.baseline([])
            run.assert_not_called()

    def test_b_refuses_existing_work_without_launch_or_mutation(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
             mock.patch.object(launcher.release, "inspect_runtime"), \
             mock.patch.object(launcher, "project_scope", return_value=("repo", "state")), \
             mock.patch.object(launcher, "scoped_snapshot", return_value=launcher.release.RuntimeSnapshot((), ())), \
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
