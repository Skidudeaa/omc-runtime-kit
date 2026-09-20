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

from pair_runtime import GateError, Ledger, Native, process_identity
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
        return {'pid': 123, 'started': 'fixture', 'effort': 'medium' if b['profile'] == 'omc-pair' else 'high'}

    def stopped(self, process):
        return self.dead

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


if __name__ == '__main__':
    unittest.main()
