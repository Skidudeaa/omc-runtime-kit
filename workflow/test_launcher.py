from __future__ import annotations

import hashlib
import fcntl
import json
import os
import subprocess
import shutil
import shlex
import uuid
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import launcher
import build_candidate
import cage


class LauncherTests(unittest.TestCase):
    def test_lead_telemetry_and_foreground_sleep_while_supervising(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(Path, "home", return_value=Path(tmp)):
            session = Path(tmp) / "session"
            event = {"hook_event_name": "PreToolUse", "model": "claude-fable-5-2", "effort": {"level": "high"},
                     "tool_name": "Bash", "tool_input": {"command": "secret-payload"}}
            for record in (event, event, dict(event, agent_id="other", model="other"),
                           dict(event, model="claude-opus-5-6", effort={"level": "xhigh"})):
                cage.record_lead(record, session)
            rows = (session / "lead-events.jsonl").read_text()
            self.assertNotIn("secret-payload", rows)
            self.assertEqual([json.loads(line)["effort"] for line in rows.splitlines()], ["high", "xhigh"])
            self.assertEqual(json.loads((session / "lead.json").read_text())["model"], "claude-opus-5-6")
            directory = Path(tmp) / ".local/share/omc-build/jobs/a/runner"
            directory.mkdir(parents=True)
            (directory.parent / "job.json").write_text(json.dumps({"session": str(session)}))
            (directory / "launch.json").write_text('{"lead_checkpoints":{"interval":300}}')
            def blocked(command, background=False):
                return cage.blocking_supervision_wait(dict(event, tool_input={
                    "command": command, "run_in_background": background}), session)
            for command in ("sleep 420", "sleep 300 && echo done", "date; sleep 540", "while true; do sleep 1; done"):
                self.assertTrue(blocked(command))
            self.assertFalse(blocked("echo sleep 300"))
            self.assertFalse(blocked("sleep 2"))
            self.assertFalse(blocked("sleep 420", True))
            (directory / "result.json").write_text("{}")
            self.assertFalse(blocked("sleep 420"))

    def test_attachment_isolates_terminal_flags_and_closes_its_descriptor(self):
        import pty
        master, shell = pty.openpty()
        attached = []
        try:
            def attach(args, **kwargs):
                terminal = kwargs["stdin"]
                attached.append(terminal)
                self.assertEqual(os.ttyname(terminal), os.ttyname(shell))
                os.set_blocking(terminal, False)
                self.assertTrue(os.get_blocking(shell))
                # A shell/job reset must not turn the server's read blocking.
                os.set_blocking(shell, True)
                self.assertFalse(os.get_blocking(terminal))
                return subprocess.CompletedProcess(args, 7)
            with mock.patch.object(launcher.os, "isatty", return_value=True), \
                 mock.patch.object(launcher.os, "ttyname", return_value=os.ttyname(shell)), \
                 mock.patch.object(launcher.subprocess, "run", side_effect=attach):
                self.assertEqual(launcher.attach_session("test", {}), 7)
            with self.assertRaises(OSError):
                fcntl.fcntl(attached[0], fcntl.F_GETFL)
        finally:
            os.close(shell)
            os.close(master)

    def test_attachment_closes_private_terminal_on_failure(self):
        import pty
        master, shell = pty.openpty()
        try:
            with mock.patch.object(launcher.os, "isatty", return_value=True), \
                 mock.patch.object(launcher.os, "ttyname", return_value=os.ttyname(shell)), \
                 mock.patch.object(launcher.subprocess, "run", side_effect=OSError("attach failed")) as run:
                with self.assertRaisesRegex(OSError, "attach failed"):
                    launcher.attach_session("test", {})
            with self.assertRaises(OSError):
                fcntl.fcntl(run.call_args.kwargs["stdin"], fcntl.F_GETFL)
        finally:
            os.close(shell)
            os.close(master)

    def test_observe_cli_uses_frozen_build_transport_without_model_preflight(self):
        argv = ["observe", "--input", "-"]
        manifest = {"root": "/frozen/candidate"}
        with mock.patch.dict(os.environ), \
             mock.patch.object(launcher.sys, "argv", ["omc", "build", *argv]), \
             mock.patch.object(launcher.release, "object_at", return_value=manifest), \
             mock.patch.object(launcher, "verify_candidate") as verify, \
             mock.patch.object(launcher.os, "execv") as execute, \
             mock.patch.object(launcher, "inspect_worker_model") as preflight, \
             mock.patch.object(launcher, "launch_b") as launch:
            self.assertEqual(launcher.main(), 0)
        verify.assert_called_once_with(manifest, check_baseline=False)
        execute.assert_called_once_with(launcher.sys.executable,
            [launcher.sys.executable, "/frozen/candidate/build_worker.py", *argv])
        preflight.assert_not_called()
        launch.assert_not_called()

    def test_budget_status_ignores_newer_status_cache(self):
        import contextlib
        import io
        import os
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            folder = root / 'budgets'
            folder.mkdir()
            state = launcher.dispatch_budget.create(folder / 'omc-pair-test.json', Path.cwd(), 'omc-pair-test')
            cache = folder / 'omc-pair-test.status.json'
            cache.write_text(json.dumps({'project': str(Path.cwd()), 'raw_tokens': 123}))
            os.utime(cache, (2_000_000_000, 2_000_000_000))
            with mock.patch.object(launcher, 'STATE', root), mock.patch.dict(launcher.os.environ, {}, clear=True), \
                 mock.patch.object(launcher.dispatch_budget, 'run', return_value={}) as run, contextlib.redirect_stdout(io.StringIO()):
                launcher.budget_command([])
                self.assertEqual(run.call_args.args[0], folder / 'omc-pair-test.json')

    def test_owner_budget_extension_requires_exact_session_and_forwards_absolute_limits(self):
        import contextlib
        import io
        with self.assertRaisesRegex(ValueError, '--session'):
            launcher.budget_command(['extend', '--teams', '4', '--reason', 'Owner approval'])
        with self.assertRaisesRegex(ValueError, 'invalid budget session'):
            launcher.budget_command(['extend', '--session', '../other', '--teams', '4'])
        with mock.patch.object(launcher.dispatch_budget, 'extend', return_value={}) as extend, contextlib.redirect_stdout(io.StringIO()):
            launcher.budget_command(['extend', '--session', 'omc-pair-test', '--teams', '4',
                                    '--raw-tokens', '8000000', '--reason', 'One final review'])
            self.assertEqual(extend.call_args.args, (launcher.STATE / 'budgets/omc-pair-test.json',))
            self.assertEqual(extend.call_args.kwargs, {'limits': {'teams': 4, 'raw_tokens': 8_000_000},
                                                       'reason': 'One final review'})

    def test_explicit_budget_limit_requires_exact_session_and_forwards_limits(self):
        import contextlib
        import io
        with self.assertRaisesRegex(ValueError, '--session'):
            launcher.budget_command(['limit', '--teams', '2', '--reason', 'User limit'])
        with mock.patch.object(launcher.dispatch_budget, 'set_limit', return_value={}) as limit, contextlib.redirect_stdout(io.StringIO()):
            launcher.budget_command(['limit', '--session', 'omc-pair-test', '--teams', '2',
                                    '--worker-launches', '3', '--reason', 'User limit'])
            self.assertEqual(limit.call_args.args, (launcher.STATE / 'budgets/omc-pair-test.json',))
            self.assertEqual(limit.call_args.kwargs, {'limits': {'teams': 2, 'worker_launches': 3},
                                                      'reason': 'User limit'})

    def test_review_worktree_can_stage_but_cannot_activate_as_canonical(self):
        from types import SimpleNamespace
        for stage_only in (True, False):
            with self.subTest(stage_only=stage_only), \
                 mock.patch.object(build_candidate, 'KIT', Path('/review/worktree')), \
                 mock.patch.object(build_candidate, 'PLUGIN', Path('/missing/omc-plugin')), \
                 mock.patch.object(build_candidate, 'linked_repository', return_value=Path('/canonical/source')), \
                 mock.patch.object(build_candidate.storage, 'canonical_source') as canonical, \
                 mock.patch.object(build_candidate, 'source_identity', return_value={}), \
                 mock.patch.object(build_candidate, 'live_b_sessions', return_value=[]):
                with self.assertRaisesRegex(SystemExit, 'plugin not found'):
                    build_candidate.build(SimpleNamespace(stage_only=stage_only, activate_staged=None, rebuild=True, refresh_from_active=False))
                canonical.assert_called_once_with(build_candidate.HOME,
                    Path('/canonical/source') if stage_only else Path('/review/worktree'), register=not stage_only)

    def test_matching_active_runtime_is_reused_without_creating_another_stage(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / 'candidate.json').write_text('{"root":"/verified/runtime"}')
            with mock.patch.object(build_candidate, 'STATE', root), \
                 mock.patch.object(build_candidate.storage, 'canonical_source'), \
                 mock.patch.object(launcher, 'verify_candidate') as verify, \
                 mock.patch.object(build_candidate.shutil, 'copytree') as copy:
                self.assertEqual(build_candidate.build(SimpleNamespace(stage_only=False, activate_staged=None, rebuild=False, refresh_from_active=False)), 0)
                verify.assert_called_once_with({'root': '/verified/runtime'}, require_current_source=True)
                copy.assert_not_called()

    def test_compiled_input_identity_covers_patch_and_exact_charter_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inputs = {'runtime.patch': b'patched native source\n',
                      'OPERATING_CHARTER.md': b'RAW facts; replace the architecture.\r\n'}
            for name, value in inputs.items():
                (root / name).write_bytes(value)
            with mock.patch.object(build_candidate, 'HERE', root):
                self.assertEqual(build_candidate.compiled_input_identity(),
                                 {name: hashlib.sha256(value).hexdigest() for name, value in inputs.items()})

    def test_full_build_records_compiled_inputs_and_pins_doctrine(self):
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        import io
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            kit, plugin = home / 'kit', home / 'plugin'
            here = kit / 'workflow'
            here.mkdir(parents=True)
            for source in build_candidate.HERE.iterdir():
                if source.is_file() and source.suffix in {'.py', '.txt', '.md', '.patch'}:
                    (here / source.name).write_text('fixture source: ' + source.name)
            (here / 'doctrine.py').write_text('DOCTRINE = "RAW facts"\n')
            (here / 'runtime.patch').write_text('native patch input\n')
            (here / 'OPERATING_CHARTER.md').write_text('RAW facts; disposable theories.\n')
            for relative in ('kit.py', 'config/pinned-runtime.json', 'config/coordinator.md',
                             'runtime/observer_session.py', 'runtime/python_runtime.py',
                             'mods/omc/plugin.json', 'vendor/omc-source-5.4.0.tar.gz'):
                path = kit / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('fixture source')
            plugin_files = {
                'skill-bodies/team/SKILL.md': '---\nname: team\n---\nTeam body',
                'skill-bodies/autopilot/SKILL.md': '---\nname: autopilot\n---\nAutopilot body',
                'bin/omc-pair-runtime': '#!/bin/sh\nexec __OMC_PAIR_PYTHON__ "$@"\n',
                'src/utils/omc-cli-rendering.ts': "const cli = '__OMC_PAIR_RUNTIME__';\nconst path = '__OMC_PAIR_RUNTIME_PATH__';",
                'src/team/worker-bootstrap.ts': "const charter = '__OMC_EXECUTION_CHARTER__';",
            }
            for relative, text in plugin_files.items():
                path = plugin / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
            with mock.patch.object(build_candidate, 'HOME', home), \
                 mock.patch.object(build_candidate, 'KIT', kit), \
                 mock.patch.object(build_candidate, 'HERE', here), \
                 mock.patch.object(build_candidate, 'STATE', home / 'state'), \
                 mock.patch.object(build_candidate, 'PLUGIN', plugin), \
                 mock.patch.object(build_candidate, 'SOURCE_ARCHIVE', kit / 'vendor/omc-source-5.4.0.tar.gz'), \
                 mock.patch.object(build_candidate, 'BASELINE_PINNED', []), \
                 mock.patch.object(build_candidate, 'PINNED', ['coordinator.txt', 'OPERATING_CHARTER.md', 'doctrine.py']), \
                 mock.patch.object(build_candidate, 'linked_repository', return_value=None), \
                 mock.patch.object(build_candidate.storage, 'canonical_source'), \
                 mock.patch.object(build_candidate, 'restore_kit_source'), \
                 mock.patch.object(build_candidate, 'runtime_python', return_value='/usr/bin/python3'), \
                 mock.patch.object(build_candidate, 'run'), \
                 mock.patch.object(build_candidate, 'activate_candidate') as activate, redirect_stdout(io.StringIO()):
                self.assertEqual(build_candidate.build(SimpleNamespace(
                    stage_only=True, activate_staged=None, rebuild=True, refresh_from_active=False)), 0)
                manifests = list(build_candidate.storage.base(home).glob('runtimes/*/candidate.json'))
                self.assertEqual(len(manifests), 1)
                manifest = json.loads(manifests[0].read_text())
                expected = {name: hashlib.sha256((here / name).read_bytes()).hexdigest()
                            for name in ('runtime.patch', 'OPERATING_CHARTER.md')}
                self.assertEqual(manifest['compiled_inputs'], expected)
                candidate = Path(manifest['root'])
                self.assertEqual(manifest['files']['doctrine.py'], hashlib.sha256((here / 'doctrine.py').read_bytes()).hexdigest())
                self.assertEqual((candidate / 'doctrine.py').read_bytes(), (here / 'doctrine.py').read_bytes())
                literal = (candidate / 'src/team/worker-bootstrap.ts').read_text().removeprefix('const charter = ').removesuffix(';')
                self.assertEqual(json.loads(literal), (here / 'OPERATING_CHARTER.md').read_text())
                activate.assert_not_called()

    def test_refresh_refuses_missing_or_changed_compiled_inputs_before_packaging(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'runtime.patch').write_text('current native patch\n')
            (root / 'OPERATING_CHARTER.md').write_text('current execution charter\n')
            with mock.patch.object(build_candidate, 'HERE', root), \
                 mock.patch.object(build_candidate, 'STATE', root), \
                 mock.patch.object(launcher, 'verify_candidate'), \
                 mock.patch.object(build_candidate, 'source_identity') as source, \
                 mock.patch.object(build_candidate.shutil, 'copytree') as copy, \
                 mock.patch.object(build_candidate, 'publish_next') as publish:
                expected = build_candidate.compiled_input_identity()
                cases = [None, {**expected, 'OPERATING_CHARTER.md': 'previous-charter'},
                         {**expected, 'runtime.patch': 'previous-patch'}]
                for proof in cases:
                    with self.subTest(proof=proof):
                        manifest = {'root': '/previous/runtime', 'patch_sha256': expected['runtime.patch']}
                        if proof is not None:
                            manifest['compiled_inputs'] = proof
                        (root / 'candidate.json').write_text(json.dumps(manifest))
                        with self.assertRaisesRegex(ValueError, 'build_candidate.py --stage-only'):
                            build_candidate.refresh_from_active(SimpleNamespace(publish_next=True))
                source.assert_not_called()
                copy.assert_not_called()
                publish.assert_not_called()

    def test_refresh_accepts_matching_compiled_inputs_past_guard(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proof = {'runtime.patch': 'patch-hash', 'OPERATING_CHARTER.md': 'charter-hash'}
            (root / 'candidate.json').write_text(json.dumps({'root': '/previous/runtime', 'compiled_inputs': proof}))
            with mock.patch.object(build_candidate, 'STATE', root), \
                 mock.patch.object(launcher, 'verify_candidate') as verify, \
                 mock.patch.object(build_candidate, 'compiled_input_identity', return_value=proof), \
                 mock.patch.object(build_candidate, 'source_identity', side_effect=RuntimeError('packaging reached')) as source:
                with self.assertRaisesRegex(RuntimeError, 'packaging reached'):
                    build_candidate.refresh_from_active(SimpleNamespace(publish_next=False))
                verify.assert_called_once_with({'root': '/previous/runtime', 'compiled_inputs': proof}, check_baseline=True)
                source.assert_called_once_with(build_candidate.KIT)

    def test_managed_runtime_process_blocks_activation_without_a_tmux_pane(self):
        snapshot = launcher.release.RuntimeSnapshot((launcher.release.Process(7654321, 1,
            'node /home/test/.local/share/omc-runtime-kit/runtimes/release/candidate/bridge/cli.cjs'),), ())
        self.assertTrue(launcher.pair_blockers(snapshot))

    def test_runtime_check_surfaces_authentication_and_drift_failures(self):
        for code in (0, 1, 2):
            for failure in ("Claude is not signed in. Run `claude auth login`.", "Worker wrapper differs from lock"):
                result = subprocess.CompletedProcess([], code,
                    stdout=json.dumps({"ok": False, "failures": [failure]}), stderr="private raw output")
                with self.subTest(code=code, failure=failure), \
                     mock.patch.object(launcher.subprocess, "run", return_value=result):
                    with self.assertRaises(ValueError) as caught:
                        launcher.inspect_shared_runtime()
                    self.assertIn(failure, str(caught.exception))
                    self.assertNotIn("private", str(caught.exception))

    def test_runtime_check_rejects_malformed_diagnostics_without_echoing_output(self):
        for output in ("private non-JSON output", "[]", '{"ok": false, "failures": "private malformed failures"}'):
            result = subprocess.CompletedProcess([], 2, stdout=output, stderr="private raw output")
            with self.subTest(output=output), mock.patch.object(launcher.subprocess, "run", return_value=result):
                with self.assertRaises(ValueError) as caught:
                    launcher.inspect_shared_runtime()
                self.assertIn("omc-check", str(caught.exception))
                self.assertNotIn("private", str(caught.exception))

    def test_explicit_lead_model_reaches_preflight_and_new_launch(self):
        model = "claude-opus-5-5[1m]"
        with mock.patch.object(launcher.sys, "argv", ["omc", "--model", model, "fix the parser"]), \
             mock.patch.object(launcher, "launch_b", return_value=0) as start:
            self.assertEqual(launcher.main(), 0)
            start.assert_called_once_with(["fix the parser"], lead_model_override=model)
        for args in (["--model"], ["--model", "--check"], ["--model", "bad model"]):
            with self.subTest(args=args), mock.patch.object(launcher.sys, "argv", ["omc", *args]), \
                 mock.patch.object(launcher, "launch_b") as start:
                self.assertEqual(launcher.main(), 1)
                start.assert_not_called()
        with mock.patch.object(launcher.sys, "argv", ["omc", "--model", model, "--check"]), \
             mock.patch.object(launcher.release, "object_at", return_value={}), \
             mock.patch.object(launcher, "verify_candidate"), \
             mock.patch.object(launcher, "inspect_shared_runtime", return_value={"lock_values": {
                 "paths": {"codex_worker": "/pinned/codex"}, "config": {"lead_model": model}}}) as inspect, \
             mock.patch.object(launcher.profiles, "require_chatgpt_login"), \
             mock.patch.object(launcher.profiles, "require_model_available") as catalog:
            self.assertEqual(launcher.main(), 0)
            inspect.assert_called_once_with(model)
            catalog.assert_called_once_with("/pinned/codex", mock.ANY, "gpt-6.3-astra")

    def test_worker_model_and_lead_options_combine_in_either_order(self):
        for options in (["--worker-model", "sol", "--model", "claude-opus-5-5[1m]"],
                        ["--model", "claude-opus-5-5[1m]", "--worker-model", "gpt-6.1-sol"]):
            with mock.patch.object(launcher.sys, "argv", ["omc", *options, "fix the parser"]), \
                 mock.patch.object(launcher, "launch_b", return_value=0) as start:
                self.assertEqual(launcher.main(), 0)
                start.assert_called_once_with(["fix the parser"], lead_model_override="claude-opus-5-5[1m]",
                                             worker_model_override="gpt-6.1-sol")
        with mock.patch.object(launcher.sys, "argv", ["omc", "--worker-model", "opus", "--lead-effort", "medium"]), \
             mock.patch.object(launcher, "launch_b", return_value=0) as start:
            self.assertEqual(launcher.main(), 0)
            start.assert_called_once_with([], worker_model_override="claude-opus-5-6", lead_effort="medium")
        for options in (["--worker-model", "fable"], ["--lead-effort", "extra"], ["--worker-model", "sol", "--worker-model", "astra"]):
            with mock.patch.object(launcher.sys, "argv", ["omc", *options]), \
                 mock.patch.object(launcher, "launch_b") as start:
                self.assertEqual(launcher.main(), 1)
                start.assert_not_called()

    def test_neon_alias_and_worker_policy_resolve_in_either_order(self):
        for options in (["--worker-model", "neon", "--worker-policy", "high-first"],
                        ["--worker-policy", "high-first", "--worker-model", "neon"]):
            with mock.patch.object(launcher.sys, "argv", ["omc", *options, "build feature"]), \
                 mock.patch.object(launcher, "launch_b", return_value=0) as launch:
                self.assertEqual(launcher.main(), 0)
                launch.assert_called_once_with(["build feature"], "high-first", worker_model_override="gemini-4-neon-high")
        with mock.patch.object(launcher.sys, "argv", ["omc", "--worker-model", "neon", "build feature"]), \
             mock.patch.object(launcher, "launch_b", return_value=0) as launch:
            self.assertEqual(launcher.main(), 0)
            launch.assert_called_once_with(["build feature"], worker_model_override="gemini-4-neon-xhigh")

    def test_review_model_and_deep_policy_reach_launch(self):
        with mock.patch.object(launcher.sys, "argv", ["omc", "--review-model", "astra", "--worker-policy", "deep-first", "--worker-model", "sol", "build feature"]), \
             mock.patch.object(launcher, "launch_b", return_value=0) as start:
            self.assertEqual(launcher.main(), 0)
            start.assert_called_once_with(["build feature"], "deep-first", worker_model_override="gpt-6.1-sol", review_model_override="gpt-6.3-astra")

    def test_review_only_sol_check_refuses_missing_model_without_launch(self):
        facts = {"lock_values": {"config": {"lead_model": "claude-fable-5-1[1m]"}, "paths": {"codex_worker": "/pinned/codex"}}}
        with mock.patch.object(launcher.sys, "argv", ["omc", "--review-model", "sol", "--check"]), \
             mock.patch.object(launcher.release, "object_at", return_value={}), \
             mock.patch.object(launcher, "verify_candidate"), \
             mock.patch.object(launcher, "inspect_shared_runtime", return_value=facts), \
             mock.patch.object(launcher.profiles, "require_chatgpt_login"), \
             mock.patch.object(launcher.profiles, "require_model_available", side_effect=[None, ValueError("Sol unavailable")]) as catalog, \
             mock.patch.object(launcher, "launch_b") as start:
            self.assertEqual(launcher.main(), 1)
            self.assertEqual([call.args[2] for call in catalog.call_args_list], ["gpt-6.3-astra", "gpt-6.1-sol"])
            start.assert_not_called()

    def test_sol_check_refuses_unavailable_catalog_without_launch(self):
        facts = {"lock_values": {"config": {"lead_model": "claude-fable-5-1[1m]"},
                                  "paths": {"codex_worker": "/pinned/codex"}}}
        with mock.patch.object(launcher.sys, "argv", ["omc", "--worker-model", "sol", "--check"]), \
             mock.patch.object(launcher.release, "object_at", return_value={}), \
             mock.patch.object(launcher, "verify_candidate"), \
             mock.patch.object(launcher, "inspect_shared_runtime", return_value=facts), \
             mock.patch.object(launcher.profiles, "require_chatgpt_login"), \
             mock.patch.object(launcher.profiles, "require_model_available", side_effect=ValueError("Sol unavailable")), \
             mock.patch.object(launcher, "launch_b") as start:
            self.assertEqual(launcher.main(), 1)
            start.assert_not_called()

    def test_public_command_defaults_to_supervised_and_legacy_is_explicit(self):
        for args, supervised, forwarded in [
            ([], True, []), (["fix the parser"], True, ["fix the parser"]),
            (["launch"], True, []), (["--legacy", "launch"], False, ["launch"]),
            (["--version"], False, ["--version"]),
            (["--legacy", "team", "status", "fixture"], False, ["team", "status", "fixture"]),
        ]:
            with self.subTest(args=args), mock.patch.object(launcher.sys, "argv", ["omc", *args]), \
                 mock.patch.object(launcher, "launch_b", return_value=0) as pair, \
                 mock.patch.object(launcher, "baseline", return_value=0) as legacy:
                self.assertEqual(launcher.main(), 0)
                (pair if supervised else legacy).assert_called_once_with(forwarded)
                (legacy if supervised else pair).assert_not_called()

    def test_public_shutdown_and_recovery_never_fall_through_to_legacy(self):
        for args in (["team", "shutdown", "fixture", "--force"],
                     ["team", "status", "fixture"],
                     ["step", "startup-failed", "--input", "{}"]):
            with self.subTest(args=args), \
                 mock.patch.object(launcher.sys, "argv", ["omc", *args]), \
                 mock.patch.object(launcher, "baseline", return_value=0) as legacy, \
                 mock.patch.object(launcher, "launch_b", return_value=0) as start, \
                 mock.patch.object(launcher.release, "object_at", return_value={"root": "/frozen/runtime"}), \
                 mock.patch.object(launcher, "verify_candidate") as verify, \
                 mock.patch.object(launcher.os, "execv") as execute:
                launcher.main()
                legacy.assert_not_called()
                start.assert_not_called()
                execute.assert_called_once_with("/frozen/runtime/bin/omc-pair-runtime",
                    ["/frozen/runtime/bin/omc-pair-runtime", *args])
                verify.assert_called_once_with({"root": "/frozen/runtime"}, check_baseline=False)

    def test_raw_team_launch_cannot_silently_select_legacy(self):
        with mock.patch.object(launcher.sys, "argv", ["omc", "team", "2:codex", "work"]), \
             mock.patch.object(launcher, "launch_b") as pair, \
             mock.patch.object(launcher, "baseline") as legacy:
            self.assertEqual(launcher.main(), 1)
            pair.assert_not_called()
            legacy.assert_not_called()

    def test_shared_runtime_is_resolved_from_same_repository(self):
        self.assertEqual(launcher.KIT, Path(launcher.__file__).resolve().parents[1])
        self.assertEqual(build_candidate.KIT, launcher.KIT)

    @unittest.skipUnless(shutil.which("tmux"), "tmux required for isolated launch smoke test")
    def test_two_real_tmux_sessions_launch_and_reattach_without_models(self):
        real_run = subprocess.run
        socket = "omc-scope-test-" + uuid.uuid4().hex
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            candidate = root / "candidate"
            candidate.mkdir()
            # This smoke test isolates launcher/session ownership. The real
            # observer lifecycle and PID mapping have their own tests.
            (candidate / "process_observer.py").write_text("import subprocess,sys\nraise SystemExit(subprocess.call(sys.argv[1:]))\n")
            prompt = Path(launcher.__file__).with_name("coordinator.txt").read_bytes()
            (candidate / "coordinator.txt").write_bytes(prompt)
            manifest = root / "candidate.json"
            manifest.write_text(json.dumps({"root": str(candidate), "files": {}, "activation_ready": True,
                "source_files": build_candidate.source_identity(launcher.KIT),
                "coordinator_sha256": hashlib.sha256(prompt).hexdigest()}))
            projects = [root / "first", root / "second", root / "third"]
            for project in projects:
                real_run(["git", "init", "-q", str(project)], check=True)
            agent = root / "inert-agent"
            agent.write_text('#!/bin/sh\n[ -z "${ANTHROPIC_API_KEY+x}" ] || exit 97\n[ -z "${OPENAI_API_KEY+x}" ] || exit 98\nexec /bin/sleep 60\n')
            agent.chmod(0o700)
            current = [projects[0]]
            attached = []
            baseline_calls = []

            def run(args, **kwargs):
                if args[0] == str(launcher.BASELINE):
                    baseline_calls.append(args)
                    return subprocess.CompletedProcess(args, 0)
                if args == [str(launcher.HOME / ".local/bin/omc-check"), "--json"]:
                    model = kwargs.get("env", {}).get("ANTHROPIC_MODEL", "opus[1m]")
                    facts = {"ok": True, "lock_values": {"paths": {"codex_worker": "/pinned/codex"}, "config": {
                        "roles": {"executor": {"provider": "codex", "model": "gpt-6.3-astra"},
                                  "code-reviewer": {"provider": "codex", "model": "gpt-6.3-astra"},
                                  "orchestrator": {"model": "claude-fable-5-1[1m]"}}, "lead_model": model, "worker_profile_efforts":
                        {"omc-worker": "xhigh", "omc-routine": "high", "omc-deep": "xhigh", "omc-review": "xhigh", "omc-pair": "medium"}}}}
                    return subprocess.CompletedProcess(args, 0, stdout=json.dumps(facts))
                if args[0] == "tmux":
                    if args[1] == "attach-session":
                        attached.append(args[-1])
                        return subprocess.CompletedProcess(args, 0)
                    if args[1] == "new-window":
                        args = [*args[:-1], "/bin/sleep 60"]
                    args = ["tmux", "-L", socket, *args[1:]]
                return real_run(args, **kwargs)

            def snapshot():
                result = real_run(["tmux", "-L", socket, "list-panes", "-a", "-F",
                                   "#{session_name}\t#{pane_id}\t#{pane_pid}\t#{pane_dead}\t#{pane_current_command}\t#{pane_current_path}"],
                                  capture_output=True, text=True)
                panes = []
                for line in result.stdout.splitlines():
                    name, pane, pid, dead, command, cwd = line.split("\t")
                    panes.append(launcher.release.Pane(name, pane, int(pid), dead == "1", command, cwd))
                return launcher.release.RuntimeSnapshot((), tuple(panes))

            try:
                with mock.patch.object(launcher, "STATE", root / "state"), \
                     mock.patch.object(launcher, "MANIFEST", manifest), \
                     mock.patch.object(launcher, "CLAUDE", agent), \
                     mock.patch.object(launcher.Path, "cwd", side_effect=lambda: current[0]), \
                     mock.patch.object(launcher.subprocess, "run", side_effect=run), \
                     mock.patch.object(launcher.release, "inspect_runtime", side_effect=snapshot), \
                     mock.patch.object(launcher.profiles, "require_chatgpt_login"), \
                     mock.patch.object(launcher.profiles, "require_model_available"), \
                     mock.patch.dict(launcher.os.environ, {"CLAUDECODE": "", "OMC_TEAM_WORKER": "", "OMC_PAIR_ACTIVE": "", "OMC_EXECUTION_MODE": "managed", "ANTHROPIC_API_KEY": "fixture-only", "OPENAI_API_KEY": "fixture-only"}):
                    self.assertEqual(launcher.launch_b(["fixture one"]), 0)
                    first = attached[-1]
                    record = json.loads((root / "state/sessions" / (first + ".json")).read_text())
                    self.assertEqual(record["effective_effort"], "xhigh")
                    self.assertEqual(record["lead_model"], "opus[1m]")
                    environment = real_run(["tmux", "-L", socket, "display-message", "-p", "-t", first, "#{pane_start_command}"], capture_output=True, text=True, check=True).stdout
                    launch_file = root / 'state/sessions' / (first + '.sh')
                    self.assertIn(str(launch_file), environment)
                    self.assertIn("OMC_CODEX_WORKER_PROFILE=omc-deep", launch_file.read_text())
                    self.assertIn('cage.py', launch_file.read_text())
                    argv = shlex.split(launch_file.read_text().partition("\n")[2])
                    self.assertEqual(argv[argv.index("--model") + 1], "opus[1m]")
                    self.assertEqual(json.loads(argv[argv.index("--settings") + 1])["forceLoginMethod"], "claudeai")
                    self.assertIn("--strict-mcp-config", argv)
                    self.assertEqual(json.loads(argv[argv.index("--mcp-config") + 1]), {"mcpServers": {}})
                    self.assertEqual(launch_file.stat().st_mode & 0o777, 0o700)
                    # Lead continuity and the session Conductor share one session id and journal.
                    lead_session = argv[argv.index("--session-id") + 1]
                    self.assertEqual(str(uuid.UUID(lead_session)), lead_session)
                    resume = shlex.split(launch_file.with_suffix(".resume.sh").read_text().partition("\n")[2])
                    self.assertEqual(resume[resume.index("--resume") + 1], lead_session)
                    self.assertNotIn("--disallowedTools", argv)
                    self.assertNotIn("--disallowedTools", resume)
                    self.assertNotIn("--session-id", resume)
                    self.assertEqual(resume[resume.index("--model") + 1], "opus[1m]")
                    conductor_argv = shlex.split(launch_file.with_suffix(".conductor.sh").read_text().partition("\n")[2])
                    self.assertEqual(conductor_argv[conductor_argv.index("--lead-session-id") + 1], lead_session)
                    self.assertEqual(conductor_argv[conductor_argv.index("--lead-resume-script") + 1],
                                     str(launch_file.with_suffix(".resume.sh")))
                    journal = next(a for a in argv if a.startswith("OMC_PAIR_JOURNAL=")).split("=", 1)[1]
                    self.assertIn("OMC_PAIR_JOURNAL=" + journal, conductor_argv)
                    self.assertTrue(journal.endswith("/state/pair-ledger") and Path(journal).is_dir())
                    self.assertEqual(os.path.realpath(journal), journal)
                    windows = real_run(["tmux", "-L", socket, "list-windows", "-t", first, "-F", "#{window_name}"],
                                       capture_output=True, text=True, check=True).stdout.split()
                    self.assertIn("conductor", windows)
                    lead = real_run(["tmux", "-L", socket, "display-message", "-p", "-t", first + ":0.0", "#{pane_dead}"], capture_output=True, text=True, check=True)
                    self.assertEqual(lead.stdout.strip(), "0", "inert lead must remain alive, not just its throttle window")
                    current[0] = projects[1]
                    launcher.os.environ["OMC_EXECUTION_MODE"] = "build"
                    self.assertEqual(launcher.launch_b(["fixture two"], "deep-first", "claude-opus-5-6[1m]", "gpt-6.1-sol", "gpt-6.3-astra", lead_effort="medium"), 0)
                    second = attached[-1]
                    record = json.loads((root / "state/sessions" / (second + ".json")).read_text())
                    self.assertEqual(record["effective_effort"], "xhigh")
                    self.assertEqual(record["review_model"], "gpt-6.3-astra")
                    self.assertEqual(record["lead_model"], "claude-opus-5-6[1m]")
                    self.assertEqual(record["lead_effort"], "medium")
                    self.assertEqual(record["worker_effort"], "xhigh")
                    self.assertEqual(record["worker_model"], "gpt-6.1-sol")
                    self.assertEqual(record["build_routing"], "fixed")
                    second_launch = (root / "state/sessions" / (second + ".sh")).read_text()
                    second_argv = shlex.split(second_launch.partition("\n")[2])
                    self.assertEqual(second_argv[second_argv.index("--model") + 1], "claude-opus-5-6[1m]")
                    second_resume = (root / "state/sessions" / (second + ".resume.sh")).read_text()
                    for command in (second_argv, shlex.split(second_resume.partition("\n")[2])):
                        self.assertEqual(command[command.index("--disallowedTools") + 1], "Agent")
                        self.assertEqual(command[command.index("--effort") + 1], "medium")
                        self.assertIn("OMC_BUILD_ROUTING=fixed", command)
                        self.assertIn("OMC_BUILD_SUPERVISION=1", command)
                    role_env = next(arg for arg in second_argv if arg.startswith("OMC_TEAM_ROLE_OVERRIDES="))
                    self.assertEqual(json.loads(role_env.split("=", 1)[1]),
                                     {"executor": {"provider": "codex", "model": "gpt-6.1-sol"},
                                      "code-reviewer": {"provider": "codex", "model": "gpt-6.3-astra"}})
                    self.assertNotEqual(first, second)
                    self.assertEqual({p.session for p in snapshot().panes}, {first, second})
                    current[0] = projects[0]
                    self.assertEqual(launcher.launch_b([]), 0)
                    self.assertEqual(attached[-1], first)
                    with self.assertRaisesRegex(ValueError, "already running"):
                        launcher.launch_b(["duplicate"])
                    with self.assertRaisesRegex(ValueError, "already running"):
                        launcher.launch_b([], lead_model_override="claude-opus-5-5[1m]")
                    with self.assertRaisesRegex(ValueError, "already running"):
                        launcher.launch_b([], worker_model_override="gpt-6.1-sol")
                    with self.assertRaisesRegex(ValueError, "already running"):
                        launcher.launch_b([], review_model_override="gpt-6.3-astra")
                    with self.assertRaisesRegex(ValueError, "Finish B"):
                        launcher.baseline([])
                    self.assertFalse(baseline_calls)
                    current[0] = projects[2]
                    self.assertEqual(launcher.baseline([]), 0)
                    self.assertEqual(len(baseline_calls), 1)
                    self.assertEqual(launcher.launch_b(["fixture automatic routing"]), 0)
                    auto_launch = (root / "state/sessions" / (attached[-1] + ".sh")).read_text()
                    self.assertIn("OMC_BUILD_ROUTING=auto", auto_launch)
                    self.assertIn("Research and rivals to Codex work use Neon XHigh", auto_launch)
            finally:
                real_run(["tmux", "-L", socket, "kill-server"], capture_output=True)

    def test_frozen_source_matches_the_identity_the_launcher_verifies(self):
        with tempfile.TemporaryDirectory() as directory:
            frozen = Path(directory) / "kit"
            self.assertEqual(build_candidate.freeze_source(build_candidate.KIT, frozen),
                             build_candidate.source_identity(build_candidate.KIT))
            self.assertTrue((frozen / "workflow/launcher.py").is_file())
            self.assertTrue((frozen / "runtime/release_manager.py").is_file())
            self.assertTrue((frozen / "mods/omc/hooks/omc.mjs").is_file())
            self.assertTrue((frozen / "workflow/mod_bridge.py").is_file())
            with self.assertRaises(FileExistsError):
                build_candidate.freeze_source(build_candidate.KIT, frozen)

    def test_candidate_build_binds_cli_and_skills_to_its_own_snapshot(self):
        with tempfile.TemporaryDirectory(prefix="pair build ") as directory:
            root = Path(directory)
            baseline, candidate = root / "baseline", root / "candidate"
            source = candidate / "src/utils/omc-cli-rendering.ts"
            source.parent.mkdir(parents=True)
            source.write_text("const PAIR_CLI = '__OMC_PAIR_RUNTIME__';\nconst PAIR_RUNTIME_PATH = '__OMC_PAIR_RUNTIME_PATH__';")
            (candidate / "coordinator.txt").write_text("CURRENT EFFORT POLICY")
            charter = 'SHARED EXECUTION CHARTER\nUse RAW "facts"; discard theories.\nPreserve literal \\paths.\n'
            (candidate / "OPERATING_CHARTER.md").write_text(charter)
            worker = candidate / "src/team/worker-bootstrap.ts"
            worker.parent.mkdir(parents=True)
            worker.write_text("const charter = '__OMC_EXECUTION_CHARTER__';")
            for name in ("team", "autopilot"):
                for base in (baseline, candidate):
                    path = base / "skill-bodies" / name / "SKILL.md"
                    path.parent.mkdir(parents=True)
                    path.write_text("---\nname: fixture\n---\nORIGINAL BODY")
            wrapper = candidate / "bin/omc-pair-runtime"
            wrapper.parent.mkdir()
            wrapper.write_text('#!/bin/sh\nexec __OMC_PAIR_PYTHON__ "$@"\n')
            build_candidate.finalize_candidate(candidate, baseline)
            self.assertNotIn("__OMC_PAIR_PYTHON__", wrapper.read_text())
            self.assertIn(build_candidate.runtime_python(), wrapper.read_text())
            self.assertNotIn('/Cellar/', wrapper.read_text())
            self.assertIn(str(candidate / "bin/omc-pair-runtime"), source.read_text())
            self.assertNotIn("__OMC_PAIR_RUNTIME__", source.read_text())
            self.assertEqual(json.loads(worker.read_text().removeprefix('const charter = ').removesuffix(';')), charter)
            self.assertEqual((candidate / 'coordinator.txt').read_text(), charter + '\nCURRENT EFFORT POLICY')
            for name in ("team", "autopilot"):
                text = (candidate / "skill-bodies" / name / "SKILL.md").read_text()
                self.assertIn("CURRENT EFFORT POLICY", text)
                self.assertIn(charter, text)
                self.assertTrue(text.endswith("ORIGINAL BODY"))

    def test_trial_requires_verified_effective_profiles(self):
        expected = {"omc-worker": "xhigh", "omc-routine": "high", "omc-deep": "xhigh", "omc-review": "xhigh", "omc-pair": "medium"}
        for mapping in ({}, {**expected, "omc-pair": "high"}, expected):
            facts = {"ok": True, "lock_values": {"config": {"lead_model": "opus[1m]", "worker_profile_efforts": mapping}}}
            with mock.patch.object(launcher.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=json.dumps(facts))):
                if mapping == expected:
                    self.assertEqual(launcher.inspect_shared_runtime(), facts)
                else:
                    with self.assertRaisesRegex(ValueError, "lacks verified"):
                        launcher.inspect_shared_runtime()

    def test_current_source_required_rejects_stale_and_unversioned_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "coordinator.txt").write_text("frozen")
            manifest = {"root": directory, "files": {},
                        "coordinator_sha256": hashlib.sha256(b"frozen").hexdigest()}
            for identity in (None, {"workflow/runtime.patch": "stale"}):
                manifest["source_files"] = identity
                with self.assertRaisesRegex(ValueError, "does not match OMC source"):
                    launcher.verify_candidate(manifest, require_current_source=True)
            manifest["source_files"] = build_candidate.source_identity(launcher.KIT)
            launcher.verify_candidate(manifest, require_current_source=True)

    def test_candidate_activation_preserves_previous_and_refuses_unresolved_workers(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            lock = root / "runtime-lock.json"
            lock.write_text("{}")
            active = root / "candidate.json"
            active.write_text('{"root":"previous"}')
            staged = root / "stage/candidate.json"
            staged.parent.mkdir()
            staged.write_text('{"root":"new"}')
            layout = SimpleNamespace(lock=lock, marker=root / ".config/claude-omc/release-in-progress.json")
            layout.marker.parent.mkdir(parents=True)
            with mock.patch.object(build_candidate, "STATE", root), \
                 mock.patch.object(launcher, "STATE", root), \
                 mock.patch.object(launcher, "HOME", root), \
                 mock.patch.object(launcher, "verify_candidate"), \
                 mock.patch.object(launcher.release, "production_layout", return_value=layout), \
                 mock.patch.object(launcher.release, "inspect_runtime"), \
                 mock.patch.object(launcher.release, "runtime_blockers", return_value=["Unresolved team startup"]) as blockers:
                with self.assertRaisesRegex(ValueError, "Unresolved team startup"):
                    build_candidate.activate_candidate(staged)
                self.assertEqual(json.loads(active.read_text())["root"], "previous")
                self.assertFalse(layout.marker.exists())
                blockers.return_value = []
                with launcher.project_lock(("repository", "team-state")):
                    with self.assertRaises(BlockingIOError):
                        build_candidate.activate_candidate(staged)
                self.assertEqual(json.loads(active.read_text())["root"], "previous")
                build_candidate.activate_candidate(staged)
                self.assertEqual(json.loads(active.read_text())["root"], "new")
                receipt = json.loads((staged.parent / "activation-receipt.json").read_text())
                self.assertEqual(json.loads(Path(receipt["previous_manifest"]).read_text())["root"], "previous")
                self.assertFalse(layout.marker.exists())
                active.unlink()
                build_candidate.activate_candidate(staged)
                receipt = json.loads((staged.parent / "activation-receipt.json").read_text())
                self.assertIsNone(receipt["previous_manifest"])
                second = root / "next" / "candidate.json"
                second.parent.mkdir()
                second.write_text('{"root":"published"}')
                with mock.patch.object(build_candidate, "live_b_sessions", return_value=[]):
                    build_candidate.publish_next(second)
                receipt = json.loads((second.parent / "activation-receipt.json").read_text())
                self.assertEqual(json.loads(Path(receipt["previous_manifest"]).read_text())["root"], "new")

    def test_candidate_prompt_is_independent_of_working_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "coordinator.txt").write_text("validated snapshot")
            manifest = {"root": directory, "files": {},
                        "coordinator_sha256": hashlib.sha256(b"validated snapshot").hexdigest()}
            launcher.verify_candidate(manifest)
            (root / "coordinator.txt").write_text("changed")
            with self.assertRaisesRegex(ValueError, "coordinator instructions changed"):
                launcher.verify_candidate(manifest)

    def test_shared_upgrades_still_use_global_blockers(self):
        with mock.patch.object(launcher.release, "production_layout"), \
             mock.patch.object(launcher.release, "inspect_runtime") as inspect, \
             mock.patch.object(launcher.release, "runtime_blockers", return_value=["other project active"]) as blockers, \
             mock.patch.object(launcher.os, "execv") as execute:
            with self.assertRaisesRegex(ValueError, "Shared runtime maintenance"):
                launcher.baseline(["update"])
            inspect.assert_called_once()
            self.assertNotIn("team_roots", blockers.call_args.kwargs)
            execute.assert_not_called()

    def test_project_locks_allow_unrelated_projects_and_reject_shared_resources(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
             mock.patch.object(launcher, "HOME", Path(directory).resolve()):
            with launcher.project_lock(("repo-a", "state-a")):
                with launcher.project_lock(("repo-b", "state-b")):
                    pass
                for scope in [("repo-a", "state-b"), ("repo-b", "state-a")]:
                    with self.assertRaisesRegex(ValueError, "owns this repository"):
                        with launcher.project_lock(scope):
                            pass
            with launcher.project_lock(("repo-a", "state-a")):
                pass

    def test_release_marker_blocks_all_project_launches(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
             mock.patch.object(launcher, "HOME", Path(directory).resolve()):
            marker = Path(directory) / ".config/claude-omc/release-in-progress.json"
            marker.parent.mkdir(parents=True)
            marker.write_text("{}")
            with self.assertRaisesRegex(ValueError, "shared runtime release"):
                with launcher.project_lock(("repo-a", "state-a")):
                    pass

    def test_git_worktrees_and_symlinks_share_repository_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            repo = root / "repo"
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.test",
                            "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "commit", "--allow-empty", "-qm", "fixture"], check=True)
            worktree = root / "worktree"
            subprocess.run(["git", "-C", str(repo), "worktree", "add", "--detach", "-q", str(worktree)], check=True)
            alias = root / "alias"
            alias.symlink_to(repo, target_is_directory=True)
            with mock.patch.object(launcher.profiles, "canonical_team_state_root", side_effect=lambda path, *args: path / ".omc/state/team/launch-scope"):
                self.assertEqual(launcher.project_scope(repo)[0], launcher.project_scope(worktree)[0])
                self.assertEqual(launcher.project_scope(repo), launcher.project_scope(alias))

    def test_snapshot_excludes_other_projects_but_retains_session_ownership_after_cd(self):
        pane = launcher.release.Pane("omc-pair-other", "%1", 123, False, "claude", "/other")
        snapshot = launcher.release.RuntimeSnapshot((), (pane,))
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
             mock.patch.object(launcher, "project_scope", return_value=("/other", "/other-state")):
            self.assertFalse(launcher.scoped_snapshot(snapshot, ("/here", "/here-state")).panes)
            record = Path(directory) / "sessions/omc-pair-other.json"
            record.parent.mkdir()
            record.write_text(json.dumps({"repository": "/here", "team_root": "/here-state"}))
            self.assertEqual(launcher.scoped_snapshot(snapshot, ("/here", "/here-state")).panes, (pane,))
            record.write_text(json.dumps({"repository": None, "team_root": "/here-state"}))
            with self.assertRaisesRegex(ValueError, "Invalid project ownership"):
                launcher.scoped_snapshot(snapshot, ("/here", "/here-state"))

    def test_orphan_runtime_is_scoped_by_actual_cwd(self):
        process = launcher.release.Process(123, 1, "node /candidate/bridge/runtime-cli.cjs")
        snapshot = launcher.release.RuntimeSnapshot((process,), ())
        with mock.patch.object(launcher, "process_cwd", return_value="/other"), \
             mock.patch.object(launcher, "project_scope", return_value=("other", "other-state")):
            self.assertFalse(launcher.scoped_snapshot(snapshot, ("here", "here-state")).processes)
            self.assertEqual(launcher.scoped_snapshot(snapshot, ("other", "other-state")).processes, (process,))

    def test_unidentifiable_live_runtime_blocks_launch(self):
        process = launcher.release.Process(123, 1, "node /candidate/bridge/runtime-cli.cjs")
        with mock.patch.object(launcher, "process_cwd", return_value=None), \
             mock.patch.object(launcher.os, "kill"), self.assertRaisesRegex(ValueError, "Cannot establish project"):
            launcher.scoped_snapshot(launcher.release.RuntimeSnapshot((process,), ()), ("here", "state"))

    def test_standalone_agents_in_same_repo_do_not_block_launch(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher, "STATE", Path(directory)), \
                mock.patch.object(launcher, "project_scope", return_value=(directory, directory + '/teams')), \
                mock.patch.object(launcher, "process_cwd", side_effect=AssertionError('ordinary agent cwd is irrelevant')):
            for command in ('claude', 'codex', '/Users/example/.local/share/claude/versions/2.1.283',
                            'node /usr/lib/node_modules/@anthropic-ai/claude-code/cli.js'):
                with self.subTest(command=command):
                    process = launcher.release.Process(30786, 1, command)
                    pane = launcher.release.Pane('personal-claude', '%1', 30786, False, 'claude', directory, command)
                    snapshot = launcher.scoped_snapshot(launcher.release.RuntimeSnapshot((process,), (pane,)),
                                                        (directory, directory + '/teams'))
                    self.assertEqual(launcher.blockers_for_b(snapshot), [])

    def test_actual_omc_process_still_blocks_launch_in_same_repo(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher, "STATE", Path(directory)), \
                mock.patch.object(launcher, "project_scope", return_value=(directory, directory + '/teams')), \
                mock.patch.object(launcher, "process_cwd", return_value=directory):
            process = launcher.release.Process(30786, 1, 'node /candidate/bridge/runtime-cli.cjs')
            snapshot = launcher.scoped_snapshot(launcher.release.RuntimeSnapshot((process,), ()),
                                                (directory, directory + '/teams'))
            self.assertIn('Live OMC/runtime owner process: pid 30786', launcher.blockers_for_b(snapshot))

    def test_registered_orphan_worker_is_still_live_without_an_omc_pane(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.object(launcher, "STATE", Path(directory)), \
                mock.patch.object(launcher, "project_scope", return_value=(str(Path(directory).resolve()), str(Path(directory).resolve() / 'teams'))):
            team = Path(directory) / 'teams/demo'
            team.mkdir(parents=True)
            (team / 'config.json').write_text(json.dumps({'workers': [{'name': 'worker-1', 'pid': 30786}]}))
            process = launcher.release.Process(30786, 1, 'codex')
            snapshot = launcher.scoped_snapshot(launcher.release.RuntimeSnapshot((process,), ()),
                                                (directory, directory + '/teams'))
            self.assertIn('Live registered worker: demo/worker-1', launcher.blockers_for_b(snapshot))

    def test_registered_runtime_remains_live_after_changing_projects_without_a_pane(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            scope = (str(root), str(root / 'teams'))
            other = root / 'other'
            other_scope = (str(other), str(other / 'teams'))
            process = launcher.release.Process(30786, 1, 'node /candidate/bridge/runtime-cli.cjs')
            team = root / 'teams/demo'
            team.mkdir(parents=True)
            with mock.patch.object(launcher, 'STATE', root), \
                    mock.patch.object(launcher, 'project_scope', side_effect=lambda p: other_scope if p == other else scope), \
                    mock.patch.object(launcher, 'process_cwd', return_value=str(other)):
                snapshot = launcher.scoped_snapshot(launcher.release.RuntimeSnapshot((process,), ()), scope)
                # An unrelated OMC runtime is still allowed in another project.
                self.assertEqual(launcher.blockers_for_b(snapshot), [])
                (team / 'config.json').write_text(json.dumps({'workers': [{'name': 'worker-1', 'pid': 30786}]}))
                self.assertIn('Live registered worker: demo/worker-1', launcher.blockers_for_b(snapshot))

    def test_pair_launch_and_reattach_are_project_scoped_and_release_lock_before_attach(self):
        for same_project in [False, True]:
            with self.subTest(same_project=same_project), tempfile.TemporaryDirectory() as directory, \
                 mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
                 mock.patch.object(launcher, "HOME", Path(directory).resolve()), \
                 mock.patch.object(launcher, "project_scope", side_effect=lambda path: (str(path), str(path) + "/state")), \
                 mock.patch.object(launcher, "start_b", return_value="new-session") as start, \
                 mock.patch.dict(launcher.os.environ, {"CLAUDECODE": "", "OMC_TEAM_WORKER": ""}):
                scope = launcher.project_scope(Path.cwd())
                pane = launcher.release.Pane("omc-pair-existing", "%1", 123, False, "claude", str(Path.cwd()) if same_project else "/other")
                snapshot = launcher.release.RuntimeSnapshot((), (pane,))
                def attach(args, **kwargs):
                    with launcher.project_lock(scope):
                        pass
                    self.assertEqual(args[-1], "omc-pair-existing" if same_project else "new-session")
                    return mock.Mock(returncode=0)
                with mock.patch.object(launcher.release, "inspect_runtime", return_value=snapshot), \
                     mock.patch.object(launcher.subprocess, "run", side_effect=attach):
                    self.assertEqual(launcher.launch_b([]), 0)
                self.assertEqual(start.call_count, 0 if same_project else 1)

    def test_check_rejects_shared_worker_runtime_failure(self):
        with mock.patch.object(launcher.sys, "argv", ["omc-pair", "--check"]), \
             mock.patch.object(launcher.release, "object_at", return_value={}), \
             mock.patch.object(launcher, "verify_candidate"), \
             mock.patch.object(launcher.subprocess, "run", return_value=subprocess.CompletedProcess(
                 [], 1, stdout="", stderr="legacy diagnostic")) as run:
            self.assertEqual(launcher.main(), 1)
            run.assert_called_once_with([str(launcher.HOME / ".local/bin/omc-check"), "--json"], capture_output=True, text=True, timeout=120)

    def test_a_diagnostics_and_mailbox_operations_are_not_launches(self):
        for args in (["--version"], ["doctor", "conflicts"], ["team", "api", "mailbox-list"],
                     ["team", "status", "test"], ["team", "shutdown", "test"]):
            with self.subTest(args=args):
                self.assertFalse(launcher.is_launch(args))

    def test_a_startup_and_worker_spawn_are_guarded(self):
        for args in ([], ["launch"], ["--effort", "high"], ["team", "2:codex", "task"],
                     ["team", "resume", "test"]):
            with self.subTest(args=args):
                self.assertTrue(launcher.is_launch(args))

    def test_detached_pair_panes_still_block_a(self):
        pane = launcher.release.Pane("omc-pair-test", "%1", 123, False, "claude", "/tmp")
        snapshot = launcher.release.RuntimeSnapshot((), (pane,))
        self.assertTrue(launcher.pair_blockers(snapshot))

    def test_orphan_b_runtime_still_blocks_a(self):
        process = launcher.release.Process(123, 1, "node /home/test/.local/share/omc-pair/candidate/bridge/runtime-cli.cjs")
        self.assertTrue(launcher.pair_blockers(launcher.release.RuntimeSnapshot((process,), ())))

    def test_a_refuses_live_b_without_starting_anything(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
             mock.patch.object(launcher.release, "inspect_runtime"), \
             mock.patch.object(launcher, "project_scope", return_value=("repo", "state")), \
             mock.patch.object(launcher, "scoped_snapshot"), \
             mock.patch.object(launcher, "blockers_for_b", return_value=[]), \
             mock.patch.object(launcher, "pair_blockers", return_value=["B still active"]), \
             mock.patch.object(launcher.subprocess, "run") as run, \
             mock.patch.dict(launcher.os.environ, {"OMC_PAIR_ACTIVE": ""}):
            with self.assertRaisesRegex(ValueError, "Finish B"):
                launcher.baseline([])
            run.assert_not_called()

    def test_b_refuses_existing_work_without_launch_or_mutation(self):
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(launcher, "STATE", Path(directory).resolve()), \
             mock.patch.object(launcher.release, "inspect_runtime"), \
             mock.patch.object(launcher, "project_scope", return_value=("repo", "state")), \
             mock.patch.object(launcher, "scoped_snapshot", return_value=launcher.release.RuntimeSnapshot((), ())), \
             mock.patch.object(launcher, "blockers_for_b", return_value=["existing A"]), \
             mock.patch.object(launcher.subprocess, "run") as run, \
             mock.patch.dict(launcher.os.environ, {"CLAUDECODE": "", "OMC_TEAM_WORKER": ""}):
            with self.assertRaisesRegex(ValueError, "B was not started"):
                launcher.launch_b([])
            run.assert_not_called()

    def test_b_disallows_resume_and_permission_overrides(self):
        for args in (["--resume", "session"], ["-c"], ["--dangerously-skip-permissions"],
                     ["--permission-mode=auto"], ["--model", "another-model"]):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "Do not resume A"):
                launcher.launch_b(args)

    def test_b_rejects_candidate_tampering_and_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "bundle.js").write_text("original")
            (root / "coordinator.txt").write_bytes(Path(launcher.__file__).with_name("coordinator.txt").read_bytes())
            manifest = {
                "root": directory, "files": {"bundle.js": hashlib.sha256(b"original").hexdigest()},
                "coordinator_sha256": hashlib.sha256(Path(launcher.__file__).with_name("coordinator.txt").read_bytes()).hexdigest(),
            }
            launcher.verify_candidate(manifest)
            (root / "bundle.js").write_text("changed")
            with self.assertRaisesRegex(ValueError, "changed after validation"):
                launcher.verify_candidate(manifest)
            manifest["files"] = {"../escape": "wrong"}
            with self.assertRaisesRegex(ValueError, "Invalid B manifest"):
                launcher.verify_candidate(manifest)

    def test_baseline_drift_requires_reconciliation_not_lock_acceptance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = root / "baseline.js"
            baseline.write_text("before")
            (root / "coordinator.txt").write_bytes(Path(launcher.__file__).with_name("coordinator.txt").read_bytes())
            manifest = {
                "root": directory, "files": {},
                "baseline_files": {str(baseline): hashlib.sha256(b"before").hexdigest()},
                "coordinator_sha256": hashlib.sha256(Path(launcher.__file__).with_name("coordinator.txt").read_bytes()).hexdigest(),
            }
            launcher.verify_candidate(manifest)
            baseline.write_text("after")
            with self.assertRaisesRegex(ValueError, "A changed since B was staged"):
                launcher.verify_candidate(manifest)
            launcher.verify_candidate(manifest, check_baseline=False)
            (root / "coordinator.txt").write_text("tampered")
            with self.assertRaisesRegex(ValueError, "coordinator instructions changed"):
                launcher.verify_candidate(manifest, check_baseline=False)



if __name__ == "__main__":
    unittest.main()
