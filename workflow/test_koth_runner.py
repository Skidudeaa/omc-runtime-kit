"""Runner contract checks: real child lifecycles, accounting and shared admission."""
import contextlib
import json
import os
import signal
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from unittest import mock

import koth_runner as runner
import build_worker
import doctrine
import mod_bridge


def cli_settings(argv):
    """The CLI treats paths as literal dot-separated keys, not TOML keys."""
    result = {}
    for index, argument in enumerate(argv):
        if argument != "-c":
            continue
        key, value = argv[index + 1].split("=", 1)
        node = result
        parts = key.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = tomllib.loads("value=" + value)["value"]
    return result


class EventTests(unittest.TestCase):
    def test_opus_auth_and_model_mismatch_fail_closed(self):
        clean = runner.opus_environment({"ANTHROPIC_AUTH_TOKEN": "secret", "ANTHROPIC_BASE_URL": "proxy",
            "CLAUDE_CODE_OAUTH_TOKEN": "token", "CLAUDE_CODE_EFFORT_LEVEL": "max", "OMC_MOD_SESSION": "lead"})
        self.assertFalse(any(key in clean for key in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
            "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_EFFORT_LEVEL", "OMC_MOD_SESSION")))
        auth = dict(loggedIn=True, authMethod="claude.ai", apiProvider="firstParty", subscriptionType="max")
        for change in ({"loggedIn": False}, {"subscriptionType": "pro"}, {"apiProvider": "external"},
                       {"authMethod": "apiKey"}):
            with mock.patch.object(runner.subprocess, "run", side_effect=[
                    mock.Mock(returncode=0, stdout="2.1.354"), mock.Mock(returncode=0, stdout=json.dumps(auth | change))]):
                with self.assertRaisesRegex(ValueError, "Max"):
                    runner.check_opus("fixture", {})
        events = runner.Events("claude")
        events.feed({"type": "result", "subtype": "success"})
        self.assertEqual(events.model_issue(runner.OPUS_MODEL), "model_unverified")
        events.feed({"type": "assistant", "message": {"model": runner.OPUS_MODEL}})
        self.assertIsNone(events.model_issue(runner.OPUS_MODEL))
        events.feed({"type": "assistant", "message": {"model": "wrong"}})
        self.assertEqual(events.model_issue(runner.OPUS_MODEL), "model_mismatch")

    def test_antigravity_counts_completed_tools_and_partial_usage_once(self):
        events = runner.Events("antigravity")
        for index, fields in enumerate(({"step_type": "tool", "tool_name": "run_command"},
                                        {"step_type": "tool", "tool_info": {"name": "replace_file_content"}},
                                        {"step_type": "write_to_file"}, {"step_type": "agent_response"})):
            step = {"step_index": index, "conversation_id": "neon", **fields,
                    "usage": {"input_tokens": 100, "output_tokens": 20, "thinking_tokens": 12}}
            for state in ("ACTIVE", "DONE", "DONE"):
                events.feed({"event": "step_update", "step_update": {**step, "state": state}})
        snapshot = events.snapshot()
        self.assertEqual(snapshot["activity"], {"commands": 1, "file_changes": 2, "messages": 1})
        self.assertEqual(snapshot["thinking_tokens"], 48)
        self.assertEqual(snapshot["tokens"], 480)
        self.assertFalse(snapshot["usage_complete"])

    def test_antigravity_separate_cache_reads_cannot_erase_the_entire_step(self):
        # Google's stream example reports cache reads larger than all tokens in this step.
        events = runner.Events("antigravity")
        events.feed({"event": "step_update", "step_update": {"conversation_id": "neon", "step_index": 4,
                    "step_type": "agent_response", "state": "DONE", "usage": {
                        "input_tokens": 278, "output_tokens": 4, "total_tokens": 282, "cache_read_tokens": 30214}}})
        self.assertEqual(events.snapshot()["tokens"], 282)
        self.assertEqual(events.snapshot()["cached_input_tokens"], 30214)

    def test_codex_overlapping_usage_streams_are_not_added(self):
        events = runner.Events("codex")
        for response, inputs, outputs, cached in (("a", 100, 10, 50), ("b", 130, 20, 70)):
            event = {"type": "token_usage_record", "payload": {"response_id": response,
                     "usage": {"input_tokens": inputs, "output_tokens": outputs, "cached_input_tokens": cached}}}
            events.feed(event)
            events.feed(event)
        events.feed({"type": "event_msg", "payload": {"type": "token_count", "info": {
            "total_token_usage": {"input_tokens": 230, "output_tokens": 30, "cached_input_tokens": 120}}}})
        events.feed({"type": "turn.completed", "usage": {
            "input_tokens": 230, "output_tokens": 30, "cached_input_tokens": 120}})
        value = events.snapshot()
        self.assertEqual((value["tokens"], value["processed_tokens"], value["input_tokens"], value["output_tokens"],
                          value["cached_input_tokens"]), (140, 260, 230, 30, 120))

    def test_claude_cached_tokens_are_part_of_input(self):
        events = runner.Events("claude")
        events.feed({"type": "assistant", "message": {"id": "a", "model": "claude-opus-5-5", "usage": {
            "input_tokens": 10, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 20, "output_tokens": 5}}})
        events.feed({"type": "result", "subtype": "success", "structured_output": {"winner": "champion", "reason": "same"},
                     "usage": {"input_tokens": 10, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 20, "output_tokens": 5}})
        value = events.snapshot()
        self.assertEqual(value["processed_tokens"], 135)
        self.assertEqual(value["tokens"], 35)  # cache writes are charged; cache reads are not
        self.assertEqual(value["cached_input_tokens"], 100)
        self.assertEqual(value["structured"]["winner"], "champion")

    def test_cache_rereads_do_not_exhaust_the_allowance(self):
        # Shape of build 1fe295caff51: killed at token_limit under the old
        # accounting with 97.5% of its input served from cache.
        events = runner.Events("codex")
        events.feed({"type": "turn.completed", "usage": {
            "input_tokens": 3525567, "cached_input_tokens": 3435776, "output_tokens": 21464}})
        value = events.snapshot()
        self.assertEqual(value["processed_tokens"], 3547031)
        self.assertEqual(value["tokens"], 111255)
        self.assertLess(value["tokens"], 2_000_000)

    def test_legacy_receipts_are_charged_without_cache_rereads(self):
        legacy = {"tokens": 3547031, "input_tokens": 3525567, "cached_input_tokens": 3435776, "output_tokens": 21464}
        self.assertEqual(runner.charged_tokens(legacy), 111255)
        self.assertEqual(runner.charged_tokens({"tokens": 70, "processed_tokens": 110, "cached_input_tokens": 40}), 70)
        self.assertEqual(runner.charged_tokens({"tokens": 0, "usage_complete": True}), 0)

    def test_recovered_transport_retries_are_not_provider_failures(self):
        # Shape of build 66e997f4cd09: exit 0 with a complete result, previously
        # recorded as "Provider reported a failure".
        events = runner.Events("codex")
        for attempt in (2, 3, 4):
            events.feed({"type": "error", "message": f"Reconnecting... {attempt}/5 (request timed out)"})
        events.feed({"type": "item.completed", "item": {"type": "agent_message",
                     "text": json.dumps({"mechanism": "m", "summary": "s"})}})
        events.feed({"type": "turn.completed", "usage": {"input_tokens": 10, "output_tokens": 1}})
        value = events.snapshot()
        self.assertEqual(value["error"], "")
        self.assertEqual(value["transport_retries"], 3)

    def test_unrecovered_transport_failure_is_still_a_failure(self):
        events = runner.Events("codex")
        events.feed({"type": "error", "message": "Reconnecting... 5/5 (503 Service Unavailable)"})
        events.feed({"type": "turn.failed", "error": {"message": "Selected model is at capacity."}})
        self.assertEqual(events.snapshot()["error"], "Provider reported a failure")
        events = runner.Events("codex")
        events.feed({"type": "error", "message": "stream disconnected before completion"})
        self.assertEqual(events.snapshot()["error"], "Provider reported a failure")

    def test_resumed_turn_usage_replaces_earlier_turns_and_fresh_relaunch_adds(self):
        def turn(inputs, cached, outputs):
            events = runner.Events("codex")
            events.feed({"type": "turn.completed", "usage": {"input_tokens": inputs, "cached_input_tokens": cached, "output_tokens": outputs}})
            return events
        first, resumed, fresh = turn(100, 40, 10), turn(300, 200, 30), turn(50, 0, 5)
        merged = runner._merge_usage([{"events": first, "resumed": False}, {"events": resumed, "resumed": True}])
        self.assertEqual((merged["tokens"], merged["processed_tokens"]), (130, 330))  # not 70 + 130
        merged = runner._merge_usage([{"events": first, "resumed": False}, {"events": fresh, "resumed": False}])
        self.assertEqual((merged["tokens"], merged["processed_tokens"]), (125, 165))
        killed = runner.Events("codex")  # a resumed turn stopped before reporting usage adds nothing
        merged = runner._merge_usage([{"events": first, "resumed": False}, {"events": killed, "resumed": True}])
        self.assertEqual(merged["tokens"], 70)
        self.assertFalse(merged["usage_complete"])

    def test_rate_limit_event_preserves_retry_after(self):
        events = runner.Events("codex")
        events.feed({"type": "turn.failed", "error": {"message": "Rate limit. Retry-after: 2 minutes"}})
        self.assertTrue(events.snapshot()["rate_limited"])
        self.assertEqual(events.snapshot()["retry_after_seconds"], 120)

    def test_subscription_environment_and_argv_keep_hooks(self):
        env = runner.runner_environment({"OPENAI_API_KEY": "secret", "ANTHROPIC_API_KEY": "secret",
                                        "OMC_PAIR_ACTIVE": "1", "OMC_TEAM_WORKER": "x/y",
                                        "CLAUDECODE": "1", "PATH": "/bin", "USER_SETTING": "kept"})
        self.assertEqual(env, {"PATH": "/bin", "USER_SETTING": "kept"})
        argv = runner._codex_argv("/codex", Path("/work"), Path("/job"), "gpt-6.3-astra", False)
        self.assertIn('forced_login_method="chatgpt"', argv)
        self.assertIn('model_provider="openai"', argv)
        self.assertIn("workspace-write", argv)
        self.assertIn("skills.include_instructions=false", argv)
        self.assertIn("skills.bundled.enabled=false", argv)
        self.assertFalse(any("features.hooks" in x or "ignore-rules" in x or "bypass" in x for x in argv))

    def test_mcp_overrides_disable_discovered_servers_without_changing_user_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            home, work = root / "home", root / "work"
            plugin = home / "plugins/cache/community/navigation/1.0"
            files = {
                home / "config.toml": '[mcp_servers.serena]\ncommand="serena"\n[features]\nhooks=true\n'
                    '[plugins."navigation@community"]\nenabled=true\n',
                work / ".codex/config.toml": '[mcp_servers.local]\ncommand="local"\n'
                    '[plugins."navigation@community".mcp_servers.project]\nenabled=true\n',
                plugin / ".codex-plugin/plugin.json": json.dumps({"name": "navigation"}),
                plugin / ".mcp.json": json.dumps({"mcpServers": {"map": {"command": "map"}}}),
            }
            for path, content in files.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
            (work / ".git").mkdir()
            before = {path: path.read_bytes() for path in files}
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(home)}):
                argv = runner._codex_argv("/codex", work, root / "job", "gpt-6.3-astra", False)
            settings = cli_settings(argv)
            self.assertEqual(settings["mcp_servers"], {"local": {"enabled": False}, "serena": {"enabled": False}})
            self.assertEqual(settings["plugins"], {"navigation@community": {"mcp_servers": {
                "map": {"enabled": False}, "project": {"enabled": False}}}})
            self.assertEqual(settings["features"], {"fast_mode": False, "memories": False, "apps": False})
            self.assertIn("workspace-write", argv)
            self.assertFalse(any("ignore-rules" in value or "allowedTools" in value for value in argv))
            self.assertEqual({path: path.read_bytes() for path in files}, before)


class DurableRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.work = self.root / "work"
        self.work.mkdir()
        subprocess.run(["git", "init", "-q", str(self.work)], check=True)
        self.fake = self.root / "codex"
        self.fake.write_text("#!" + sys.executable + "\n" + '''import json, os, pathlib, subprocess, sys, time
if sys.argv[1:3] == ['login','status']:
    print('Logged in using ChatGPT')
    raise SystemExit(0)
prompt = sys.stdin.read()
last_message = sys.argv[sys.argv.index('--output-last-message')+1]
if 'resume' in sys.argv:
    # Resumed turns report the conversation's cumulative usage, as real Codex does.
    pathlib.Path('resume-argv.json').write_text(json.dumps(sys.argv))
    pathlib.Path('resume-prompt.txt').open('a').write(prompt + '\\n---\\n')
    print(json.dumps({'type':'thread.started','thread_id':sys.argv[-2]}), flush=True)
    if pathlib.Path('mode').read_text() == 'capacity-always':
        print(json.dumps({'type':'turn.failed','error':{'message':'Selected model is at capacity. Please try a different model.'}}), flush=True)
        raise SystemExit(1)
    result = {'mechanism':'resumed','summary':'finished from the same thread'}
    print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps(result)}}), flush=True)
    print(json.dumps({'type':'turn.completed','usage':{'input_tokens':300,'cached_input_tokens':200,'output_tokens':30}}), flush=True)
    pathlib.Path(last_message).write_text(json.dumps(result))
    raise SystemExit(0)
pathlib.Path('received-prompt.txt').write_text(prompt)
prompt = prompt.rsplit('\\n', 1)[-1]
pathlib.Path('mode').write_text(prompt)
pathlib.Path('launch-count').open('a').write('launch\\n')
print(json.dumps({'type':'thread.started','thread_id':'fixture'}), flush=True)
print(json.dumps({'type':'turn.started','model':'gpt-6.3-astra'}), flush=True)
if prompt == 'slow':
    time.sleep(120)
if prompt in ('capacity-once', 'capacity-always'):
    print(json.dumps({'type':'turn.failed','error':{'message':'Selected model is at capacity. Please try a different model.'}}), flush=True)
    raise SystemExit(1)
if prompt == 'login-fail':
    print(json.dumps({'type':'turn.failed','error':{'message':'Not logged in. Run codex login.'}}), flush=True)
    raise SystemExit(1)
if prompt in ('hold', 'checkpoint'):
    if prompt == 'checkpoint':
        pathlib.Path('candidate.txt').write_text('partial implementation')
    subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])
    time.sleep(120)
if prompt == 'token-stop':
    print(json.dumps({'type':'turn.completed','usage':{'input_tokens':100,'cached_input_tokens':40,'output_tokens':10}}), flush=True)
    time.sleep(120)
if prompt == 'error-then-token-stop':
    print(json.dumps({'type':'error','message':'stream disconnected before completion'}), flush=True)
    print(json.dumps({'type':'turn.completed','usage':{'input_tokens':100,'cached_input_tokens':40,'output_tokens':10}}), flush=True)
    time.sleep(120)
result = {'mechanism':'fixture','summary':'owned edit'}
if prompt == 'zero-follow-up':
    result['follow_up'] = {'discovery':'Done','decision':'Deliver','experiment':'None required','max_seconds':0}
pathlib.Path('candidate.txt').write_text('fixture')
print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':json.dumps(result)}}), flush=True)
print(json.dumps({'type':'turn.completed','usage':{'input_tokens':100,'cached_input_tokens':40,'output_tokens':10}}), flush=True)
pathlib.Path(last_message).write_text(json.dumps(result))
''')
        self.fake.chmod(0o755)
        self.patch = mock.patch.dict(os.environ, {"OMC_KOTH_RUNNER_STATE": str(self.root / "rates")})
        self.patch.start()
        self.jobs = []

    def tearDown(self):
        for job in self.jobs:
            runner.cancel(job)
        self.patch.stop()
        self.temp.cleanup()

    def launch(self, prompt="go", allowance=1000, timeout=10, effort="xhigh", policy=None, direct_build=False,
               checkpoint_policy=None):
        folder = self.root / f"job-{len(self.jobs)}"
        job = folder
        if checkpoint_policy:
            job = folder / "runner"
            job.mkdir(parents=True)
            subprocess.run(["git", "-C", self.work, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                            "-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "Seed"], check=True)
            build = {"id": folder.name, "attempt": 1, "assignment": "implementation", "workspace": str(self.work),
                     "owner": str(self.work), "objective": "Complete the candidate", "scope": ["candidate.txt"],
                     "seed": build_worker.git(self.work, "rev-parse", "HEAD"), "session": str(self.root / "session"),
                     "provider": "codex", "model": "gpt-6.3-astra", "effort": effort}
            runner._write(folder / "job.json", build)
            runner.build_steering.prepare(job, self.work, {"max_tokens": allowance, "max_seconds": timeout})
        self.jobs.append(job)
        # The end-of-run policy is frozen at admission (in-process), so tests can
        # shrink its timings without patching the out-of-process supervisor.
        frozen = mock.patch.object(runner, "_resilience", return_value=policy) if policy is not None else contextlib.nullcontext()
        with mock.patch.object(runner, "_binary", return_value=str(self.fake)), \
             mock.patch.object(runner.profiles, "validate_subscription_provider"), frozen, \
             mock.patch.object(runner.build_steering, "LEAD_CHECKPOINT_POLICY", checkpoint_policy):
            descriptor = runner.start(job, runner="codex", workspace=self.work, prompt=prompt,
                                      token_allowance=allowance, timeout_seconds=timeout, effort=effort, direct_build=direct_build,
                                      lead_supervision=bool(checkpoint_policy))
        return job, descriptor

    def test_selected_effort_is_immutable_and_fast_tier_is_disabled(self):
        defaults = runner._codex_argv(str(self.fake), self.work, self.root / "job", "gpt-6.3-astra", False)
        self.assertEqual(cli_settings(defaults)["model_reasoning_effort"], "xhigh")
        for effort in ("medium", "high", "xhigh"):
            argv = runner._codex_argv(str(self.fake), self.work, self.root / "job", "gpt-6.3-astra", False, effort)
            settings = cli_settings(argv)
            self.assertEqual(settings["model_reasoning_effort"], effort)
            self.assertEqual(settings["service_tier"], "default")
            self.assertIs(settings["features"]["fast_mode"], False)
        job, first = self.launch(effort="xhigh")
        receipt = (job / "launch.json").read_bytes()
        self.assertEqual(json.loads(receipt)["effort"], "xhigh")
        second = runner.start(job, runner="codex", workspace=self.work, prompt="go", token_allowance=1000,
                              timeout_seconds=10, effort="xhigh")
        self.assertEqual(first["job_id"], second["job_id"])
        with self.assertRaisesRegex(ValueError, "different launch inputs"):
            runner.start(job, runner="codex", workspace=self.work, prompt="go", token_allowance=1000,
                         timeout_seconds=10, effort="high")
        self.assertEqual((job / "launch.json").read_bytes(), receipt)
        self.assertTrue(self.wait(job)["ok"])

    def wait(self, job, timeout=12):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = runner.poll(job)
            if value["done"]:
                return value
            time.sleep(.05)
        self.fail("Runner did not complete")

    def test_restricted_opus_child_checks_writes_and_critic_must_open_the_render(self):
        import hashlib
        binary = self.root / "claude"
        binary.write_text("#!" + sys.executable + "\n" + '''import json, os, pathlib, shlex, subprocess, sys
if "--version" in sys.argv:
    print("2.1.354")
    raise SystemExit
if sys.argv[1:3] == ["auth", "status"]:
    print(json.dumps(dict(loggedIn=True,authMethod="claude.ai",apiProvider="firstParty",subscriptionType="max")))
    raise SystemExit
assert "--restricted" in sys.argv and "--strict-mcp-config" in sys.argv
assert "--no-session-persistence" in sys.argv and "--disable-slash-commands" in sys.argv
assert sys.argv[sys.argv.index("--model")+1] == "claude-opus-5-6"
settings = json.loads(sys.argv[sys.argv.index("--settings")+1])
assert settings["forceLoginMethod"] == "claudeai"
def invoke(name, path, hook="PreToolUse"):
    cmd = settings["hooks"][hook][0]["hooks"][0]["command"]
    body = {"hook_event_name":hook,"tool_name":name,"tool_input":{"file_path":str(pathlib.Path.cwd()/path)}}
    result = subprocess.run(shlex.split(cmd), input=json.dumps(body), text=True, capture_output=True, check=True)
    return json.loads(result.stdout)
mode = sys.stdin.read().strip().splitlines()[-1]
tools = sys.argv[sys.argv.index("--tools")+1]
if mode == "write":
    assert tools == "Read,Glob,Grep,Edit,Write"
    for bad in ("foreign", "../outside", "owned/link", "owned/.claude/settings.json", "owned/CLAUDE.md"):
        assert invoke("Write", bad)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert invoke("Edit", "owned/file") == {}
    pathlib.Path("owned/file").write_text("modified")
else:
    assert tools == "Read"
    if mode == "review":
        assert invoke("Read", "view-1.png") == {}
        assert pathlib.Path("view-1.png").read_bytes()
        assert invoke("Read", "view-1.png", "PostToolUse") == {}
print(json.dumps({"type":"assistant","message":{"model":"claude-opus-5-6","content":[]}}))
print(json.dumps({"type":"result","subtype":"success","structured_output":{"mechanism":"result","summary":"ok","follow_up":None},
 "usage":{"input_tokens":10,"output_tokens":4}}))
''')
        binary.chmod(0o755)
        (self.work / "owned").mkdir()
        (self.work / "owned/link").symlink_to(self.root / "outside")
        (self.work / "view-1.png").write_bytes(b"image fixture")
        for mode in ("write", "review", "skipped"):
            job = self.root / mode / "runner"
            job.mkdir(parents=True)
            self.jobs.append(job)
            fields = {"workspace": str(self.work), "scope": ["owned"]}
            if mode != "write":
                fields["critique"] = {"renders": {"view-1.png": hashlib.sha256(b"image fixture").hexdigest()}}
            runner._write(job.parent / "job.json", fields)
            if mode == "write":
                # Let the guard see its scratch path, without simulating a full lead.
                fields.update(id="write", attempt=1, owner=str(self.work), seed="HEAD", assignment="visual")
                runner._write(job.parent / "job.json", fields)
                subprocess.run(["git", "-C", self.work, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                                "-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "--no-gpg-sign", "-m", "Seed"], check=True)
                runner.build_steering.prepare(job, self.work, {"max_tokens": 1000, "max_seconds": 10})
            with mock.patch.object(runner, "_binary", return_value=str(binary)):
                runner.start(job, runner="claude", workspace=self.work, prompt=mode, model=runner.OPUS_MODEL, effort="high",
                             token_allowance=1000, timeout_seconds=10, read_only=mode != "write", direct_build=True)
            result = self.wait(job)
            self.assertEqual(result["ok"], mode != "skipped", (job / "stderr.log").read_text() or result)
            if mode == "skipped":
                self.assertEqual(result["stop_reason"], "renders_unverified")
            self.assertEqual(result["tokens"], 14)
        self.assertEqual((self.work / "owned/file").read_text(), "modified")

    def test_handmade_worktree_and_idempotent_start_have_one_provider(self):
        job, first = self.launch()
        second = runner.start(job, runner="codex", workspace=self.work, prompt="go", token_allowance=1000, timeout_seconds=10)
        self.assertEqual(first["job_id"], second["job_id"])
        result = self.wait(job)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["tokens"], 70)
        self.assertEqual(result["observed_models"], ["gpt-6.3-astra"])
        self.assertEqual((self.work / "launch-count").read_text().splitlines(), ["launch"])
        self.assertEqual(result["structured"]["mechanism"], "fixture")
        self.assertEqual((self.work / "received-prompt.txt").read_text(), doctrine.compose("go"))
        self.assertEqual((job / "prompt.txt").read_text(), doctrine.compose("go"))
        with self.assertRaisesRegex(ValueError, "different launch inputs"):
            runner.start(job, runner="codex", workspace=self.work, prompt="different", token_allowance=1000, timeout_seconds=10)

    def test_empty_optional_experiment_preserves_completed_assignment(self):
        job, _ = self.launch("zero-follow-up", direct_build=True)
        result = self.wait(job)
        self.assertTrue(result["ok"], result)
        self.assertIsNone(result["structured"]["follow_up"])
        self.assertEqual(result["structured"]["summary"], "owned edit")
        self.assertIn("follow-up", result["follow_up_warning"])
        self.assertEqual(json.loads((job / "last-message.json").read_text())["follow_up"]["max_seconds"], 0)

    def test_cancel_stops_owned_descendants_before_receipt(self):
        job, descriptor = self.launch("hold")
        deadline = time.monotonic() + 5
        while not (self.work / "launch-count").exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertTrue(runner.cancel(job))
        result = self.wait(job)
        self.assertEqual(result["stop_reason"], "cancelled")
        self.assertFalse(result["ok"])
        self.assertTrue(result["writers_stopped"])
        self.assertFalse([p for p in runner._group_members(descriptor["pid"]) if p["pid"] != descriptor["pid"]])

    def test_observed_token_limit_reports_overshoot(self):
        job, _ = self.launch("token-stop", allowance=50)
        value = self.wait(job)
        self.assertEqual(value["stop_reason"], "token_limit")
        self.assertEqual(value["tokens"], 70)
        self.assertEqual(value["processed_tokens"], 110)
        self.assertEqual(value["token_overshoot"], 20)
        self.assertFalse(value["ok"])

    QUICK = {"landing_reserve_seconds": None, "retry_backoff_seconds": 1, "retry_min_remaining_seconds": 1}

    def wait_checkpoint(self, job, state):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            checkpoint = runner.build_steering.pending_checkpoint(job)
            if checkpoint and checkpoint["state"] == state:
                return checkpoint
            time.sleep(.05)
        self.fail(f"No {state} lead checkpoint for {job}")

    def test_unanswered_checkpoint_parks_writers_until_the_lead_steers(self):
        job, launch = self.launch("checkpoint", timeout=15, direct_build=True,
                                  checkpoint_policy={"interval": .4, "grace": 2, "hold": 8})
        folder = job.parent
        session = self.root / "session"
        with mock.patch.dict(os.environ, {"OMC_EXECUTION_MODE": "build"}), \
             mock.patch.object(build_worker, "jobs_root", return_value=self.root):
            first = self.wait_checkpoint(job, "due")
            request = {"id": folder.name, "attempt": 1, "action": "continue", "target": "Connect the candidate to the caller"}
            with self.assertRaisesRegex(ValueError, "checkpoint_id="):
                build_worker.steer(folder, request)
            with self.assertRaisesRegex(ValueError, "requires brief"):
                build_worker.steer(folder, {**request, "checkpoint_id": first["id"]})
            self.assertIsNone(runner.poll(job).get("stop_reason"))
            build_worker.steer(folder, {**request, "checkpoint_id": first["id"], "brief": "candidate.txt has the partial implementation"})

            second = self.wait_checkpoint(job, "due")
            self.assertNotEqual(first["id"], second["id"])
            snap = mod_bridge.execute("snapshot", {}, session)
            self.assertEqual(snap["builds"][0]["checkpoint"], second)
            self.assertIn("Read the actual patch", snap["notices"][0]["text"])
            mod_bridge.execute("ack", {"ids": [notice["id"] for notice in snap["notices"]]}, session)
            parked = self.wait_checkpoint(job, "parked")
            self.assertEqual(parked["id"], second["id"], "queue acknowledgement cannot substitute for a lead decision")
            self.assertEqual({p["pid"] for p in runner._group_members(launch["pid"])}, {launch["pid"]})
            before = build_worker.view(folder)["budget"]
            time.sleep(.4)
            self.assertEqual(build_worker.view(folder)["budget"], before)
            self.assertIn("partial implementation", (self.work / "candidate.txt").read_text())
            self.assertIn("writer is parked", mod_bridge.execute("snapshot", {}, session)["notices"][0]["text"])
            with self.assertRaisesRegex(ValueError, "no longer pending"):
                build_worker.steer(folder, {**request, "checkpoint_id": first["id"], "brief": "stale evidence"})

            redirect = {**request, "checkpoint_id": second["id"], "action": "redirect",
                        "target": "Keep the lookup in the original caller", "brief": "candidate.txt exposes a duplicate lookup"}
            reply = mod_bridge.execute("build", {"operation": "steer", "request": redirect}, session)["data"]
            self.assertEqual(build_worker.steer(folder, redirect), reply)
            result = self.wait(job)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["tokens"], 130)
            self.assertEqual([phase["name"] for phase in result["phases"]], ["main", "checkpoint-" + second["id"]])
            self.assertEqual(json.loads((self.work / "resume-argv.json").read_text())[-2:], ["fixture", "-"])
            resumed = (self.work / "resume-prompt.txt").read_text()
            self.assertIn(redirect["target"], resumed)
            self.assertIn(redirect["brief"], resumed)
            self.assertIsNone(build_worker.view(folder)["checkpoint"])
            receipts = build_worker.evidence_view(folder)["attempts"][0]["checkpoint_decisions"]
            self.assertEqual([r["checkpoint"]["id"] for r in receipts], [first["id"], second["id"]])

    def test_expired_checkpoint_retains_source_and_does_not_restart(self):
        job, launch = self.launch("checkpoint", timeout=10, direct_build=True,
                                  checkpoint_policy={"interval": .4, "grace": .4, "hold": .6})
        result = self.wait(job)
        self.assertEqual(result["stop_reason"], "lead_checkpoint_expired")
        self.assertTrue(result["writers_stopped"])
        self.assertFalse(runner._group_members(launch["pid"]))
        self.assertFalse((self.work / "resume-argv.json").exists())
        handoff = json.loads((job / "handoff.json").read_text())
        self.assertIn("partial implementation", Path(handoff["source"]["patch"]).read_text())

    def test_soft_deadline_resumes_the_same_thread_for_one_wrap_up_turn(self):
        job, _ = self.launch("slow", timeout=8, policy={**self.QUICK, "landing_reserve_seconds": 4})
        value = self.wait(job, timeout=20)
        self.assertEqual(value["stop_reason"], "wall_clock_limit")
        self.assertTrue(value["landed"])
        self.assertFalse(value["ok"])
        self.assertTrue(value["writers_stopped"])
        self.assertEqual(value["structured"], {"mechanism": "resumed", "summary": "finished from the same thread"})
        self.assertEqual([p["name"] for p in value["phases"]], ["main", "landing"])
        # Resumed usage is cumulative: it replaces, never adds to, the killed turn.
        self.assertEqual((value["tokens"], value["processed_tokens"]), (130, 330))
        resume = json.loads((self.work / "resume-argv.json").read_text())
        self.assertEqual(resume[1:3], ["exec", "resume"])
        self.assertEqual(resume[-2:], ["fixture", "-"])
        self.assertIn('sandbox_mode="workspace-write"', resume)
        self.assertIn('model_reasoning_effort="xhigh"', resume)
        self.assertIn("Time is nearly up", (self.work / "resume-prompt.txt").read_text())
        self.assertEqual((self.work / "launch-count").read_text().count("launch"), 1)

    def test_provider_capacity_failure_is_retried_once_in_the_same_thread(self):
        job, _ = self.launch("capacity-once", timeout=20, policy=self.QUICK)
        value = self.wait(job, timeout=20)
        self.assertTrue(value["ok"], value)
        self.assertEqual(value["error"], "")
        self.assertEqual([(p["name"], p["resumed"]) for p in value["phases"]], [("main", False), ("retry", True)])
        self.assertIn("at capacity", " ".join(value["retried_errors"]))
        self.assertIn("provider failure", (self.work / "resume-prompt.txt").read_text())

    def test_provider_failure_is_retried_at_most_once(self):
        job, _ = self.launch("capacity-always", timeout=20, policy=self.QUICK)
        value = self.wait(job, timeout=20)
        self.assertFalse(value["ok"])
        self.assertEqual([p["name"] for p in value["phases"]], ["main", "retry"])
        self.assertEqual(value["error"], "Provider reported a failure")

    def test_login_failure_is_reported_without_a_retry(self):
        job, _ = self.launch("login-fail", timeout=20, policy=self.QUICK)
        value = self.wait(job, timeout=20)
        self.assertFalse(value["ok"])
        self.assertEqual([p["name"] for p in value["phases"]], ["main"])
        self.assertFalse((self.work / "resume-argv.json").exists())

    def test_launch_without_a_frozen_policy_keeps_the_single_run(self):
        # Jobs admitted before the policy existed must not change behavior mid-flight.
        job, _ = self.launch("capacity-once", timeout=20, policy={})
        value = self.wait(job, timeout=20)
        self.assertFalse(value["ok"])
        self.assertEqual([p["name"] for p in value["phases"]], ["main"])

    def test_resilience_policy_reserves_ten_percent_only_for_long_codex_builds(self):
        self.assertEqual(runner._resilience("codex", False, 1800)["landing_reserve_seconds"], 180)
        self.assertEqual(runner._resilience("codex", False, 600)["landing_reserve_seconds"], 120)
        self.assertEqual(runner._resilience("codex", False, 14400)["landing_reserve_seconds"], 600)
        self.assertIsNone(runner._resilience("codex", False, 300)["landing_reserve_seconds"])
        self.assertIsNone(runner._resilience("claude", True, 1800)["landing_reserve_seconds"])
        self.assertIsNone(runner._resilience("antigravity", False, 1800)["landing_reserve_seconds"])

    def test_runner_stop_reason_outranks_an_earlier_provider_error(self):
        # Shape of build 6da331840643: crossed its allowance after a provider
        # error event and was labelled "Provider reported a failure".
        job, _ = self.launch("error-then-token-stop", allowance=50)
        value = self.wait(job)
        self.assertEqual((value["stop_reason"], value["error"]), ("token_limit", "token_limit"))
        self.assertEqual(value["provider_error"], "Provider reported a failure")
        self.assertFalse(value["ok"])

    def test_wall_clock_limit_terminates_provider(self):
        job, _ = self.launch("hold", timeout=1)
        value = self.wait(job)
        self.assertEqual(value["stop_reason"], "wall_clock_limit")
        self.assertTrue(value["writers_stopped"])

    def test_supervisor_crash_is_recoverable_without_a_second_provider(self):
        job, descriptor = self.launch("hold")
        deadline = time.monotonic() + 5
        while not (self.work / "launch-count").exists() and time.monotonic() < deadline:
            time.sleep(.05)
        os.kill(descriptor["pid"], signal.SIGKILL)
        while runner.process_identity(descriptor["pid"]) and time.monotonic() < deadline:
            time.sleep(.05)
        runner.start(job, runner="codex", workspace=self.work, prompt="hold", token_allowance=1000, timeout_seconds=10)
        value = self.wait(job)
        self.assertFalse(value["ok"])
        self.assertTrue(value["writers_stopped"])
        self.assertEqual(value["stop_reason"], "runner_error")
        self.assertIn("will not launch twice", (job / "supervisor.log").read_text())
        self.assertEqual((self.work / "launch-count").read_text().splitlines(), ["launch"])
        self.assertFalse(value["usage_complete"])

    def test_fresh_progress_poll_does_not_inspect_process_identity(self):
        job, _ = self.launch("hold")
        deadline = time.monotonic() + 5
        while not (job / "progress.json").exists() and time.monotonic() < deadline:
            time.sleep(.05)
        with mock.patch.object(runner, "process_identity", side_effect=AssertionError("unexpected inspection")):
            value = runner.poll(job)
        self.assertFalse(value["done"])

    def test_reused_pid_never_receives_a_signal(self):
        identity = {"pid": os.getpid(), "started": "definitely-not-current"}
        self.assertFalse(runner._alive(identity))

    def test_runner_cooldown_is_shared_across_processes_and_idempotent(self):
        limited = {"job_id": "a", "rate_limited": True, "retry_after_seconds": 40}
        until = runner.note_rate_limit("codex", limited)
        self.assertEqual(until, runner.note_rate_limit("codex", limited))
        code = "import sys; sys.path.insert(0,sys.argv[1]); import koth_runner; print(koth_runner.cooldown('codex'))"
        observed = subprocess.check_output([sys.executable, "-c", code, str(Path(runner.__file__).parent)], text=True)
        self.assertEqual(float(observed), until)
        self.assertEqual(runner.cooldown("claude"), 0)
        rows = (self.root / "rates/codex.jsonl").read_text().splitlines()
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
