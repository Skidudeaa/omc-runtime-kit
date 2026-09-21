"""Read-only review uses the durable lifecycle without fake implementation tests."""
import copy
import json
import subprocess
from unittest import mock

from pair_runtime import GateError, Ledger
import test_step_runtime
import unittest


class ReviewTests(unittest.TestCase):
    tearDown = test_step_runtime.StepTests.tearDown
    call = test_step_runtime.StepTests.call
    decide = test_step_runtime.StepTests.decide
    ack = test_step_runtime.StepTests.ack
    register = test_step_runtime.StepTests.register

    def setUp(self):
        test_step_runtime.StepTests.setUp(self)
        self.ledger.db.close()
        self.ledger = Ledger(self.root / 'review-journal', self.native)
        self.commit = subprocess.check_output(['git', '-C', self.repo, 'rev-parse', 'HEAD'], text=True).strip()
        self.ledger.register({'work_id': 'fix-answer', 'kind': 'review', 'workspace': str(self.repo),
            'reviewed_commit': self.commit, 'brief': 'Review exact commit', 'rollback': 'Read only', 'external_effects': []})
        self.result = {'kind': 'omc-code-review', 'reviewedCommit': self.commit, 'verdict': 'approved', 'summary': 'Independent review findings.'}

    def ready(self, verdict='approved'):
        self.call('bind', team='review', task='1', worker='worker-1', profile='omc-review', workspace=str(self.repo))
        self.call('claim', as_worker=True, expected_version=1)
        self.result['verdict'] = verdict
        self.call('request', as_worker=True, kind='step_ready', evidence='Reviewed diff', result=self.result)
        return self.call('check')

    def test_review_needs_no_fake_acceptance_and_preserves_exact_native_result(self):
        state = self.ready()
        self.assertTrue(state['proof']['ok'])
        self.decide('finish'); self.ack()
        with mock.patch.object(self.native, 'api', wraps=self.native.api) as api:
            self.assertEqual(self.call('complete', as_worker=True)['phase'], 'completed')
        payload = api.call_args.args[1]['result']
        self.assertEqual(json.loads(payload), self.result)
        self.assertNotIn('\nVerification:', payload)

    def test_rejected_review_can_complete_without_becoming_approval(self):
        self.ready('rejected'); self.decide('finish'); self.ack()
        with mock.patch.object(self.native, 'api', wraps=self.native.api) as api:
            self.call('complete', as_worker=True)
        self.assertEqual(json.loads(api.call_args.args[1]['result'])['verdict'], 'rejected')

    def test_readonly_changes_and_wrong_profile_are_rejected(self):
        with self.assertRaisesRegex(GateError, 'profile must match'):
            self.call('bind', team='review', task='1', worker='worker-1', profile='omc-pair', workspace=str(self.repo))
        self.ready()
        (self.repo / 'main.py').write_text('edited by reviewer')
        with self.assertRaisesRegex(GateError, 'exceed registered scope'):
            self.decide('finish')

    def test_verdict_change_after_check_cannot_complete(self):
        self.ready(); self.decide('finish'); self.ack()
        state = self.ledger.read('fix-answer'); state['review_result']['verdict'] = 'rejected'; self.ledger.save(state, 'simulate-tamper')
        with self.assertRaisesRegex(GateError, 'verdict changed'):
            self.call('complete', as_worker=True)

    def test_wrong_commit_or_prose_does_not_count_as_review(self):
        self.call('bind', team='review', task='1', worker='worker-1', profile='omc-review', workspace=str(self.repo))
        self.call('claim', as_worker=True, expected_version=1)
        for result in ['looks good', {**self.result, 'reviewedCommit': '0' * 40}, {**self.result, 'extra': 'unowned'}]:
            with self.assertRaises(GateError):
                self.call('request', as_worker=True, kind='step_ready', evidence='review', result=result)

    def test_review_cannot_commit_even_an_empty_tree_change(self):
        self.ready()
        subprocess.run(['git', '-C', self.repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
            '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-qm', 'reviewer commit'],check=True)
        with self.assertRaisesRegex(GateError, 'review commit changed'):
            self.decide('finish')
