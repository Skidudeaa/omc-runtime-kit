import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch


path = Path(__file__).resolve().parents[1] / "tools/rollout.py"
spec = importlib.util.spec_from_file_location("rollout", path)
rollout = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rollout)


class RolloutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.source = self.root / "source"
        self.source.mkdir()
        for name in ["one", "two", rollout.HELPER]:
            p = self.source / name
            p.parent.mkdir(exist_ok=True)
            p.write_text("new " + name)
        (self.source / ".env").write_text("outside release")
        self.names = ["one", "two", rollout.HELPER]
        self.index = {name: rollout.digest((self.source / name).read_bytes()) for name in self.names}
        (self.source / rollout.CATALOG).write_text(json.dumps(self.index))
        self.archive = self.root / "release.tgz"
        self.key = rollout.pack(self.source, self.archive)
        self.release, self.files = rollout.extract(self.archive, self.root / "state", self.key)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "Tester")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", "/dev/null")
        for n in ["one", "two", "other"]:
            (self.repo / n).write_text("prior " + n)
        self.git("add", ".")
        self.git("commit", "-qm", "base")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True).strip()

    def apply_release(self, source, files):
        head = self.git("rev-parse", "HEAD")
        rollout.canonical_import(source, files, self.repo, head, head)

    def corrected_release(self):
        for name in self.names:
            (self.source / name).write_text("corrected " + name)
        index = {name: rollout.digest((self.source / name).read_bytes()) for name in self.names}
        (self.source / rollout.CATALOG).write_text(json.dumps(index))
        key = rollout.pack(self.source, self.archive)
        return rollout.extract(self.archive, self.root / "state", key)

    def test_release_is_exact_cache_is_verified(self):
        with tarfile.open(self.archive) as stream:
            self.assertEqual(set(stream.getnames()), {*self.names, rollout.CATALOG})
        self.assertFalse((self.release / ".env").exists())
        with self.assertRaisesRegex(ValueError, "different checksum"):
            rollout.extract(self.archive, self.root / "state", "0" * 64)
        (self.release / "one").write_text("changed cache")
        with self.assertRaisesRegex(ValueError, "bytes differ"):
            rollout.extract(self.archive, self.root / "state", self.key)

    def test_dirty_input_blocks_before_any_source_copy(self):
        (self.repo / "two").write_text("unpublished")
        with self.assertRaisesRegex(ValueError, "two"):
            self.apply_release(self.release, self.files)
        self.assertEqual((self.repo / "one").read_text(), "prior one")
        self.assertEqual((self.repo / "two").read_text(), "unpublished")
        self.assertFalse((self.repo / rollout.HELPER).exists())

    def test_repeatable_import_preserves_unrelated_changes_and_git_index(self):
        (self.repo / "other").write_text("unpublished")
        self.git("add", "other")
        expected_index = self.git("write-tree")
        for _ in range(2):
            self.apply_release(self.release, self.files)
            rollout.verify(self.repo, self.files)
        self.assertEqual((self.repo / "other").read_text(), "unpublished")
        self.assertEqual(self.git("write-tree"), expected_index)

    def test_untracked_collision_and_symlink_are_preserved(self):
        (self.repo / "tools").mkdir()
        helper = self.repo / rollout.HELPER
        helper.write_text("personal tool")
        with self.assertRaisesRegex(ValueError, "rollout.py"):
            self.apply_release(self.release, self.files)
        helper.unlink()
        helper.symlink_to(self.repo / "other")
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.apply_release(self.release, self.files)
        self.assertTrue(helper.is_symlink())

    def test_upgrade_uncommitted_prior_release_preserves_head_index_and_owner_work(self):
        (self.repo / "other").write_text("staged work in progress")
        self.git("add", "other")
        expected_index = self.git("write-tree")
        expected_head = self.git("rev-parse", "HEAD")
        self.apply_release(self.release, self.files)
        corrected, files = self.corrected_release()
        self.apply_release(corrected, files)
        rollout.verify(self.repo, files)
        rollout.verify(self.release, self.files)
        self.assertEqual((self.repo / "other").read_text(), "staged work in progress")
        self.assertEqual(self.git("write-tree"), expected_index)
        self.assertEqual(self.git("rev-parse", "HEAD"), expected_head)

    def test_edits_after_import_block_entire_upgrade(self):
        self.apply_release(self.release, self.files)
        corrected, files = self.corrected_release()
        target = self.repo / "two"
        for change in ["content", "mode", "staged", "deleted", "edited catalog"]:
            with self.subTest(change=change):
                if change == "content":
                    target.write_text("owner edit")
                elif change == "mode":
                    target.chmod(0o755)
                elif change == "staged":
                    self.git("add", "two")
                elif change == "deleted":
                    target.unlink()
                else:
                    (self.repo / rollout.CATALOG).write_text("local draft checksums")
                expected = rollout.file_state(target)
                expected_catalog = (self.repo / rollout.CATALOG).read_bytes()
                expected_index = self.git("write-tree")
                with self.assertRaisesRegex(ValueError, "conflicting local changes"):
                    self.apply_release(corrected, files)
                self.assertEqual(rollout.file_state(target), expected)
                self.assertEqual((self.repo / rollout.CATALOG).read_bytes(), expected_catalog)
                self.assertEqual(self.git("write-tree"), expected_index)
                self.assertEqual((self.repo / "one").read_text(), "new one")
                self.git("reset", "-q", "HEAD", "--", "two")
                rollout.shutil.copy2(self.release / "two", target)
                rollout.shutil.copy2(self.release / rollout.CATALOG, self.repo / rollout.CATALOG)

    def test_previous_cache_tampering_blocks_upgrade(self):
        self.apply_release(self.release, self.files)
        corrected, files = self.corrected_release()
        (self.release / "one").write_text("tampered cache")
        with self.assertRaisesRegex(ValueError, "Release bytes differ"):
            self.apply_release(corrected, files)
        rollout.verify(self.repo, self.files)

    def test_deletion_of_untracked_imported_path_is_preserved(self):
        self.apply_release(self.release, self.files)
        corrected, files = self.corrected_release()
        helper = self.repo / rollout.HELPER
        helper.unlink()
        with self.assertRaisesRegex(ValueError, rollout.HELPER):
            self.apply_release(corrected, files)
        self.assertFalse(helper.exists())

    def two_histories(self):
        mac = self.root / "mac"
        subprocess.run(["git", "clone", "-q", str(self.repo), str(mac)], check=True)
        base = self.git("rev-parse", "HEAD")
        subprocess.run(["git", "-C", str(mac), "-c", "user.name=Tester", "-c", "user.email=test@example.invalid",
                        "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "commit", "--allow-empty",
                        "-qm", "independent Mac commit"], check=True)
        return mac, base

    def test_unknown_host_commit_preserves_committed_additions_and_local_work(self):
        mac, ancestor = self.two_histories()
        (self.repo / "host-only").write_text("independently committed")
        self.git("add", "host-only")
        self.git("commit", "-qm", "new droplet feature")
        (self.repo / "other").write_text("staged draft")
        self.git("add", "other")
        head, base = rollout.common_revision(mac, "HEAD", self.git("rev-list", "--topo-order", "HEAD"))
        self.assertEqual(base, ancestor)
        self.assertEqual(head, self.git("rev-parse", "HEAD"))
        tree = self.git("write-tree")
        rollout.canonical_import(self.release, self.files, self.repo, base, head)
        rollout.verify(self.repo, self.files)
        self.assertEqual(self.git("rev-parse", "HEAD"), head)
        self.assertEqual(self.git("write-tree"), tree)
        self.assertEqual((self.repo / "host-only").read_text(), "independently committed")
        self.assertEqual((self.repo / "other").read_text(), "staged draft")

    def test_host_commit_overlap_content_addition_deletion_and_executable_preserved(self):
        mac, ancestor = self.two_histories()
        (self.repo / "one").write_text("host implementation")
        (self.repo / "two").unlink()
        helper = self.repo / rollout.HELPER
        helper.parent.mkdir()
        helper.write_text("host-owned helper")
        self.git("add", "-A")
        self.git("commit", "-qm", "host feature")
        head, base = rollout.common_revision(mac, "HEAD", self.git("rev-list", "--topo-order", "HEAD"))
        with self.assertRaisesRegex(ValueError, "one.*tools/rollout.py.*two"):
            rollout.canonical_import(self.release, self.files, self.repo, base, head)
        self.assertFalse((self.repo / rollout.CATALOG).exists())
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.git("checkout", "-q", "--detach", ancestor)
        (self.repo / "two").chmod(0o755)
        self.git("add", "two")
        self.git("commit", "-qm", "make droplet script executable")
        head, base = rollout.common_revision(mac, "HEAD", self.git("rev-list", "--topo-order", "HEAD"))
        with self.assertRaisesRegex(ValueError, "two"):
            rollout.canonical_import(self.release, self.files, self.repo, base, head)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_preimage_check_catches_owner_mode_even_when_git_ignores_it(self):
        base = self.git("rev-parse", "HEAD")
        self.git("config", "core.filemode", "false")
        (self.repo / "one").chmod(0o755)
        with self.assertRaisesRegex(ValueError, "one"):
            rollout.canonical_import(self.release, self.files, self.repo, base, base)
        self.assertEqual((self.repo / "two").read_text(), "prior two")

    def test_release_anchor_may_include_reviewed_descendant(self):
        _, ancestor = self.two_histories()
        self.git("commit", "--allow-empty", "-qm", "upstream fixes")
        reviewed = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "--detach", ancestor)
        (self.source / rollout.BASELINE).parent.mkdir()
        (self.source / rollout.BASELINE).write_text(json.dumps({"commit": reviewed}))
        self.index[rollout.BASELINE] = rollout.digest((self.source / rollout.BASELINE).read_bytes())
        (self.source / rollout.CATALOG).write_text(json.dumps(self.index))
        rollout.pack(self.source, self.archive)
        with tarfile.open(self.archive) as bundle:
            self.assertEqual(rollout.release_base(self.repo, bundle), reviewed)
        with self.assertRaisesRegex(ValueError, "No proven common"):
            rollout.common_revision(self.repo, reviewed, "a" * 40)

    def test_all_provider_admissions_are_attempted(self):
        attempted = []
        def check(argv, **kwargs):
            attempted.append(argv[2])
            if argv[2] == "astra":
                raise subprocess.CalledProcessError(1, argv)
        with patch.object(rollout, "command", side_effect=check), patch.object(rollout.shutil, "which", return_value="/bin/agy"):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(rollout.installed_checks(self.repo, "mac"), 21)
        self.assertEqual(attempted, ["astra", "neon", "opus"])

    def test_remote_failure_does_not_block_local_activation(self):
        stages = []
        def host(label, *args):
            stages.append(label)
            return (False, "SSH unavailable") if label == "droplet" else (True, "activated")
        def release(root, archive):
            rollout.shutil.copyfile(self.archive, archive)
            return self.key
        with patch.object(rollout, "pack", side_effect=release), patch.object(rollout, "deploy_host", side_effect=host), \
             patch.object(rollout, "DEPLOY", self.root / "state"):
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(rollout.both(), 1)
        self.assertEqual(set(stages), {"mac", "droplet"})
        reports = self.root / "state/results" / self.key
        self.assertTrue(json.loads((reports / "mac.json").read_text())["ready"])
        self.assertEqual(json.loads((reports / "droplet.json").read_text())["result"], "SSH unavailable")
