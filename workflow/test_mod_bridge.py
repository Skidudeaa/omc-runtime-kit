import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import mod_bridge
import mod_transport


class ModBridgeTests(unittest.TestCase):
    def test_hill_delegates_controls_without_adding_a_lifecycle_or_scores(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for operation in ("start", "status", "stop", "close", "help"):
                request = {"id": "importer"} if operation != "help" else {}
                result = {"id": "importer", "phase": "running"}
                with mock.patch.object(mod_bridge.koth, "control", return_value=result) as control:
                    self.assertEqual(mod_bridge.execute("hill", {"operation": operation, "request": request}, root),
                                     {"ok": True, "data": result})
                    control.assert_called_once_with(operation, request, root)
            with mock.patch.object(mod_bridge.koth, "control", side_effect=ValueError("slots and ceilings are required")):
                with self.assertRaisesRegex(ValueError, "slots and ceilings"):
                    mod_bridge.execute("hill", {"operation": "start", "request": {}}, root)

    def test_snapshot_contains_replayed_engine_summaries(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hills = [{"id": "importer", "champion": {"epoch": 3}, "fresh_losses": 1}]
            with mock.patch.object(mod_bridge.conductor, "open_journal", return_value=object()), \
                 mock.patch.object(mod_bridge.conductor, "work_rows", return_value=[]), \
                 mock.patch.object(mod_bridge.koth, "summaries", return_value=hills) as summaries:
                result = mod_bridge.execute("snapshot", {}, root)
            self.assertEqual(result, {"ok": True, "mission": None, "rows": [], "notices": [], "hills": hills})
            summaries.assert_called_once_with(root)

    def test_delivery_survives_restart_and_is_not_acked_on_publish(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertFalse(mod_transport.publish(root, "ready:x", "build", "PASSED"))
            self.assertFalse(mod_transport.publish(root, "ready:x", "build", "duplicate"))
            notices = mod_transport.pending(Path(directory))
            self.assertEqual(len(notices), 1)
            self.assertEqual(notices[0]["text"], "PASSED")
            with self.assertRaises(ValueError):
                mod_transport.acknowledge(root, ["../../outside"])
            mod_transport.acknowledge(root, [notices[0]["id"]])
            self.assertEqual(mod_transport.pending(root), [])
            self.assertTrue(mod_transport.publish(root, "ready:x", "build", "again"))

    def test_mission_reaches_worker_registration_without_changing_scope_or_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            mission = {"objective": "Replace the mechanism", "outcome": "No lost events",
                       "evidence": "raw-failure.json", "constraints": "Preserve the database"}
            mod_bridge.execute("mission", mission, root)
            request = {"brief": "Diagnose independently", "scope": ["src/"], "profile": "omc-deep"}
            with mock.patch.object(mod_bridge.conductor, "open_journal", return_value=object()), \
                 mock.patch.object(mod_bridge.conductor, "work_add", return_value={"work_id": "build"}) as add:
                mod_bridge.execute("add", request, root)
                forwarded = add.call_args.args[1]
                self.assertIn("No lost events", forwarded["brief"])
                self.assertIn("Diagnose independently", forwarded["brief"])
                self.assertEqual(forwarded["scope"], request["scope"])
                self.assertEqual(forwarded["profile"], request["profile"])
                self.assertEqual(request["brief"], "Diagnose independently")
                self.assertEqual(add.call_args.kwargs, {})
            self.assertEqual(mod_bridge.mission_at(Path(directory)), mission)

    def test_invalid_mission_and_unknown_operation_do_not_create_authority(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for op, request in (("mission", {"objective": "", "outcome": "done"}), ("launch", {})):
                with self.assertRaises(ValueError):
                    mod_bridge.execute(op, request, root)
            self.assertFalse((root / "mission.json").exists())

    def test_bridge_process_rejects_unmanaged_session_and_worker(self):
        for env in ({}, {"OMC_PAIR_ACTIVE": "1", "OMC_MOD_SESSION": "/unused", "OMC_TEAM_WORKER": "worker-1"}):
            result = subprocess.run([sys.executable, mod_bridge.__file__, "mission"], input="{}", text=True,
                                    capture_output=True, env={"PATH": os.environ["PATH"], **env})
            self.assertEqual(result.returncode, 1)
            self.assertFalse(json.loads(result.stdout)["ok"])

    def test_cli_errors_remain_errors(self):
        def refused(argv):
            print(json.dumps({"ok": False, "error": "finish requires checked proof"}))
            return 1
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(mod_bridge.conductor, "work_main", side_effect=refused):
            result = mod_bridge.execute("decide", {"decision": "finish"}, Path(directory))
            self.assertFalse(result["ok"])
            self.assertIn("checked proof", result["error"])
