import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import rollout_checkout as checkout


class CheckoutAlignmentTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.repo = self.home / "repo"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "checkout@example.invalid")
        self.git("config", "user.name", "Checkout")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", "/dev/null")
        self.git("remote", "add", "origin", str(self.home / "unused-remote"))
        self.git("config", "branch.main.remote", "origin")
        self.git("config", "branch.main.merge", "refs/heads/main")
        (self.repo / "kit").write_bytes(b"before")
        (self.repo / "review").write_bytes(b"before")
        (self.repo / "other").write_bytes(b"tracked owner file")
        self.git("add", ".")
        self.git("commit", "-qm", "source")
        self.before = self.git("rev-parse", "HEAD")
        (self.repo / "kit").write_bytes(b"upstream implementation")
        self.git("commit", "-qam", "reviewed behavior")
        self.intermediate = self.git("rev-parse", "HEAD")
        (self.repo / "review").write_bytes(b"upstream docs")
        self.git("commit", "-qam", "reviewed documentation")
        self.target = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", self.target)
        self.git("reset", "--hard", self.before)
        self.release = {"kit": b"upstream implementation plus local work",
                        "review": b"upstream docs", checkout.BASELINE: json.dumps(
                            {"commit": self.target, "checkout_from": self.before}).encode()}
        for name, value in self.release.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)
        (self.repo / "other").write_bytes(b"local draft")
        (self.repo / "untracked").write_bytes(b"local untracked")
        layout = self.home / ".local/share/omc-runtime-kit/layout.json"
        layout.parent.mkdir(parents=True)
        layout.write_text(json.dumps({"canonical_source": str(self.repo)}))
        self.addCleanup(patch.stopall)
        patch.object(checkout.Path, "home", return_value=self.home).start()
        patch.object(checkout.sys, "platform", "darwin").start()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True).strip()

    def run_alignment(self):
        data = io.BytesIO()
        with tarfile.open(fileobj=data, mode="w") as bundle:
            for name, value in self.release.items():
                member = tarfile.TarInfo(name)
                member.size = len(value)
                member.mode = 0o644
                bundle.addfile(member, io.BytesIO(value))
        data.seek(0)
        with tarfile.open(fileobj=data) as bundle:
            return checkout.align_mac_checkout(self.repo, bundle)

    def working(self):
        return {p.relative_to(self.repo): (p.read_bytes(), p.stat().st_mode)
                for p in self.repo.rglob("*") if ".git" not in p.parts and p.is_file()}

    def test_native_fast_forward_preserves_all_files_never_runs_hooks_and_is_repeatable(self):
        case = self.home / "hooks"
        case.mkdir()
        touched = self.home / "hook-called"
        hook = case / "post-merge"
        hook.write_text(f"#!/bin/sh\ntouch '{touched}'\n")
        hook.chmod(0o755)
        self.git("config", "core.hooksPath", str(case))
        old = self.working()
        self.assertIn("fast-forwarded", self.run_alignment())
        self.assertEqual(self.git("rev-parse", "HEAD"), self.target)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.assertEqual(self.git("diff", "--name-only").splitlines(), ["kit", "other"])
        self.assertEqual(self.working(), old)
        self.assertFalse(touched.exists())
        self.assertIn("already", self.run_alignment())
        self.assertEqual(self.working(), old)

    def test_intermediate_reviewed_head_can_resume(self):
        self.git("reset", "--mixed", "--no-refresh", self.intermediate)
        old = self.working()
        self.assertIn("fast-forwarded", self.run_alignment())
        self.assertEqual(self.working(), old)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.target)

    def test_staged_work_is_preserved_at_either_head_including_intent_to_add(self):
        for head, intent in [(self.before, False), (self.before, True), (self.target, False)]:
            with self.subTest(head=head, intent=intent):
                self.git("reset", "--mixed", "--no-refresh", head)
                if intent:
                    self.git("add", "-N", "untracked")
                else:
                    self.git("add", "kit", "other")
                expected_index = (self.repo / ".git/index").read_bytes()
                expected_work = self.working()
                self.assertIn("staged work", self.run_alignment())
                self.assertEqual(self.git("rev-parse", "HEAD"), head)
                self.assertEqual((self.repo / ".git/index").read_bytes(), expected_index)
                self.assertEqual(self.working(), expected_work)

    def test_active_git_operation_diverged_remote_and_other_branch_are_skipped(self):
        marker = self.repo / ".git/rebase-merge"
        marker.mkdir()
        self.assertIn("operation in progress", self.run_alignment())
        marker.rmdir()
        self.git("update-ref", "refs/remotes/origin/main", self.intermediate)
        self.assertIn("differs", self.run_alignment())
        self.git("update-ref", "refs/remotes/origin/main", self.target)
        self.git("switch", "-qc", "work")
        self.assertIn("not main", self.run_alignment())
        self.assertEqual(self.git("rev-parse", "HEAD"), self.before)

    def test_missing_reviewed_member_owner_edit_or_mode_blocks_before_git_changes(self):
        original = self.release.pop("kit")
        self.assertIn("outside the verified release", self.run_alignment())
        self.release["kit"] = original
        path = self.repo / "kit"
        path.write_bytes(b"edited during deployment")
        self.assertIn("differs", self.run_alignment())
        path.write_bytes(original)
        path.chmod(0o755)
        self.assertIn("differs", self.run_alignment())
        self.assertEqual(self.git("rev-parse", "HEAD"), self.before)

    def test_unregistered_checkout_and_divergent_local_head_are_skipped(self):
        layout = self.home / ".local/share/omc-runtime-kit/layout.json"
        layout.write_text(json.dumps({"canonical_source": str(self.home / "another")}))
        self.assertIn("not the installed canonical source", self.run_alignment())
        layout.write_text(json.dumps({"canonical_source": str(self.repo)}))
        self.git("commit", "--allow-empty", "-qm", "private commit")
        owner_head = self.git("rev-parse", "HEAD")
        self.assertIn("outside the reviewed", self.run_alignment())
        self.assertEqual(self.git("rev-parse", "HEAD"), owner_head)
