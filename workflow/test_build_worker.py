import json
import os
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

    def test_research_delegates_to_selected_worker_and_delivers_cited_notes(self):
        with mock.patch.dict(os.environ, {"OMC_BUILD_PROVIDER": "codex", "OMC_BUILD_MODEL": "gpt-6.3-astra",
                                         "OMC_BUILD_EFFORT": "xhigh"}):
            job = self.build("start", workspace=str(self.owner), objective="Measure the river",
                             assignment="research", scope=["river.md"])
        self.assertEqual((job["provider"], job["model"], job["effort"]), ("codex", "gpt-6.3-astra", "xhigh"))
        prompt = (build_worker.job_path(job["id"]) / "runner/prompt.txt").read_text()
        self.assertIn("Cite direct links", prompt)
        self.assertNotIn("Implement now", prompt)
        (Path(job["workspace"]) / "river.md").write_text("Fixture measurement with a source pointer.")
        patch = self.build("diff", id=job["id"])
        self.assertIn("Fixture measurement", Path(patch["patch"]).read_text())
        self.build("integrate", id=job["id"])
        self.assertIn("source pointer", (self.owner / "river.md").read_text())
        self.assertEqual(self.build("push", id=job["id"], target="Verify the gauge date")["assignment"], "research")
        self.assertEqual(self.build("challenge", id=job["id"])["assignment"], "research")

    def test_google_settings_cannot_be_delivered_as_product_source(self):
        job = self.build("start", workspace=str(self.owner), objective="Connected search", scope=["search.py"], model="argon")
        settings = Path(job["workspace"]) / ".gemini/settings.json"
        settings.parent.mkdir()
        settings.write_text('{"permissions":{"allow":["command(*)"]}}')
        with self.assertRaisesRegex(ValueError, "instruction/security"):
            self.build("integrate", id=job["id"])
        self.assertFalse((self.owner / ".gemini").exists())

    def test_neon_provider_survives_start_push_and_cross_model_challenge(self):
        neon = self.build("start", workspace=str(self.owner), objective="Connect search",
                          scope=["search.py"], model="neon")
        pushed = self.build("push", id=neon["id"], target="Cover the empty result")
        for job in (neon, pushed):
            self.assertEqual((job["provider"], job["model"], job["effort"]),
                             ("antigravity", "gemini-4-neon-xhigh", "xhigh"))
        high = self.build("challenge", id=pushed["id"], effort="high")
        self.assertEqual((high["provider"], high["model"], high["effort"]),
                         ("antigravity", "gemini-4-neon-high", "high"))
        codex = self.build("challenge", id=high["id"], model="astra")
        self.assertEqual((codex["provider"], codex["model"], codex["effort"]),
                         ("codex", build_worker.runner.profiles.MODEL, "xhigh"))
        self.assertEqual(codex["seed"], neon["seed"])

    def test_automatic_routes_research_and_both_rival_paths_by_role(self):
        def selection(job):
            return job["provider"], job["model"], job["effort"]

        project = {"workspace": str(self.owner), "objective": "Connect search"}
        astra = ("codex", "gpt-6.3-astra", "xhigh")
        neon = ("antigravity", "gemini-4-neon-xhigh", "xhigh")
        with mock.patch.dict(os.environ, {"OMC_BUILD_ROUTING": "auto", "OMC_BUILD_MODEL": "gpt-6.3-astra",
                                         "OMC_BUILD_PROVIDER": "codex", "OMC_BUILD_EFFORT": "xhigh"}):
            primary = self.build("start", **project, scope=["search.py"], max_seconds=800, max_tokens=4000)
            research = self.build("start", **project, scope=["findings.md"], assignment="research")
            finished_rival = self.build("challenge", id=primary["id"])
            self.assertEqual(selection(primary), astra)
            self.assertEqual(selection(research), neon)
            self.assertEqual(selection(finished_rival), neon)
            self.assertEqual(selection(self.build("challenge", id=finished_rival["id"])), astra)
            self.assertEqual(selection(self.build("push", id=research["id"], target="Confirm the source date")), neon)
            self.assertEqual(selection(self.build("challenge", id=primary["id"], model="astra")), astra)

            (self.jobs / primary["id"] / "runner/result.json").unlink()
            live_rival = self.build("race", id=primary["id"], attempt=1, new_id="live", target="Show the empty lookup")
            self.assertEqual(selection(live_rival), neon)
            self.assertEqual(live_rival["seed"], primary["seed"])
            self.assertEqual(live_rival["budget"]["max_seconds"], 200)
            with self.assertRaisesRegex(ValueError, "another worker selection"):
                self.build("race", id=primary["id"], attempt=1, new_id="live", target="Show the empty lookup", model="astra")

        with mock.patch.dict(os.environ, {"OMC_BUILD_ROUTING": "fixed", "OMC_BUILD_MODEL": "gpt-6.3-astra",
                                         "OMC_BUILD_PROVIDER": "codex", "OMC_BUILD_EFFORT": "xhigh"}):
            pinned = self.build("start", **project, scope=["findings.md"], assignment="research")
            self.assertEqual(selection(pinned), astra)
            self.assertEqual(selection(self.build("challenge", id=pinned["id"])), astra)

    def test_failed_automatic_neon_dispatch_exposes_the_error_without_rerouting(self):
        error = "gemini-4-neon-xhigh is absent from this Antigravity account's model catalog"
        with mock.patch.dict(os.environ, {"OMC_BUILD_ROUTING": "auto", "OMC_EXECUTION_MODE": "build"}), \
             mock.patch.object(build_worker.runner, "start", side_effect=ValueError(error)) as launch:
            with self.assertRaisesRegex(ValueError, "absent from this Antigravity account"):
                self.build("start", id="research", workspace=str(self.owner), objective="Check the trend",
                           assignment="research", scope=["report.md"])
            launch.assert_called_once()
            self.assertEqual(launch.call_args.kwargs["model"], "gemini-4-neon-xhigh")
            saved = self.build("status", id="research")
            self.assertEqual((saved["phase"], saved["error"]), ("launch_failed", error))
            notice = mod_bridge.execute("snapshot", {}, self.session)["notices"][0]["text"]
            self.assertIn("antigravity/gemini-4-neon-xhigh launch failed", notice)
            self.assertIn(error, notice)

    def test_parallel_implementation_is_scoped_and_respects_pins_and_continuations(self):
        args = dict(workspace=str(self.owner), objective="Connect search", scope=["search.py"])
        with mock.patch.dict(os.environ, {"OMC_BUILD_ROUTING": "auto"}):
            primary = self.build("start", **args)
            self.assertEqual((primary["model"], primary["effort"]), ("gpt-6.3-astra", "xhigh"))
            result = self.jobs / primary["id"] / "runner/result.json"
            finished = result.read_bytes()
            result.unlink()
            self.assertFalse(build_worker.astra_building(self.session, self.root))
            self.assertFalse(build_worker.astra_building(self.root, self.owner))
            parallel = self.build("start", **{**args, "scope": ["page.py"]})
            self.assertEqual((parallel["model"], parallel["effort"]), ("gemini-4-neon-xhigh", "xhigh"))
            self.assertEqual(self.build("start", **args, model="astra")["model"], primary["model"])
            with mock.patch.dict(os.environ, {"OMC_BUILD_ROUTING": "fixed"}):
                self.assertEqual(self.build("start", **args)["model"], primary["model"])
            result.write_bytes(finished)
            self.assertEqual(self.build("start", **args)["model"], primary["model"])
            self.assertEqual(self.build("push", id=parallel["id"], target="Wire page")["model"], parallel["model"])
        self.assertEqual(build_worker.selected({}, {"model":"gpt-6.2-astra", "effort":"high"}),
                         ("codex", "gpt-6.2-astra", "high"))

    def build(self, operation, **request):
        return mod_bridge.execute("build", {"operation": operation, "request": request}, self.session)["data"]

    def test_wait_reads_live_checkpoint_before_sibling_completion_and_new_discovery(self):
        for identifier in ("done", "active"):
            self.build("start", id=identifier, objective="Connected search", scope=["search.py"], workspace=str(self.owner))
        active = self.jobs / "active/runner"
        (active / "result.json").unlink()
        checkpoint = {"id": "cp", "state": "parked", "expires_at": time.time() + 10}
        (active / "latest-discovery.json").write_text('{"id":"finding"}')
        (active / "progress.json").write_text('{"next_checkpoint_at":12345}')
        (active / "checkpoint.json").write_text(json.dumps(checkpoint))
        with mock.patch.object(build_worker, "observation", side_effect=AssertionError("wait scanned the worktree")):
            result = self.build("wait", id="done")
            self.assertEqual([row["event"] for row in result["events"]], ["checkpoint", "completed"])
            self.assertEqual(result["events"][0]["checkpoint"], checkpoint)
            (active / "checkpoint-decisions").mkdir()
            (active / "checkpoint-decisions/cp.json").write_text("{}")
            self.assertEqual(self.build("wait")["reason"], "discovery")
            with mock.patch.object(build_worker.time, "monotonic", side_effect=[1, 5]):
                timeout = self.build("wait", seen_discoveries=["finding"], timeout_seconds=1)
                self.assertEqual(timeout["reason"], "timeout")
                self.assertEqual(timeout["active"][0]["next_checkpoint_at"], 12345)
            def finished(_):
                (active / "result.json").write_text('{"ok":false,"stop_reason":"lead_checkpoint_expired"}')
            with mock.patch.object(build_worker.time, "sleep", side_effect=finished):
                failure = self.build("wait", seen_discoveries=["finding"])
                self.assertEqual(failure["events"][0]["reason"], "lead_checkpoint_expired")
            self.assertEqual(self.build("wait")["reason"], "idle")
            (active / "result.json").unlink()
            os.utime(active / "progress.json", (1, 1))
            with mock.patch.object(build_worker.runner, "cancel", side_effect=AssertionError("wait must not cancel")):
                self.assertEqual(self.build("wait", id="active")["events"][0]["reason"], "supervisor_lost")
        with self.assertRaisesRegex(ValueError, "1..300"):
            self.build("wait", timeout_seconds=301)

    def test_visual_routes_to_restricted_opus_without_overriding_explicit_worker(self):
        with mock.patch.dict(os.environ, {"OMC_BUILD_ROUTING": "auto"}):
            first = self.build("start", assignment="visual", workspace=str(self.owner), objective="Readable labels",
                               scope=["search.py"])
            self.assertEqual((first["provider"], first["model"], first["effort"]), ("claude", "claude-opus-5-6", "high"))
            self.assertIn("Make visuals look better.", (self.jobs / first["id"] / "runner/prompt.txt").read_text())
            self.assertEqual(build_worker.routed({"assignment": "visual", "model": "astra"})[0], "codex")
            self.assertEqual(build_worker.routed({"assignment": "visual", "effort": "medium"})[1:], ("claude-opus-5-6", "medium"))
            self.assertEqual(build_worker.routed({"assignment": "research"})[0], "antigravity")
        with mock.patch.dict(os.environ, {"OMC_BUILD_ROUTING": "fixed", "OMC_BUILD_PROVIDER": "codex",
                                          "OMC_BUILD_MODEL": "gpt-6.3-astra"}):
            self.assertEqual(build_worker.routed({"assignment": "visual"})[0], "codex")
        with self.assertRaises(ValueError):
            build_worker.routed({"provider": "codex", "model": "opus"})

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

    def test_live_proposal_survives_poll_and_completion_without_starting_work(self):
        job = self.build("start", id="probe", workspace=str(self.owner), objective="Connect search", scope=["search.py"])
        folder = self.jobs / job["id"]
        runner = build_worker.current(folder, job)
        result = runner / "result.json"
        completed = result.read_bytes()
        result.unlink()
        proposal = {"discovery": "Both queries scan the same table", "decision": "Keep or replace the index",
                    "experiment": "Measure indexed query latency on the frozen fixture", "max_seconds": 45}
        path = Path(job["workspace"]) / ".omc" / job["follow_up_file"]
        self.assertIn(".omc/" + path.name, (runner / "prompt.txt").read_text())
        path.parent.mkdir()
        path.write_text(json.dumps(proposal))
        with mock.patch.dict(os.environ, {"OMC_EXECUTION_MODE": "build"}):
            def snapshot():
                return mod_bridge.execute("snapshot", {}, self.session)
            live = snapshot()
            self.assertEqual([(row["id"], row["phase"], row["follow_up"]) for row in live["builds"]],
                             [("probe", "running", proposal)])
            self.assertEqual(live["builds"][0]["source"]["changed_paths"], [])
            self.assertEqual(len(live["notices"]), 1)
            self.assertIn(proposal["decision"], live["notices"][0]["text"])
            mod_bridge.mod_transport.acknowledge(self.session, [live["notices"][0]["id"]])
            path.write_text(json.dumps({**proposal, "discovery": "a later revision"}))
            self.assertEqual(snapshot()["notices"], [])
            self.assertEqual(self.build("diff", id="probe")["follow_up"], proposal)
            result.write_bytes(completed)
            self.assertEqual(self.build("status", id="probe")["follow_up"], proposal)
            self.assertEqual(len(snapshot()["notices"]), 1)  # normal ready notice
        pushed = self.build("push", id="probe", target="Connect the search view")
        self.assertIsNone(pushed["follow_up"])
        self.assertNotEqual(pushed["follow_up_file"], job["follow_up_file"])

    def test_terminal_proposal_and_workspace_file_limits(self):
        job = self.build("start", id="probe", workspace=str(self.owner), objective="Connect search", scope=["search.py"])
        runner = build_worker.current(self.jobs / job["id"], job)
        result = runner / "result.json"
        completed = json.loads(result.read_text())
        proposal = {"discovery": "Index exists", "decision": "Reuse the index", "experiment": "Replay old queries",
                    "max_seconds": 30}
        path = Path(job["workspace"]) / ".omc" / job["follow_up_file"]
        outside = self.root / path.name
        outside.write_text(json.dumps(proposal))
        path.parent.symlink_to(self.root, target_is_directory=True)
        self.assertIsNone(build_worker.new_follow_up_file(path.parent.parent))
        self.assertIsNone(self.build("status", id="probe")["follow_up"])
        path.parent.unlink()
        path.parent.mkdir()
        path.symlink_to(outside)
        with mock.patch.object(build_worker.uuid, "uuid4") as nonce:
            nonce.return_value.hex = path.name.removeprefix("follow-up-").removesuffix(".json")
            self.assertIsNone(build_worker.new_follow_up_file(path.parent.parent))
        self.assertIsNone(self.build("status", id="probe")["follow_up"])
        path.unlink()
        os.link(outside, path)
        self.assertIsNone(self.build("status", id="probe")["follow_up"])
        path.unlink()
        os.mkfifo(path)
        self.assertIsNone(self.build("status", id="probe")["follow_up"])
        path.unlink()
        path.write_text(" " * build_worker.MAX_FOLLOW_UP_BYTES + json.dumps(proposal))
        self.assertIsNone(self.build("status", id="probe")["follow_up"])
        path.write_text(json.dumps({**proposal, "max_seconds": True}))
        self.assertIsNone(self.build("status", id="probe")["follow_up"])
        completed["structured"]["follow_up"] = proposal
        result.write_text(json.dumps(completed))
        row = self.build("status", id="probe")
        self.assertEqual(row["follow_up"], proposal)
        self.assertEqual(row["result"]["follow_up"], proposal)
        self.assertEqual(self.build("diff", id="probe")["follow_up"], proposal)
        self.assertEqual(len(list(self.jobs.glob("*/job.json"))), 1)

    def test_direct_result_contract_accepts_legacy_or_one_bounded_proposal(self):
        validate = build_worker.runner.valid_implementation_result
        base = {"mechanism": "index", "summary": "Wired lookup"}
        proposal = {"discovery": "Existing index", "decision": "Reuse it", "experiment": "Replay queries",
                    "max_seconds": 30}
        for extra in ({}, {"follow_up": None}, {"follow_up": proposal}):
            self.assertTrue(validate({**base, **extra}, direct_build=True))
        self.assertTrue(validate(base, direct_build=False))
        self.assertFalse(validate({**base, "follow_up": proposal}, direct_build=False))
        for invalid in ({**proposal, "decision": " "}, {**proposal, "max_seconds": 0},
                        {**proposal, "max_seconds": True}, {**proposal, "command": "execute"}):
            self.assertFalse(validate({**base, "follow_up": invalid}, direct_build=True))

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
            self.assertTrue(launch["direct_build"])
            self.assertEqual(json.loads((folder / "schema.json").read_text()), build_worker.runner.BUILD_SCHEMA)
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

    def finished_job(self, identifier):
        def git(*args):
            return build_worker.command(self.owner, *args).decode().strip()
        if not (self.owner / ".git").exists():
            git("init", "-q")
            (self.owner / ".gitignore").write_text("scratch/\n")
            git("add", "-A")
            git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-qm", "seed")
        job = self.build("start", id=identifier, workspace=str(self.owner), objective="Connected search",
                         scope=["search.py"])
        tree = Path(job["workspace"])
        (tree / "search.py").write_text("def search():\n    return ['edited']\n")
        (tree / "caller.py").write_text("import search\n")
        (tree / "scratch").mkdir()
        (tree / "scratch/render.bin").write_bytes(b"x" * 4096)
        return job, tree

    def test_retirement_holds_missing_evidence_named_publish_json(self):
        job, tree = self.finished_job("missing")
        runner = self.jobs / "missing/runner"
        publish = tree / json.loads((runner / "scratch.json").read_text())["path"] / "publish.json"
        publish.write_text(json.dumps({"finding": "render", "files": ["scratch/render.bin", "scratch/publish.json"]}))
        report = self.build("retire", older_than_seconds=0)
        self.assertEqual(report["retired"], [])
        self.assertIn("publish.json", report["held"][0]["reason"])
        self.assertTrue((tree / "scratch/render.bin").is_file())
        (tree / "scratch/publish.json").write_text("results")
        self.assertEqual(self.build("retire", older_than_seconds=0)["retired"][0]["id"], "missing")
        saved = json.loads((runner / "latest-discovery.json").read_text())
        self.assertEqual((Path(saved["bundle"]) / "scratch/publish.json").read_text(), "results")

    def test_retirement_retries_a_previously_saved_publication(self):
        job, tree = self.finished_job("retry")
        folder = self.jobs / "retry"
        runner = folder / "runner"
        publish = tree / json.loads((runner / "scratch.json").read_text())["path"] / "publish.json"
        original = json.dumps({"finding": "render", "files": ["scratch/render.bin"]})
        publish.write_text(original)
        build_worker.build_evidence.checkpoint(folder, runner, job)
        publish.write_text(json.dumps({"finding": "alternative", "files": ["search.py"]}))
        build_worker.build_evidence.checkpoint(folder, runner, job)
        (tree / "scratch/render.bin").unlink()
        publish.write_text(json.dumps({"finding": "new render", "files": ["missing.png"]}))
        self.assertIn("missing.png", self.build("retire", older_than_seconds=0)["held"][0]["reason"])
        publish.write_text(original)
        report = self.build("retire", older_than_seconds=0)
        self.assertFalse(report["held"])
        self.assertEqual(report["retired"][0]["id"], "retry")
        self.assertFalse(tree.exists())
        saved = json.loads((runner / "latest-discovery.json").read_text())
        self.assertEqual(saved["finding"], "render")
        self.assertEqual((Path(saved["bundle"]) / "scratch/render.bin").read_bytes(), b"x" * 4096)

    def test_idle_finished_job_retires_its_worktree_and_restores_the_same_source(self):
        job, tree = self.finished_job("idle")
        held = self.build("retire")
        self.assertEqual(held["held"], [{"id": "idle", "reason": "active within the grace period"}])
        self.assertTrue(tree.is_dir())
        self.assertEqual(self.build("retire", older_than_seconds=0, dry_run=True)["eligible"][0]["id"], "idle")
        self.assertTrue(tree.is_dir())

        report = self.build("retire", older_than_seconds=0)
        self.assertEqual([item["id"] for item in report["retired"]], ["idle"])
        self.assertEqual(report["errors"], [])
        self.assertGreater(report["bytes_freed"], 4096)
        self.assertFalse(tree.exists())
        self.assertNotIn(str(tree), build_worker.git(self.owner, "worktree", "list"))
        status = self.build("status", id="idle")
        self.assertEqual(status["delivery"], "retired")
        self.assertIn("edited", Path(status["retired"]["patch"]).read_text())
        self.assertIn("caller.py", Path(status["retired"]["patch"]).read_text())
        # History survives: the job still lists, and its receipts are intact.
        self.assertEqual([row["id"] for row in self.build("status")], ["idle"])
        self.assertEqual(self.build("retire", older_than_seconds=0)["held"],
                         [{"id": "idle", "reason": "already retired"}])
        for operation, extra in (("diff", {}), ("integrate", {}), ("push", {"target": "Wire the caller"}),
                                 ("observe", {"outcome": "runs", "argv": ["true"]})):
            with self.assertRaisesRegex(ValueError, "build restore"):
                self.build(operation, id="idle", **extra)

        restored = self.build("restore", id="idle")
        self.assertIsNone(restored["retired"])
        self.assertEqual((tree / "search.py").read_text(), "def search():\n    return ['edited']\n")
        self.assertEqual((tree / "caller.py").read_text(), "import search\n")
        self.assertFalse((tree / "scratch").exists())
        # Unstaged edit plus untracked file, as the worker left them (git() strips the leading space).
        self.assertEqual(build_worker.git(tree, "status", "--porcelain"), "M search.py\n?? caller.py")
        self.assertEqual(self.build("push", id="idle", target="Wire the caller")["attempt"], 2)
        self.build("integrate", id="idle")
        self.assertIn("edited", (self.owner / "search.py").read_text())

    def test_retirement_holds_running_and_locked_jobs(self):
        job, tree = self.finished_job("busy")
        result = self.jobs / "busy/runner/result.json"
        finished = result.read_text()
        result.write_text(json.dumps({"done": False, "writers_stopped": False}))
        self.assertEqual(self.build("retire", older_than_seconds=0)["held"],
                         [{"id": "busy", "reason": "writers not proven stopped"}])
        result.write_text(finished)
        with build_worker.locked(self.jobs / "busy"):
            self.assertEqual(self.build("retire", older_than_seconds=0)["held"],
                             [{"id": "busy", "reason": "job lock held"}])
        self.assertTrue((tree / "scratch/render.bin").exists())

    def test_retirement_refuses_switched_branch(self):
        job, tree = self.finished_job("changed")
        build_worker.git(tree, "switch", "-c", "owner-edit")
        held = self.build("retire", older_than_seconds=0)["held"]
        self.assertEqual(held, [{"id": "changed", "reason": "worktree branch changed"}])
        self.assertTrue((tree / "scratch/render.bin").is_file())


if __name__ == "__main__":
    unittest.main()
