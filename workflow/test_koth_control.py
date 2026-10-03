"""Direct control admission and immutable scoring receipt recovery."""
from __future__ import annotations

import copy
import fcntl
import json
import os
from pathlib import Path
import signal
import sys
import subprocess
import tempfile
import time
import unittest
from unittest import mock

import koth
import koth_git as kg
import koth_scorer


class ControlChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="hill-control-")
        self.root = Path(self.temporary.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        kg.git(self.repo, "init", "-q")
        (self.repo / "source.txt").write_text("7\n")
        (self.repo / "metric.py").write_text("print('{\"cost\":7}')\n")
        (self.repo / "smoke.py").write_text("print('ready')\n")
        kg.git(self.repo, "add", ".")
        kg.git(self.repo, "commit", "-qm", "control fixture")
        self.spec = {"objective": "Reduce actual cost", "scope": ["source.txt"],
                     "metric_files": ["metric.py"], "metric_argv": [sys.executable, "metric.py"],
                     "smoke_files": ["smoke.py"], "smoke_argv": [sys.executable, "smoke.py"],
                     "metrics": [{"name": "cost", "direction": "min"}], "timeout_seconds": 5}
        self.request = {**self.spec, "id": "control", "workspace": str(self.repo), "slots": 2,
                        "max_launches": 10, "max_tokens": 1000, "max_seconds": 30,
                        "external_effects": [], "runner": "codex", "model": "gpt-6-astra", "referee": False}
        self.environment = mock.patch.dict("os.environ", {"OMC_KOTH_HOME": str(self.root / "catalog")})
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.temporary.cleanup()

    def test_actual_start_projects_controls_away_from_scorer_contract(self):
        actual_popen = subprocess.Popen
        launches = []

        def dispatch(argv, **kwargs):
            if "_run" in argv:
                launches.append(argv)
                return mock.Mock()
            return actual_popen(argv, **kwargs)

        with mock.patch("workspace_preflight.require_workspace_trust") as trust, \
             mock.patch.object(koth.subprocess, "Popen", side_effect=dispatch):
            result = koth.control("start", copy.deepcopy(self.request))
        trust.assert_called_once_with(self.repo)
        self.assertEqual(len(launches), 1)
        state = koth.read(Path(result["run_dir"]))
        self.assertEqual(state["slots"], 2)
        self.assertEqual(state["max_tokens"], 1000)
        self.assertEqual(state["effort"], "medium")
        self.assertEqual(state["contract"]["metric_argv"], self.spec["metric_argv"])
        self.assertEqual(state["contract"]["smoke_argv"], self.spec["smoke_argv"])
        self.assertEqual(set(state["contract"]["input_hashes"]), {"metric.py", "smoke.py"})
        for name in ["slots", "id", "max_launches", "max_seconds", "external_effects", "runner", "model"]:
            self.assertNotIn(name, state["contract"])

    def test_control_rejects_retired_and_unknown_specification_fields_explicitly(self):
        for key, value in {"acceptance_files": [], "falsifiers": [], "samples": 1, "unknown_gate": []}.items():
            with self.subTest(key=key), mock.patch("workspace_preflight.require_workspace_trust"), \
                 mock.patch.object(koth.subprocess, "Popen") as launch:
                with self.assertRaisesRegex(ValueError, "deprecated|unsupported"):
                    koth.control("start", {**self.request, "id": "retired", key: value})
                launch.assert_not_called()

    def test_orphaned_durable_score_receipt_is_reused_without_measurement(self):
        contract = koth_scorer.prepare(self.repo, self.spec)
        folder = self.root / "score-job"
        folder.mkdir()
        job = folder / "job.json"
        job.write_text(json.dumps({"commit": contract["seed"], "contract": contract}))
        scored = koth_scorer.score(contract, contract["seed"], folder / "evidence", self.root / "scoring.lock")
        receipt = folder / "evidence/score.json"
        frozen_bytes = receipt.read_bytes()
        with mock.patch.object(koth_scorer, "score", side_effect=AssertionError("measurement may not repeat")):
            koth.score_process(job)
        self.assertEqual(json.loads((folder / "result.json").read_text()), {"ok": True, "score": scored})
        self.assertEqual(receipt.read_bytes(), frozen_bytes)
        (folder / "result.json").unlink()
        cached = json.loads(frozen_bytes)
        cached["commit"] = "0" * 40
        receipt.write_text(json.dumps(cached))
        with mock.patch.object(koth_scorer, "score", side_effect=AssertionError("mismatched receipt may not rerun")):
            koth.score_process(job)
        result = json.loads((folder / "result.json").read_text())
        self.assertFalse(result["ok"])
        self.assertIn("does not match", result["error"])

    def test_failed_hill_can_close_without_delivery_only_after_all_ownership_ends(self):
        actual_popen = subprocess.Popen

        def dispatch(argv, **kwargs):
            return mock.Mock() if "_run" in argv else actual_popen(argv, **kwargs)

        with mock.patch("workspace_preflight.require_workspace_trust"), \
             mock.patch.object(koth.subprocess, "Popen", side_effect=dispatch):
            started = koth.control("start", copy.deepcopy(self.request))
        run = Path(started["run_dir"])
        journal = koth.journal(run)
        journal.append("phase", phase="stopped")
        journal.append("grading", commit="pending", entry_id="seed", job_file="pending")
        with self.assertRaisesRegex(ValueError, "finish owned cleanup"):
            koth.control("close", {"run_dir": str(run)})
        journal.append("grading")
        journal.append("referee", id="referee", state="running")
        with self.assertRaisesRegex(ValueError, "finish owned cleanup"):
            koth.control("close", {"run_dir": str(run)})
        journal.append("referee", id="referee", state="cancelled")
        closed = koth.control("close", {"run_dir": str(run)})
        self.assertEqual(closed["phase"], "closed")
        self.assertEqual(closed["reason"], "no eligible champion")
        self.assertIsNone(closed["delivery"])

    def test_killed_scorer_child_holds_lock_until_exact_identity_recovery(self):
        (self.repo / "metric.py").write_text("import time\ntime.sleep(30)\nprint('{\"cost\":7}')\n")
        kg.git(self.repo, "add", ".")
        kg.git(self.repo, "commit", "-qm", "long metric fixture")
        contract = koth_scorer.prepare(self.repo, {**self.spec, "timeout_seconds": 35})
        folder = self.root / "orphan-job"
        folder.mkdir()
        job = folder / "job.json"
        job.write_text(json.dumps({"commit": contract["seed"], "contract": contract}))
        lock_path = self.root / "inherited.lock"
        code = ("import sys; from pathlib import Path; import koth_scorer,koth; "
                "koth_scorer.DEFAULT_LOCK=Path(sys.argv[2]); koth.score_process(Path(sys.argv[1]))")
        argv = [sys.executable, "-c", code, str(job), str(lock_path)]
        scorer = subprocess.Popen(argv, cwd=Path(koth.__file__).parent, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        child = None
        try:
            until = time.monotonic() + 5
            while not (folder / "children.json").exists() and time.monotonic() < until:
                time.sleep(.02)
            self.assertTrue((folder / "children.json").exists())
            child = json.loads((folder / "children.json").read_text())[0]
            self.assertEqual(koth.process_identity(child["pid"]), child["identity"])
            scorer.kill()
            scorer.communicate(timeout=3)
            with lock_path.open("a+") as descriptor:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                recovered = subprocess.run(argv, cwd=Path(koth.__file__).parent,
                                           capture_output=True, timeout=5)
                self.assertEqual(recovered.returncode, 0, recovered.stderr.decode())
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertNotEqual(koth.process_identity(child["pid"]), child["identity"])
            result = json.loads((folder / "result.json").read_text())
            self.assertFalse(result["ok"])
            self.assertIn("worktree path already exists", result["error"])
            self.assertTrue((folder / "evidence/tree").exists())
            self.assertEqual((self.repo / "source.txt").read_text(), "7\n")
        finally:
            if scorer.poll() is None:
                scorer.kill()
                scorer.communicate(timeout=3)
            if child and koth.process_identity(child["pid"]) == child["identity"]:
                os.killpg(child["group"], signal.SIGKILL)


if __name__ == "__main__":
    unittest.main()
