"""Execution authority and recoverable test defects without erasing failed work."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest import mock

from pair_runtime import GateError, Ledger
import test_step_runtime as fixture


class MandateTests(unittest.TestCase):
    tearDown = fixture.StepTests.tearDown
    register = fixture.StepTests.register

    def setUp(self):
        fixture.StepTests.setUp(self)
        self.ledger.db.close()
        self.ledger = Ledger(self.root / 'mandates', self.native)
        (self.repo / 'accept.py').write_text("from main import answer\nfrom pathlib import Path\nassert answer == 42\nassert 'answer = 42' not in Path('main.py').read_text(), 'bad textual acceptance'\n")
        self.commit(self.repo)
        self.native.process = lambda b: {'pid': 123 if b['team'] == 'implementation' else 456,
            'started': b['team'], 'effort': 'xhigh' if b['profile'] == 'omc-review' else 'medium'}
        self.registration = {'work_id': 'work', 'workspace': str(self.repo), 'scope': ['main.py'],
            'acceptance_files': ['accept.py'], 'acceptance_argv': [sys.executable, '-B', 'accept.py'],
            'brief': 'Return 42', 'rollback': 'restore implementation from baseline', 'external_effects': []}
        self.ledger.register(self.registration)

    def commit(self, root):
        subprocess.run(['git', '-C', root, 'add', '.'], check=True)
        subprocess.run(['git', '-C', root, '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
            '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture'], check=True)
        return subprocess.check_output(['git', '-C', root, 'rev-parse', 'HEAD'], text=True).strip()

    def call(self, op, as_worker=False, work_id='work', **args):
        s = self.ledger.read(work_id)
        identity = f"{s['binding']['team']}/{s['binding']['worker']}" if as_worker else ''
        with mock.patch.dict(os.environ, {'OMC_TEAM_WORKER': identity}):
            return self.ledger.execute(op, {'work_id': work_id, 'revision': s['revision'], **args})

    def bind(self, work_id='work', team='implementation', workspace=None, **args):
        s = self.ledger.read(work_id)
        return self.call('bind', work_id=work_id, team=team, task='1', worker='worker-1',
            profile='omc-review' if s['contract']['kind'] == 'review' else 'omc-pair',
            workspace=str(workspace or self.repo), **args)

    def decide(self, choice, work_id='work', **args):
        s = self.ledger.read(work_id)
        return self.call('decide', work_id=work_id, request_id=s['request']['id'], decision=choice,
            reason='concrete evidence', next_action='execute the assignment', expected_proof='actual result', **args)

    def ack(self, work_id='work'):
        return self.call('ack', as_worker=True, work_id=work_id, decision_id=self.ledger.read(work_id)['decision']['id'])

    def test_dispatch_grants_execution_but_reclaim_does_not_reuse_old_authority(self):
        self.bind()
        s = self.call('claim', as_worker=True, expected_version=1)
        self.assertEqual(s['phase'], 'working')
        self.assertIsNone(s['decision'])
        self.call('release', as_worker=True)
        native = self.native.tasks[('implementation', '1')]
        s = self.call('claim', as_worker=True, expected_version=native['version'])
        self.assertEqual(s['phase'], 'claimed')

    def test_explicit_limits_apply_and_default_does_not_dead_end_after_two(self):
        self.bind(); self.call('claim', as_worker=True, expected_version=1)
        for attempt in range(2, 5):
            self.call('request', as_worker=True, kind='consult', evidence='new experiment, measured result')
            self.decide('revise', failure_class='reasoning', recovery='retain evidence and try a different approach')
            self.assertEqual(self.ack()['attempt'], attempt)
        state = self.ledger.read('work')
        state['contract']['attempt_limit'] = 4
        self.ledger.save(state, 'fixture-explicit-budget')
        self.call('request', as_worker=True, kind='consult', evidence='budget reached')
        before = self.ledger.read('work')
        with self.assertRaisesRegex(GateError, 'budget exhausted'):
            self.decide('revise', failure_class='reasoning', recovery='cannot exceed explicit cap')
        self.assertEqual(self.ledger.read('work'), before)

    def test_old_records_keep_consultation_and_two_attempt_limit(self):
        state = self.ledger.read('work')
        for key in ('execution_mode', 'attempt_limit'): state['contract'].pop(key)
        self.ledger.save(state, 'fixture-old-format')
        self.bind(); self.assertEqual(self.call('claim', as_worker=True, expected_version=1)['phase'], 'claimed')
        self.call('request', as_worker=True, kind='consult', evidence='first retry')
        self.decide('revise', failure_class='reasoning', recovery='historical trial'); self.ack()
        self.call('request', as_worker=True, kind='consult', evidence='third attempt')
        with self.assertRaisesRegex(GateError, 'budget exhausted'):
            self.decide('revise', failure_class='reasoning', recovery='still forbidden')

    def correction(self, verdict='approved', same_team=False):
        self.bind(); self.call('claim', as_worker=True, expected_version=1)
        (self.repo / 'main.py').write_text('answer = 42\n')
        self.call('request', as_worker=True, kind='step_ready', evidence='valid implementation')
        self.assertFalse(self.call('check')['proof']['ok'])
        failed = self.call('fail', as_worker=True, failure_class='ambiguity', evidence='textual false positive')
        corrected = self.root / 'correction'
        subprocess.run(['git', '-C', self.repo, 'worktree', 'add', '--detach', '-q', corrected, failed['contract']['baseline']], check=True)
        (corrected / 'accept.py').write_text('from main import answer\nassert answer == 42\n')
        sha = self.commit(corrected)
        self.ledger.register({'work_id': 'judge', 'kind': 'review', 'workspace': str(corrected), 'reviewed_commit': sha,
            'brief': 'Review the false-positive correction and its counterexamples', 'rollback': 'read only', 'external_effects': []})
        team = 'implementation' if same_team else 'independent-review'
        # Reusing the exact native task is itself forbidden; use a separate review team in normal cases.
        self.bind(work_id='judge', team='independent-review', workspace=corrected)
        self.call('claim', as_worker=True, work_id='judge', expected_version=1)
        result = {'kind': 'omc-code-review', 'reviewedCommit': sha, 'verdict': verdict,
                  'summary': 'Original rejects valid source text; corrected assertion still rejects answer 0.'}
        self.call('request', as_worker=True, work_id='judge', kind='step_ready', evidence='synthetic counterexample', result=result)
        self.call('check', work_id='judge'); self.decide('finish', work_id='judge'); self.ack('judge')
        self.call('complete', as_worker=True, work_id='judge')
        if same_team:
            review = self.ledger.read('judge'); review['binding']['team'] = team
            self.ledger.save(review, 'fixture-invalid-independent-identity')
        return failed, corrected, {'workspace': str(corrected), 'baseline': sha, 'review_work_id': 'judge',
            'reason': 'remove false positive, preserve behavioral requirement', 'evidence': 'valid answer 42 rejected solely by source text',
            'rollback': 'retain original patch and contract'}

    def test_correct_bad_acceptance_after_implementation_and_complete_retained_work(self):
        failed, corrected, args = self.correction()
        checkpoint = Path(failed['checkpoint'])
        patch = (checkpoint / 'tracked.patch').read_bytes()
        state = self.call('amend-contract', **args)
        self.assertEqual(state['attempt'], 1)
        self.assertEqual(state['phase'], 'failed')
        self.assertEqual(state['amendments'][0]['previous_contract'], failed['contract'])
        self.assertEqual((checkpoint / 'tracked.patch').read_bytes(), patch)
        self.assertEqual((self.repo / 'main.py').read_text(), 'answer = 42\n')
        snapshot = Path(state['contract']['tripwire']['snapshot'])
        self.assertEqual((snapshot / 'inputs/accept.py').read_bytes(), (corrected / 'accept.py').read_bytes())
        # The corrected check still fails the old broken implementation.
        self.assertNotEqual(subprocess.run([sys.executable, '-B', 'accept.py'], cwd=corrected, capture_output=True).returncode, 0)
        self.bind(team='replacement', workspace=corrected, recovery='carry the saved implementation patch')
        self.call('claim', as_worker=True, expected_version=1)
        subprocess.run(['git', '-C', corrected, 'apply', '-'], input=patch, check=True)
        self.call('request', as_worker=True, kind='step_ready', evidence='retained implementation on corrected baseline')
        self.assertTrue(self.call('check')['proof']['ok'])
        self.decide('finish'); self.ack()
        final = self.call('complete', as_worker=True)
        self.assertEqual((final['phase'], final['attempt']), ('completed', 2))

    def test_rejected_or_nonindependent_correction_cannot_change_contract(self):
        failed, _, args = self.correction(verdict='rejected')
        with self.assertRaisesRegex(GateError, 'did not approve'):
            self.call('amend-contract', **args)
        self.assertEqual(self.ledger.read('work'), failed)

    def test_review_from_same_team_is_not_independent(self):
        failed, _, args = self.correction(same_team=True)
        with self.assertRaisesRegex(GateError, 'independent reviewer'):
            self.call('amend-contract', **args)
        self.assertEqual(self.ledger.read('work'), failed)

    def test_changed_review_verdict_cannot_authorize_correction(self):
        failed, _, args = self.correction()
        review = self.ledger.read('judge'); review['review_result']['summary'] = 'tampered'
        self.ledger.save(review, 'fixture-tampered-review')
        with self.assertRaisesRegex(GateError, 'verdict changed'):
            self.call('amend-contract', **args)
        self.assertEqual(self.ledger.read('work'), failed)

    def test_review_of_another_commit_cannot_authorize_correction(self):
        failed, _, args = self.correction()
        review = self.ledger.read('judge')
        review['contract']['reviewed_commit'] = failed['contract']['baseline']
        self.ledger.save(review, 'fixture-review-of-wrong-commit')
        with self.assertRaisesRegex(GateError, 'exact corrected baseline'):
            self.call('amend-contract', **args)
        self.assertEqual(self.ledger.read('work'), failed)

    def test_authorized_work_requires_independent_review_even_without_source_edits(self):
        self.bind(); self.call('claim', as_worker=True, expected_version=1)
        self.call('fail', as_worker=True, failure_class='ambiguity', evidence='contradictory acceptance found during orientation')
        corrected = self.root / 'correction'
        baseline = self.ledger.read('work')['contract']['baseline']
        subprocess.run(['git', '-C', self.repo, 'worktree', 'add', '--detach', '-q', corrected, baseline], check=True)
        (corrected / 'accept.py').write_text('from main import answer\nassert answer == 42\n')
        sha = self.commit(corrected)
        before = self.ledger.read('work')
        with self.assertRaisesRegex(GateError, 'independent review_work_id'):
            self.call('amend-contract', workspace=str(corrected), baseline=sha, reason='false positive', rollback='preserve')
        self.assertEqual(self.ledger.read('work'), before)
