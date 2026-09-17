from __future__ import annotations

import copy
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kit


class KitTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
