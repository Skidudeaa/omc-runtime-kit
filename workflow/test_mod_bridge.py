import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import mod_bridge
import mod_transport


class ModBridgeTests(unittest.TestCase):
    def test_live_checkpoints_outrank_backlog_and_superseded_notices_disappear(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for i in range(12):
                mod_transport.publish(root, str(i), "busy", "normal")
            for key, state, deadline in [("late", "due", 30), ("soon", "due", 10), ("soon", "parked", 20)]:
                cp = {"id": key, "state": state, "expires_at": deadline}
                mod_transport.publish(root, key + state, key, key + state, checkpoint=cp)
            live = [{"id": "soon", "checkpoint": cp},
                    {"id": "late", "checkpoint": {"id": "late", "state": "due", "expires_at": 30}}]
            self.assertEqual([n["text"] for n in mod_transport.pending(root, live)][:3],
                             ["soonparked", "latedue", "normal"])
            self.assertTrue(all(n["text"] == "normal" for n in mod_transport.pending(root, [])))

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
            self.assertEqual(result, {"ok": True, "charter": mod_bridge.doctrine.charter(), "mission": None,
                                      "rows": [], "notices": [], "hills": hills})
            summaries.assert_called_once_with(root)

    @unittest.skipUnless(shutil.which("node"), "Node is required to exercise the actual mod hooks")
    def test_canonical_doctrine_reaches_composed_and_queued_prompts_after_reload(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.dict(os.environ, {"OMC_EXECUTION_MODE": "build"}), \
             mock.patch.object(mod_bridge.build_worker, "summaries", return_value=[]), \
             mock.patch.object(mod_bridge.build_observation, "summaries", return_value=[]):
            root = Path(directory)
            snapshot = mod_bridge.execute("snapshot", {}, root)
            canonical = Path(mod_bridge.__file__).with_name("OPERATING_CHARTER.md").read_text()
            self.assertEqual(snapshot["charter"], canonical)
            # Load the actual hook module with an offline host. The Python bridge
            # above supplies canonical bytes; no model or provider is invoked.
            script = r'''
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
const input = JSON.parse(readFileSync(0, 'utf8'));
const hooks = [], state = new Map(), prompts = [], notices = [];
let tick, offline = false;
const env = { OMC_PAIR_ACTIVE: '1', OMC_MOD_PYTHON: '/python',
  OMC_MOD_BRIDGE: '/runtime/mod_bridge.py', OMC_CAGE_LEADER: '/project', OMC_EXECUTION_MODE: 'build' };
const $ = {
  env: { get: async key => env[key] },
  clock: { every: (delay, callback) => { tick = callback; return { cancel() {} }; } },
  state: { get: async key => ({ value: state.get(key.key) }), set: async (key, value) => state.set(key.key, value) },
  tool: { register: async () => ({}) }, command: { register: async () => ({}) },
  prompt: { submit: async ({text}) => { prompts.push(text); return {}; } },
  process: { run: async (argv, options) => {
    if (offline) return {exitCode: 1, stdout: JSON.stringify({ok: false, error: 'offline'})};
    const request = JSON.parse(options.stdin), operation = argv[2];
    let body = {ok: true};
    if (operation === 'snapshot') body = {...input.snapshot, notices: [...notices]};
    if (operation === 'advance') notices.push({id: String(notices.length + 1), text: request.text});
    if (operation === 'ack') notices.splice(0, notices.length);
    return {exitCode: 0, stdout: JSON.stringify(body)};
  } },
};
const {register} = await import(pathToFileURL(input.hook));
register((event, filter, handler) => hooks.push({event,
  filter: typeof filter === 'function' ? {} : filter,
  handler: typeof filter === 'function' ? filter : handler}));
async function call(event, value = {}) {
  const hook = hooks.find(h => h.event === event && Object.entries(h.filter).every(([k, v]) => value[k] === v));
  assert.ok(hook, event);
  return hook.handler($, value, async () => event === 'prompt.compose'
    ? {sections: [{id: 'intro', scope: 'shared', text: 'Core instructions'}]} : {});
}
function assertDoctrine(text) {
  assert.ok(text.startsWith(input.snapshot.charter + '\n'));
  assert.equal(text.split(input.snapshot.charter).length - 1, 1);
}
assertDoctrine((await call('prompt.compose')).sections.find(s => s.id === 'omc:mission').text);
await call('session.start');
assertDoctrine((await call('prompt.compose')).sections.find(s => s.id === 'omc:mission').text);
await call('command.run', {command: 'omc-push', args: 'Replace the repeated scans'});
await call('command.run', {command: 'omc-challenge', args: ''});
assert.equal(prompts.length, 0);
assert.equal(notices.length, 2);
assert.ok(notices.every(n => !n.text.includes(input.snapshot.charter)));
await call('session.end', {reason: 'resume'});
await call('session.start');
assertDoctrine((await call('prompt.compose')).sections.find(s => s.id === 'omc:mission').text);
tick();
await new Promise(resolve => setImmediate(resolve));
assert.equal(prompts.length, 1);
assertDoctrine(prompts[0]);
assert.ok(prompts[0].includes('[OMC push: continue THIS conversation'));
assert.ok(prompts[0].includes('[OMC challenge: continue THIS conversation'));
assert.ok(prompts[0].includes('system bottleneck or inherited architecture'));
assert.equal(notices.length, 0);
offline = true;
await call('session.end', {reason: 'resume'});
await call('session.start');
assertDoctrine((await call('prompt.compose')).sections.find(s => s.id === 'omc:mission').text);
console.log('canonical doctrine preserved in composed and queued prompts across reload and bridge failure');
'''
            result = subprocess.run([shutil.which("node"), "--input-type=module", "-e", script],
                                    input=json.dumps({"snapshot": snapshot,
                                        "hook": str(Path(mod_bridge.__file__).resolve().parents[1] / "mods/omc/hooks/omc.mjs")}),
                                    capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_ready_notice_preserves_structural_ambition_and_observation_limits(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.dict(os.environ, {"OMC_EXECUTION_MODE": "build"}), \
             mock.patch.object(mod_bridge.build_worker, "summaries", return_value=[
                 {"id": "build", "attempt": 1, "phase": "ready"}]), \
             mock.patch.object(mod_bridge.build_observation, "summaries", return_value=[]):
            snapshot = mod_bridge.execute("snapshot", {}, Path(directory))
            text = snapshot["notices"][0]["text"]
            self.assertIn("central mechanism, system bottleneck or inherited architecture", text)
            self.assertIn("Inspect the observation's captured source, runtime binding and limits", text)
            self.assertIn("An unverified outcome alone is not a defect", text)
            self.assertNotIn("largest evidenced gap", text)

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
