from __future__ import annotations

import copy
from concurrent.futures import ThreadPoolExecutor
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

import koth_scorer


class ScorerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="redline-scorer-")
        self.root = Path(self.temporary.name).resolve()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        (self.repo / "source.txt").write_text("7\n")
        (self.repo / "package.json").write_text('{"arbitrary":true}\n')
        (self.repo / "smoke.py").write_text("raise SystemExit(0)\n")
        (self.repo / "metric.py").write_text(
            "import json\nfrom pathlib import Path\n"
            "print(json.dumps({'cost': int(Path('source.txt').read_text())}))\n")
        self.commit()
        self.spec = {"scope": ["source.txt"], "objective": "Reduce actual cost while responding",
                     "smoke_files": ["smoke.py"], "smoke_argv": [sys.executable, "smoke.py"],
                     "metric_files": ["metric.py"], "metric_argv": [sys.executable, "metric.py"],
                     "metrics": [{"name": "cost", "direction": "min"}], "timeout_seconds": 5}
        self.lock = self.root / "scoring.lock"

    def tearDown(self):
        self.temporary.cleanup()

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                                        "-c", "user.name=Scorer Fixture", "-c", "user.email=scorer@fixture.invalid",
                                        *args], cwd=self.repo, stderr=subprocess.PIPE).decode().strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def prepare(self, **changes):
        return koth_scorer.prepare(self.repo, {**self.spec, **changes})

    def score(self, contract=None, label="receipt", commit=None):
        return koth_scorer.score(contract or self.prepare(), commit or self.git("rev-parse", "HEAD"),
                                 self.root / label, self.lock)

    def test_exact_two_commands_measure_candidate_and_pin_only_declared_inputs(self):
        timeline = self.root / "order"
        (self.repo / "metric.py").write_text(
            "import json\nfrom pathlib import Path\n"
            f"with Path({str(timeline)!r}).open('a') as h: h.write('metric\\n')\n"
            "print(json.dumps({'cost':int(Path('source.txt').read_text()),'latency':1}))\n")
        (self.repo / "smoke.py").write_text(
            "from pathlib import Path\n"
            f"with Path({str(timeline)!r}).open('a') as h: h.write('smoke\\n')\n"
            "raise SystemExit(0 if Path('source.txt').read_text() == '3\\n' else 1)\n")
        self.commit()
        spec = copy.deepcopy(self.spec)
        contract = self.prepare(metrics=[{"name": "latency", "direction": "min"},
                                         {"name": "cost", "direction": "min"}])
        self.assertEqual(self.spec, spec)
        self.assertEqual(set(contract["input_hashes"]), {"metric.py", "smoke.py"})
        self.assertNotIn("samples", contract)
        self.assertNotIn("tripwire", contract)
        (self.repo / "source.txt").write_text("3\n")
        # Scope capture is the engine's concern. Arbitrary config is not another
        # pinned evaluator input or a hidden verification command.
        (self.repo / "package.json").write_text('{"arbitrary":false}\n')
        candidate = self.commit()
        result = self.score(contract, commit=candidate)
        self.assertTrue(result["eligible"], result["errors"])
        self.assertFalse(result["infrastructure_error"])
        self.assertEqual(result["metrics"], {"latency": 1, "cost": 3})
        self.assertEqual(list(result["metrics"]), ["latency", "cost"])
        self.assertEqual(timeline.read_text(), "metric\nsmoke\n")
        self.assertEqual(result["measures"]["returncode"], 0)
        self.assertEqual(result["smoke"]["returncode"], 0)
        self.assertLessEqual(result["started_at"], result["ended_at"])
        self.assertEqual(json.loads((self.root / "receipt/score.json").read_text()), result)
        self.assertNotIn("test", json.dumps(result).lower())
        self.assertNotIn("checks", result)
        self.assertNotIn("samples", result)
        self.assertFalse((self.root / "receipt/tree").exists())
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertEqual(self.git("rev-parse", "HEAD"), candidate)
        with self.assertRaisesRegex(ValueError, "immutable receipt"):
            self.score(contract, commit=candidate)

    def test_fixed_inputs_metadata_and_retired_fields_are_enforced(self):
        with self.assertRaisesRegex(ValueError, "overlaps fixed"):
            self.prepare(scope=["source.txt", "metric.py"])
        for key, value in {"acceptance_files": [], "falsifiers": [], "samples": 1}.items():
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "deprecated"):
                self.prepare(**{key: value})
        for name in ["tests_passed", "unit_tests", "testsPassed", "pytest_count"]:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "actual outcome"):
                self.prepare(metrics=[{"name": name, "direction": "max"}])
        for name in ["metric.py", "smoke.py"]:
            with self.subTest(name=name):
                contract = self.prepare()
                (self.repo / name).write_text((self.repo / name).read_text() + "# modified\n")
                candidate = self.commit()
                with self.assertRaisesRegex(ValueError, "fixed evaluator input changed"):
                    koth_scorer.verify_inputs(self.repo, contract)
                result = self.score(contract, label=name, commit=candidate)
                self.assertFalse(result["eligible"])
                self.assertTrue(result["infrastructure_error"])
                self.assertIn("fixed evaluator input changed", " ".join(result["errors"]))
                self.assertIsNone(result["measures"])
                self.assertIsNone(result["smoke"])
        contract = self.prepare()
        contract["objective"] = "Changed after freezing"
        result = self.score(contract, label="metadata")
        self.assertTrue(result["infrastructure_error"])
        self.assertIn("contract digest changed", " ".join(result["errors"]))

    def test_metric_json_requires_exact_finite_numbers_and_still_runs_smoke(self):
        outputs = ['{"cost": NaN}', '{"cost": Infinity}', '{"cost": true}', '{"cost": "7"}',
                   '{"cost": 1, "extra": 2}', '{"cost": 1, "cost": 2}']
        for index, output in enumerate(outputs):
            with self.subTest(output=output):
                (self.repo / "metric.py").write_text("print(" + repr(output) + ")\n")
                self.commit()
                result = self.score(label=f"json-{index}")
                self.assertFalse(result["eligible"])
                self.assertFalse(result["infrastructure_error"])
                self.assertEqual(result["metrics"], {})
                self.assertTrue(result["measures"]["ran"])
                self.assertTrue(result["smoke"]["ran"])
                self.assertEqual(result["smoke"]["returncode"], 0)

    def test_smoke_failure_command_fault_and_shared_deadline_have_distinct_receipts(self):
        for code in (1, 2):
            with self.subTest(code=code):
                (self.repo / "smoke.py").write_text(f"raise SystemExit({code})\n")
                self.commit()
                result = self.score(label=f"exit-{code}")
                self.assertFalse(result["eligible"])
                self.assertFalse(result["infrastructure_error"])
                self.assertEqual(result["measures"]["returncode"], 0)
                self.assertEqual(result["smoke"]["returncode"], code)
        (self.repo / "metric.py").write_text("raise SystemExit(1)\n")
        (self.repo / "smoke.py").write_text("raise SystemExit(0)\n")
        self.commit()
        result = self.score(label="metric-fault")
        self.assertFalse(result["infrastructure_error"])
        self.assertTrue(result["smoke"]["ran"])
        (self.repo / "metric.py").write_text("import time\ntime.sleep(.6)\nprint('{\"cost\":7}')\n")
        (self.repo / "smoke.py").write_text("import time\ntime.sleep(.6)\n")
        self.commit()
        result = self.score(self.prepare(timeout_seconds=1), label="deadline")
        self.assertTrue(result["infrastructure_error"])
        self.assertEqual(result["measures"]["returncode"], 0)
        self.assertTrue(result["smoke"]["ran"])
        self.assertIn("shared evaluation deadline", result["smoke"]["error"])
        self.assertLess(result["seconds"], 2)
        (self.repo / "metric.py").write_text("print('{\"cost\":7}')\n")
        (self.repo / "smoke.py").write_text("raise SystemExit(0)\n")
        self.commit()
        self.assertTrue(self.score(label="after-deadline")["eligible"])

    def test_source_or_index_changes_in_evaluator_invalidate_score_and_preserve_owner(self):
        scripts = [
            "from pathlib import Path\nPath('source.txt').write_text('0\\n')\nprint('{\"cost\":0}')\n",
            "import subprocess\nsubprocess.run(['git','update-index','--skip-worktree','source.txt'],check=True)\n"
            "print('{\"cost\":7}')\n",
        ]
        for index, script in enumerate(scripts):
            with self.subTest(index=index):
                (self.repo / "metric.py").write_text(script)
                self.commit()
                result = self.score(label=f"source-{index}")
                self.assertFalse(result["eligible"])
                self.assertTrue(result["infrastructure_error"])
                self.assertIn("evaluator changed source or index", " ".join(result["errors"]))
                self.assertIsNone(result["smoke"])
                self.assertEqual((self.repo / "source.txt").read_text(), "7\n")
                self.assertEqual(self.git("status", "--porcelain"), "")

    def test_cancellation_interrupts_lock_wait_and_reaps_live_process(self):
        waiting = threading.Event()

        class Cancellation(threading.Event):
            def wait(self, timeout=None):
                waiting.set()
                return super().wait(timeout)

        cancellation = Cancellation()
        contract = self.prepare()
        with self.lock.open("w") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(koth_scorer.score, contract, contract["seed"],
                                         self.root / "waiting", self.lock, cancel_event=cancellation)
                self.assertTrue(waiting.wait(2))
                cancellation.set()
                result = future.result(timeout=3)
        self.assertTrue(result["infrastructure_error"])
        self.assertIsNone(result["started_at"])
        self.assertIn("cancelled", " ".join(result["errors"]))
        self.assertFalse((self.root / "waiting/tree").exists())
        (self.repo / "metric.py").write_text("import time\ntime.sleep(10)\n")
        self.commit()
        contract, cancellation, children = self.prepare(), threading.Event(), []

        def child_started(child):
            children.append(child)
            cancellation.set()

        began = time.monotonic()
        result = koth_scorer.score(contract, contract["seed"], self.root / "running", self.lock,
                                   started_child=child_started, cancel_event=cancellation)
        self.assertLess(time.monotonic() - began, 3)
        self.assertTrue(result["infrastructure_error"])
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll())
        self.assertFalse((self.root / "running/tree").exists())

    def test_independent_processes_serialize_both_commands_under_shared_host_lock(self):
        timeline = self.root / "timeline.jsonl"
        for name, kind in [("metric.py", "metric"), ("smoke.py", "smoke")]:
            (self.repo / name).write_text(
                "import json, os, time\nfrom pathlib import Path\n"
                f"p=Path({str(timeline)!r})\n"
                "def event(kind):\n"
                "    with p.open('a') as h: h.write(json.dumps([kind,os.getppid(),time.time_ns()])+'\\n')\n"
                f"event('{kind}-start')\ntime.sleep(.2)\nevent('{kind}-end')\n"
                + ("print('{\"cost\":7}')\n" if kind == "metric" else ""))
        commit = self.commit()
        frozen = self.root / "contract.json"
        frozen.write_text(json.dumps(self.prepare()))
        code = ("import json,sys; from pathlib import Path; import koth_scorer; "
                "r=koth_scorer.score(json.loads(Path(sys.argv[1]).read_text()),sys.argv[2],"
                "Path(sys.argv[3]),Path(sys.argv[4])); print(json.dumps(r)); "
                "sys.exit(0 if r['eligible'] else 1)")
        processes = [subprocess.Popen([sys.executable, "-c", code, str(frozen), commit,
                                       str(self.root / f"process-{index}"), str(self.lock)],
                                      cwd=Path(koth_scorer.__file__).parent, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) for index in range(2)]
        results = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=20)
            self.assertEqual(process.returncode, 0, stderr or stdout)
            results.append(json.loads(stdout))
        events = [json.loads(line) for line in timeline.read_text().splitlines()]
        self.assertEqual([event[0] for event in events],
                         ["metric-start", "metric-end", "smoke-start", "smoke-end"] * 2)
        self.assertEqual(len({event[1] for event in events[:4]}), 1)
        self.assertEqual(len({event[1] for event in events[4:]}), 1)
        self.assertNotEqual(events[0][1], events[4][1])
        self.assertGreaterEqual(events[4][2], events[3][2])
        first, second = sorted(results, key=lambda result: result["started_at"])
        self.assertGreaterEqual(second["started_at"], first["ended_at"])
        self.assertGreater(second["lock_wait_seconds"], .1)


if __name__ == "__main__":
    unittest.main()
