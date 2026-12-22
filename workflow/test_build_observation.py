"""Focused behavior proofs for source-bound observation and continuation."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

import build_worker
import build_observation


class BuildObservationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.owner = self.root / "project"
        self.owner.mkdir()
        (self.owner / "search.py").write_text('print("generic page")\n')
        self.session = self.root / "session"
        self.session.mkdir()
        self.jobs = self.root / "jobs"
        self.enterContext(mock.patch.object(build_worker, "jobs_root", return_value=self.jobs))
        # A host with ~/.config/claude-omc/build-storage.json (the droplet) would
        # otherwise create real job folders on its storage volume, and the second
        # run fails on the folder the first run left behind.
        self.enterContext(mock.patch.object(build_worker.build_storage, "configuration", return_value=None))

    def recipe(self, body):
        return [sys.executable, "-B", "-c", textwrap.dedent("""\
            import json, os, pathlib, subprocess, sys, time
            result_path = pathlib.Path(os.environ["OMC_OBSERVATION_RESULT"])
            artifact_dir = pathlib.Path(os.environ["OMC_OBSERVATION_DIR"])
            source_tree = os.environ["OMC_OBSERVATION_SOURCE_TREE"]
        """) + textwrap.dedent(body)]

    def observe(self, body, **request):
        request.setdefault("workspace", str(self.owner))
        if request.get("id"):
            request.pop("workspace", None)
        return build_worker.control("observe", {
            "outcome": "Selecting a search result opens its exact passage",
            "argv": self.recipe(body),
            **request,
        }, self.session)

    def supported_recipe(self):
        return """\
            actual = subprocess.check_output([sys.executable, "-B", "search.py"], text=True).strip()
            (artifact_dir / "selection.txt").write_text(actual)
            result_path.write_text(json.dumps({
                "finding": "supported" if actual == "passage:42" else "contradicted",
                "observed": "Selection opened " + actual,
                "runtime": {"target": "local search CLI", "source_tree": source_tree},
                "artifacts": ["selection.txt"],
            }))
        """

    def test_lead_only_plain_folder_observes_real_cli_without_initializing_project(self):
        (self.owner / "search.py").write_text('print("passage:42")\n')
        before = {str(p.relative_to(self.owner)): p.read_bytes() for p in self.owner.rglob("*") if p.is_file()}
        receipt = self.observe(self.supported_recipe())
        self.assertEqual(receipt["finding"], "supported")
        self.assertEqual(receipt["runtime"]["binding"], "reported")
        self.assertTrue(receipt["source_unchanged"])
        self.assertEqual(receipt["source"]["workspace"], str(self.owner))
        self.assertTrue(receipt["source"]["tree"])
        self.assertEqual(receipt["observed"], "Selection opened passage:42")
        self.assertTrue(Path(receipt["receipt"]).is_file())
        self.assertTrue(receipt["artifacts"])
        self.assertFalse((self.owner / ".git").exists())
        after = {str(p.relative_to(self.owner)): p.read_bytes() for p in self.owner.rglob("*") if p.is_file()}
        self.assertEqual(after, before)

    def test_observation_preserves_existing_git_index_and_dirty_files(self):
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=self.owner, stderr=subprocess.DEVNULL)
        git("init", "--template=")
        git("add", "search.py")
        git("-c", "user.name=Observation test", "-c", "user.email=test@localhost",
            "-c", "commit.gpgsign=false", "commit", "-m", "baseline")
        (self.owner / "search.py").write_text('print("staged passage")\n')
        git("add", "search.py")
        (self.owner / "search.py").write_text('print("passage:42")\n')
        (self.owner / "unrelated.txt").write_text("keep this untracked file\n")
        status = git("status", "--porcelain=v1", "-z")
        staged = git("diff", "--cached", "--binary")
        unstaged = git("diff", "--binary")
        receipt = self.observe(self.supported_recipe())
        self.assertEqual(receipt["finding"], "supported")
        self.assertEqual(git("status", "--porcelain=v1", "-z"), status)
        self.assertEqual(git("diff", "--cached", "--binary"), staged)
        self.assertEqual(git("diff", "--binary"), unstaged)

    def test_zero_exit_without_structured_result_is_inconclusive(self):
        receipt = self.observe('print("Command succeeded, but no behavior was reported")\n')
        self.assertEqual(receipt["finding"], "inconclusive")
        self.assertIn("Command succeeded", (Path(receipt["receipt"]).parent / "stdout.log").read_text())
        self.assertEqual(receipt["runtime"]["binding"], "unknown")

    def test_empty_ancestor_git_marker_is_not_a_repository_but_owned_marker_is_preserved(self):
        (self.root / ".git").mkdir()
        (self.owner / "search.py").write_text('print("passage:42")\n')
        receipt = self.observe(self.supported_recipe())
        self.assertEqual(receipt["finding"], "supported")
        self.assertFalse((self.owner / ".git").exists())
        (self.owner / ".git").mkdir()
        with self.assertRaises(ValueError):
            self.observe(self.supported_recipe())
        self.assertEqual(list((self.owner / ".git").iterdir()), [])

    def test_mismatched_runtime_is_not_bound_to_captured_source(self):
        receipt = self.observe("""\
            result_path.write_text(json.dumps({
                "finding": "supported", "observed": "Production shows the expected passage",
                "runtime": {"target": "production", "build_id": "older-release", "source_tree": "0" * 40},
            }))
        """)
        self.assertEqual(receipt["runtime"]["binding"], "mismatch")
        self.assertNotEqual(receipt["source"]["tree"], receipt["runtime"]["source_tree"])
        self.assertEqual(receipt["runtime"]["build_id"], "older-release")
        self.assertEqual(receipt["finding"], "inconclusive")
        self.assertEqual(receipt["reported_finding"], "supported")

    def test_source_change_during_observation_is_detected(self):
        receipt = self.observe("""\
            source = pathlib.Path("search.py")
            before = source.stat()
            source.write_text(source.read_text().replace("generic page", "passage:0042"))
            os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns))
            result_path.write_text(json.dumps({
                "finding": "supported", "observed": "Recipe changed the program before reporting",
                "runtime": {"target": "local CLI", "source_tree": source_tree},
            }))
        """)
        self.assertFalse(receipt["source_unchanged"])
        self.assertEqual(receipt["finding"], "inconclusive")
        self.assertIn("passage:0042", (self.owner / "search.py").read_text())

    def test_timeout_preserves_partial_stdout_and_stops_spawned_child(self):
        pid_path = self.root / "child.pid"
        child = "import time; time.sleep(30)"
        body = f"""\
            child = subprocess.Popen([sys.executable, "-c", {child!r}])
            pathlib.Path({str(pid_path)!r}).write_text(str(child.pid))
            print("partial observation reached the product", flush=True)
            time.sleep(30)
        """
        def cleanup_child():
            if pid_path.exists():
                try:
                    os.killpg(os.getpgid(int(pid_path.read_text())), signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.addCleanup(cleanup_child)
        started = time.monotonic()
        receipt = self.observe(body, timeout_seconds=1)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(receipt["finding"], "inconclusive")
        self.assertIn("timeout", receipt.get("error", "").lower())
        self.assertIn("partial observation reached the product",
                      (Path(receipt["receipt"]).parent / "stdout.log").read_text())
        self.assertTrue(pid_path.exists(), "Recipe must have spawned its child before timing out")
        pid = int(pid_path.read_text())
        def running():
            result = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
            return result.returncode == 0 and bool(result.stdout.strip()) and not result.stdout.strip().startswith("Z")
        try:
            deadline = time.monotonic() + 2
            while running() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertFalse(running(), "Observation timeout left a spawned child running")
        finally:
            if running():
                os.kill(pid, signal.SIGKILL)

    def test_artifact_escape_cannot_be_presented_as_valid_evidence(self):
        private = self.root / "outside.txt"
        private.write_text("Unrelated file must not be collected")
        receipt = self.observe(f"""\
            (artifact_dir / "escape.txt").symlink_to({str(private)!r})
            result_path.write_text(json.dumps({{
                "finding": "supported", "observed": "Claims unrelated file as supporting evidence",
                "runtime": {{"target": "local CLI", "source_tree": source_tree}},
                "artifacts": ["escape.txt"],
            }}))
        """)
        self.assertEqual(receipt["finding"], "inconclusive")
        self.assertTrue(receipt.get("error"))
        self.assertEqual(private.read_text(), "Unrelated file must not be collected")

    def test_signal_interruption_retains_receipt_and_stops_recipe_children(self):
        pid_path = self.root / "interrupted-child.pid"
        child_code = "import time; time.sleep(30)"
        request = {
            "workspace": str(self.owner), "outcome": "Open the selected passage", "timeout_seconds": 20,
            "argv": self.recipe(f"""\
                child = subprocess.Popen([sys.executable, "-c", {child_code!r}])
                print("partial result before interruption", flush=True)
                time.sleep(0.1)
                pathlib.Path({str(pid_path)!r}).write_text(str(child.pid))
                time.sleep(30)
            """),
        }
        collector = subprocess.Popen([
            sys.executable, "-B", str(Path(build_worker.__file__).resolve()), "observe", "--input", json.dumps(request),
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env={**os.environ, "OMC_MOD_SESSION": str(self.session)})
        def cleanup():
            if collector.poll() is None:
                collector.kill()
                collector.wait(timeout=5)
            collector.stdout.close()
            collector.stderr.close()
            if pid_path.exists():
                try:
                    os.killpg(os.getpgid(int(pid_path.read_text())), signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.addCleanup(cleanup)
        deadline = time.monotonic() + 5
        while not pid_path.exists() and collector.poll() is None and time.monotonic() < deadline:
            time.sleep(0.025)
        self.assertTrue(pid_path.exists(), "Collector did not start the real recipe")
        collector.send_signal(signal.SIGTERM)
        stdout, stderr = collector.communicate(timeout=5)
        self.assertEqual(collector.returncode, 0, stderr)
        result = json.loads(stdout)
        self.assertTrue(result["ok"])
        receipt = result["data"]
        self.assertEqual(receipt["status"], "interrupted")
        self.assertEqual(receipt["finding"], "inconclusive")
        self.assertIn("signal", receipt.get("error", "").lower())
        self.assertEqual(json.loads(Path(receipt["receipt"]).read_text())["status"], "interrupted")
        self.assertIn("partial result before interruption",
                      (Path(receipt["receipt"]).parent / "stdout.log").read_text())
        pid = int(pid_path.read_text())
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
        self.assertTrue(state.returncode != 0 or not state.stdout.strip() or state.stdout.strip().startswith("Z"),
                        "Signal interruption left a recipe child running")

    def test_observed_failure_drives_same_worktree_repair_and_honest_delivery(self):
        def complete_provider(directory, **request):
            (directory / "prompt.txt").write_text(request["prompt"])
            (directory / "launch.json").write_text(json.dumps({
                "created_at": time.time(), "token_allowance": request["token_allowance"],
                "timeout_seconds": request["timeout_seconds"],
            }))
            if directory.name == "runner" and directory.parent.name == "0002":
                (request["workspace"] / "search.py").write_text('print("passage:42")\n')
            (directory / "result.json").write_text(json.dumps({
                "done": True, "ok": True, "writers_stopped": True,
                "usage_complete": True, "tokens": 10, "elapsed_seconds": 1,
                "structured": {"mechanism": "fixture", "summary": "Provider fixture only"},
            }))
        with mock.patch.object(build_worker.runner, "start", side_effect=complete_provider):
            original = build_worker.control("start", {
                "id": "search", "workspace": str(self.owner), "objective": "Open the exact search passage",
                "scope": ["search.py"], "outcomes": ["Selecting a search result opens its exact passage"],
            }, self.session)
            failed = self.observe(self.supported_recipe(), id="search")
            self.assertEqual(failed["finding"], "contradicted")
            self.assertEqual(failed["observed"], "Selection opened generic page")
            after_observation = build_worker.control("status", {"id": "search"}, self.session)
            self.assertLess(after_observation["budget"]["seconds_remaining"], original["budget"]["seconds_remaining"])
            self.assertGreaterEqual(after_observation["budget"]["seconds_used"],
                                    original["budget"]["seconds_used"] + failed["elapsed_seconds"] - 0.1)
            continued = build_worker.control("push", {
                "id": "search", "target": "Preserve the passage identifier through navigation",
            }, self.session)
            self.assertEqual(continued["workspace"], original["workspace"])
            self.assertEqual(continued["attempt"], 2)
            prompt = (build_worker.current(self.jobs / "search", continued) / "prompt.txt").read_text()
            self.assertIn(failed["observed"], prompt)
            self.assertIn(failed["receipt"], prompt)
            passed = self.observe(self.supported_recipe(), id="search")
            self.assertEqual(passed["finding"], "supported")
            self.assertEqual(passed["observed"], "Selection opened passage:42")
            self.assertNotEqual(failed["source"]["tree"], passed["source"]["tree"])
            delivered = build_worker.control("integrate", {"id": "search"}, self.session)
            self.assertEqual((self.owner / "search.py").read_text(), 'print("passage:42")\n')
            self.assertTrue(delivered["observations"])
            self.assertIn(passed["receipt"], json.dumps(delivered["observations"]))
            self.assertIn(passed["receipt"], json.dumps(delivered["integration"]["observations"]))
            self.assertNotIn(failed["receipt"], json.dumps(delivered["integration"]["observations"]))
            self.assertIn("not committed, deployed", delivered["integration"]["note"])
            self.assertFalse((self.owner / ".git").exists())

    def test_hard_killed_collector_is_recovered_without_losing_source_or_partial_evidence(self):
        original_source = (self.owner / "search.py").read_bytes()
        pid_path = self.root / "orphan-child.pid"
        child_code = "import time; time.sleep(30)"
        request = {
            "workspace": str(self.owner), "outcome": "Open the selected passage", "timeout_seconds": 20,
            "argv": self.recipe(f"""\
                child = subprocess.Popen([sys.executable, "-c", {child_code!r}])
                (artifact_dir / "partial.txt").write_text("Captured product response before interruption")
                print("partial output before collector death", flush=True)
                time.sleep(0.1)
                pathlib.Path({str(pid_path)!r}).write_text(str(child.pid))
                time.sleep(30)
            """),
        }
        collector = subprocess.Popen([
            sys.executable, "-B", str(Path(build_worker.__file__).resolve()), "observe", "--input", json.dumps(request),
        ], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env={**os.environ, "OMC_MOD_SESSION": str(self.session)})
        def cleanup():
            if collector.poll() is None:
                collector.kill()
                collector.wait(timeout=5)
            collector.stdout.close()
            collector.stderr.close()
            if pid_path.exists():
                try:
                    os.killpg(os.getpgid(int(pid_path.read_text())), signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.addCleanup(cleanup)
        deadline = time.monotonic() + 5
        while not pid_path.exists() and collector.poll() is None and time.monotonic() < deadline:
            time.sleep(0.025)
        self.assertTrue(pid_path.exists(), "Collector did not start the real recipe")
        receipt_paths = list((self.session / "observations").glob("*/receipt.json"))
        self.assertEqual(len(receipt_paths), 1)
        before = json.loads(receipt_paths[0].read_text())
        self.assertEqual(before["status"], "running")
        self.assertTrue(build_worker.runner._alive(before["child"]))
        collector.kill()
        collector.communicate(timeout=5)
        self.assertEqual(collector.returncode, -signal.SIGKILL)

        rows = build_observation.summaries(self.session)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "interrupted")
        self.assertEqual(rows[0]["finding"], "inconclusive")
        self.assertIn("Collector exited", rows[0]["error"])
        saved = json.loads(receipt_paths[0].read_text())
        self.assertEqual(saved["status"], "interrupted")
        self.assertFalse(build_worker.runner._alive(before["child"]))
        self.assertIsNone(build_worker.runner.process_identity(int(pid_path.read_text())))
        self.assertEqual((self.owner / "search.py").read_bytes(), original_source)
        self.assertFalse((self.owner / ".git").exists())
        self.assertIn("partial output before collector death",
                      (receipt_paths[0].parent / "stdout.log").read_text())
        self.assertEqual((receipt_paths[0].parent / "partial.txt").read_text(),
                         "Captured product response before interruption")


    def test_reuse_requires_unchanged_source_question_recipe_external_inputs_runtime_and_artifacts(self):
        recipe = self.supported_recipe().replace('"target": "local search CLI"', '"target": "local search CLI", "build_id": "v1"')
        same = dict(reuse=True, runtime_target="local search CLI", build_id="v1", inputs_sha256="1" * 64)
        first = self.observe(recipe, **same)
        with mock.patch.object(build_observation, "_run", side_effect=AssertionError("duplicate execution")):
            hit = self.observe(recipe, **same)
        self.assertTrue(hit["reused"])
        self.assertEqual(hit["id"], first["id"])
        self.assertEqual(len(build_observation.summaries(self.session)), 1)
        Path(first["artifacts"][0]["path"]).write_text("altered")
        second = self.observe(recipe, **same)
        self.assertNotEqual(second["id"], first["id"])
        (self.owner / "search.py").write_text('print("passage:42")\n')
        third = self.observe(recipe, **same)
        self.assertEqual(third["finding"], "supported")
        self.assertNotEqual(second["id"], third["id"])
        for changed in ({"inputs_sha256": "2" * 64}, {"outcome": "Different task"}, {"build_id": "v2"},
                        {"runtime_target": "remote"}, {"argv": self.recipe(recipe + "\n")}, {"reuse": False}):
            fresh = self.observe(recipe, **{**same, **changed})
            self.assertFalse(fresh.get("reused"))
            if {"runtime_target", "build_id"}.intersection(changed):
                self.assertEqual(fresh["finding"], "inconclusive")
        with self.assertRaisesRegex(ValueError, "reuse requires"):
            self.observe(recipe, reuse=True)

    def test_two_blind_reviews_receive_only_actual_renders_and_neutral_outcome(self):
        recipe = """
            import base64
            png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
            (artifact_dir / "best-version.png").write_bytes(png + b"ROUND")
            (artifact_dir / "notes.txt").write_text("builder opinion")
            result_path.write_text(json.dumps({"finding":"inconclusive","observed":"builder opinion",
                "artifacts":["best-version.png","notes.txt"]}))
        """
        def review(label):
            observation = self.observe(recipe.replace("ROUND", label))
            return build_worker.control("critique", {"observation_id": observation["id"]}, self.session)
        with mock.patch.object(build_worker.runner, "start") as launch:
            first = review("one")
            self.assertTrue(launch.call_args.kwargs["read_only"])
            self.assertEqual(launch.call_args.kwargs["model"], "claude-opus-5-6")
            self.assertEqual(first["critique"]["round"], 1)
            self.assertNotIn("builder opinion", launch.call_args.kwargs["prompt"])
            self.assertNotIn("best-version", launch.call_args.kwargs["prompt"])
            self.assertEqual(sorted(p.name for p in Path(first["workspace"]).iterdir()), [".git", "view-1.png"])
            self.assertEqual(first["budget"]["max_seconds"], 120)
            with self.assertRaisesRegex(ValueError, "read-only"):
                build_worker.control("integrate", {"id": first["id"]}, self.session)
            with self.assertRaisesRegex(ValueError, "changed product"):
                review("one")
            (self.jobs / first["id"] / "runner/result.json").write_text('{"ok":true}')
            self.assertEqual(review("two")["critique"]["round"], 2)
            with self.assertRaisesRegex(ValueError, "two rounds"):
                review("three")
            self.assertEqual(launch.call_count, 2)


if __name__ == "__main__":
    unittest.main()
