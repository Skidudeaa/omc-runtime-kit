import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

import build_worker
import mod_bridge
import doctrine

REAL_RUNNER_START = build_worker.runner.start


class OutcomeContinuationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.owner = self.root / "project"
        self.owner.mkdir()
        (self.owner / "search.py").write_text("def search():\n    return []\n")
        self.session = self.root / "session"
        self.jobs = self.root / "jobs"
        self.enterContext(mock.patch.object(build_worker, "jobs_root", return_value=self.jobs))
        self.enterContext(mock.patch.object(build_worker.build_storage, "configuration", return_value=None))
        self.enterContext(mock.patch.object(build_worker.runner, "start", side_effect=self.complete_provider))

    def complete_provider(self, directory, **request):
        (directory / "prompt.txt").write_text(request["prompt"])
        (directory / "launch.json").write_text(json.dumps({
            "created_at": time.time(), "token_allowance": request["token_allowance"],
            "timeout_seconds": request["timeout_seconds"]}))
        (directory / "result.json").write_text(json.dumps({
            "done": True, "ok": True, "writers_stopped": True,
            "usage_complete": True, "tokens": 10, "elapsed_seconds": 1,
            "structured": {"mechanism": "fixture", "summary": "Provider fixture only"}}))

    def test_argon_challenge_inherits_selection_on_push_and_can_switch_back(self):
        first = self.build("start", workspace=str(self.owner), objective="Connected search", scope=["search.py"],
                           model="astra", effort="xhigh")
        (Path(first["workspace"]) / "search.py").write_text("def search():\n    return ['rival-source']\n")
        rival = self.build("challenge", id=first["id"], model="argon")
        self.assertEqual((rival["provider"], rival["model"], rival["effort"]),
                         ("antigravity", "gemini-4-argon", "high"))
        prompt = (build_worker.job_path(rival["id"]) / "runner/prompt.txt").read_text()
        self.assertIn("source_patch", prompt)
        self.assertIn("rival-source", prompt)
        pushed = self.build("push", id=rival["id"], target="Connect search to its caller")
        self.assertEqual((pushed["provider"], pushed["model"], pushed["effort"]),
                         ("antigravity", "gemini-4-argon", "high"))
        self.assertEqual(pushed["attempt"], 2)
        switched = self.build("challenge", id=pushed["id"], model="sol")
        self.assertEqual((switched["provider"], switched["model"], switched["effort"]),
                         ("codex", "gpt-6.1-sol", "medium"))
        self.assertEqual(switched["seed"], first["seed"])

    def test_google_settings_cannot_be_delivered_as_product_source(self):
        job = self.build("start", workspace=str(self.owner), objective="Connected search", scope=["search.py"], model="argon")
        settings = Path(job["workspace"]) / ".gemini/settings.json"
        settings.parent.mkdir()
        settings.write_text('{"permissions":{"allow":["command(*)"]}}')
        with self.assertRaisesRegex(ValueError, "instruction/security"):
            self.build("integrate", id=job["id"])
        self.assertFalse((self.owner / ".gemini").exists())

    def build(self, operation, **request):
        return mod_bridge.execute("build", {"operation": operation, "request": request}, self.session)["data"]

    def expect_context(self, job, outcomes):
        self.assertEqual(self.build("status", id=job["id"])["outcomes"], outcomes)
        folder = self.jobs / job["id"]
        self.assertEqual(json.loads((folder / "job.json").read_text())["outcomes"], outcomes)
        directory = build_worker.current(folder, job)
        prompt = (directory / "prompt.txt").read_text()
        context = prompt.split("Outcome examples (context, not an exhaustive acceptance contract):\n", 1)[1]
        self.assertEqual(json.loads(context.split("\nOriginal implementation brief:", 1)[0]), outcomes)
        receipt = folder / "first-attempt.json" if job["attempt"] == 1 else directory.parent / "attempt.json"
        self.assertEqual(json.loads(receipt.read_text())["outcomes"], outcomes)
        self.assertEqual(self.build("diff", id=job["id"])["outcomes"], outcomes)

    def test_push_and_challenge_retain_outcomes_and_gap_evidence(self):
        outcomes = ["Find a saved annotation", "Open its exact passage"]
        original = self.build("start", id="search", workspace=str(self.owner),
                              objective="Connect annotation search", scope=["search.py"], outcomes=outcomes)
        self.expect_context(original, outcomes)
        tree = Path(original["workspace"])
        (tree / "search.py").write_text('def search():\n    return ["saved annotation"]\n')
        continued = self.build("push", id="search", target="Open the result passage",
                               brief="search.py returns results without invoking passage navigation")
        self.expect_context(continued, outcomes)
        rival = self.build("challenge", id="search", new_id="rival", target="Connect passage navigation")
        self.expect_context(rival, outcomes)
        self.assertIn("returns results without invoking passage navigation", rival["brief"])
        packet = rival["rivals"][0]
        self.assertIn("saved annotation", Path(packet["patch"]).read_text())
        self.assertEqual(packet["outcomes"], outcomes)
        self.assertEqual(packet["continuation_brief"], continued["continuation_brief"])
        self.assertFalse((self.owner / ".git").exists())
        self.assertEqual((self.owner / "search.py").read_text(), "def search():\n    return []\n")

    def test_real_admission_delivers_full_doctrine_on_start_push_and_challenge(self):
        def dispatch(folder, launch, env):
            prompt = (folder / "prompt.txt").read_text()
            self.assertTrue(prompt.startswith(doctrine.charter() + "\n"))
            self.assertEqual(prompt.count(doctrine.charter()), 1)
            self.assertIn("User objective:\nReplace the search bottleneck", prompt)
            self.complete_provider(folder, prompt=prompt, token_allowance=launch["token_allowance"],
                                   timeout_seconds=launch["timeout_seconds"])
            return {"job_id": launch["job_id"]}

        runner = build_worker.runner
        with mock.patch.object(runner, "start", wraps=REAL_RUNNER_START), \
             mock.patch.object(runner, "_dispatch", side_effect=dispatch) as dispatched, \
             mock.patch.object(runner, "_binary", return_value="/unused/provider"), \
             mock.patch.object(runner, "cooldown", return_value=0), \
             mock.patch.object(runner.profiles, "validate_subscription_provider"), \
             mock.patch.object(runner.profiles, "require_chatgpt_login"):
            first = self.build("start", id="doctrine", workspace=str(self.owner),
                               objective="Replace the search bottleneck", scope=["search.py"], model="astra")
            (Path(first["workspace"]) / "search.py").write_text("def search():\n    return ['raw rival']\n")
            self.build("push", id=first["id"], target="Replace repeated scanning with an index")
            self.build("challenge", id=first["id"], new_id="doctrine-rival",
                       target="Remove the dominant lookup constraint")
            self.assertEqual(dispatched.call_count, 3)

    def test_configured_storage_supports_build_continuation_and_diff(self):
        physical = self.root / "volume/jobs"
        physical.mkdir(parents=True)
        with mock.patch.object(build_worker.build_storage, "configuration", return_value={"directory": physical}):
            original = self.build("start", id="volume", workspace=str(self.owner),
                                  objective="Connect annotation search", scope=["search.py"])
            folder = self.jobs / original["id"]
            self.assertTrue(folder.is_symlink())
            tree = Path(original["workspace"])
            (tree / "search.py").write_text('def search():\n    return ["saved annotation"]\n')
            continued = self.build("push", id="volume", target="Open the result passage")
            self.assertEqual(continued["attempt"], 2)
            self.assertEqual(Path(continued["workspace"]), tree)
            self.assertEqual((physical / "volume/tree/search.py").read_text(), (tree / "search.py").read_text())
            diff = self.build("diff", id="volume")
            self.assertIn("saved annotation", Path(diff["patch"]).read_text())
            self.assertEqual((self.owner / "search.py").read_text(), "def search():\n    return []\n")

    def test_capture_ignores_hook_state_in_repositories_that_do_not_ignore_it(self):
        def git(*args):
            return build_worker.command(self.owner, *args).decode().strip()
        git("init", "-q")
        (self.owner / ".omc").mkdir()
        (self.owner / ".omc/tracked.json").write_text("seed")
        git("add", "-A")
        git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-qm", "seed")
        seed = git("rev-parse", "HEAD")
        before = build_worker.capture_source(self.owner, seed, self.root / "before", "refs/omc-build/t/before")
        (self.owner / ".omc/tracked.json").write_text("rewritten by a hook")
        (self.owner / ".omc/state.json").write_text("{}")
        (self.owner / "pkg/.omc").mkdir(parents=True)
        (self.owner / "pkg/.omc/state.json").write_text("{}")
        (self.owner / ".abide").mkdir()
        (self.owner / ".abide/events.jsonl").write_text("{}\n")
        after = build_worker.capture_source(self.owner, seed, self.root / "after", "refs/omc-build/t/after")
        self.assertEqual(before["tree"], after["tree"])
        (self.owner / "search.py").write_text("def search():\n    return [1]\n")
        edited = build_worker.capture_source(self.owner, seed, self.root / "edited", "refs/omc-build/t/edited")
        self.assertEqual(git("diff", "--name-only", seed, edited["tree"]), "search.py")


if __name__ == "__main__":
    unittest.main()
