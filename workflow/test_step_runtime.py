from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from pair_runtime import GateError, Ledger, Native, PROFILES, process_identity
from process_observer import observe


class FakeNative:
    def __init__(self):
        self.tasks = {}
        self.crash = False
        self.dead = True
        self.calls = 0

    def preflight(self, workspace):
        return {"codex_trust": "trusted"}

    def bindable(self, binding):
        pass

    def task(self, b):
        return copy.deepcopy(self.tasks.setdefault((b['team'], b['task']), {'id': b['task'], 'status': 'pending', 'version': 1}))

    def scaffolding(self, b):
        return {}

    def process(self, b):
        return {'pid': 123, 'started': 'fixture', 'effort': PROFILES[b['profile']]}

    def stopped(self, process):
        return self.dead

    def closed_attempt(self, s):
        if not self.dead or self.task(s['binding'])['status'] != 'failed':
            raise GateError('closure is not proven')
        return [{'termination': 'fixture'}]

    def api(self, op, args):
        self.calls += 1
        t = self.tasks[(args['team_name'], args['task_id'])]
        if op == 'claim-task':
            if t['version'] != args['expected_version']:
                raise GateError('native claim conflict')
            t.update(status='in_progress', claim={'owner': args['worker'], 'token': f'token-{t["version"]}',
                'leased_until': (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()})
        else:
            t.pop('claim', None)
            t['status'] = 'pending' if op == 'release-task-claim' else args['to']
        t['version'] += 1
        if self.crash:
            raise RuntimeError('simulated lost response after native success')
        return {'ok': True, 'task': copy.deepcopy(t)}


class StepTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.native = FakeNative()
        self.ledger = Ledger(self.root / 'journal', self.native)
        (self.repo / '.gitignore').write_text('__pycache__/\n.omc/\n')
        (self.repo / 'main.py').write_text('answer = 0\n')
        (self.repo / 'accept.py').write_text('from main import answer\nassert answer == 42\n')
        subprocess.run(['git', 'init', '-q', self.repo], check=True)
        subprocess.run(['git', '-C', self.repo, 'add', '.'], check=True)
        subprocess.run(['git', '-C', self.repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
                        '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture'], check=True)
        self.env = mock.patch.dict(os.environ, {'OMC_TEAM_WORKER': '', 'OMC_TEAM_LEADER_CWD': str(self.repo)})
        self.env.start()
        self.observer = observe(self.repo, journal=self.root / 'observer-journal')
        self.observer.__enter__()
        self.register()

    def tearDown(self):
        self.observer.__exit__(None, None, None)
        self.env.stop()
        self.ledger.db.close()
        self.temp.cleanup()

    def register(self, **extra):
        return self.ledger.execute('register', {'work_id': 'fix-answer', 'workspace': str(self.repo), 'scope': ['main.py'],
            'execution_mode': 'consult-first', 'attempt_limit': 2,
            'acceptance_files': ['accept.py'], 'acceptance_argv': [sys.executable, '-B', 'accept.py'],
            'brief': 'Return the requested answer', 'rollback': 'restore main.py from HEAD', 'external_effects': [], **extra})

    def call(self, op, as_worker=False, **extra):
        s = self.ledger.read('fix-answer')
        identity = f'{s["binding"]["team"]}/{s["binding"]["worker"]}' if as_worker else ''
        with mock.patch.dict(os.environ, {'OMC_TEAM_WORKER': identity}):
            return self.ledger.execute(op, {'work_id': 'fix-answer', 'revision': s['revision'], **extra})

    def claimed(self):
        self.call('bind', team='fixture', task='1', worker='worker-1', profile='omc-pair', workspace=str(self.repo))
        return self.call('claim', as_worker=True, expected_version=1)

    def request(self, kind='step_ready'):
        return self.call('request', as_worker=True, kind=kind, evidence='source and acceptance output')

    def decide(self, choice, **extra):
        s = self.ledger.read('fix-answer')
        return self.call('decide', request_id=s['request']['id'], decision=choice, reason='reviewed evidence',
                         next_action='bounded action', expected_proof='fixed acceptance', **extra)

    def ack(self):
        return self.call('ack', as_worker=True, decision_id=self.ledger.read('fix-answer')['decision']['id'])

    def ready(self):
        self.claimed()
        (self.repo / 'main.py').write_text('answer = 42\n')
        self.request()
        self.call('check')
        self.decide('finish')
        self.ack()

    def test_untrusted_registration_does_not_allocate_an_attempt(self):
        with mock.patch.object(self.native, 'preflight', side_effect=ValueError('workspace_trust_required')):
            with self.assertRaisesRegex(ValueError, 'workspace_trust_required'):
                self.register(work_id='untrusted')
        self.assertEqual([s['work_id'] for s in self.ledger.all()], ['fix-answer'])
        self.assertEqual(self.native.calls, 0)

    def test_failed_readiness_does_not_spend_binding_attempt(self):
        with mock.patch.object(self.native, 'preflight', side_effect=ValueError('process_observer_unavailable')):
            with self.assertRaisesRegex(ValueError, 'process_observer_unavailable'):
                self.call('bind', team='fixture', task='1', worker='worker-1',
                          profile='omc-pair', workspace=str(self.repo))
        state = self.ledger.read('fix-answer')
        self.assertEqual((state['phase'], state['attempt'], state['revision']), ('registered', 0, 1))

    def correction(self):
        self.claimed()
        self.request('consult')
        self.decide('hold')
        self.ack()
        self.call('fail', as_worker=True, failure_class='ambiguity', evidence='lead acceptance contradicts its brief')
        (self.repo / 'accept.py').write_text('from main import answer\nassert answer == 43\n')
        subprocess.run(['git', '-C', self.repo, 'add', 'accept.py'], check=True)
        subprocess.run(['git', '-C', self.repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
                        '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'correct check'], check=True)
        return {'baseline': subprocess.check_output(['git', '-C', self.repo, 'rev-parse', 'HEAD'], text=True).strip(),
                'reason': 'reviewed contradictory lead-owned assertion', 'rollback': 'restore original implementation'}

    def test_amendment_preserves_failure_and_consumes_normal_remaining_attempt(self):
        args = self.correction()
        old = self.ledger.read('fix-answer')
        result = self.call('amend-contract', **args)
        self.assertEqual((result['phase'], result['attempt']), ('failed', 1))
        self.assertEqual(result['failure'], old['failure'])
        self.assertEqual(result['amendments'][0]['previous_contract'], old['contract'])
        self.assertEqual(result['contract']['baseline'], args['baseline'])
        self.assertIsNone(result['decision'])
        self.call('bind', team='replacement', task='1', worker='worker-1', profile='omc-pair',
                  workspace=str(self.repo), recovery='original implementation unchanged; corrected acceptance committed')
        self.assertEqual(self.ledger.read('fix-answer')['attempt'], 2)
        with self.assertRaisesRegex(GateError, 'failed, closed attempt'):
            self.call('amend-contract', **args)

    def test_amendment_rejects_live_worker_and_stale_revision_without_mutation(self):
        args = self.correction()
        old = self.ledger.read('fix-answer')
        self.native.dead = False
        with self.assertRaisesRegex(GateError, 'closure'):
            self.call('amend-contract', **args)
        self.assertEqual(self.ledger.read('fix-answer'), old)
        with self.assertRaisesRegex(GateError, 'stale revision'):
            self.call('amend-contract', revision=old['revision'] - 1, **args)

    def test_amendment_rejects_worker_edit_or_missing_historical_head(self):
        args = self.correction()
        old = self.ledger.read('fix-answer')
        checkpoint = Path(old['checkpoint'])
        (checkpoint / 'tracked.patch').write_text('implementation changed')
        with self.assertRaisesRegex(GateError, 'independent review_work_id'):
            self.call('amend-contract', **args)
        (checkpoint / 'tracked.patch').write_bytes(b'')
        record = json.loads((checkpoint / 'record.json').read_text())
        record.pop('head')
        (checkpoint / 'record.json').write_text(json.dumps(record))
        with self.assertRaisesRegex(GateError, 'historical evidence'):
            self.call('amend-contract', **args)
        self.assertEqual(self.ledger.read('fix-answer'), old)

    def test_amendment_rejects_changed_implementation_in_new_baseline(self):
        args = self.correction()
        (self.repo / 'main.py').write_text('answer = 43\n')
        subprocess.run(['git', '-C', self.repo, 'add', 'main.py'], check=True)
        subprocess.run(['git', '-C', self.repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
                        '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'implementation'], check=True)
        args['baseline'] = subprocess.check_output(['git', '-C', self.repo, 'rev-parse', 'HEAD'], text=True).strip()
        with self.assertRaisesRegex(GateError, 'only pinned acceptance'):
            self.call('amend-contract', **args)

    def test_amendment_rejects_worker_actor_and_second_amendment(self):
        args = self.correction()
        with self.assertRaisesRegex(GateError, 'leader operation'):
            self.call('amend-contract', as_worker=True, **args)
        self.call('amend-contract', **args)
        with self.assertRaisesRegex(GateError, 'failure checkpoint differs'):
            self.call('amend-contract', **args)

    def test_amendment_rejects_unreviewed_baseline_after_authorization(self):
        self.claimed()
        self.request('consult')
        self.decide('continue')
        self.ack()
        self.call('fail', as_worker=True, failure_class='ambiguity', evidence='invalid check found after editing was authorized')
        with self.assertRaisesRegex(GateError, 'reviewed baseline differs'):
            self.call('amend-contract', baseline='unused', reason='correct check', rollback='restore')

    def test_amendment_rejects_untracked_implementation(self):
        args = self.correction()
        checkpoint = Path(self.ledger.read('fix-answer')['checkpoint'])
        (checkpoint / 'untracked').mkdir(exist_ok=True)
        (checkpoint / 'untracked/new.py').write_text('answer = 43')
        with self.assertRaisesRegex(GateError, 'independent review_work_id'):
            self.call('amend-contract', **args)

    def test_stopped_team_cannot_acquire_a_binding(self):
        with mock.patch.object(self.native, 'bindable', side_effect=GateError('team is stopped')):
            with self.assertRaisesRegex(GateError, 'stopped'):
                self.call('bind', team='fixture', task='1', worker='worker-1',
                          profile='omc-pair', workspace=str(self.repo))
        self.assertEqual(self.ledger.read('fix-answer')['attempt'], 0)

    def test_full_acceptance_completion_and_persistence(self):
        self.ready()
        self.assertEqual(self.call('complete', as_worker=True)['phase'], 'completed')
        other = Ledger(self.root / 'journal', self.native)
        self.assertEqual(other.read('fix-answer')['attempt'], 1)
        other.db.close()
        self.assertTrue(Path(self.ledger.read('fix-answer')['proof']['output']).is_file())

    def test_no_completion_without_independent_acceptance_and_ack(self):
        self.claimed()
        self.request()
        with self.assertRaisesRegex(GateError, 'independent acceptance'):
            self.decide('finish')
        with self.assertRaisesRegex(GateError, 'acknowledged'):
            self.call('complete', as_worker=True)
        with self.assertRaisesRegex(GateError, 'leader operation'):
            self.call('check', as_worker=True)

    def test_changed_tests_or_post_acceptance_edits_cannot_pass(self):
        self.ready()
        (self.repo / 'main.py').write_text('answer = 43\n')
        with self.assertRaisesRegex(GateError, 'changed after acceptance'):
            self.call('complete', as_worker=True)
        (self.repo / 'main.py').write_text('answer = 42\n')
        (self.repo / 'accept.py').write_text('pass\n')
        with self.assertRaises(GateError):
            self.call('complete', as_worker=True)

    def test_stale_revision_and_duplicate_ack(self):
        self.claimed()
        self.request('consult')
        self.decide('continue')
        s = self.ledger.read('fix-answer')
        self.ack()
        with mock.patch.dict(os.environ, {'OMC_TEAM_WORKER': 'fixture/worker-1'}):
            with self.assertRaisesRegex(GateError, 'stale revision'):
                self.ledger.execute('ack', {'work_id': 'fix-answer', 'revision': s['revision'], 'decision_id': s['decision']['id']})
        with self.assertRaisesRegex(GateError, 'duplicate'):
            self.ack()

    def test_deep_implementation_claim_needs_no_exception(self):
        self.call('bind', team='deep', task='1', worker='worker-1', profile='omc-deep', workspace=str(self.repo))
        claimed = self.call('claim', as_worker=True, expected_version=1)
        self.assertEqual(claimed['process']['effort'], 'xhigh')
        self.assertEqual(claimed['phase'], 'claimed')
        self.assertIsNone(claimed['binding']['exception_reason'])

    def test_high_to_deep_escalation_preserves_failure_and_attempts(self):
        self.call('bind', team='high', task='1', worker='worker-1', profile='omc-routine', workspace=str(self.repo))
        self.call('claim', as_worker=True, expected_version=1)
        failed = self.call('fail', as_worker=True, failure_class='reasoning', evidence='counterexample defeats current algorithm')
        retry = self.call('bind', team='deep', task='1', worker='worker-1', profile='omc-deep', workspace=str(self.repo), recovery='baseline unchanged')
        self.assertEqual(retry['attempt'], 2)
        self.assertEqual(retry['history'][0]['failure'], failed['failure'])
        self.assertEqual(self.call('claim', as_worker=True, expected_version=1)['process']['effort'], 'xhigh')

    def test_environment_failure_is_not_fixed_by_more_effort(self):
        self.call('bind', team='high', task='1', worker='worker-1', profile='omc-routine', workspace=str(self.repo))
        self.call('claim', as_worker=True, expected_version=1)
        self.call('fail', as_worker=True, failure_class='environment', evidence='dependency missing')
        with self.assertRaisesRegex(GateError, 'only reasoning failures'):
            self.call('bind', team='deep', task='1', worker='worker-1', profile='omc-deep', workspace=str(self.repo), recovery='baseline unchanged')
        with self.assertRaisesRegex(GateError, 'profile must match'):
            self.call('bind', team='review', task='1', worker='worker-1', profile='omc-review', workspace=str(self.repo), recovery='baseline unchanged')

    def test_retry_budget_survives_team_replacement(self):
        self.claimed()
        failed = self.call('fail', as_worker=True, failure_class='reasoning', evidence='wrong answer')
        self.assertTrue(Path(failed['checkpoint']).is_dir())
        self.native.dead = False
        params = dict(team='retry', task='1', worker='worker-1', profile='omc-routine', workspace=str(self.repo),
                      recovery='baseline unchanged', exception_reason='reasoning failure')
        with self.assertRaisesRegex(GateError, 'still live'):
            self.call('bind', **params)
        self.native.dead = True
        self.assertEqual(self.call('bind', **params)['attempt'], 2)
        self.call('claim', as_worker=True, expected_version=1)
        self.call('fail', as_worker=True, failure_class='reasoning', evidence='still wrong')
        with self.assertRaisesRegex(GateError, 'budget exhausted'):
            self.call('bind', **{**params, 'team': 'third'})
        with self.assertRaisesRegex(GateError, 'overlaps'):
            self.register(work_id='new-id-does-not-reset-budget')

    def test_failed_team_does_not_block_disjoint_teams_or_share_claim_authority(self):
        self.claimed()
        failed = self.call('fail', as_worker=True, failure_class='ambiguity', evidence='preserve the broken contract')
        for suffix in ('b', 'c'):
            workspace = self.root / ('worktree-' + suffix)
            subprocess.run(['git', '-C', self.repo, 'worktree', 'add', '--detach', '-q', workspace, 'HEAD'], check=True)
            work_id, team = 'independent-' + suffix, 'team-' + suffix
            step = self.register(work_id=work_id, workspace=str(workspace), scope=[suffix + '.py'])
            step = self.ledger.execute('bind', {'work_id': work_id, 'revision': step['revision'],
                'team': team, 'task': '1', 'worker': 'worker-1', 'profile': 'omc-pair', 'workspace': str(workspace)})
            with mock.patch.dict(os.environ, {'OMC_TEAM_WORKER': team + '/worker-1'}):
                step = self.ledger.execute('claim', {'work_id': work_id, 'revision': step['revision'], 'expected_version': 1})
            self.assertEqual((step['phase'], step['attempt']), ('claimed', 1))
            with self.assertRaisesRegex(GateError, 'overlaps'):
                self.register(work_id='overlap-' + suffix, workspace=str(workspace), scope=['main.py'])
        self.assertEqual(self.ledger.read('fix-answer'), failed)
        before = self.ledger.read('independent-c')
        with mock.patch.dict(os.environ, {'OMC_TEAM_WORKER': 'team-b/worker-1'}):
            with self.assertRaises(GateError):
                self.ledger.execute('request', {'work_id': 'independent-c', 'revision': before['revision'],
                    'kind': 'consult', 'evidence': 'wrong team, same worker name'})
        self.assertEqual(self.ledger.read('independent-c'), before)

    def test_same_claim_retry_consumes_budget(self):
        self.claimed()
        for attempt in (1, 2):
            self.request()
            result = self.call('check')
            self.assertFalse(result['proof']['ok'])
            with self.assertRaises(GateError):
                self.decide('continue')
            if attempt == 1:
                self.decide('revise', failure_class='reasoning', recovery='baseline unchanged')
                self.ack()
            else:
                with self.assertRaisesRegex(GateError, 'budget exhausted'):
                    self.decide('revise', failure_class='reasoning', recovery='baseline unchanged')

    def test_native_success_lost_response_reconciles_without_duplicate_dispatch(self):
        self.call('bind', team='fixture', task='1', worker='worker-1', profile='omc-pair', workspace=str(self.repo))
        self.native.crash = True
        with self.assertRaises(RuntimeError):
            self.call('claim', as_worker=True, expected_version=1)
        self.assertIsNotNone(self.ledger.read('fix-answer')['pending'])
        with self.assertRaisesRegex(GateError, 'still live'):
            self.call('reconcile')
        with mock.patch('pair_runtime.process_identity', return_value=None):
            self.assertEqual(self.call('reconcile')['phase'], 'claimed')
        self.assertEqual(self.native.calls, 1)

    def test_rejected_native_claim_reconciles_to_retryable_binding(self):
        self.call('bind', team='fixture', task='1', worker='worker-1', profile='omc-pair', workspace=str(self.repo))
        with self.assertRaises(GateError):
            self.call('claim', as_worker=True, expected_version=99)
        with mock.patch('pair_runtime.process_identity', return_value=None):
            self.assertEqual(self.call('reconcile')['phase'], 'bound')
        self.assertEqual(self.call('claim', as_worker=True, expected_version=1)['phase'], 'claimed')

    def test_released_claim_does_not_reuse_old_decision(self):
        self.claimed()
        self.request('consult')
        self.decide('continue')
        old = self.ledger.read('fix-answer')['decision']['id']
        self.ack()
        self.call('release', as_worker=True)
        self.call('claim', as_worker=True, expected_version=3)
        self.assertEqual(self.ledger.read('fix-answer')['attempt'], 1)
        with self.assertRaises(GateError):
            self.call('ack', as_worker=True, decision_id=old)

    def test_expired_claim_cannot_advance(self):
        self.claimed()
        self.native.tasks[('fixture', '1')]['claim']['leased_until'] = '2000-01-01T00:00:00Z'
        with self.assertRaisesRegex(GateError, 'expired'):
            self.request()

    def test_unbound_native_claim_is_blocked(self):
        with self.assertRaisesRegex(GateError, 'register/bind'):
            self.ledger.gate_native('claim-task', {'team_name': 'unknown', 'task_id': '1'})

    def test_scope_escape_is_rejected(self):
        self.claimed()
        (self.repo / 'unrelated.py').write_text('oops\n')
        self.request()
        with self.assertRaisesRegex(GateError, 'exceed registered scope'):
            self.call('check')

    def test_effective_effort_comes_from_codex_child_not_launch_shell(self):
        native = Native(self.repo)
        team = self.root / 'team'
        directory = team / 'workers/worker-1/launch-attempts'
        (directory / 'attempt-one').mkdir(parents=True)
        (directory / 'current.json').write_text(json.dumps({'attempt_id':'attempt-one'}))
        (directory / 'attempt-one/provider-started.json').write_text(json.dumps({'pid':100}))
        binding = {'team':'fixture','worker':'worker-1','profile':'omc-pair'}
        rows = [{'pid':100,'started':'shell','argv':['/bin/sh','launch.sh','codex']},
                {'pid':101,'started':'worker','argv':['/pinned/codex','-c','model_reasoning_effort="medium"']}]
        with mock.patch.object(native, 'team_root', return_value=team), mock.patch('pair_runtime.sys.platform','darwin'), mock.patch('pair_runtime.run') as probe:
            probe.return_value.stdout = json.dumps(rows)
            actual = native.process(binding)
            self.assertEqual((actual['pid'],actual['supervisor_pid'],actual['effort']), (101,100,'medium'))
            rows[1]['argv'][-1] = 'model_reasoning_effort="high"'
            probe.return_value.stdout = json.dumps(rows)
            with self.assertRaisesRegex(GateError, 'mismatched'): native.process(binding)

    def test_native_retired_startup_without_current_pointer(self):
        native = Native(self.repo)
        team = self.root / 'team'
        directory = team / 'workers/worker-1/launch-attempts'
        attempt = directory / 'attempt-one'
        attempt.mkdir(parents=True)
        binding = {'team':'fixture','worker':'worker-1'}
        (attempt / 'decision.json.retired').write_text(json.dumps({
            'attempt_id':'attempt-one','team_name':'fixture','worker_name':'worker-1'}))
        (attempt / 'provider-started.json').write_text(json.dumps({'pid':123}))
        (attempt / 'provider-started.json.terminal').write_text(json.dumps({
            'attempt_id':'attempt-one','pid':123,'cleanup_verified':True}))
        with mock.patch.object(native, 'team_root', return_value=team), mock.patch('pair_runtime.process_identity', return_value=None):
            self.assertEqual(native.startup_failure(binding)['launch_attempt'], 'attempt-one')
            (directory / 'attempt-two').mkdir()
            with self.assertRaisesRegex(GateError, 'ambiguous'):
                native.startup_failure(binding)

    def test_startup_failure_accepts_exact_forced_termination_receipt(self):
        native = Native(self.repo)
        team = self.root / 'team'
        directory = team / 'workers/worker-1/launch-attempts'
        attempt = directory / 'attempt-one'
        attempt.mkdir(parents=True)
        (directory / 'current.json').write_text(json.dumps({'attempt_id': 'attempt-one'}))
        started = {'attempt_id': 'attempt-one', 'pid': 123, 'process_start_identity': '1',
                   'nonce': 'owned', 'team_name': 'fixture', 'worker_name': 'worker-1'}
        (attempt / 'provider-started.json').write_text(json.dumps(started))
        proof = {**started, 'kind': 'worker_launch_termination_complete', 'cleanup_verified': True}
        target = attempt / 'provider-started.json.termination-complete'
        target.write_text(json.dumps(proof))
        with mock.patch.object(native, 'team_root', return_value=team), \
             mock.patch('pair_runtime.process_identity', return_value=None):
            self.assertEqual(native.startup_failure({'team': 'fixture', 'worker': 'worker-1'})['launch_attempt'], 'attempt-one')
            target.write_text(json.dumps({**proof, 'nonce': 'foreign'}))
            with self.assertRaisesRegex(GateError, 'not proven'):
                native.startup_failure({'team': 'fixture', 'worker': 'worker-1'})

    def test_missing_startup_evidence_has_actionable_hold_not_ledger_reset(self):
        native = Native(self.repo)
        with mock.patch.object(native, 'team_root', return_value=self.root/'missing-team'):
            with self.assertRaisesRegex(GateError, 'do not rename/reset'):
                native.startup_failure({'team':'fixture','worker':'worker-1'})

    def test_failed_startup_can_close_without_fabricating_a_claim(self):
        self.call('bind', team='fixture', task='1', worker='worker-1', profile='omc-pair', workspace=str(self.repo))
        with mock.patch.object(self.native, 'startup_failure', create=True, side_effect=GateError('termination is not proven')):
            with self.assertRaisesRegex(GateError, 'not proven'):
                self.call('startup-failed', evidence='startup timeout')
        with mock.patch.object(self.native, 'startup_failure', create=True, return_value={'pid':123,'started':'terminal','effort':None}):
            result = self.call('startup-failed', evidence='native terminal proof')
        self.assertEqual(result['phase'], 'failed')
        self.assertEqual(self.native.calls, 0)
        self.assertTrue(result['failure']['before_claim'])
        self.assertEqual(self.native.task(result['binding'])['status'], 'pending')
        self.assertEqual(self.call('bind', team='retry', task='1', worker='worker-1', profile='omc-pair', workspace=str(self.repo), recovery='baseline untouched')['attempt'], 2)

    def test_native_generated_overlay_is_pinned_not_silently_ignored(self):
        native = Native(self.repo)
        directory = self.root / 'native/workers/worker-1'
        directory.mkdir(parents=True)
        overlay = '# Team Worker Protocol\nfixture only\n'
        (self.repo / 'AGENTS.md').write_text(overlay)
        (directory / 'worktree-root-agents.json').write_text(json.dumps({'worktreePath':str(self.repo), 'installedContent':overlay}))
        self.native.scaffolding = native.scaffolding
        with mock.patch.object(native, 'team_root', return_value=self.root / 'native'):
            self.claimed()
        (self.repo / 'main.py').write_text('answer = 42\n')
        self.request()
        self.assertTrue(self.call('check')['proof']['ok'])
        (self.repo / 'AGENTS.md').write_text('unapproved edit\n')
        with self.assertRaisesRegex(GateError, 'scaffolding changed'):
            self.decide('finish')

    def test_competing_requests_commit_only_one_revision(self):
        from concurrent.futures import ThreadPoolExecutor
        state = self.claimed()
        def request():
            ledger = Ledger(self.root / 'journal', self.native)
            try:
                ledger.execute('request', {'work_id':'fix-answer','revision':state['revision'],'kind':'consult','evidence':'orientation'})
                return 'saved'
            except GateError as error:
                return str(error)
            finally:
                ledger.db.close()
        with mock.patch.dict(os.environ, {'OMC_TEAM_WORKER':'fixture/worker-1'}), ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: request(), range(2)))
        self.assertEqual(outcomes.count('saved'), 1)
        self.assertTrue(any('stale revision' in v for v in outcomes))

    def test_real_native_claim_and_completion(self):
        manifest = Path.home() / '.local/share/omc-pair/candidate.json'
        if not manifest.exists():
            self.skipTest('requires built OMC candidate')
        native = Native(self.repo, Path(json.loads(manifest.read_text())['root']))
        team = native.team_root('fixture')
        (team / 'tasks').mkdir(parents=True, exist_ok=True)
        (team / 'config.json').write_text(json.dumps({'name': 'fixture', 'task': 'bounded fixture', 'agent_type': 'codex',
            'worker_count': 1, 'max_workers': 20, 'tmux_session': 'pair-test-fixture',
            'workers': [{'name': 'worker-1', 'index': 1, 'role': 'executor', 'assigned_tasks': []}],
            'created_at': datetime.now(timezone.utc).isoformat(), 'next_task_id': 1}))
        created = native.api('create-task', {'team_name': 'fixture', 'subject': 'answer', 'description': 'Fix answer',
            'delegation': {'mode': 'auto', 'required_parallel_probe': True, 'skip_allowed_reason_required': True}})
        self.assertEqual(created['task']['id'], '1')
        self.ledger.native = native
        with mock.patch.object(native, 'process', return_value={'pid': 123, 'started': 'fixture', 'effort': 'medium'}), \
             mock.patch('pair_runtime.require_workspace_trust', return_value={'codex_trust': 'trusted'}):
            self.ready()
            result = self.call('complete', as_worker=True)
        self.assertEqual(result['phase'], 'completed')
        self.assertEqual(native.task(result['binding'])['status'], 'completed')
        self.assertEqual(native.task(result['binding'])['delegation_compliance']['status'], 'skipped')


class ClosedAttemptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.live = self.root / 'team/fixture'
        self.archive = self.root / 'team-archive/fixture-timestamp'
        self.native = Native(self.root)
        self.step = {'work_id': 'fix-answer', 'attempt': 1, 'checkpoint': '/saved/checkpoint',
                     'binding': {'team': 'fixture', 'task': '1', 'worker': 'worker-1'},
                     'process': {'pid': 123, 'started': 'old', 'supervisor_pid': 124, 'launch_attempt': 'launch-1'}}
        self.receipt = {'attempt_id': 'launch-1', 'nonce': 'nonce-1', 'team_name': 'fixture',
                        'worker_name': 'worker-1', 'pid': 124, 'process_start_identity': 'old-supervisor'}
        self.relative = 'workers/worker-1/launch-attempts/launch-1/provider-started.json'
        self.put('archived.json', {'team': 'fixture', 'source': str(self.live)})
        self.put('config.json', {'lifecycle_state': 'stopped'})
        self.put('tasks/task-1.json', {'id': '1', 'owner': 'worker-1', 'status': 'failed',
                 'error': json.dumps({'work_id': 'fix-answer', 'attempt': 1, 'evidence': '/saved/checkpoint'})})
        self.put(self.relative, self.receipt)
        self.put(self.relative + '.termination-complete', {**self.receipt, 'cleanup_verified': True})
        for patcher in (mock.patch.object(self.native, 'team_root', return_value=self.live),
                        mock.patch('pair_runtime.process_identity', return_value=None)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def put(self, path, value):
        target = self.archive / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(value))

    def test_archived_exact_launch_closure_is_accepted_read_only(self):
        before = {str(p): p.read_bytes() for p in self.archive.rglob('*') if p.is_file()}
        proof = self.native.closed_attempt(self.step)
        self.assertEqual(proof[0]['root'], str(self.archive))
        self.assertEqual(before, {str(p): p.read_bytes() for p in self.archive.rglob('*') if p.is_file()})

    def test_wrong_launch_or_unverified_termination_is_rejected(self):
        for extra in ({'nonce': 'different'}, {'cleanup_verified': False}):
            self.put(self.relative + '.termination-complete', {**self.receipt, 'cleanup_verified': True, **extra})
            with self.assertRaisesRegex(GateError, 'termination'):
                self.native.closed_attempt(self.step)

    def test_live_team_cannot_fall_back_to_old_archive(self):
        self.live.mkdir(parents=True)
        (self.live / 'config.json').write_text('{"lifecycle_state":"running"}')
        (self.live / 'tasks').mkdir()
        (self.live / 'tasks/task-1.json').write_text((self.archive / 'tasks/task-1.json').read_text())
        with self.assertRaisesRegex(GateError, 'shutdown'):
            self.native.closed_attempt(self.step)

    def test_claim_or_foreign_archive_is_rejected(self):
        task = json.loads((self.archive / 'tasks/task-1.json').read_text())
        self.put('tasks/task-1.json', {**task, 'claim': {'owner': 'worker-1'}})
        with self.assertRaisesRegex(GateError, 'claim'):
            self.native.closed_attempt(self.step)
        self.put('tasks/task-1.json', task)
        self.put('archived.json', {'team': 'fixture', 'source': '/another/team/fixture'})
        with self.assertRaisesRegex(GateError, 'different team'):
            self.native.closed_attempt(self.step)


if __name__ == '__main__':
    unittest.main()
