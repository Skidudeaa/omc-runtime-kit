from __future__ import annotations

import copy
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
import os
import re
import subprocess
from pathlib import Path
import sys
import tomllib
import tarfile
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kit

spec = importlib.util.spec_from_file_location("omc_check", kit.ROOT / "runtime/omc-check.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)
spec = importlib.util.spec_from_file_location("worker_profiles", kit.ROOT / "runtime/worker_profiles.py")
profiles = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profiles)


class KitTests(unittest.TestCase):
    def test_legacy_queue_overlay_stages_and_reinstalls_idempotently(self):
        targets = ("dist/team/codex-queue.js", "bridge/cli.cjs")
        pins = kit.read_json(kit.ROOT / "config/pinned-runtime.json")["integrity"]["omc_runtime_sha256"]
        index = kit.read_json(kit.ROOT / "vendor/files.json")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            archive = root / "queue.tar.gz"
            source = kit.ROOT / "vendor/omc-npm-5.4.0.tar.gz"
            with tarfile.open(source) as original, tarfile.open(archive, "w:gz", compresslevel=1) as subset:
                for name in targets:
                    member = original.getmember(name)
                    subset.addfile(member, original.extractfile(member))
            records = {name: index["npm"][name] for name in targets}
            queue_pins = {name: pins[f"npm/{name}"] for name in targets}
            installed = root / "installed"
            self.assertEqual(kit.stage_vendor_runtime(archive, installed, root / "empty", records, queue_pins),
                             set(targets))
            for name in targets:
                self.assertEqual(kit.release.sha256((installed / name).read_bytes()), pins[f"plugin/{name}"])
            self.assertEqual(kit.stage_vendor_runtime(archive, root / "second", installed, records, queue_pins), set())
            (installed / targets[0]).unlink()
            self.assertEqual(kit.stage_vendor_runtime(archive, root / "repair", installed, records, queue_pins),
                             {targets[0]})

    def test_worker_model_is_consistent_across_packaged_and_generated_routes(self):
        config = kit.ROOT / "config"
        expected = "gpt-6.2-astra"
        locked = kit.read_json(config / "pinned-runtime.json")["config"]
        routing = kit.read_json(config / "omc-routing.json")
        self.assertEqual(profiles.MODEL, expected)
        self.assertEqual(checker.WORKER_MODEL, expected)
        self.assertEqual(kit.read_json(kit.ROOT / "manifest.json")["defaults"]["worker"], expected)
        self.assertEqual(locked["worker_model"], expected)
        for roles in (locked["roles"], routing["team"]["roleRouting"]):
            self.assertEqual({r["model"] for r in roles.values() if r.get("provider") == "codex"}, {expected})
        for name in profiles.PROFILES:
            profile = tomllib.loads((config / f"{name}.config.toml").read_text())
            self.assertEqual(profile["model"], expected)
        self.assertEqual(profiles.requested_model([]), expected)
        self.assertEqual(profiles.requested_model(["--model", "gpt-6-astra"]), "gpt-6-astra")

    def test_install_migrates_the_claude_env_route_that_overrides_native_routing(self):
        key = "OMC_EXTERNAL_MODELS_DEFAULT_CODEX_MODEL"
        old = {"model": "custom-lead", "env": {key: "gpt-6-astra", "UNRELATED": "preserve"}}
        staged = kit.merge_settings(old, kit.read_json(kit.ROOT / "config/claude-settings.json"))
        env = checker.effective_settings_env(staged, {key: "gpt-6-astra"})
        self.assertEqual(env[key], profiles.MODEL)
        self.assertEqual(env["UNRELATED"], "preserve")
        self.assertEqual(staged["model"], "custom-lead")

    def test_sol_worker_uses_same_subscription_and_sandbox_pins(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            profiles.generate(root, root)
            env = {"PATH": "/usr/bin", "OPENAI_API_KEY": "inert-fixture", "OMC_CODEX_WORKER_PROFILE": "omc-review"}
            with mock.patch.object(profiles, "worker_state_root", return_value=[]):
                argv, child = profiles.launch_args(root, root, env, ["--model", "gpt-6.1-sol", "--version"])
                for rejected in (["--model", "claude-opus-5-5"], ["--model", "gpt-6-sol"],
                                 ["--model", "gpt-6.1-sol", "-m", "gpt-6.2-astra"],
                                 ["--model", "gpt-6.1-sol", "-c", 'forced_login_method="api"']):
                    with self.assertRaises(ValueError):
                        profiles.launch_args(root, root, env, rejected)
            self.assertEqual(argv[:2], ["--model", "gpt-6.1-sol"])
            for pin in ('model="gpt-6.1-sol"', 'model_reasoning_effort="xhigh"',
                        'forced_login_method="chatgpt"', 'model_provider="openai"',
                        'sandbox_mode="workspace-write"', 'approvals_reviewer="auto_review"',
                        'service_tier="default"', 'features.fast_mode=false'):
                self.assertIn(pin, argv)
            self.assertNotIn("OPENAI_API_KEY", child)
            self.assertEqual(tomllib.loads((root / "omc-review.config.toml").read_text())["model"], "gpt-6.2-astra")

    def test_model_catalog_inspection_is_paginated_and_never_requests_inference(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            recorder = root / "catalog-codex"
            calls = root / "calls.jsonl"
            recorder.write_text(f"#!{sys.executable}\n" +
                "import json,os,sys\n" +
                f"log=open({str(calls)!r},'a',buffering=1)\n" +
                "assert not os.environ.get('OPENAI_API_KEY')\n" +
                "for line in sys.stdin:\n" +
                " row=json.loads(line);log.write(json.dumps(row)+'\\n')\n" +
                " if 'id' not in row:continue\n" +
                " assert row['method'] in ('initialize','model/list')\n" +
                " page={'data':[{'model':'gpt-6.2-astra'}],'nextCursor':'page2'}\n" +
                " if row.get('params',{}).get('cursor'):page={'data':[{'model':os.environ['CATALOG_MODEL']}],'nextCursor':None}\n" +
                " print(json.dumps({'id':row['id'],'result':{} if row['method']=='initialize' else page}),flush=True)\n")
            recorder.chmod(0o700)
            for available in (True, False):
                env = {"OPENAI_API_KEY": "inert-fixture", "CATALOG_MODEL": "gpt-6.1-sol" if available else "other"}
                if available:
                    profiles.require_model_available(str(recorder), env, "gpt-6.1-sol")
                else:
                    with self.assertRaisesRegex(ValueError, "absent.*No worker launched"):
                        profiles.require_model_available(str(recorder), env, "gpt-6.1-sol")
            methods = {json.loads(row)["method"] for row in calls.read_text().splitlines()}
            self.assertEqual(methods, {"initialize", "initialized", "model/list"})

    def test_subscription_worker_strips_api_credentials_and_pins_login(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            profiles.generate(root, root)
            (root / 'config.toml').write_text('[shell_environment_policy.set]\nCLAUDE_CODE_USE_BEDROCK="1"\nOPENAI_API_KEY="inert-fixture"\n')
            env = {key: 'inert-fixture' for key in profiles.API_ENV}
            env.update(PATH='/usr/bin', APPLICATION_SETTING='preserved')
            with mock.patch.object(profiles, 'worker_state_root', return_value=[]):
                argv, child = profiles.launch_args(root, root, env, ['--version'])
            self.assertIn('forced_login_method="chatgpt"', argv)
            self.assertIn('model_provider="openai"', argv)
            self.assertIn('shell_environment_policy.set.OPENAI_API_KEY=""', argv)
            self.assertIn('shell_environment_policy.set.CLAUDE_CODE_USE_BEDROCK="0"', argv)
            self.assertFalse(set(profiles.API_ENV) & child.keys())
            self.assertEqual(child['APPLICATION_SETTING'], 'preserved')
            self.assertEqual(env['OPENAI_API_KEY'], 'inert-fixture')
            for override in [['-c', 'forced_login_method="api"'], ['-c', 'model_provider="proxy"']]:
                with self.assertRaisesRegex(ValueError, 'override is not allowed'):
                    profiles.launch_args(root, root, env, override)

    def test_subscription_worker_rejects_custom_builtin_provider(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            profiles.generate(root, root)
            for config in ['[model_providers.openai]\nbase_url="https://example.invalid"\n']:
                (root / 'config.toml').write_text(config)
                with self.assertRaisesRegex(ValueError, 'OMC'):
                    profiles.launch_args(root, root, {}, ['--version'])

    def test_subscription_worker_login_refuses_api_and_signed_out_without_model_call(self):
        for code, output, accepted in [(0, 'Logged in using ChatGPT', True),
                                        (0, 'Logged in using an API key', False),
                                        (1, 'Not logged in', False)]:
            result = subprocess.CompletedProcess([], code, stdout='', stderr=output)
            with mock.patch.object(profiles.subprocess, 'run', return_value=result) as run:
                if accepted:
                    profiles.require_chatgpt_login('/pinned/codex', {})
                else:
                    with self.assertRaisesRegex(ValueError, 'ChatGPT login'):
                        profiles.require_chatgpt_login('/pinned/codex', {})
                self.assertEqual(run.call_args.args[0], ['/pinned/codex', 'login', 'status'])

    def test_personal_codex_default_is_advisory_but_worker_route_is_strict(self):
        saved = {'versions': {'codex_npm': 'codex-cli 1.2.3', 'codex_worker': 'codex-cli 1.2.3'},
                 'config': {'direct_codex_model': 'gpt-6.2-astra', 'worker_model': 'gpt-6.2-astra'}}
        observed = copy.deepcopy(saved)
        observed['config']['direct_codex_model'] = 'gpt-6-sol'
        drift, notices = checker.runtime_differences(saved, observed)
        self.assertEqual(drift, [])
        self.assertTrue(any('personal Codex default' in notice for notice in notices))
        observed['config']['worker_model'] = 'gpt-6-sol'
        drift, _ = checker.runtime_differences(saved, observed)
        self.assertTrue(any('config.worker_model' in item for item in drift))

    def test_install_candidate_records_personal_codex_default(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / '.codex').mkdir()
            (home / '.codex/config.toml').write_text('model = "gpt-6-sol"\n')
            self.assertEqual(kit.installation_direct_codex_model(home), 'gpt-6-sol')

    def test_vendor_verification_keeps_only_changed_payload_and_still_checks_omitted_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            archive = root / 'vendor.tar.gz'
            expected = {}
            with tarfile.open(archive, 'w:gz') as handle:
                for name, data in [('changed', b'new'), ('unchanged', b'existing')]:
                    info = tarfile.TarInfo(name)
                    info.mode = 0o644
                    info.size = len(data)
                    handle.addfile(info, io.BytesIO(data))
                    expected[name] = {'sha256': kit.release.sha256(data), 'mode': 0o644}
            kit.unpack_payload(archive, root / 'payload', expected, {'changed'})
            self.assertEqual((root / 'payload/changed').read_bytes(), b'new')
            self.assertFalse((root / 'payload/unchanged').exists())
            expected['unchanged']['sha256'] = '0' * 64
            with self.assertRaisesRegex(ValueError, 'integrity mismatch'):
                kit.unpack_payload(archive, root / 'other', expected, {'changed'})

    @unittest.skipUnless(sys.platform == 'linux', 'Linux session mailbox')
    def test_cross_workspace_observer_grant_is_only_the_validated_mailbox(self):
        from observer_session import SESSION_ENV, process_start
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            team = home / 'baseline/.omc/state/team/example'
            team.mkdir(parents=True)
            session = 'a' * 32
            owner = home / '.local/share/omc-pair/observers' / session
            owner.mkdir(parents=True, mode=0o700)
            mailbox = owner / 'mailbox'
            mailbox.mkdir(mode=0o700)
            record = owner / 'owner.json'
            data = dict(schema_version=1, session=session, directory=str(mailbox),
                        pid=os.getpid(), started=process_start(os.getpid()))
            record.write_text(json.dumps(data))
            record.chmod(0o600)
            env = {'OMC_TEAM_WORKER': 'example/worker-1', 'OMC_TEAM_LEADER_CWD': str(home / 'baseline'),
                   'OMC_TEAM_STATE_ROOT': str(team), SESSION_ENV: session}
            with mock.patch.object(profiles.Path, 'home', return_value=home), \
                 mock.patch.object(profiles, 'canonical_team_state_root', return_value=team):
                self.assertEqual(profiles.worker_state_root(env), [str(team), str(mailbox)])
                data['directory'] = str(home)
                record.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, 'identity mismatch'):
                    profiles.worker_state_root(env)
    def test_step_ledger_grant_is_native_scoped_and_rejects_symlinks(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            team = root / ".omc/state/team/example"
            team.mkdir(parents=True)
            env = {"OMC_TEAM_WORKER": "example/worker-1", "OMC_TEAM_LEADER_CWD": str(root), "OMC_TEAM_STATE_ROOT": str(team)}
            with mock.patch.object(profiles, "canonical_team_state_root", return_value=team):
                self.assertEqual(profiles.worker_state_root(env), [str(team)])
                ledger = root / ".omc/state/pair-ledger"
                ledger.mkdir()
                self.assertEqual(profiles.worker_state_root(env), [str(team), str(ledger)])
                ledger.rmdir()
                ledger.symlink_to(root)
                with self.assertRaisesRegex(ValueError, "real directory"):
                    profiles.worker_state_root(env)

    def test_session_journal_grant_is_exact_real_state_pair_ledger(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            team = root / "baseline/.omc/state/team/example"
            team.mkdir(parents=True)
            journal = root / "project/.omc/state/pair-ledger"
            journal.mkdir(parents=True)
            env = {"OMC_TEAM_WORKER": "example/worker-1", "OMC_TEAM_LEADER_CWD": str(root / "baseline"),
                   "OMC_TEAM_STATE_ROOT": str(team), "OMC_PAIR_JOURNAL": str(journal)}
            with mock.patch.object(profiles, "canonical_team_state_root", return_value=team):
                self.assertEqual(profiles.worker_state_root(env), [str(team), str(journal)])
                link = root / "link"
                link.symlink_to(root / "project")
                for bad in (str(link / ".omc/state/pair-ledger"), "relative/state/pair-ledger",
                            str(root / "project/.omc/state"), str(root / "missing/state/pair-ledger")):
                    with self.assertRaisesRegex(ValueError, "OMC_PAIR_JOURNAL"):
                        profiles.worker_state_root({**env, "OMC_PAIR_JOURNAL": bad})

    def test_medium_default_preserves_explicit_profiles_and_rejects_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            found = {"mcp_servers": [], "plugins": {}}
            for name in profiles.PROFILES:
                (root / f"{name}.config.toml").write_text("\n".join(profiles.assignments(profiles.profile_settings(name, found))) + "\n")
            with mock.patch.object(profiles, "inventory", return_value=found), \
                 mock.patch.object(profiles, "worker_state_root", return_value=[]):
                for name, effort in {"omc-worker": "medium", "omc-pair": "medium", "omc-routine": "high", "omc-deep": "xhigh", "omc-review": "xhigh"}.items():
                    env = {"PATH": "/usr/bin", "OMC_CODEX_WORKER_PROFILE": name}
                    argv, _ = profiles.launch_args(root, root, env, ["--version"])
                    self.assertIn(f'model_reasoning_effort="{effort}"', argv)
                    self.assertIn('sandbox_mode="workspace-write"', argv)
                    self.assertIn('service_tier="default"', argv)
                    self.assertIn('features.fast_mode=false', argv)
                    for override in (["-c", 'service_tier="fast"'], ["--enable", "fast_mode"]):
                        with self.assertRaisesRegex(ValueError, "override is not allowed"):
                            profiles.launch_args(root, root, env, override)
                    with self.assertRaisesRegex(ValueError, "override is not allowed"):
                        profiles.launch_args(root, root, env, ["-c", 'model_reasoning_effort="max"'])
                argv, _ = profiles.launch_args(root, root, {"PATH": "/usr/bin"}, ["--version"])
                self.assertIn('model_reasoning_effort="medium"', argv)
                path = root / "omc-pair.config.toml"
                path.write_text(path.read_text().replace('effort="medium"', 'effort="high"'))
                with self.assertRaisesRegex(ValueError, "differs from the enforced"):
                    profiles.launch_args(root, root, {"OMC_CODEX_WORKER_PROFILE": "omc-pair"}, ["--version"])

    def test_cage_admission_is_pinned_and_worker_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            candidate = root / 'candidate'
            candidate.mkdir()
            found = {'mcp_servers': [], 'plugins': {}}
            (root / 'omc-pair.config.toml').write_text('\n'.join(profiles.assignments(profiles.profile_settings('omc-pair', found))))
            files = {}
            for name in ('codex_cage.py', 'cage.py', 'tripwire.py', 'pair_runtime.py', 'host_runtime.py',
                         'process_observer.py', 'workspace_preflight.py'):
                (candidate / name).write_text('# frozen fixture\n')
                files[name] = profiles.hashlib.sha256((candidate / name).read_bytes()).hexdigest()
            (root / 'candidate.json').write_text(json.dumps({'root':str(candidate), 'files':files}))
            env = {'OMC_CAGE_RUNTIME':str(candidate), 'OMC_CODEX_WORKER_PROFILE':'omc-pair'}
            result = subprocess.CompletedProcess([], 0, stdout=json.dumps(['features.hooks=true', 'hooks.state={}']))
            with mock.patch.object(profiles, 'inventory', return_value=found), \
                 mock.patch.object(profiles, 'worker_state_root', return_value=[]), \
                 mock.patch.object(profiles.subprocess, 'run', return_value=result) as admission:
                argv, child = profiles.launch_args(root, root, env, ['--version'], '/pinned/codex')
                self.assertGreater(argv.index('features.hooks=true'), argv.index('features.hooks=false'))
                self.assertNotIn('--dangerously-bypass-hook-trust', argv)
                self.assertIn('/pinned/codex', admission.call_args.args[0])
                self.assertEqual(child['OMC_CAGE_RUNTIME'], str(candidate))
                (candidate / 'cage.py').write_text('changed')
                with self.assertRaisesRegex(ValueError, 'integrity differs'):
                    profiles.launch_args(root, root, env, ['--version'], '/pinned/codex')

    def test_mac_worker_captures_signed_bundle_layout_and_verifies_every_companion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            package = root / "app"
            home = root / "home"
            companions = kit.MAC_BUNDLE_EXECUTABLES | kit.MAC_BUNDLE_METADATA
            for name in companions | {kit.MAC_BUNDLE_MAIN}:
                f = package / name
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(name.encode())
                f.chmod(0o644 if name in kit.MAC_BUNDLE_METADATA else 0o755)
            checksum = kit.release.sha256(kit.MAC_BUNDLE_MAIN.encode())
            pins = {"integrity": {"codex_worker_sha256": checksum,
                "codex_worker_companions_sha256": {key: kit.release.sha256(key.encode()) for key in companions}}}
            source = package / kit.MAC_BUNDLE_MAIN
            cached = kit.mac_worker(home, pins, capture=True, source=source)
            package.rename(root / "removed-app")
            self.assertEqual(kit.mac_worker(home, pins), cached)
            self.assertEqual(cached.name, "codex")
            helper = cached.parents[3] / "bin/codex-exec-server"
            helper.chmod(0o755)
            helper.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "reviewed pin"):
                kit.mac_worker(home, pins)

    def test_mac_worker_survives_app_update_and_rejects_cache_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory).resolve()
            source = home / "app-codex"
            source.write_bytes(b"reviewed worker")
            source.chmod(0o755)
            companion = source.with_name("codex-code-mode-host")
            companion.write_bytes(b"reviewed host")
            companion.chmod(0o755)
            pinned = {"integrity": {"codex_worker_sha256": kit.release.sha256(source.read_bytes()),
                "codex_worker_companions_sha256": {"codex-code-mode-host": kit.release.sha256(companion.read_bytes())}}}
            self.assertEqual(kit.mac_worker(home, pinned, source=source), source)
            cached = kit.mac_worker(home, pinned, capture=True, source=source)
            self.assertNotEqual(source.stat().st_ino, cached.stat().st_ino)
            source.write_bytes(b"updated worker")
            companion.write_bytes(b"updated host")
            cached_host = cached.with_name("codex-code-mode-host")
            self.assertNotEqual(companion.stat().st_ino, cached_host.stat().st_ino)
            self.assertEqual(cached_host.read_bytes(), b"reviewed host")
            cached_host.chmod(0o755)
            cached_host.write_bytes(b"tampered host")
            with self.assertRaisesRegex(ValueError, "bytes differ"):
                kit.mac_worker(home, pinned, source=source)
            cached_host.write_bytes(b"reviewed host")
            self.assertEqual(kit.mac_worker(home, pinned, source=source), cached)
            self.assertEqual(cached.read_bytes(), b"reviewed worker")
            cached.chmod(0o755)
            cached.write_bytes(b"tampered worker")
            with self.assertRaisesRegex(ValueError, "bytes differ"):
                kit.mac_worker(home, pinned, capture=True, source=source)
            cached.unlink()
            with self.assertRaisesRegex(ValueError, "bytes differ"):
                kit.mac_worker(home, pinned, capture=True, source=source)
            cached.symlink_to(source)
            with self.assertRaises(kit.release.ReleaseError):
                kit.mac_worker(home, pinned, source=source)

    def test_wrapper_uses_cached_worker_but_preserves_interactive_binary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            worker, direct, helper = (root / name for name in ("worker", "direct", "helper.py"))
            for binary in (worker, direct):
                binary.write_text("#!/bin/sh\nprintf '%s\\n' " + binary.name + "\n")
                binary.chmod(0o755)
            helper.write_text("import os, sys\nos.execv(sys.argv[3], [sys.argv[3], *sys.argv[5:]])\n")
            ctx = {"python": sys.executable, "node": "/unused", "psPython": sys.executable,
                   "binary": str(worker), "directBinary": str(direct)}
            wrapper = root / "wrapper"
            wrapper.write_bytes(kit.render("codex.sh", ctx, helper))
            for team, expected in [("", "direct"), ("team/worker-1", "worker")]:
                result = subprocess.run(["/bin/sh", str(wrapper), "--version"],
                    env={"OMC_TEAM_WORKER": team}, capture_output=True, text=True, check=True)
                self.assertEqual(result.stdout.strip(), expected)

    def test_app_relocation_and_update_do_not_change_wrapper_or_worker(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            old = root / "My App.app/Contents/Resources/codex"
            new = old.parent / "codex-cli/bin/codex"
            worker, helper, wrapper = (root / name for name in ("worker", "helper.py", "wrapper"))
            def binary(path, label):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("#!/bin/sh\nprintf '%s\\n' '" + label + "' \"$@\"\n")
                path.chmod(0o755)
            binary(old, "old-app")
            binary(worker, "pinned-worker")
            helper.write_text("import os, sys\nos.execv(sys.argv[3], [sys.argv[3], *sys.argv[5:]])\n")
            ctx = {"python": sys.executable, "node": "/unused", "psPython": sys.executable,
                   "binary": str(worker), "directBinary": str(old), "directBinaries": (str(new), str(old))}
            content = kit.render("codex.sh", ctx, helper)
            wrapper.write_bytes(content)
            def launch(team=""):
                return subprocess.run(["/bin/sh", str(wrapper), "a spaced argument", "--version"],
                    env={"OMC_TEAM_WORKER": team}, capture_output=True, text=True)
            self.assertEqual(launch().stdout.splitlines(), ["old-app", "a spaced argument", "--version"])
            old.unlink()
            binary(new, "moved-app")
            self.assertEqual(launch().stdout.splitlines()[0], "moved-app")
            binary(new, "updated-app")
            self.assertEqual(launch().stdout.splitlines()[0], "updated-app")
            self.assertEqual(launch("team/worker-1").stdout.splitlines(),
                             ["pinned-worker", "a spaced argument", "--version"])
            new.unlink()
            self.assertEqual(launch().returncode, 127)
            self.assertEqual(launch("team/worker-1").returncode, 0)
            self.assertEqual(wrapper.read_bytes(), content)

    def test_packaged_codex_readiness_ignores_historical_loading_banner(self) -> None:
        cases = [
            ("model: loading\nAsk Codex\nmodel: gpt-6.2-astra high\nAsk Codex", False),
            ("model: gpt-6.2-astra high\nmodel: loading\nAsk Codex", True),
            ("connecting to provider", True),
            ("│ model: gpt-6.2-astra high │\nAsk Codex", False),
        ]
        for kind in ("npm", "plugin"):
            checked = 0
            with tarfile.open(kit.ROOT / f"vendor/omc-{kind}-5.4.0.tar.gz") as archive:
                for entry in archive:
                    if not entry.name.endswith((".js", ".cjs")):
                        continue
                    text = archive.extractfile(entry).read().decode()
                    match = re.search(r"function paneIsBootstrapping\(captured, provider\) \{.*?\n}", text, re.S)
                    if not match:
                        continue
                    script = "function paneHasClaudeStartupBanner() { return false; }\n" + match.group()
                    script += "\nconst cases = " + json.dumps(cases) + ";\n"
                    script += "for (const [capture, expected] of cases) { if (paneIsBootstrapping(capture, 'codex') !== expected) process.exit(1); }"
                    script += "if (!paneIsBootstrapping(cases[0][0], 'claude')) process.exit(2);"
                    subprocess.run(["node", "-e", script], check=True, capture_output=True)
                    checked += 1
            self.assertEqual(checked, 5)

    def test_linux_context_uses_reviewed_clients_without_mac_process_helper(self) -> None:
        pinned = kit.read_json(kit.ROOT / "config/pinned-runtime.json")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "omc"
            entry.write_text("reviewed Linux launcher")
            node = root / "node"
            node.symlink_to(entry)
            pinned["platforms"]["linux-x86_64"]["omc_entry_sha256"] = kit.release.sha256(entry.read_bytes())
            layout = SimpleNamespace(home=root, npm=root / "npm/oh-my-claude-sisyphus")
            with mock.patch.object(kit.sys, "platform", "linux"), \
                 mock.patch.object(kit.platform, "machine", return_value="x86_64"), \
                 mock.patch.object(kit.release, "production_layout", return_value=layout), \
                 mock.patch.object(kit, "read_json", side_effect=lambda _: copy.deepcopy(pinned)), \
                 mock.patch.object(kit.shutil, "which", side_effect=lambda name: str(node if name == "node" else entry)), \
                 mock.patch.object(kit, 'select_python', return_value='/usr/bin/python3'), \
                 mock.patch.object(kit.subprocess, "run") as subprocess_run, \
                 mock.patch.object(kit, "run", side_effect=["2.1.276 (Claude Code)", "codex-cli 0.155.1",
                     "codex-cli 0.155.1", "tmux 3.4", "5.4.0"]):
                ctx = kit.context()
                self.assertEqual(ctx["binary"], str(root / "npm/@openai/codex/bin/codex.js"))
                self.assertIsNone(ctx["psPython"])
                self.assertEqual(ctx["node"], str(node), "preserve the Node shim basename")
                self.assertNotIn("process_helper_sha256", ctx["pinned"]["integrity"])
                subprocess_run.assert_not_called()
                entry.write_text("changed launcher")
                with self.assertRaisesRegex(ValueError, "Linux OMC launcher differs"):
                    kit.context()
                # After promotion, PATH selects the new supervised wrapper;
                # repeated activation must validate the saved native fallback.
                saved = root / ".local/bin/omc-legacy"
                saved.parent.mkdir(parents=True)
                saved.write_text("reviewed Linux launcher")
                with mock.patch.object(kit, "run", side_effect=["2.1.276 (Claude Code)", "codex-cli 0.155.1",
                    "codex-cli 0.155.1", "tmux 3.4", "5.4.0"]):
                    self.assertEqual(kit.context()["legacyEntry"], str(saved))

    def test_checks_see_shell_path_not_pyenv_exec_injection(self) -> None:
        env = {"PYENV_ROOT": "/u/.pyenv", "PATH": "/u/.pyenv/versions/3.12.0/bin:/u/.local/bin:/u/.pyenv/shims:/usr/bin"}
        kit.strip_version_manager_path(env)
        self.assertEqual(env["PATH"], "/u/.local/bin:/u/.pyenv/shims:/usr/bin")
        untouched = {"PATH": "/opt/versions/bin:/usr/bin"}
        kit.strip_version_manager_path(untouched)
        self.assertEqual(untouched["PATH"], "/opt/versions/bin:/usr/bin")

    def test_omc_entry_runs_active_candidate_frozen_source_not_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            entry = home / "omc"
            entry.write_text(kit.launcher_entry(sys.executable, home))
            entry.chmod(0o755)
            frozen = home / "candidate/kit/workflow/launcher.py"
            frozen.parent.mkdir(parents=True)
            frozen.write_text("import sys; print('frozen', *sys.argv[1:])\n")
            manifest = home / ".local/share/omc-pair/candidate.json"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"root": str(home / "candidate")}))
            result = subprocess.run([str(entry), "task with spaces", "--check"], capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout.strip(), "frozen task with spaces --check")
            # A candidate built before snapshots keeps using the checkout launcher.
            frozen.unlink()
            result = subprocess.run([str(entry), "--help"], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("omc [task text]", result.stdout)
            self.assertEqual(kit.pinned_interpreters(entry), [sys.executable, sys.executable])

    def test_reinstall_keeps_installed_launcher_python_unless_switched_explicitly(self) -> None:
        pinned = kit.read_json(kit.ROOT / "config/pinned-runtime.json")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "omc"
            entry.write_text("reviewed Linux launcher")
            pinned["platforms"]["linux-x86_64"]["omc_entry_sha256"] = kit.release.sha256(entry.read_bytes())
            launcher = root / ".local/bin/omc"
            launcher.parent.mkdir(parents=True)
            launcher.write_text('#!/bin/sh\nexec /pinned/bin/python3.12 /kit/workflow/launcher.py "$@"\n')
            layout = SimpleNamespace(home=root, npm=root / "npm/oh-my-claude-sisyphus")
            versions = ["2.1.276 (Claude Code)", "codex-cli 0.155.1", "codex-cli 0.155.1", "tmux 3.4", "5.4.0"]
            with mock.patch.object(kit.sys, "platform", "linux"), \
                 mock.patch.object(kit.platform, "machine", return_value="x86_64"), \
                 mock.patch.object(kit.release, "production_layout", return_value=layout), \
                 mock.patch.object(kit, "read_json", side_effect=lambda _: copy.deepcopy(pinned)), \
                 mock.patch.object(kit.shutil, "which", side_effect=lambda name: str(entry)), \
                 mock.patch.object(kit, "select_python", side_effect=lambda candidates, psutil=False: candidates[0]):
                with mock.patch.object(kit, "run", side_effect=versions):
                    self.assertEqual(kit.context()["python"], "/pinned/bin/python3.12")
                with mock.patch.object(kit, "run", side_effect=versions):
                    self.assertEqual(kit.context("/new/bin/python3.13")["python"], "/new/bin/python3.13")
                launcher.unlink()
                with mock.patch.object(kit, "run", side_effect=versions):
                    self.assertEqual(kit.context()["python"], getattr(kit.sys, "_base_executable", kit.sys.executable))

    def test_installed_worker_wrapper_survives_removal_of_invoking_venv(self) -> None:
        pinned = kit.read_json(kit.ROOT / "config/pinned-runtime.json")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = root / "omc"
            entry.write_text("reviewed Linux launcher")
            pinned["platforms"]["linux-x86_64"]["omc_entry_sha256"] = kit.release.sha256(entry.read_bytes())
            layout = SimpleNamespace(home=root, npm=root / "npm/oh-my-claude-sisyphus")
            helper = root / "helper.py"
            helper.write_text('import sqlite3, tomllib; print("worker-ready")\n')
            wrapper = root / "worker-wrapper"
            with tempfile.TemporaryDirectory(dir=root) as project:
                venv = Path(project) / "venv"
                subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True)
                python = str(venv / "bin/python")
                with mock.patch.object(kit.sys, "platform", "linux"), \
                     mock.patch.object(kit.sys, "executable", python), \
                     mock.patch.object(kit.platform, "machine", return_value="x86_64"), \
                     mock.patch.object(kit.release, "production_layout", return_value=layout), \
                     mock.patch.object(kit, "read_json", side_effect=lambda _: copy.deepcopy(pinned)), \
                     mock.patch.object(kit.shutil, "which", side_effect=lambda name: python if name == "python3" else str(entry)), \
                     mock.patch.object(kit, "run", side_effect=["2.1.276 (Claude Code)", "codex-cli 0.155.1",
                         "codex-cli 0.155.1", "tmux 3.4", "5.4.0"]):
                    wrapper.write_bytes(kit.render("codex.sh", kit.context(), helper))
            result = subprocess.run(["/bin/sh", str(wrapper), "--version"],
                env={"OMC_TEAM_WORKER": "example/worker-1"}, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "worker-ready")

    def test_worker_path_shim_is_mac_only(self) -> None:
        env = {"PATH": "/usr/local/bin:/usr/bin"}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for platform in ("linux", "darwin"):
                with mock.patch.object(profiles.sys, "platform", platform), \
                     mock.patch.object(profiles.Path, "home", return_value=root), \
                     mock.patch.object(profiles, "validate_profile"), \
                     mock.patch.object(profiles, "inventory", return_value={"mcp_servers": [], "plugins": {}}), \
                     mock.patch.object(profiles, "worker_state_root", return_value=[]):
                    argv, result = profiles.launch_args(root, root, env, ["--version"])
                    self.assertIn("--approve-for-me", argv)
                    self.assertNotIn("--no-alt-screen", argv)
                    self.assertIn('tui.alternate_screen="always"', argv)
                    self.assertIn("tui.raw_output_mode=false", argv)
                    self.assertEqual(result["PATH"], env["PATH"] if platform == "linux" else
                                     str(root / ".local/omc-worker-bin") + ":" + env["PATH"])

    def test_maintenance_keeps_global_discovery_unless_launch_scope_is_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            layout = kit.release.Layout.for_tests(root)
            snapshot = kit.release.RuntimeSnapshot((), ())
            with mock.patch.object(kit.release, "known_team_roots", return_value=set()) as discover:
                kit.release.runtime_blockers(layout, root, snapshot)
                discover.assert_called_once()
                discover.reset_mock()
                kit.release.runtime_blockers(layout, root, snapshot, team_roots={root / "team"})
                discover.assert_not_called()

    def test_worker_catalog_isolation_is_pinned_for_every_profile(self) -> None:
        for name in profiles.PROFILES:
            settings = profiles.profile_settings(name, {"mcp_servers": ["custom"], "plugins": {"omc@omc": ["t"]}})
            self.assertFalse(settings["features"]["plugins"])
            self.assertFalse(settings["features"]["skill_search"])
            self.assertFalse(settings["features"]["skill_mcp_dependency_install"])
            self.assertFalse(settings["skills"]["include_instructions"])
            self.assertFalse(settings["skills"]["bundled"]["enabled"])
            self.assertFalse(settings["check_for_update_on_startup"])
            self.assertFalse(settings["mcp_servers"]["custom"]["enabled"])
            self.assertEqual(settings["sandbox_mode"], "workspace-write")
            for override in [["--enable", "plugins"], ["-c", "skills.include_instructions=true"]]:
                with self.assertRaises(ValueError):
                    profiles.clean_args(override, name)

    def test_worker_isolation_uses_effective_codex_outputs(self) -> None:
        guidance = 'Skills appear under "### Available skills" when the catalog is enabled.'
        mounted = "<skills_instructions>\n## Skills\n### Available skills\n- sample: fixture\n</skills_instructions>"
        for catalogs, enabled, text in [(0, [], guidance), (1, ["t"], mounted), (1, [], "### Available skills")]:
            prompt = [{"type": "message", "role": "developer", "content": [
                {"type": "input_text", "text": text}]}]
            servers = [{"name": "t", "enabled": bool(enabled)}]
            with mock.patch.object(checker, "run", side_effect=[json.dumps(prompt), json.dumps(servers)]) as run:
                result = checker.inspect_worker_isolation(Path("/codex"), ["-c", "features.plugins=false", "--version"], {})
            self.assertEqual(result, {"automatic_skill_catalogs": catalogs, "enabled_mcp_servers": enabled})
            self.assertNotIn("--version", run.call_args_list[0].args[0])
            self.assertIn("prompt-input", run.call_args_list[0].args[0])
            self.assertEqual(run.call_args_list[1].args[0][-3:], ["mcp", "list", "--json"])

    def test_worker_isolation_rejects_unknown_inspection_shapes(self) -> None:
        for prompt, servers in [({}, []), ([], []), ([{}], [{"name": "t"}]), ([{}], {})]:
            with mock.patch.object(checker, "run", side_effect=[json.dumps(prompt), json.dumps(servers)]), \
                 self.assertRaises(RuntimeError):
                checker.inspect_worker_isolation(Path("/codex"), ["--version"], {})

    def test_settings_merge_preserves_unrelated_values_and_is_idempotent(self) -> None:
        existing = {"env": {"PRIVATE_SETTING": "test-only"}, "effortLevel": "xhigh", "hooks": {
            "SessionStart": [{"matcher": "startup", "hooks": [{"type": "command", "command": "echo keep"},
                 {"type": "command", "command": "# omc-native-session\necho old"}]}],
            "Stop": [{"hooks": [{"type": "command", "command": "echo user-stop"}]}]}}
        before = copy.deepcopy(existing)
        patch = kit.read_json(kit.ROOT / "config/claude-settings.json")
        result = kit.merge_settings(existing, patch)
        self.assertEqual(existing, before)
        self.assertEqual(result["env"]["PRIVATE_SETTING"], "test-only")
        self.assertEqual(result["effortLevel"], "xhigh")
        self.assertEqual(result["hooks"]["Stop"], existing["hooks"]["Stop"])
        self.assertEqual(result["hooks"]["SessionStart"][0]["matcher"], "startup")
        self.assertEqual(result["hooks"]["SessionStart"][-1]["matcher"], "startup|resume|clear|compact|fork")
        self.assertEqual(kit.merge_settings(result, patch), result)

    def test_instruction_merge_replaces_only_owned_section(self) -> None:
        existing = "User prefix\n# oh-my-claudecode: Claude orchestrates, Codex codes\nOld OMC\n## Nested\nOld details\n# Personal rules\nKeep me\n"
        result = kit.merge_instructions(existing, "New OMC\n")
        self.assertTrue(result.startswith("User prefix\n"))
        self.assertIn("# Personal rules\nKeep me\n", result)
        self.assertNotIn("Old details", result)
        self.assertEqual(kit.merge_instructions(result, "New OMC\n"), result)
        with self.assertRaises(ValueError):
            kit.merge_instructions(kit.END + kit.BEGIN, "new")

    def test_routing_merge_preserves_other_features(self) -> None:
        base = {"team": {"ops": {"unrelated": True}}, "custom": [1, 2]}
        result = kit.deep_merge(base, kit.read_json(kit.ROOT / "config/omc-routing.json"))
        self.assertEqual(result["custom"], [1, 2])
        self.assertTrue(result["team"]["ops"]["unrelated"])
        self.assertEqual(result["team"]["roleRouting"]["executor"]["model"], "gpt-6.2-astra")

    def test_routing_repairs_missing_and_drifted_autopilot(self) -> None:
        patch = kit.read_json(kit.ROOT / "config/omc-routing.json")
        expected = kit.read_json(kit.ROOT / "config/pinned-runtime.json")["config"]["autopilot"]
        for base in [{}, {"autopilot": {"execution": "local", "team": {
                "agentTypes": ["claude"], "unrelated": True}}}]:
            with self.subTest(base=base):
                before = copy.deepcopy(base)
                result = kit.deep_merge(base, patch)["autopilot"]
                self.assertEqual(base, before)
                self.assertEqual(result["execution"], expected["execution"])
                self.assertEqual(result["team"]["agentTypes"], expected["agentTypes"])
                if base:
                    self.assertTrue(result["team"]["unrelated"])
                self.assertNotIn("agentTypes", result)

    def test_render_handles_spaces_without_shell_interpolation(self) -> None:
        ctx = {"python": "/runtime/python3", "node": "/runtime/node", "psPython": "/path with spaces/python3",
               "binary": "/Applications/My App/codex", "directBinary": "/Applications/Direct App/codex"}
        helper = Path("/home/user name/runtime/worker_profiles.py")
        for name in ["codex.sh", "ps.sh", "omc-check.py", "worker_profiles.py"]:
            result = kit.render(name, ctx, helper).decode()
            self.assertNotIn("@@", result)
            if name.endswith(".py"):
                compile(result, name, "exec")
        self.assertIn("REAL='/Applications/My App/codex'", kit.render("codex.sh", ctx, helper).decode())

    def test_archive_rejects_traversal_symlinks_and_wrong_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name,kind in [("../outside", tarfile.REGTYPE), ("link", tarfile.SYMTYPE), ("valid", tarfile.REGTYPE)]:
                archive = root / "payload.tar.gz"
                with tarfile.open(archive, "w:gz") as tar:
                    entry = tarfile.TarInfo(name)
                    entry.type = kind
                    if kind == tarfile.REGTYPE:
                        entry.size = 3
                        tar.addfile(entry, io.BytesIO(b"abc"))
                    else:
                        entry.linkname = "/outside"
                        tar.addfile(entry)
                with self.assertRaises((ValueError, kit.release.ReleaseError)):
                    kit.unpack_payload(archive, root / "dest", {"valid": {"sha256": "0" * 64, "mode": 0o644}})

    def test_global_claude_instructions_carry_only_the_activation_boundary(self) -> None:
        block = kit.claude_global_instructions()
        self.assertIn("# OMC activation boundary", block)
        self.assertIn(str(kit.ROOT / "workflow/OPERATING_CHARTER.md"), block)
        # The charter and the authorized-session policy must not load in every session.
        self.assertNotIn("Tollbooth Kill-Switch", block)
        self.assertNotIn("# Authorized OMC sessions", block)
        self.assertNotIn("mcp__omc__build", block)
        self.assertLess(len(block), 1200)
        merged = kit.merge_instructions("# User rules\n", block)
        self.assertEqual(kit.merge_instructions(merged, block), merged)

    def test_prepare_stages_global_instructions_without_the_charter(self) -> None:
        # Drives prepare() itself: a test of claude_global_instructions() alone stayed green
        # with the install line reverted to the full charter (mutation run 2026-11-03).
        pinned = kit.read_json(kit.ROOT / "config/pinned-runtime.json")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            layout = kit.release.Layout.for_tests(root)
            (layout.home / ".claude").mkdir(parents=True)
            old_block = kit.BEGIN + "\n" + (kit.ROOT / "workflow/OPERATING_CHARTER.md").read_text() + kit.END + "\n"
            (layout.home / ".claude/CLAUDE.md").write_text(old_block + "\n# User rules\nkeep me\n")
            legacy = root / "legacy-omc"
            legacy.write_text("legacy")
            ctx = {"layout": layout, "pinned": copy.deepcopy(pinned), "python": sys.executable, "node": "node",
                   "binary": str(root / "codex"), "legacyEntry": str(legacy)}
            manager = mock.Mock()
            manager.prepare.return_value = {"planDigest": "x", "files": []}
            with mock.patch.object(kit.storage, "canonical_source"), \
                 mock.patch.object(kit, "verify", return_value={"contentDigest": "0" * 64}), \
                 mock.patch.object(kit, "context", return_value=ctx), \
                 mock.patch.object(kit, "render", return_value=b"rendered"), \
                 mock.patch.object(kit, "mac_worker", return_value=root / "codex"), \
                 mock.patch.object(kit, "stage_vendor_runtime", return_value=set()), \
                 mock.patch.object(kit, "launcher_entry", return_value="#!/bin/sh\n"), \
                 mock.patch.object(kit, "installation_lead_model", return_value="model"), \
                 mock.patch.object(kit, "installation_direct_codex_model", return_value=None), \
                 mock.patch.object(kit.release, "ReleaseManager", return_value=manager):
                kit.prepare(root)
            staged = list((layout.home / ".local/share/omc-runtime-kit/transactions").glob("*/payload/CLAUDE.md"))
            self.assertEqual(len(staged), 1)
            text = staged[0].read_text()
            self.assertIn("# OMC activation boundary", text)
            self.assertNotIn("Tollbooth Kill-Switch", text)
            self.assertIn("keep me", text)

    def test_bundle_configuration_contains_only_exported_runtime_policy(self) -> None:
        settings = kit.read_json(kit.ROOT / "config/claude-settings.json")
        self.assertEqual(set(settings), {"model", "env", "enabledPlugins", "hooks"})
        self.assertEqual(settings["env"], {"CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS": "1",
                                           "OMC_EXTERNAL_MODELS_DEFAULT_CODEX_MODEL": profiles.MODEL})
        text = (kit.ROOT / "config/coordinator.md").read_text()
        self.assertNotIn("imported-from", text)
        self.assertNotIn("## CLINICAL", text)
        self.assertNotIn("Dr. Nick", text)

    def test_restore_never_pins_claude_client_but_retains_worker_pin(self) -> None:
        pinned = kit.read_json(kit.ROOT / "config/pinned-runtime.json")
        with tempfile.TemporaryDirectory() as directory:
            layout = SimpleNamespace(home=Path(directory), npm=Path(directory) / "npm")
            for worker in [pinned["versions"]["codex_worker"], "codex-cli 999.0.0"]:
                with self.subTest(worker=worker), \
                     mock.patch.object(kit.sys, "platform", "darwin"), \
                     mock.patch.object(kit.platform, "machine", return_value="arm64"), \
                     mock.patch.object(kit, "mac_worker", return_value=Path("/cached/codex")), \
                     mock.patch.object(kit.release, "production_layout", return_value=layout), \
                     mock.patch.object(kit, "read_json", return_value=copy.deepcopy(pinned)), \
                     mock.patch.object(kit.shutil, "which", return_value="/usr/bin/python3"), \
                     mock.patch.object(kit.subprocess, "run", return_value=SimpleNamespace(returncode=0)), \
                     mock.patch.object(kit, "run", side_effect=["2.1.275 (Claude Code)", worker,
                         pinned["versions"]["codex_npm"], pinned["versions"]["tmux"], pinned["versions"]["omc_cli"]]):
                    if worker == pinned["versions"]["codex_worker"]:
                        ctx = kit.context()
                        self.assertNotIn("claude", ctx["pinned"]["versions"])
                        self.assertEqual(ctx["pinned"]["versions"]["codex_worker"], worker)
                    else:
                        with self.assertRaisesRegex(ValueError, "codex_worker"):
                            kit.context()

    def test_restore_observes_updated_npm_without_a_new_kit_pin(self) -> None:
        pinned = kit.read_json(kit.ROOT / "config/pinned-runtime.json")
        with tempfile.TemporaryDirectory() as directory:
            layout = SimpleNamespace(home=Path(directory), npm=Path(directory) / "npm")
            with mock.patch.object(kit.sys, "platform", "darwin"), \
                 mock.patch.object(kit.platform, "machine", return_value="arm64"), \
                 mock.patch.object(kit, "mac_worker", return_value=Path("/cached/codex")), \
                 mock.patch.object(kit.release, "production_layout", return_value=layout), \
                 mock.patch.object(kit, "read_json", return_value=copy.deepcopy(pinned)), \
                 mock.patch.object(kit.shutil, "which", return_value="/usr/bin/python3"), \
                 mock.patch.object(kit.subprocess, "run", return_value=SimpleNamespace(returncode=0)), \
                 mock.patch.object(kit, "run", side_effect=["2.1.999 (Claude Code)", pinned["versions"]["codex_worker"],
                     "codex-cli 0.156.0", pinned["versions"]["tmux"], pinned["versions"]["omc_cli"]]):
                self.assertEqual(kit.context()["pinned"]["versions"]["codex_npm"], "codex-cli 0.156.0")

    def test_settings_upgrade_removes_prompt_veto_and_preserves_other_hooks(self) -> None:
        custom = {"type": "command", "command": "echo unrelated"}
        old = {"type": "command", "command": "# omc-runtime-lock-gate\nexit 2"}
        base = {"permissions": {"deny": ["Read(.env)"]}, "hooks": {
            "UserPromptSubmit": [{"matcher": "", "hooks": [old, custom]}],
            "Stop": [{"hooks": [custom]}]}}
        result = kit.merge_settings(base, kit.read_json(kit.ROOT / "config/claude-settings.json"))
        self.assertEqual(result["permissions"], base["permissions"])
        self.assertEqual(result["hooks"]["Stop"], base["hooks"]["Stop"])
        hooks = [h for g in result["hooks"]["UserPromptSubmit"] for h in g["hooks"]]
        self.assertIn(custom, hooks)
        self.assertNotIn(old, hooks)
        self.assertFalse(any("omc-check" in h["command"] for h in hooks))
        self.assertEqual(result, kit.merge_settings(result, kit.read_json(kit.ROOT / "config/claude-settings.json")))

    def test_linux_restore_observes_current_worker_and_npm_versions(self) -> None:
        pinned = kit.read_json(kit.ROOT / "config/pinned-runtime.json")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / ".local/bin/omc-legacy"
            legacy.parent.mkdir(parents=True)
            legacy.write_bytes(b"reviewed launcher")
            pinned["platforms"]["linux-x86_64"]["omc_entry_sha256"] = kit.release.sha256(legacy.read_bytes())
            with mock.patch.object(kit.sys, "platform", "linux"), \
                 mock.patch.object(kit.platform, "machine", return_value="x86_64"), \
                 mock.patch.object(kit.release, "production_layout", return_value=SimpleNamespace(home=root, npm=root / "npm")), \
                 mock.patch.object(kit, "read_json", return_value=pinned), \
                 mock.patch.object(kit.shutil, "which", return_value="/usr/bin/node"), \
                 mock.patch.object(kit, "run", side_effect=["2.1.999 (Claude Code)", "codex-cli 0.156.0",
                     "codex-cli 0.156.0", "tmux 3.4", "5.4.0"]):
                versions = kit.context()["pinned"]["versions"]
                self.assertEqual(versions["codex_npm"], "codex-cli 0.156.0")
                self.assertEqual(versions["codex_worker"], "codex-cli 0.156.0")


class RuntimeCheckTests(unittest.TestCase):
    def test_claude_signed_out_status_is_actionable_even_with_exit_one(self) -> None:
        for code in (0, 1):
            result = subprocess.CompletedProcess([], code, json.dumps({
                "loggedIn": False, "authMethod": "none", "apiProvider": "firstParty",
                "subscriptionType": None, "email": "private-account@example.test"}), "private stderr")
            with self.subTest(code=code), mock.patch.object(checker.subprocess, "run", return_value=result):
                with self.assertRaises(checker.CheckFailure) as caught:
                    checker.inspect_claude_auth("claude", {})
                self.assertIn("claude auth login", str(caught.exception))
                self.assertNotIn("private", str(caught.exception))

    def test_claude_auth_fails_closed_without_disclosing_output(self) -> None:
        cases = [(1, "private malformed output"), (0, "[]"), (0, '{"loggedIn": "false"}'),
                 (2, '{"loggedIn": false}'), (1, '{"loggedIn": true}')]
        for code, stdout in cases:
            with self.subTest(code=code, stdout=stdout), mock.patch.object(checker.subprocess, "run",
                    return_value=subprocess.CompletedProcess([], code, stdout, "private stderr")):
                with self.assertRaises(RuntimeError) as caught:
                    checker.inspect_claude_auth("claude", {})
                self.assertIn("claude auth status", str(caught.exception))
                self.assertNotIn("private", str(caught.exception))
                self.assertNotIsInstance(caught.exception, checker.CheckFailure)

    def test_claude_max_auth_is_allowlisted_and_other_accounts_block(self) -> None:
        expected = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty", "subscriptionType": "max"}
        for subscription in ("max", "pro", None):
            raw = {**expected, "subscriptionType": subscription, "email": "private-account@example.test"}
            with self.subTest(subscription=subscription), mock.patch.object(checker.subprocess, "run",
                    return_value=subprocess.CompletedProcess([], 0, json.dumps(raw), "")):
                if subscription == "max":
                    self.assertEqual(checker.inspect_claude_auth("claude", {}), expected)
                else:
                    with self.assertRaisesRegex(checker.CheckFailure, "expected Max subscription"):
                        checker.inspect_claude_auth("claude", {})

    def test_claude_auth_timeout_is_actionable_and_redacted(self) -> None:
        with mock.patch.object(checker.subprocess, "run", side_effect=subprocess.TimeoutExpired(
                ["claude", "auth", "status"], 25, output="private stdout", stderr="private stderr")):
            with self.assertRaisesRegex(RuntimeError, "Claude auth status timed out") as caught:
                checker.inspect_claude_auth("claude", {})
            self.assertNotIn("private", str(caught.exception))

    def test_inspection_failures_remain_machine_readable_and_do_not_rewrite_lock(self) -> None:
        for error, expected_code, message in [
            (checker.CheckFailure("Claude is not signed in. Run `claude auth login`."), 1,
             "Claude is not signed in. Run `claude auth login`."),
            (RuntimeError("Claude auth status inspection failed"), 2, "Claude auth status inspection failed"),
            (ValueError("private data"), 2, "invalid local inspection data"),
        ]:
            with self.subTest(error=error), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                lock = root / "lock.json"
                lock.write_text("unchanged lock")
                output, stderr = io.StringIO(), io.StringIO()
                previous = Path.cwd()
                try:
                    with mock.patch.object(checker.sys, "argv", ["omc-check", "--json", "--project", directory,
                                                                  "--lock", str(lock)]), \
                         mock.patch.object(checker, "RELEASE_MARKER", root / "marker.json"), \
                         mock.patch.object(checker, "inspect_runtime", side_effect=error), \
                         redirect_stdout(output), redirect_stderr(stderr):
                        self.assertEqual(checker.main(), expected_code)
                finally:
                    kit.os.chdir(previous)
                self.assertEqual(json.loads(output.getvalue()), {"ok": False, "failures": [message]})
                self.assertEqual(stderr.getvalue(), "")
                self.assertEqual(lock.read_text(), "unchanged lock")

    def setUp(self) -> None:
        self.saved = {"omc_version": "5.4.0", "versions": {
            "omc_cli": "5.4.0", "codex_npm": "codex-cli 0.154.0", "codex_worker": "codex-cli 0.154.0-alpha.6.2"},
            "integrity": {"worker_wrapper_sha256": "original"}, "config": {"worker_model": "gpt-6.2-astra"}}

    def check(self, observed: dict, failures: list[str] | None = None,
              accept: bool = False) -> tuple[int, dict]:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            lock = root / "lock.json"
            original = json.dumps(self.saved).encode()
            lock.write_bytes(original)
            argv = ["omc-check", "--json", "--project", directory, "--lock", str(lock)]
            if accept:
                argv += ["--accept-lock", str(lock), "--omc-version", "5.4.0"]
            output = io.StringIO()
            previous = Path.cwd()
            try:
                with mock.patch.object(checker.sys, "argv", argv), \
                     mock.patch.object(checker, "RELEASE_MARKER", root / "marker.json"), \
                     mock.patch.object(checker, "inspect_runtime", return_value=({"lock_values": observed}, failures or [])), \
                     redirect_stdout(output):
                    code = checker.main()
            finally:
                kit.os.chdir(previous)
            self.assertEqual(lock.read_bytes(), original, "A check must not automatically accept new lock values")
            return code, json.loads(output.getvalue())

    def test_lead_selection_is_advisory_but_worker_model_remains_locked(self):
        self.saved["config"]["lead_model"] = checker.LEAD_MODEL
        for model in ("opus[1m]", "claude-opus-5-5", checker.LEAD_MODEL):
            observed = copy.deepcopy(self.saved)
            observed["config"]["lead_model"] = model
            code, result = self.check(observed)
            self.assertEqual(code, 0)
            self.assertEqual(result["lock_values"]["config"]["lead_model"], model)
            self.assertEqual(bool(result["notices"]), model != checker.LEAD_MODEL)
            observed["config"]["worker_model"] = "other-worker"
            code, result = self.check(observed)
            self.assertEqual(code, 1)
            self.assertTrue(any("config.worker_model" in item for item in result["failures"]))

    def test_lead_selection_resolves_settings_environment_and_default(self):
        self.assertEqual(checker.selected_lead_model({"model": "opus[1m]"}, {}), "opus[1m]")
        self.assertEqual(checker.selected_lead_model({"model": "opus[1m]"},
                         {"ANTHROPIC_MODEL": checker.LEAD_MODEL}), checker.LEAD_MODEL)
        self.assertEqual(checker.selected_lead_model({}, {}), checker.LEAD_MODEL)
        for model in (123, ["opus"], "opus --dangerous", "opus\n"):
            with self.assertRaises(checker.CheckFailure):
                checker.selected_lead_model({"model": model}, {})

    def test_model_override_keeps_managed_provider_routing(self):
        settings = {"model": checker.LEAD_MODEL, "env": {
            "ANTHROPIC_MODEL": "sonnet", "CLAUDE_CODE_USE_BEDROCK": "0"}}
        env = checker.effective_settings_env(settings, {
            "ANTHROPIC_MODEL": "claude-opus-5-5[1m]", "CLAUDE_CODE_USE_BEDROCK": "1"})
        self.assertEqual(checker.selected_lead_model(settings, env), "claude-opus-5-5[1m]")
        self.assertEqual(env["CLAUDE_CODE_USE_BEDROCK"], "0")

    def test_install_lock_uses_preserved_selection_and_project_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            project = home / "project"
            (home / ".claude").mkdir()
            (project / ".claude").mkdir(parents=True)
            global_settings = home / ".claude/settings.json"
            global_settings.write_text('{"model": "opus[1m]"}')
            with mock.patch.object(kit.Path, "home", return_value=home), \
                 mock.patch.dict(os.environ, {}, clear=True):
                self.assertEqual(kit.installation_lead_model(project), "opus[1m]")
                (project / ".claude/settings.local.json").write_text('{"model": "sonnet", "env": {"ANTHROPIC_MODEL": "haiku"}}')
                self.assertEqual(kit.installation_lead_model(project), "haiku")
                with mock.patch.dict(os.environ, {"ANTHROPIC_MODEL": checker.LEAD_MODEL}):
                    self.assertEqual(kit.installation_lead_model(project), checker.LEAD_MODEL)
            self.assertEqual(global_settings.read_text(), '{"model": "opus[1m]"}')

    def test_installer_preserves_user_model_and_only_defaults_a_fresh_install(self):
        patch = kit.read_json(kit.ROOT / "config/claude-settings.json")
        for model in ("opus[1m]", "claude-opus-5-5", checker.LEAD_MODEL):
            base = {"model": model, "env": {"ANTHROPIC_MODEL": "opus"}}
            result = kit.merge_settings(base, patch)
            self.assertEqual(result["model"], model)
            self.assertEqual(result["env"]["ANTHROPIC_MODEL"], "opus")
            self.assertEqual(kit.merge_settings(result, patch), result)
            self.assertEqual(base["model"], model)
        self.assertEqual(kit.merge_settings({}, patch)["model"], checker.LEAD_MODEL)

    def test_claude_client_is_never_locked_or_reported(self) -> None:
        # The lock carries no Claude Code version, so client updates cannot cause drift.
        observed = copy.deepcopy(self.saved)
        code, result = self.check(observed)
        self.assertEqual(code, 0)
        self.assertTrue(result["ok"])
        self.assertEqual(result["failures"], [])
        self.assertEqual(result["notices"], [])
        self.assertNotIn("claude", result["lock_values"]["versions"])

    def test_legacy_claude_pin_in_saved_lock_is_ignored(self) -> None:
        for version in ["2.1.274", "2.1.275", "unknown"]:
            with self.subTest(version=version):
                self.saved["versions"]["claude"] = version + " (Claude Code)" if version != "unknown" else version
                observed = copy.deepcopy(self.saved)
                del observed["versions"]["claude"]
                code, result = self.check(observed)
                self.assertEqual(code, 0)
                self.assertEqual(result["failures"], [])

    def test_real_runtime_failures_still_block(self) -> None:
        for section, key, value in [("versions", "omc_cli", "5.5.0"),
                                    ("integrity", "worker_wrapper_sha256", "modified"),
                                    ("config", "worker_model", "wrong-model")]:
            with self.subTest(section=section):
                observed = copy.deepcopy(self.saved)
                observed[section][key] = value
                code, result = self.check(observed)
                self.assertEqual(code, 1)
                self.assertFalse(result["ok"])
                self.assertTrue(any(f"{section}.{key}:" in failure for failure in result["failures"]))
        code, result = self.check(copy.deepcopy(self.saved), ["authentication probe failed"])
        self.assertEqual(code, 1)
        self.assertIn("authentication probe failed", result["failures"])

    def test_reported_codex_update_incidents_and_next_update_do_not_block(self) -> None:
        for before, after in [("0.154.0", "0.155.1"), ("0.155.0-alpha.9", "0.155.0-alpha.9.2"),
                              ("0.155.1", "0.156.0")]:
            with self.subTest(before=before, after=after):
                for key in ("codex_npm", "codex_worker"):
                    self.saved["versions"][key] = "codex-cli " + before
                observed = copy.deepcopy(self.saved)
                for key in ("codex_npm", "codex_worker"):
                    observed["versions"][key] = "codex-cli " + after
                code, result = self.check(observed)
                self.assertEqual(code, 0)
                self.assertEqual(result["failures"], [])
                self.assertEqual(len(result["notices"]), 2)
                # New CLI contracts still fail closed even during a version change.
                code, result = self.check(observed, ["Worker Codex no longer documents sandboxed automatic review"])
                self.assertEqual(code, 1)

    def test_version_notice_cannot_hide_changed_immutable_worker_bytes(self) -> None:
        self.saved["integrity"]["codex_worker_sha256"] = "reviewed"
        observed = copy.deepcopy(self.saved)
        observed["versions"]["codex_worker"] = "codex-cli 0.156.0"
        observed["integrity"]["codex_worker_sha256"] = "replaced"
        code, result = self.check(observed)
        self.assertEqual(code, 1)
        self.assertTrue(any("integrity.codex_worker_sha256" in s for s in result["failures"]))

    def test_unidentified_codex_is_not_a_harmless_update(self) -> None:
        for actual in ("", "unknown", "codex-cli 999", None):
            observed = copy.deepcopy(self.saved)
            observed["versions"]["codex_worker"] = actual
            code, result = self.check(observed)
            self.assertEqual(code, 1)
            self.assertIn("could not be identified", result["failures"][0])

    def test_explicit_codex_lock_acceptance_stays_strict(self) -> None:
        observed = copy.deepcopy(self.saved)
        observed["versions"]["codex_worker"] = "codex-cli 0.156.0"
        code, result = self.check(observed, accept=True)
        self.assertEqual(code, 1)
        self.assertTrue(any("versions.codex_worker:" in s for s in result["failures"]))

    def test_explicit_lock_acceptance_stays_strict(self) -> None:
        # A legacy candidate still carrying a Claude pin must be regenerated, not accepted as-is.
        self.saved["versions"]["claude"] = "2.1.275 (Claude Code)"
        observed = copy.deepcopy(self.saved)
        del observed["versions"]["claude"]
        code, result = self.check(observed, accept=True)
        self.assertEqual(code, 1)
        self.assertTrue(any(failure.startswith("versions.claude:") for failure in result["failures"]))


if __name__ == "__main__":
    unittest.main()
