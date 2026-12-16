"""Google event accounting, admission and real subprocess ownership (fixture CLI)."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import antigravity
import build_worker
import koth_runner as runner
import launcher
import doctrine


class SelectionTests(unittest.TestCase):
    def test_neon_defaults_to_exact_xhigh_even_inside_codex_session(self):
        with mock.patch.dict(os.environ, {"OMC_BUILD_PROVIDER": "codex", "OMC_BUILD_MODEL": "astra",
                                         "OMC_BUILD_EFFORT": "medium"}, clear=True):
            for model in ("neon", "gemini-4-neon", "gemini-4-neon-xhigh"):
                self.assertEqual(build_worker.selected({"model": model}, {}),
                                 ("antigravity", "gemini-4-neon-xhigh", "xhigh"))
            self.assertEqual(build_worker.selected({"model": "neon", "effort": "high"}, {}),
                             ("antigravity", "gemini-4-neon-high", "high"))
            with self.assertRaisesRegex(ValueError, "requires effort"):
                build_worker.selected({"model": "gemini-4-neon-xhigh", "effort": "medium"}, {})
            with self.assertRaisesRegex(ValueError, "Unsupported"):
                build_worker.selected({"model": "gemini-4-neon-max"}, {})
            with self.assertRaisesRegex(ValueError, "disagree"):
                build_worker.selected({"model": "neon", "provider": "codex"}, {})

    def test_neon_launcher_pins_antigravity_and_keeps_managed_roles_codex(self):
        model = launcher.worker_model_selection("neon")
        self.assertEqual(model, "gemini-4-neon-xhigh")
        self.assertEqual(launcher.default_worker_policy(model), "deep-first")
        env = launcher.worker_routing(model, {"lock_values": {"config": {"roles": ["critic", "executor"]}}})
        self.assertEqual(env["OMC_BUILD_PROVIDER"], "antigravity")
        self.assertEqual(env["OMC_BUILD_MODEL"], model)
        self.assertNotIn(model, env["OMC_TEAM_ROLE_OVERRIDES"])
        with self.assertRaisesRegex(ValueError, "workflow build"):
            launcher.inspect_worker_model(model, {}, {"OMC_EXECUTION_MODE": "hill"})
        with self.assertRaisesRegex(ValueError, "requires effort"):
            launcher.worker_model_selection(model, "high")
        with self.assertRaisesRegex(ValueError, "Codex reviewer"):
            launcher.worker_routing(model, {}, "neon")

    def test_defaults_explicit_cross_provider_selection_and_legacy_push(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(build_worker.selected({}, {}), ("codex", "gpt-6.3-astra", "xhigh"))
            old = {"model": "gpt-6-astra", "effort": "xhigh"}
            self.assertEqual(build_worker.selected({"model": "argon"}, old), ("antigravity", antigravity.MODEL, "high"))
            google = {"provider": "antigravity", "model": antigravity.MODEL, "effort": "high"}
            self.assertEqual(build_worker.selected({}, google), ("antigravity", antigravity.MODEL, "high"))
            self.assertEqual(build_worker.selected({"model": "sol"}, google), ("codex", "gpt-6.1-sol", "medium"))
            with mock.patch.dict(os.environ, {"OMC_BUILD_PROVIDER": "antigravity", "OMC_BUILD_MODEL": antigravity.MODEL}):
                self.assertEqual(build_worker.selected({}, old), ("codex", "gpt-6-astra", "xhigh"))
            with self.assertRaisesRegex(ValueError, "disagree"):
                build_worker.selected({"provider": "codex", "model": "argon"}, {})

    def test_launcher_selects_argon_only_for_direct_builds(self):
        self.assertEqual(launcher.worker_model_selection("argon"), antigravity.MODEL)
        facts = {"lock_values": {"config": {"roles": ["executor", "critic", "orchestrator"]}}}
        env = launcher.worker_routing(antigravity.MODEL, facts)
        self.assertEqual(env["OMC_BUILD_PROVIDER"], "antigravity")
        self.assertEqual(env["OMC_BUILD_MODEL"], antigravity.MODEL)
        self.assertNotIn(antigravity.MODEL, env["OMC_TEAM_ROLE_OVERRIDES"])
        with self.assertRaisesRegex(ValueError, "workflow build"):
            launcher.inspect_worker_model(antigravity.MODEL, facts, {"OMC_EXECUTION_MODE": "managed"})


class EventTests(unittest.TestCase):
    def test_duplicate_steps_and_overlapping_final_usage_are_not_added(self):
        events = runner.Events("antigravity")
        events.feed({"event": "init", "conversation_id": "test", "init": {"model": antigravity.MODEL}})
        step = {"event": "step_update", "step_update": {"conversation_id": "test", "step_index": 1,
                "state": "DONE", "step_type": "agent_response", "usage": {
                    "input_tokens": 100, "output_tokens": 20, "thinking_tokens": 15, "cache_read_tokens": 80, "total_tokens": 120}}}
        events.feed(step)
        events.feed(step)
        for total in (120, 150):
            events.feed({"event": "result", "result": {"status": "SUCCESS", "conversation_id": "test",
                "structured_output": {"mechanism": "fixture", "summary": "edit"},
                "usage": {"input_tokens": total - 20, "output_tokens": 20, "cache_read_tokens": 80, "thinking_tokens": 15, "total_tokens": total}}})
        result = events.snapshot()
        self.assertEqual((result["tokens"], result["processed_tokens"]), (70, 150))
        self.assertEqual(result["cached_input_tokens"], 80)
        self.assertEqual(result["thinking_tokens"], 15)
        self.assertEqual(result["activity"]["messages"], 1)
        self.assertTrue(result["usage_complete"])

    def test_non_success_and_quota_error_remain_failures(self):
        events = runner.Events("antigravity")
        events.feed({"event": "result", "result": {"status": "ERROR", "error": "Rate limit; retry after 20s"}})
        result = events.snapshot()
        self.assertEqual(result["terminal_status"], "ERROR")
        self.assertTrue(result["rate_limited"])
        self.assertEqual(result["retry_after_seconds"], 20)

    def test_missing_token_fields_keep_accounting_incomplete(self):
        events = runner.Events("antigravity")
        events.feed({"event": "result", "result": {"status": "SUCCESS", "usage": {}}})
        self.assertFalse(events.snapshot()["usage_complete"])


class RunnerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.work = self.root / "work"
        self.work.mkdir()
        subprocess.run(["git", "init", "-q", str(self.work)], check=True)
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(self.root), "OMC_KOTH_RUNNER_STATE": str(self.root / "rates"),
            "GEMINI_API_KEY": "fixture-secret", "GOOGLE_GEMINI_BASE_URL": "fixture-endpoint"}))
        self.fake = self.root / "agy"
        self.fake.write_text("#!" + sys.executable + "\n" + '''import json, os, pathlib, subprocess, sys, time
assert 'GEMINI_API_KEY' not in os.environ
assert 'GOOGLE_GEMINI_BASE_URL' not in os.environ
if sys.argv[-1] == 'models':
    if len(sys.argv) > 2:
        assert sys.argv[1] == '--settings' and json.loads(sys.argv[2])['useG1Credits'] is False
    elif (pathlib.Path.home()/'.gemini/antigravity-cli/settings.json').exists():
        assert not json.loads((pathlib.Path.home()/'.gemini/antigravity-cli/settings.json').read_text()).get('useG1Credits')
    print('gemini-4-argon   Gemini 4 Argon')
    print('gemini-4-neon-xhigh   Gemini 4 Neon (XHigh)')
    raise SystemExit(0)
assert '--sandbox' in sys.argv and '--dangerously-skip-permissions' not in sys.argv
message = json.loads(sys.stdin.readline())
prompt = message['message']['content'].rsplit('\\n', 1)[-1]
assert not sys.stdin.read()
pathlib.Path('started').write_text(prompt)
if prompt == 'quota':
    print('You have exhausted your capacity on this model. Your quota will reset after 155h14m1s.',
          file=sys.stderr, flush=True)
    raise SystemExit(1)
model = 'gemini-3.8-flash' if prompt == 'wrong-model' else sys.argv[sys.argv.index('--model') + 1]
print(json.dumps({'event':'init','conversation_id':'fixture','init':{} if prompt == 'missing-model' else {'model':model}}),flush=True)
if prompt == 'hold':
    subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)'])
    time.sleep(120)
pathlib.Path('candidate.txt').write_text('owned edit')
result = {'mechanism':'fixture','summary':'owned edit'}
if prompt != 'missing-terminal':
    print(json.dumps({'event':'result','result':{'status':'SUCCESS','structured_output':result,
        'response':json.dumps(result),'usage':{'input_tokens':100,'output_tokens':10,'thinking_tokens':5,'cache_read_tokens':40,'total_tokens':110}}}),flush=True)
else:
    print(json.dumps({'event':'step_update','step_update':{'step_index':1,'state':'DONE','step_type':'agent_response','text_delta':json.dumps(result)}}),flush=True)
''')
        self.fake.chmod(0o755)
        self.enterContext(mock.patch.object(runner, "_binary", return_value=str(self.fake)))
        self.jobs = []
        self.addCleanup(lambda: [runner.cancel(job) for job in self.jobs])

    def launch(self, prompt="go", model=antigravity.MODEL, effort="high"):
        job = self.root / f"job-{len(self.jobs)}"
        self.jobs.append(job)
        runner.start(job, runner="antigravity", workspace=self.work, model=model,
                     prompt=prompt, effort=effort, token_allowance=1000, timeout_seconds=10)
        return job

    def wait(self, job):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            result = runner.poll(job)
            if result["done"]:
                return result
            time.sleep(.05)
        self.fail("Supervisor did not complete")

    def test_neon_fixture_edit_uses_exact_subscription_slug_and_effort(self):
        settings = self.root / ".gemini/antigravity-cli/settings.json"
        settings.parent.mkdir(parents=True)
        settings.write_text('{"useG1Credits":true}')
        job = self.launch(model="gemini-4-neon-xhigh", effort="xhigh")
        result = self.wait(job)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["observed_models"], ["gemini-4-neon-xhigh"])
        self.assertEqual((self.work / "candidate.txt").read_text(), "owned edit")
        argv = json.loads((job / "launch.json").read_text())["argv"]
        self.assertEqual(argv[argv.index("--effort") + 1], "xhigh")
        self.assertEqual(argv[argv.index("--model") + 1], "gemini-4-neon-xhigh")
        self.assertIs(json.loads(argv[argv.index("--settings") + 1])["useG1Credits"], False)
        self.assertEqual(settings.read_text(), '{"useG1Credits":true}')

    def test_real_child_edits_and_receipts_then_idempotent_replay(self):
        job = self.launch()
        result = self.wait(job)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["writers_stopped"])
        self.assertEqual((result["tokens"], result["processed_tokens"]), (70, 110))
        self.assertEqual((self.work / "candidate.txt").read_text(), "owned edit")
        self.assertEqual((job / "prompt.txt").read_text(), doctrine.compose("go"))
        self.assertEqual(json.loads((job / "input.jsonl").read_text())["message"]["content"], doctrine.compose("go"))
        receipt = (job / "result.json").read_bytes()
        runner.start(job, runner="antigravity", workspace=self.work, model=antigravity.MODEL,
                     prompt="go", effort="high", token_allowance=1000, timeout_seconds=10)
        self.assertEqual(receipt, (job / "result.json").read_bytes())

    def test_cancellation_stops_descendants(self):
        job = self.launch("hold")
        deadline = time.monotonic() + 5
        while not (self.work / "started").exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue(runner.cancel(job))
        result = self.wait(job)
        self.assertFalse(result["ok"])
        self.assertEqual(result["stop_reason"], "cancelled")
        self.assertTrue(result["writers_stopped"])

    def test_missing_terminal_result_is_not_success(self):
        result = self.wait(self.launch("missing-terminal"))
        self.assertFalse(result["ok"])
        self.assertFalse(result["usage_complete"])

    def test_a_reported_model_substitution_is_not_success(self):
        result = self.wait(self.launch("wrong-model"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["stop_reason"], "model_mismatch")

    def test_success_without_model_identity_preserves_artifact_as_unverified(self):
        result = self.wait(self.launch("missing-model"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["stop_reason"], "model_unverified")
        self.assertEqual(result["observed_models"], [])
        self.assertEqual((self.work / "candidate.txt").read_text(), "owned edit")

    def test_quota_preserves_cause_and_pauses_only_antigravity(self):
        result = self.wait(self.launch("quota"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "Provider rate limit")
        self.assertTrue(result["rate_limited"])
        self.assertEqual(result["retry_after_seconds"], 155 * 3600 + 14 * 60 + 1)
        self.assertGreater(runner.cooldown("antigravity") - time.time(), 155 * 3600)
        self.assertEqual([p["name"] for p in result["phases"]], ["main"])
        self.assertEqual(runner.cooldown("codex"), 0)
        with self.assertRaisesRegex(ValueError, "cooldown"):
            self.launch()

    def test_api_settings_credits_and_missing_model_refuse_admission(self):
        path = self.root / ".gemini/antigravity-cli/settings.json"
        path.parent.mkdir(parents=True)
        for config in ({"modelProvider": "gemini"}, {"useG1Credits": True}):
            path.write_text(json.dumps(config))
            before = path.read_bytes()
            with self.assertRaises(ValueError):
                self.launch()
            if "modelProvider" in config:
                with self.assertRaises(ValueError):
                    self.launch(model="gemini-4-neon-xhigh", effort="xhigh")
            self.assertEqual(before, path.read_bytes())
        path.write_text('{}')
        with self.assertRaisesRegex(ValueError, "absent"):
            antigravity.preflight(str(self.fake), antigravity.MODEL + "-high", dict(os.environ), self.work)
        self.assertFalse((self.work / "started").exists())


if __name__ == "__main__":
    unittest.main()
