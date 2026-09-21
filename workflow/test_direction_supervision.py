"""Exercise direction notices against real ledger events, without changing ownership."""
import copy
import json
from datetime import datetime, timezone
from unittest import mock
import unittest

from pair_runtime import GateError, Ledger
import test_step_runtime as fixture
import throttle


class DirectionTests(unittest.TestCase):
    register = fixture.StepTests.register
    call = fixture.StepTests.call
    claimed = fixture.StepTests.claimed
    request = fixture.StepTests.request
    decide = fixture.StepTests.decide
    ack = fixture.StepTests.ack
    tearDown = fixture.StepTests.tearDown

    def setUp(self):
        fixture.StepTests.setUp(self)
        self.ledger.db.close()
        (self.root / 'journal').rename(self.root / 'pair-ledger')
        self.ledger = Ledger(self.root / 'pair-ledger', self.native)
        self.team = self.root / 'team/fixture'
        (self.team / 'tasks').mkdir(parents=True)
        (self.team / 'config.json').write_text(json.dumps({'name': 'fixture', 'workers': []}))
        self.claimed()
        self.request('consult'); self.decide('continue'); self.ack()
        self.sync_task()

    def sync_task(self):
        task = self.native.tasks[('fixture', '1')]
        (self.team / 'tasks/task-1.json').write_text(json.dumps(task))

    def notices(self):
        return [f for f in throttle.evaluate(self.team, datetime.now(timezone.utc)) if f.kind == 'direction_review']

    def reports(self, values):
        for value in values:
            self.call('progress', as_worker=True, evidence=value)

    def test_repeated_busy_reports_surface_with_objective_without_stopping_worker(self):
        self.reports(['Inspecting the same parser branch'] * 3)
        before = self.ledger.read('fix-answer')
        notices = self.notices()
        self.assertEqual(len(notices), 1)
        notice = notices[0]
        self.assertEqual(notice.recipient, 'leader-fixed')
        self.assertEqual(notice.detail['objective'], before['contract']['brief'])
        self.assertEqual(notice.detail['signals'][0]['reason'], 'repeated_worker_report')
        self.assertEqual(len(notice.detail['signals'][0]['revisions']), 3)
        self.assertFalse(json.loads(throttle.render(notice))['automatic_pause'])
        self.assertEqual(before, self.ledger.read('fix-answer'))
        self.assertEqual(before['phase'], 'working')

    def test_new_evidence_and_long_elapsed_time_do_not_establish_drift(self):
        self.reports(['Ruled out decoder loss with captured bytes', 'Found duplicate ack before durable write',
                      'Reproduced loss only when spill storage fails'])
        steps = throttle.ledger_steps(self.team)
        steps[0]['updated_at'] = '2000-01-01T00:00:00+00:00'
        findings = throttle.evaluate_steps(self.team, datetime.now(timezone.utc), steps)
        self.assertNotIn('direction_review', [f.kind for f in findings])

    def test_lead_repeated_instructions_are_scrutinized(self):
        for _ in range(2):
            self.request('consult'); self.decide('continue'); self.ack()
        notice = self.notices()[0]
        self.assertEqual(notice.detail['signals'][0]['reason'], 'repeated_lead_direction')
        self.assertTrue(any(e['operation'] == 'decide' for e in notice.detail['recent_evidence']))

    def test_identical_real_failed_checks_surface_and_changed_tree_does_not(self):
        self.request(); self.call('check')
        self.decide('revise', failure_class='environment', recovery='test whether failure was transient'); self.ack()
        self.request(); self.call('check')
        notice = self.notices()[0]
        self.assertEqual(notice.detail['signals'][0]['reason'], 'unchanged_failed_check')
        # Different raw tree/output is new evidence, even when the exit code remains red.
        step = throttle.ledger_steps(self.team)[0]
        latest = [e for e in step['_recent'] if e['operation'] == 'check-result'][-1]
        latest['proof']['tree'] = 'different-tree'
        self.assertIsNone(throttle.direction_review(self.team, step))

    def test_lead_assessment_clears_review_window_and_preserves_execution_state(self):
        self.reports(['same evidence'] * 3)
        old_notice = self.notices()[0]
        before = self.ledger.read('fix-answer')
        after = self.call('progress', evidence='Intentional repeated sample to measure nondeterminism',
                          next_action='Continue the current sample; compare the collected outputs')
        for key in ('phase', 'attempt', 'claim', 'request', 'decision', 'progress', 'activity'):
            self.assertEqual(after.get(key), before.get(key), key)
        self.assertEqual(after['assessment']['through_revision'], before['revision'])
        self.assertEqual(self.notices(), [])
        self.reports(['same evidence'] * 3)
        self.assertNotEqual(self.notices()[0].key, old_notice.key)

    def test_worker_cannot_clear_lead_review_and_stale_assessment_is_rejected(self):
        self.reports(['same evidence'] * 3)
        before = self.ledger.read('fix-answer')
        self.call('progress', as_worker=True, evidence='same evidence', next_action='claim to have assessed myself')
        self.assertNotIn('assessment', self.ledger.read('fix-answer'))
        with self.assertRaisesRegex(GateError, 'stale revision'):
            self.call('progress', revision=before['revision'], evidence='stale lead assessment', next_action='continue')
        self.assertTrue(self.notices())

    def test_assessment_cannot_turn_failed_proof_green_or_acknowledge_a_decision(self):
        self.request(); failed = self.call('check')
        assessed = self.call('progress', evidence='A possible test defect deserves inspection',
                             next_action='Inspect the counterexample before deciding')
        self.assertEqual(assessed['proof'], failed['proof'])
        self.assertTrue(assessed['needs_retry'])
        with self.assertRaises(GateError):
            self.decide('finish')
        with self.assertRaises(GateError):
            self.decide('continue')
        waiting = self.decide('hold')
        assessed = self.call('progress', evidence='Retain the failed tree for review', next_action='Wait for the worker acknowledgement')
        self.assertEqual(assessed['phase'], 'awaiting_ack')
        self.assertEqual(assessed['decision'], waiting['decision'])
        self.assertEqual(self.ack()['phase'], 'held')

    def test_reclaim_does_not_inherit_old_generations_reports(self):
        self.reports(['same evidence'] * 3)
        self.call('release', as_worker=True)
        self.call('claim', as_worker=True, expected_version=self.native.tasks[('fixture', '1')]['version'])
        self.request('consult'); self.decide('continue'); self.ack(); self.sync_task()
        self.assertEqual(self.notices(), [])

    def test_announced_live_command_and_terminal_work_are_not_direction_failures(self):
        self.reports(['same evidence'] * 3)
        step = throttle.ledger_steps(self.team)[0]
        step['activity'] = {'pid': 123, 'started': 'running', 'expected_until': '2999-01-01T00:00:00+00:00'}
        with mock.patch.object(throttle, 'process_identity', return_value='running'):
            self.assertEqual(throttle.evaluate_steps(self.team, datetime.now(timezone.utc), [step]), [])
        for phase in ['completed', 'failed']:
            terminal = copy.deepcopy(step); terminal['phase'] = phase
            self.assertEqual(throttle.evaluate_steps(self.team, datetime.now(timezone.utc), [terminal]), [])

    def test_review_window_is_bounded_and_objective_can_exceed_assignment(self):
        for i in range(30):
            self.call('progress', as_worker=True, evidence=f'new observation {i}')
        step = throttle.ledger_steps(self.team)[0]
        self.assertEqual(len(step['_recent']), 12)
        registered = self.register(work_id='different-mission', scope=['another.py'],
                                   objective='Prevent acknowledged events from disappearing')
        self.assertEqual(registered['contract']['objective'], 'Prevent acknowledged events from disappearing')
