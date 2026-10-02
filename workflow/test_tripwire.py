from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import tripwire
import cage
from pair_runtime import GateError
import test_step_runtime


class TripwireTests(unittest.TestCase):
    setUp = test_step_runtime.StepTests.setUp
    tearDown = test_step_runtime.StepTests.tearDown
    register = test_step_runtime.StepTests.register
    call = test_step_runtime.StepTests.call
    claimed = test_step_runtime.StepTests.claimed
    request = test_step_runtime.StepTests.request
    # Reuse the real Git/ledger fixture and its normal lifecycle helpers.
    def test_falsifier_errors_name_the_field_and_keep_checks_strict(self):
        valid = {"name": "outage", "invariant": "Events survive", "files": ["accept.py"],
                 "argv": [sys.executable, "accept.py"]}
        cases = [({"name": 7}, r"falsifiers\[0\]\.name"),
                 ({"name": "acceptance"}, r"falsifiers\[0\]\.name duplicates"),
                 ({"invariant": " "}, r"falsifiers\[0\]\.invariant"),
                 ({"files": []}, r"falsifiers\[0\]\.files"),
                 ({"argv": []}, r"falsifiers\[0\]\.argv")]
        for patch, message in cases:
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, message):
                tripwire.prepare(self.repo, ["accept.py"], [sys.executable, "accept.py"],
                                 [{**valid, **patch}], "answer")
        with self.assertRaisesRegex(ValueError, r"falsifiers\[1\]\.name duplicates"):
            tripwire.validate_falsifiers([valid, valid])

    def test_broken_pytest_harness_is_rejected_before_worker_registration(self):
        from pair_runtime import Ledger

        tests = self.repo / 'tests'
        tests.mkdir()
        (tests / 'test_sample.py').write_text('def test_feature(): assert True\n')
        subprocess.run(['git', '-C', self.repo, 'add', 'tests/test_sample.py'], check=True)
        subprocess.run(['git', '-C', self.repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
                        '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'acceptance'], check=True)
        pytest = self.root / 'pytest'
        pytest.write_text('#!/bin/sh\nexit 4\n')
        pytest.chmod(0o755)
        journal = Ledger(self.root / 'probe-journal', self.native)
        try:
            with self.assertRaisesRegex(ValueError, 'pytest harness failed before worker registration'):
                journal.register({'work_id': 'broken-harness', 'workspace': str(self.repo), 'scope': ['main.py'],
                                  'acceptance_files': ['tests/test_sample.py'],
                                  'acceptance_argv': [str(pytest), 'tests/test_sample.py'],
                                  'brief': 'Feature works', 'rollback': 'restore main.py', 'external_effects': []})
            self.assertEqual(journal.db.execute('SELECT count(*) FROM steps').fetchone()[0], 0)
            self.assertFalse(list(tests.glob('test_omc_harness_*.py')))
        finally:
            journal.db.close()

    def test_committing_cannot_hide_out_of_scope_changes(self):
        self.claimed()
        (self.repo / 'unowned.txt').write_text('outside contract')
        subprocess.run(['git', '-C', self.repo, 'add', 'unowned.txt'], check=True)
        subprocess.run(['git', '-C', self.repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
                        '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'escaped'], check=True)
        with self.assertRaisesRegex(GateError, 'exceed registered scope'):
            self.ledger.contract_ok(self.ledger.read('fix-answer'))

    def test_original_inputs_are_retained(self):
        state = self.ledger.read('fix-answer')
        path = Path(state['contract']['tripwire']['snapshot']) / 'inputs/accept.py'
        self.assertEqual(path.read_bytes(), (self.repo / 'accept.py').read_bytes())

    def test_inherited_pytest_settings_do_not_change_check(self):
        with mock.patch.dict(os.environ, {'PYTEST_ADDOPTS': '--collect-only', 'PYTEST_PLUGINS': 'evil',
                                         'PYTHONPATH': '/evil', 'TRIPWIRE_OVERRIDE': '1', 'NODE_OPTIONS': '--require=evil'}):
            env = tripwire.environment()
        self.assertEqual(env['PYTEST_DISABLE_PLUGIN_AUTOLOAD'], '1')
        for key in ('PYTEST_ADDOPTS', 'PYTEST_PLUGINS', 'PYTHONPATH', 'TRIPWIRE_OVERRIDE', 'NODE_OPTIONS'):
            self.assertNotIn(key, env)

    def test_red_falsifier_prevents_finish_after_green_acceptance(self):
        self.ledger.db.close()
        from pair_runtime import Ledger
        self.ledger = Ledger(self.root / 'falsifier-journal', self.native)
        self.register(falsifiers=[{'name':'outage', 'invariant':'storage outages do not lose events',
                                  'files':['accept.py'], 'argv':[sys.executable, '-c', 'raise SystemExit(1)']}])
        self.claimed()
        (self.repo / 'main.py').write_text('answer = 42\n')
        self.request()
        state = self.call('check')
        self.assertEqual([r['returncode'] for r in state['proof']['checks']], [0, 1])
        self.assertFalse(state['proof']['ok'])
        self.assertIsNone(state['pending'])
        self.assertTrue(state['needs_retry'])
        with self.assertRaisesRegex(GateError, 'passing independent acceptance'):
            test_step_runtime.StepTests.decide(self, 'finish')

    def test_each_falsifier_has_independent_output_and_red_stops_pass(self):
        checks = [{'name': 'first', 'invariant': 'one', 'argv': [sys.executable, '-c', 'print("first")']},
                  {'name': 'outage', 'invariant': 'no loss', 'argv': [sys.executable, '-c', 'raise SystemExit(1)']}]
        output = tripwire.run_checks(checks, self.repo, self.root, 'falsifiers', 10, lambda child: None)
        self.assertEqual([x['returncode'] for x in output], [0, 1])
        self.assertNotEqual(output[0]['output'], output[1]['output'])
        self.assertEqual(output[0]['output_sha256'], tripwire.sha(Path(output[0]['output'])))

    def test_provider_symlink_is_preserved_and_repo_runner_is_rebased(self):
        provider = self.root / 'provider-python'
        provider.symlink_to(sys.executable)
        contract = tripwire.prepare(self.repo, ['accept.py'], [str(provider), 'accept.py'], [], 'answer')
        self.assertEqual(contract['checks'][0]['argv'][0], str(provider))
        script = self.repo / 'verify.sh'
        script.write_text('#!/bin/sh\nexit 0\n'); script.chmod(0o755)
        contract = tripwire.prepare(self.repo, ['accept.py'], ['./verify.sh'], [], 'answer')
        self.assertEqual(contract['checks'][0]['argv'][0], './verify.sh')
        self.assertIn('verify.sh', contract['protected_hashes'])

    def test_new_test_configuration_cannot_silently_change_the_judge(self):
        state = self.ledger.read('fix-answer')
        (self.repo / 'conftest.py').write_text('def pytest_collection_modifyitems(items): items.clear()')
        with self.assertRaisesRegex(ValueError, 'new verification configuration'):
            tripwire.verify(self.repo, state['contract']['tripwire'])

    def test_ignored_configuration_still_trips(self):
        state = self.ledger.read('fix-answer')
        with (self.repo / '.git/info/exclude').open('a') as handle:
            handle.write('pytest.ini\n')
        (self.repo / 'pytest.ini').write_text('[pytest]\naddopts = --collect-only\n')
        with self.assertRaisesRegex(ValueError, 'new verification configuration'):
            tripwire.verify(self.repo, state['contract']['tripwire'])

    def test_existing_adversarial_test_is_pinned_even_if_not_in_argv(self):
        directory = self.repo / 'tests/adversarial'
        directory.mkdir(parents=True)
        path = directory / 'test_loss.py'
        path.write_text('assert False')
        contract = tripwire.prepare(self.repo, ['accept.py'], [sys.executable, 'accept.py'], [], 'answer')
        path.write_text('assert True')
        with self.assertRaisesRegex(ValueError, 'fixed verification input'):
            tripwire.verify(self.repo, contract)

    def test_new_plain_falsifier_file_does_not_change_fixed_inputs(self):
        state = self.ledger.read('fix-answer')
        directory = self.repo / 'tests/adversarial'
        directory.mkdir(parents=True)
        (directory / 'test_more.py').write_text('assert False')
        tripwire.verify(self.repo, state['contract']['tripwire'])

    def test_launch_failure_records_terminal_red_proof(self):
        self.claimed()
        (self.repo / 'main.py').write_text('answer = 42\n')
        self.request()
        with mock.patch.object(tripwire.subprocess, 'Popen', side_effect=FileNotFoundError('runner missing')):
            # Patching Popen would affect Git too; exercise runner independently.
            result = tripwire.run_checks([{'name':'missing', 'invariant':'answer', 'argv':['/not/there']}],
                                        self.repo, self.root, 'missing', 10, lambda p: None)
        self.assertEqual(result[0]['returncode'], 125)
        self.assertFalse(result[0]['ok'])

    def test_timeout_is_red_and_process_is_gone(self):
        pids = []
        result = tripwire.run_checks([{'name':'slow', 'invariant':'bounded',
            'argv':[sys.executable, '-c', 'import time; time.sleep(30)']}], self.repo, self.root, 'slow', .05,
            lambda p: pids.append(p.pid))
        self.assertEqual(result[0]['returncode'], 124)
        with self.assertRaises(ProcessLookupError):
            os.kill(pids[0], 0)

    def test_during_check_tamper_has_failed_proof_not_stuck_pending(self):
        self.claimed()
        (self.repo / 'main.py').write_text('answer = 42\n')
        self.request()
        original = tripwire.run_checks
        def tamper(*args, **kwargs):
            results = original(*args, **kwargs)
            (self.repo / 'accept.py').write_text('pass\n')
            return results
        with mock.patch.object(tripwire, 'run_checks', side_effect=tamper):
            state = self.call('check')
        self.assertFalse(state['proof']['ok'])
        self.assertIsNone(state['pending'])
        self.assertTrue(state['needs_retry'])
        self.assertTrue(state['proof']['integrity_error'])


class CageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='omc cage ')
        self.root = Path(self.temp.name).resolve()
        (self.root / 'tests').mkdir()
        (self.root / 'tests/fixed.py').write_text('assert False')
        self.steps = [{'work_id':'one', 'phase':'working', 'contract': {
            'workspace': str(self.root), 'acceptance_hashes': {'tests/fixed.py':'hash'}}}]
        self.runtime = self.root.parent / 'frozen-runtime'

    def tearDown(self):
        self.temp.cleanup()

    def call(self, tool, payload, **kwargs):
        return cage.evaluate({'cwd': str(self.root), 'tool_name': tool, 'tool_input': payload},
                             self.steps, self.runtime, **kwargs)

    def test_review_worker_reads_but_cannot_edit_its_checkout(self):
        self.steps[0]['contract']['kind'] = 'review'
        self.assertEqual(self.call('Bash', {'command':'cat src/main.py'}, worker=True), {})
        self.assertTrue(self.call('Write', {'file_path':'src/new.py'}, worker=True))
        self.assertTrue(self.call('Bash', {'command':'echo changed > src/new.py'}, worker=True))

    def test_quoted_bypass_is_denied(self):
        for cmd in ["git commit '--no-verify'", 'git -c core.hooksPath=/dev/null commit', 'git commit -n',
                    'TRIPWIRE_OVERRIDE=1 git commit']:
            with self.subTest(cmd=cmd):
                self.assertTrue(self.call('Bash', {'command':cmd}))

    def test_read_and_regular_code_edits_work(self):
        self.assertEqual(self.call('Bash', {'command':'cat tests/fixed.py'}), {})
        self.assertEqual(self.call('Write', {'file_path':str(self.root / 'src/new.py')}), {})
        self.assertEqual(self.call('Write', {'file_path':str(self.root / 'tests/adversarial/test_new.py')}), {})
        self.assertEqual(self.call('Bash', {'command':"git log --grep='--no-verify'"}), {})

    def test_path_alias_and_patch_move_are_denied(self):
        for payload in [{'file_path': str(self.root / 'tests/../tests/fixed.py')},
                        {'file_path':'tests/fixed.py'}]:
            self.assertTrue(self.call('Write', payload))
        self.assertTrue(self.call('apply_patch', {'command':'*** Begin Patch\n*** Update File: src/new.py\n*** Move to: tests/fixed.py\n*** End Patch'}))
        (self.root / 'alias').symlink_to(self.root / 'tests')
        self.assertTrue(self.call('Edit', {'file_path':'alias/fixed.py'}))

    def test_runtime_and_shell_tamper_are_denied(self):
        self.assertTrue(self.call('Write', {'file_path':str(self.runtime / 'cage.py')}))
        self.assertTrue(self.call('Bash', {'command':'cp /tmp/replacement tests/fixed.py'}))
        self.assertTrue(self.call('Bash', {'command':"python3 -c \"open('tests/fixed.py','w').write('pass')\""}))

    def test_launch_brief_and_read_redirects_are_not_write_targets(self):
        command = "R=/frozen/bin/omc-pair-runtime; cd " + str(self.root) + "; $R team 1:codex:executor 'Do not edit tests/fixed.py; write code only' > /tmp/launch.log 2>&1"
        self.assertEqual(self.call('Bash', {'command':command}), {})
        self.assertEqual(self.call('Bash', {'command':'ls tests 2>/dev/null; cat tests/fixed.py'}), {})
        self.assertTrue(self.call('Bash', {'command':'cat /tmp/replacement > tests/fixed.py'}))
        self.assertTrue(self.call('Bash', {'command':"bash -c 'echo pass > tests/fixed.py'"}))

    def test_parent_deletion_and_journal_tamper_are_denied(self):
        self.assertTrue(self.call('Bash', {'command':'rm -rf tests'}))
        journal = self.root / '.omc/state/pair-ledger'
        journal.mkdir(parents=True)
        self.assertTrue(cage.evaluate({'cwd':str(self.root), 'tool_name':'Write',
            'tool_input':{'file_path':str(journal / 'steps.sqlite3')}}, self.steps, self.runtime,
            journal_paths=[journal]))

    def test_read_only_diagnostics_and_baseline_correction_are_available(self):
        self.assertEqual(self.call('Bash', {'command':"sed -n '1,20p' tests/fixed.py"}), {})
        self.assertEqual(self.call('Bash', {'command':'git config --get core.hooksPath'}), {})
        self.steps[0].update(phase='failed', attempt=1, failure={'class':'ambiguity'})
        self.assertEqual(self.call('Edit', {'file_path':'tests/fixed.py'}), {})
        self.assertTrue(self.call('Edit', {'file_path':'tests/fixed.py'}, worker=True))

    def test_commit_message_is_data_and_worker_cannot_commit(self):
        self.steps[0].update(phase='completed', proof={'ok':True})
        self.assertEqual(self.call('Bash', {'command':"git commit -m 'document --no-verify'"}), {})
        self.assertTrue(self.call('Bash', {'command':'git commit -m fix'}, worker=True))
