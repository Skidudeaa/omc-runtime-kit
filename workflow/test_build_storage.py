import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import build_storage


class BuildStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.jobs = self.root / "logical"
        self.physical = self.root / "physical"
        self.physical.mkdir()

    def test_new_job_keeps_logical_path_on_configured_storage(self):
        folder = self.jobs / "example"
        with mock.patch.object(build_storage, "configuration", return_value={"directory": self.physical}):
            build_storage.create(folder)
        (folder / "proof").write_text("source")
        self.assertTrue(folder.is_symlink())
        self.assertEqual((self.physical / "example/proof").read_text(), "source")

    def test_local_volume_keeps_space_for_recovery(self):
        usage = mock.Mock(total=100 * 1024**3, free=4 * 1024**3)
        with mock.patch.object(build_storage, "configuration", return_value=None), \
             mock.patch.object(build_storage.shutil, "disk_usage", return_value=usage):
            with self.assertRaisesRegex(ValueError, "insufficient free space"):
                build_storage.create(self.jobs / "refused")
            self.assertFalse((self.jobs / "refused").exists())
            usage.free = 6 * 1024**3
            self.assertFalse(build_storage.low_space(self.jobs))

    def test_missing_mount_refuses_without_allocating_on_root(self):
        config = self.root / "config.json"
        config.write_text(json.dumps({"volume": str(self.physical), "directory": str(self.physical / "jobs")}))
        with mock.patch.object(build_storage, "config_path", return_value=config):
            with self.assertRaisesRegex(ValueError, "not mounted separately"):
                build_storage.create(self.jobs / "refused")
        self.assertFalse(self.jobs.exists())
        self.assertFalse((self.physical / "jobs").exists())

    def test_alias_collision_preserves_original(self):
        folder = self.jobs / "same"
        folder.mkdir(parents=True)
        (folder / "work").write_text("keep")
        with mock.patch.object(build_storage, "configuration", return_value={"directory": self.physical}):
            with self.assertRaises(FileExistsError):
                build_storage.create(folder)
        self.assertEqual((folder / "work").read_text(), "keep")
        self.assertFalse((self.physical / "same").exists())

    def terminal_job(self):
        folder = self.jobs / "job"
        runner = folder / "runner"
        runner.mkdir(parents=True)
        (folder / "tree").mkdir()
        (folder / "job.json").write_text('{"id":"job"}')
        (runner / "launch.json").write_text("{}")
        return folder, runner

    def test_retired_worktree_is_left_to_retention_owner(self):
        folder, runner = self.terminal_job()
        (folder / "tree").rmdir()
        (runner / "result.json").write_text('{"done":true,"writers_stopped":true}')
        with mock.patch.object(build_storage, "logical_root", return_value=self.jobs), \
             mock.patch.object(build_storage, "configuration", return_value={"directory": self.physical}), \
             mock.patch.object(build_storage, "relocate") as move:
            report = build_storage.collect()
        move.assert_not_called()
        self.assertEqual(report["held"][0]["reason"], "worktree already retired")

    def test_unfinished_writer_is_held(self):
        folder, runner = self.terminal_job()
        (runner / "result.json").write_text('{"done":true,"writers_stopped":false}')
        with mock.patch.object(build_storage, "logical_root", return_value=self.jobs), \
             mock.patch.object(build_storage, "configuration", return_value={"directory": self.physical}), \
             mock.patch.object(build_storage, "relocate") as move:
            report = build_storage.collect()
        move.assert_not_called()
        self.assertEqual(report["held"][0]["reason"], "writers not proven stopped")
        self.assertTrue(folder.is_dir())

    def test_locked_job_is_held(self):
        folder, runner = self.terminal_job()
        (runner / "result.json").write_text('{"done":true,"writers_stopped":true}')
        with (folder / "control.lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with mock.patch.object(build_storage, "logical_root", return_value=self.jobs), \
                 mock.patch.object(build_storage, "configuration", return_value={"directory": self.physical}), \
                 mock.patch.object(build_storage, "relocate") as move:
                report = build_storage.collect()
        move.assert_not_called()
        self.assertEqual(report["held"][0]["reason"], "job lock held")

    @unittest.skipUnless(sys.platform == "linux", "Linux atomic exchange")
    def test_relocation_preserves_git_dirty_and_untracked_work(self):
        owner = self.root / "owner"
        subprocess.run(["git", "init", "-q", str(owner)], check=True)
        (owner / "source").write_text("original\n")
        subprocess.run(["git", "-C", str(owner), "add", "."], check=True)
        subprocess.run(["git", "-C", str(owner), "-c", "user.name=Fixture", "-c", "user.email=f@localhost",
                        "-c", "commit.gpgsign=false", "commit", "-qm", "seed"], check=True)
        folder = self.jobs / "dirty"
        folder.mkdir(parents=True)
        tree = folder / "tree"
        subprocess.run(["git", "-C", str(owner), "worktree", "add", "-qb", "fixture", str(tree)], check=True)
        (tree / "source").write_text("valuable edit\n")
        (tree / "untracked").write_text("new work\n")
        (tree / "alias").symlink_to("untracked")
        args = ["git", "-C", str(tree), "status", "--porcelain", "-z"]
        before = subprocess.check_output(args, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
        result = build_storage.relocate(folder, self.physical / "dirty")
        self.assertTrue(folder.is_symlink())
        self.assertEqual(before, subprocess.check_output(args, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}))
        self.assertEqual((tree / "source").read_text(), "valuable edit\n")
        self.assertEqual((tree / "alias").read_text(), "new work\n")
        self.assertEqual(result["sha256"], build_storage.fingerprint(folder)[0])


if __name__ == "__main__":
    unittest.main()
