from __future__ import annotations

import copy
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kit

spec = importlib.util.spec_from_file_location("omc_check", kit.ROOT / "runtime/omc-check.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)
spec = importlib.util.spec_from_file_location("worker_profiles", kit.ROOT / "runtime/worker_profiles.py")
profiles = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profiles)


class KitTests(unittest.TestCase):
    def test_maintenance_keeps_global_discovery_unless_launch_scope_is_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            layout = kit.release.Layout.for_tests(root)
            snapshot = kit.release.RuntimeSnapshot((), ())
            with mock.patch.object(kit.release, "known_team_roots", return_value=set()) as discover:
                kit.release.runtime_blockers(layout, root, snapshot)
                discover.assert_called_once()
                discover.reset_mock()
                kit.release.runtime_blockers(layout, root, snapshot, team_roots={root / "team"})
                discover.assert_not_called()

    def test_worker_catalog_isolation_is_pinned_for_every_profile(self) -> None:
        for name in profiles.PROFILES:
            settings = profiles.profile_settings(name, {"mcp_servers": ["custom"], "plugins": {"omc@omc": ["t"]}})
            self.assertFalse(settings["features"]["plugins"])
            self.assertFalse(settings["features"]["skill_search"])
            self.assertFalse(settings["features"]["skill_mcp_dependency_install"])
            self.assertFalse(settings["skills"]["include_instructions"])
            self.assertFalse(settings["skills"]["bundled"]["enabled"])
            self.assertFalse(settings["mcp_servers"]["custom"]["enabled"])
            self.assertEqual(settings["sandbox_mode"], "workspace-write")
            for override in [["--enable", "plugins"], ["-c", "skills.include_instructions=true"]]:
                with self.assertRaises(ValueError):
                    profiles.clean_args(override, name)

    def test_worker_isolation_uses_effective_codex_outputs(self) -> None:
        for catalogs, enabled in [(0, []), (1, ["t"])]:
            prompt = [{"type": "message", "role": "developer", "content": [
                {"type": "input_text", "text": "### Available skills" if catalogs else "Worker context"}]}]
            servers = [{"name": "t", "enabled": bool(enabled)}]
            with mock.patch.object(checker, "run", side_effect=[json.dumps(prompt), json.dumps(servers)]) as run:
                result = checker.inspect_worker_isolation(Path("/codex"), ["-c", "features.plugins=false", "--version"], {})
            self.assertEqual(result, {"automatic_skill_catalogs": catalogs, "enabled_mcp_servers": enabled})
            self.assertNotIn("--version", run.call_args_list[0].args[0])
            self.assertIn("prompt-input", run.call_args_list[0].args[0])
            self.assertEqual(run.call_args_list[1].args[0][-3:], ["mcp", "list", "--json"])

    def test_worker_isolation_rejects_unknown_inspection_shapes(self) -> None:
        for prompt, servers in [({}, []), ([], []), ([{}], [{"name": "t"}]), ([{}], {})]:
            with mock.patch.object(checker, "run", side_effect=[json.dumps(prompt), json.dumps(servers)]), \
                 self.assertRaises(RuntimeError):
                checker.inspect_worker_isolation(Path("/codex"), ["--version"], {})

    def test_settings_merge_preserves_unrelated_values_and_is_idempotent(self) -> None:
        existing = {"env": {"PRIVATE_SETTING": "test-only"}, "effortLevel": "xhigh", "hooks": {
            "SessionStart": [{"matcher": "startup", "hooks": [{"type": "command", "command": "echo keep"},
                 {"type": "command", "command": "# omc-native-session\necho old"}]}],
            "Stop": [{"hooks": [{"type": "command", "command": "echo user-stop"}]}]}}
        before = copy.deepcopy(existing)
        patch = kit.read_json(kit.ROOT / "config/claude-settings.json")
        result = kit.merge_settings(existing, patch)
        self.assertEqual(existing, before)
        self.assertEqual(result["env"]["PRIVATE_SETTING"], "test-only")
        self.assertEqual(result["effortLevel"], "xhigh")
        self.assertEqual(result["hooks"]["Stop"], existing["hooks"]["Stop"])
        self.assertEqual(result["hooks"]["SessionStart"][0]["matcher"], "startup")
        self.assertEqual(result["hooks"]["SessionStart"][-1]["matcher"], "startup|resume|clear|compact|fork")
        self.assertEqual(kit.merge_settings(result, patch), result)

    def test_instruction_merge_replaces_only_owned_section(self) -> None:
        existing = "User prefix\n# oh-my-claudecode: Claude orchestrates, Codex codes\nOld OMC\n## Nested\nOld details\n# Personal rules\nKeep me\n"
        result = kit.merge_instructions(existing, "New OMC\n")
        self.assertTrue(result.startswith("User prefix\n"))
        self.assertIn("# Personal rules\nKeep me\n", result)
        self.assertNotIn("Old details", result)
        self.assertEqual(kit.merge_instructions(result, "New OMC\n"), result)
        with self.assertRaises(ValueError):
            kit.merge_instructions(kit.END + kit.BEGIN, "new")

    def test_routing_merge_preserves_other_features(self) -> None:
        base = {"team": {"ops": {"unrelated": True}}, "custom": [1, 2]}
        result = kit.deep_merge(base, kit.read_json(kit.ROOT / "config/omc-routing.json"))
        self.assertEqual(result["custom"], [1, 2])
        self.assertTrue(result["team"]["ops"]["unrelated"])
        self.assertEqual(result["team"]["roleRouting"]["executor"]["model"], "gpt-6-astra")

    def test_routing_repairs_missing_and_drifted_autopilot(self) -> None:
        patch = kit.read_json(kit.ROOT / "config/omc-routing.json")
        expected = kit.read_json(kit.ROOT / "config/pinned-runtime.json")["config"]["autopilot"]
        for base in [{}, {"autopilot": {"execution": "local", "team": {
                "agentTypes": ["claude"], "unrelated": True}}}]:
            with self.subTest(base=base):
                before = copy.deepcopy(base)
                result = kit.deep_merge(base, patch)["autopilot"]
                self.assertEqual(base, before)
                self.assertEqual(result["execution"], expected["execution"])
                self.assertEqual(result["team"]["agentTypes"], expected["agentTypes"])
                if base:
                    self.assertTrue(result["team"]["unrelated"])
                self.assertNotIn("agentTypes", result)

    def test_render_handles_spaces_without_shell_interpolation(self) -> None:
        ctx = {"python": "/runtime/python3", "node": "/runtime/node", "psPython": "/path with spaces/python3",
               "binary": "/Applications/My App/codex"}
        helper = Path("/home/user name/runtime/worker_profiles.py")
        for name in ["codex.sh", "ps.sh", "omc-check.py", "worker_profiles.py"]:
            result = kit.render(name, ctx, helper).decode()
            self.assertNotIn("@@", result)
            if name.endswith(".py"):
                compile(result, name, "exec")
        self.assertIn("REAL='/Applications/My App/codex'", kit.render("codex.sh", ctx, helper).decode())

    def test_archive_rejects_traversal_symlinks_and_wrong_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name,kind in [("../outside", tarfile.REGTYPE), ("link", tarfile.SYMTYPE), ("valid", tarfile.REGTYPE)]:
                archive = root / "payload.tar.gz"
                with tarfile.open(archive, "w:gz") as tar:
                    entry = tarfile.TarInfo(name)
                    entry.type = kind
                    if kind == tarfile.REGTYPE:
                        entry.size = 3
                        tar.addfile(entry, io.BytesIO(b"abc"))
                    else:
                        entry.linkname = "/outside"
                        tar.addfile(entry)
                with self.assertRaises((ValueError, kit.release.ReleaseError)):
                    kit.unpack_payload(archive, root / "dest", {"valid": {"sha256": "0" * 64, "mode": 0o644}})

    def test_bundle_configuration_contains_only_exported_runtime_policy(self) -> None:
        settings = kit.read_json(kit.ROOT / "config/claude-settings.json")
        self.assertEqual(set(settings), {"model", "env", "enabledPlugins", "hooks"})
        self.assertEqual(settings["env"], {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1"})
        text = (kit.ROOT / "config/coordinator.md").read_text()
        self.assertNotIn("imported-from", text)
        self.assertNotIn("## CLINICAL", text)
        self.assertNotIn("Dr. Nick", text)

    def test_restore_never_pins_claude_client_but_retains_worker_pin(self) -> None:
        pinned = kit.read_json(kit.ROOT / "config/pinned-runtime.json")
        with tempfile.TemporaryDirectory() as directory:
            layout = SimpleNamespace(home=Path(directory), npm=Path(directory) / "npm")
            for worker in [pinned["versions"]["codex_worker"], "codex-cli 999.0.0"]:
                with self.subTest(worker=worker), \
                     mock.patch.object(kit.sys, "platform", "darwin"), \
                     mock.patch.object(kit.platform, "machine", return_value="arm64"), \
                     mock.patch.object(kit.release, "production_layout", return_value=layout), \
                     mock.patch.object(kit, "read_json", return_value=copy.deepcopy(pinned)), \
                     mock.patch.object(kit.shutil, "which", return_value="/usr/bin/python3"), \
                     mock.patch.object(kit.subprocess, "run", return_value=SimpleNamespace(returncode=0)), \
                     mock.patch.object(kit, "run", side_effect=["2.1.275 (Claude Code)", worker,
                         pinned["versions"]["codex_npm"], pinned["versions"]["tmux"], pinned["versions"]["omc_cli"]]):
                    if worker == pinned["versions"]["codex_worker"]:
                        ctx = kit.context()
                        self.assertNotIn("claude", ctx["pinned"]["versions"])
                        self.assertEqual(ctx["pinned"]["versions"]["codex_worker"], worker)
                    else:
                        with self.assertRaisesRegex(ValueError, "codex_worker"):
                            kit.context()


class RuntimeCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.saved = {"omc_version": "5.4.0", "versions": {
            "omc_cli": "5.4.0", "codex_worker": "codex-cli 0.154.0-alpha.6.2"},
            "integrity": {"worker_wrapper_sha256": "original"}, "config": {"worker_model": "gpt-6-astra"}}

    def check(self, observed: dict, failures: list[str] | None = None,
              accept: bool = False) -> tuple[int, dict]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lock = root / "lock.json"
            original = json.dumps(self.saved).encode()
            lock.write_bytes(original)
            argv = ["omc-check", "--json", "--project", directory, "--lock", str(lock)]
            if accept:
                argv += ["--accept-lock", str(lock), "--omc-version", "5.4.0"]
            output = io.StringIO()
            previous = Path.cwd()
            try:
                with mock.patch.object(checker.sys, "argv", argv), \
                     mock.patch.object(checker, "RELEASE_MARKER", root / "marker.json"), \
                     mock.patch.object(checker, "inspect_runtime", return_value=({"lock_values": observed}, failures or [])), \
                     redirect_stdout(output):
                    code = checker.main()
            finally:
                kit.os.chdir(previous)
            self.assertEqual(lock.read_bytes(), original, "A check must not automatically accept new lock values")
            return code, json.loads(output.getvalue())

    def test_claude_client_is_never_locked_or_reported(self) -> None:
        # The lock carries no Claude Code version, so client updates cannot cause drift.
        observed = copy.deepcopy(self.saved)
        code, result = self.check(observed)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["failures"], [])
        self.assertNotIn("notices", result)
        self.assertNotIn("claude", result["lock_values"]["versions"])

    def test_legacy_claude_pin_in_saved_lock_is_ignored(self) -> None:
        for version in ["2.1.274", "2.1.275", "unknown"]:
            with self.subTest(version=version):
                self.saved["versions"]["claude"] = version + " (Claude Code)" if version != "unknown" else version
                observed = copy.deepcopy(self.saved)
                del observed["versions"]["claude"]
                code, result = self.check(observed)
                self.assertEqual(code, 0)
                self.assertEqual(result["failures"], [])

    def test_real_runtime_failures_still_block(self) -> None:
        for section, key, value in [("versions", "codex_worker", "codex-cli 999"),
                                    ("integrity", "worker_wrapper_sha256", "modified"),
                                    ("config", "worker_model", "wrong-model")]:
            with self.subTest(section=section):
                observed = copy.deepcopy(self.saved)
                observed[section][key] = value
                code, result = self.check(observed)
                self.assertEqual(code, 1)
                self.assertFalse(result["ok"])
                self.assertTrue(any(f"{section}.{key}:" in failure for failure in result["failures"]))
        code, result = self.check(copy.deepcopy(self.saved), ["authentication probe failed"])
        self.assertEqual(code, 1)
        self.assertIn("authentication probe failed", result["failures"])

    def test_explicit_lock_acceptance_stays_strict(self) -> None:
        # A legacy candidate still carrying a Claude pin must be regenerated, not accepted as-is.
        self.saved["versions"]["claude"] = "2.1.275 (Claude Code)"
        observed = copy.deepcopy(self.saved)
        del observed["versions"]["claude"]
        code, result = self.check(observed, accept=True)
        self.assertEqual(code, 1)
        self.assertTrue(any(failure.startswith("versions.claude:") for failure in result["failures"]))


if __name__ == "__main__":
    unittest.main()
