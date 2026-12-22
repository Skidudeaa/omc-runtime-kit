import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
import linux_worker as linux
from tools import rollout


class LinuxWorkerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.global_cli = self.home / "global/bin/codex.js"
        self.login = self.enterContext(patch.object(linux.profiles, "require_chatgpt_login"))
        self.enterContext(patch.object(linux.profiles, "validate_subscription_provider"))
        self.catalog = self.enterContext(patch.object(linux.profiles, "require_model_available"))

    def install_fixture(self, prefix):
        cli = prefix / linux.LAUNCHER
        cli.parent.mkdir(parents=True)
        cli.write_text("fixture")
        cli.chmod(0o755)

    def prepare(self):
        return linux.prepare(self.home, self.global_cli, self.home)

    def test_capable_global_client_does_not_install_or_change_selection(self):
        with patch.object(linux, "install_private") as install:
            self.assertEqual(self.prepare(), self.global_cli)
            install.assert_not_called()
            self.assertFalse(linux.private_prefix(self.home).exists())

    def test_catalog_miss_publishes_only_verified_private_worker_and_reuses_it(self):
        self.catalog.side_effect = [linux.profiles.ModelUnavailable("absent"), None, None]
        with patch.object(linux, "install_private", side_effect=self.install_fixture) as install:
            expected = linux.private_prefix(self.home) / linux.LAUNCHER
            self.assertEqual(self.prepare(), expected)
            self.assertEqual(linux.selected(self.home, self.global_cli), expected)
            self.assertEqual(self.prepare(), expected)
            self.assertEqual(install.call_count, 1)
            self.assertFalse(self.global_cli.exists())

    def test_auth_transport_and_absence_on_fresh_cli_do_not_publish(self):
        with patch.object(linux, "install_private", side_effect=self.install_fixture) as install:
            self.login.side_effect = ValueError("missing ChatGPT login")
            with self.assertRaisesRegex(ValueError, "missing ChatGPT login"):
                self.prepare()
            self.login.side_effect = None
            self.catalog.side_effect = ValueError("catalog transport timed out")
            with self.assertRaisesRegex(ValueError, "transport"):
                self.prepare()
            install.assert_not_called()
            self.catalog.side_effect = linux.profiles.ModelUnavailable("absent")
            with self.assertRaisesRegex(ValueError, "still lacks"):
                self.prepare()
            self.assertFalse(linux.private_prefix(self.home).exists())

    def test_registry_integrity_checked_for_native_dependency_before_npm_ci(self):
        prefix = self.home / "test"
        entries = {}
        published = []
        def dist(version):
            return {"tarball": f"{linux.REGISTRY}/@openai/codex/-/codex-{version}.tgz", "integrity": "sha512-fixture"}
        for name, version in [("node_modules/@openai/codex", linux.VERSION),
                              (linux.PLATFORM_PACKAGE, linux.VERSION + "-linux-x64")]:
            metadata = dist(version)
            entries[name] = {"version": version, "resolved": metadata["tarball"], "integrity": metadata["integrity"]}
        entries[linux.PLATFORM_PACKAGE]["integrity"] = "wrong"
        def npm(argv, **kwargs):
            self.assertIn("--package-lock-only", argv)
            self.assertIn("--ignore-scripts", argv)
            (prefix / "package-lock.json").write_text(json.dumps({"packages": entries}))
        def published_dist(version):
            published.append(version)
            return dist(version)
        with patch.object(linux.subprocess, "run", side_effect=npm), patch.object(linux, "registry_dist", side_effect=published_dist):
            with self.assertRaisesRegex(ValueError, "does not match"):
                linux.install_private(prefix)
        self.assertEqual(published, [linux.VERSION, linux.VERSION + "-linux-x64"])

    def test_active_candidate_with_new_worker_updates_only_shared_installation(self):
        repo = self.home / "omc"
        repo.mkdir()
        layout = self.home / ".local/share/omc-runtime-kit/layout.json"
        layout.parent.mkdir(parents=True)
        layout.write_text(json.dumps({"canonical_source": str(repo)}))
        lock = self.home / ".config/claude-omc/runtime-lock.json"
        lock.parent.mkdir(parents=True)
        paths = {"codex_npm": str(self.global_cli), "codex_worker": str(self.global_cli)}
        pinned = repo / "config/pinned-runtime.json"
        pinned.parent.mkdir()
        config = {"roles": {"orchestrator": {"model": "claude-fable-5-1[1m]"}}}
        pinned.write_text(json.dumps({"config": config}))
        lock.write_text(json.dumps({"paths": paths, "config": config}))
        self.install_fixture(linux.private_prefix(self.home))
        active = self.home / ".local/share/omc-pair/candidate.json"
        active.parent.mkdir(parents=True)
        active.write_text('{"root":"selected-runtime"}')
        source = self.home / "release/source"
        source.mkdir(parents=True)
        (self.home / "candidate-key").write_text(str(active))
        installs = []
        def command(argv, **kwargs):
            if argv[:2] == ["git", "rev-parse"]:
                return SimpleNamespace(stdout="head")
            if argv[:2] == ["git", "merge-base"]:
                return SimpleNamespace(returncode=0)
            self.assertEqual(argv[1:3], ["kit.py", "install"])
            installs.append(argv)
            paths["codex_worker"] = str(linux.private_prefix(self.home) / linux.LAUNCHER)
            lock.write_text(json.dumps({"paths": paths, "config": config}))
            return SimpleNamespace(stdout='{"transaction":"fixture"}')
        with patch.object(rollout, "host_path", return_value=self.home), patch.object(rollout, "DEPLOY", self.home / "deploy"), \
             patch.object(rollout.sys, "platform", "linux"), patch.object(rollout, "extract", return_value=(source, {})), \
             patch.object(rollout, "verify"), patch.object(rollout, "installed_checks", return_value=0), \
             patch.object(rollout, "command", side_effect=command):
            for model in ("claude-fable-5-1[1m]", "claude-fable-5-2[1m]"):
                config["roles"]["orchestrator"]["model"] = model
                pinned.write_text(json.dumps({"config": config}))
                for _ in range(2):
                    self.assertEqual(rollout.host("activate", None, "key", "test", repo, "head", "base"), 0)
        self.assertEqual(len(installs), 2)
        self.assertEqual(paths["codex_npm"], str(self.global_cli))


if __name__ == "__main__":
    unittest.main()
