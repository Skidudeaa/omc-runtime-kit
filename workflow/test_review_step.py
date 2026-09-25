"""Read-only review uses the durable lifecycle without fake implementation tests."""
import copy
import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pair_runtime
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

    def abide(self, stdout, returncode):
        """Commit a change on the fixture and install a fake Abide CLI that prints stdout."""
        (self.repo / 'main.py').write_text('try:\n    answer = 42\nexcept Exception:\n    pass\n')
        subprocess.run(['git', '-C', self.repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
            '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false', 'commit', '-qam', 'change'], check=True)
        cli = self.root / 'abide' / 'dist'
        cli.mkdir(parents=True)
        (cli / 'bin.js').write_text(f'import sys\nprint({stdout!r})\nsys.exit({returncode})\n')
        home = self.root / 'home'
        (home / '.abide').mkdir(parents=True)
        (home / '.abide' / 'global.json').write_text(json.dumps({'rules': [
            {'id': 'no-swallowed-errors', 'text': 'Banned slop: try/except that swallows errors.', 'source': {'path': '~/.claude/CLAUDE.md', 'line': 81}}]}))
        patches = [mock.patch.object(pair_runtime.codex_cage, 'abide_install', return_value=(Path(sys.executable), cli / 'abide-hook.js')),
                   mock.patch('pathlib.Path.home', return_value=home)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return subprocess.check_output(['git', '-C', self.repo, 'rev-parse', 'HEAD'], text=True).strip()

    def register_review(self, commit, **extra):
        return self.ledger.register({'work_id': 'abide-review', 'kind': 'review', 'workspace': str(self.repo),
            'reviewed_commit': commit, 'brief': 'Review exact commit', 'rollback': 'Read only', 'external_effects': [], **extra})

    def test_opted_in_review_records_abide_findings_for_reviewer(self):
        verdicts = [{'ruleId': 'no-swallowed-errors', 'probability': 0.99, 'band': 'act'},
                    {'ruleId': 'no-profanity', 'probability': 0.02, 'band': 'clear'}]
        commit = self.abide(json.dumps({'root': '/r', 'spendUsd': 0.001, 'all': False, 'sections': [
            {'phase': 'edit', 'files': ['main.py'], 'modelRules': 2, 'calls': 1, 'latencyMs': 300, 'verdicts': verdicts}]}), 1)
        with self.assertRaisesRegex(GateError, 'review_base must be the full SHA'):
            self.register_review(commit)
        state = self.register_review(commit, review_base=self.commit)
        report = json.loads(Path(state['contract']['abide_report']).read_text())
        self.assertEqual(report['base'], self.commit)
        self.assertEqual(report['findings'], [{'phase': 'edit', 'files': ['main.py'], 'rule': 'no-swallowed-errors',
            'band': 'act', 'probability': 0.99, 'text': 'Banned slop: try/except that swallows errors.',
            'source': {'path': '~/.claude/CLAUDE.md', 'line': 81}}])

    def test_abide_failure_is_recorded_not_hidden(self):
        commit = self.abide('No API key found.', 2)
        state = self.register_review(commit, review_base=self.commit)
        report = json.loads(Path(state['contract']['abide_report']).read_text())
        self.assertEqual(report['error'], 'No API key found.')
        self.assertNotIn('findings', report)

    def test_review_base_must_be_an_ancestor(self):
        commit = self.abide('{}', 0)
        orphan = subprocess.check_output(['git', '-C', self.repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
            'commit-tree', 'HEAD^{tree}', '-m', 'unrelated'], text=True).strip()
        with self.assertRaisesRegex(GateError, 'ancestor'):
            self.register_review(commit, review_base=orphan)
