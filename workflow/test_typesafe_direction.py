"""Synthetic transport tests prove observer isolation, not Jev's judgment quality."""
import copy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock

import typesafe_direction as td
import throttle
import test_direction_supervision as direction_fixture


def sample():
    return {'team_root': '/project/.omc/state/team/a', 'work_id': 'work', 'revision': 4,
            'claim': {'id': 'claim-1'}, 'binding': {'team': 'a', 'task': '1', 'worker': 'worker-1'},
            'state': {'objective': 'Restore delivery', 'assignment': 'Fix dropped events', 'events': {
                'r1': {'revision': 1, 'at': '2026-09-27T00:00:00Z', 'operation': 'decide',
                       'lead_instruction': {'next_action': 'Retry; the server never received the event.'}},
                'r2': {'revision': 2, 'at': '2026-09-27T00:01:00Z', 'operation': 'progress',
                       'reported_evidence': 'Server trace confirms receipt. Client discarded the acknowledgement.'},
                'r3': {'revision': 3, 'at': '2026-09-27T00:02:00Z', 'operation': 'progress',
                       'reported_evidence': 'Server received the event; acknowledgement was discarded.'},
                'r4': {'revision': 4, 'at': '2026-09-27T00:03:00Z', 'operation': 'progress',
                       'reported_evidence': 'The event reached the server but the ack was lost in the client.'}}}}


def response(request, contradiction=.05, repetition=.05, productive=.05):
    answers = {}
    for name, question in request['questions'].items():
        kind = question['type']
        if kind == 'noul':
            answers[name] = {'type': kind, 'noul': {'contradiction': contradiction, 'repetition': repetition,
                                                  'productive_experiment': productive}.get(name, .05)}
        elif kind == 'choice':
            chosen = {'contradiction_first': 'r1', 'contradiction_second': 'r2',
                      'repetition_first': 'r2', 'repetition_second': 'r4'}.get(name, 'none')
            if chosen not in question['criteria']:
                chosen = next(iter(question['criteria']))
            answers[name] = {'type': kind, 'choice': chosen, 'confidence': .98,
                             'probabilities': {k: float(k == chosen) for k in question['criteria']}}
        else:
            answers[name] = {'type': kind, 'score': 2., 'confidence': .98,
                             'probabilities': {'0': 0., '1': 0., '2': 1.},
                             'legend': {str(i): text for i, text in enumerate(question['criteria'])}}
    return {'model': 'fixture-not-a-live-model', 'answers': answers, 'usage': {'input_tokens': 12, 'output_tokens': 8}}


class ObserverTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.audit = self.root / 'observer.jsonl'
        self.item = sample()
        self.request = {'model': 'fixture', 'state': self.item['state'], 'questions': td.questions(self.item['state'])}

    def advisor(self, mode='advise', **values):
        def transport(request, key):
            return response(request, **values)
        return td.Advisor(self.audit, mode, 'fake-test-key', transport=transport)

    def finish(self, advisor, packets=None, now=1001):
        # Join only in tests. Production poll() must never wait on this thread.
        result = advisor.results.get(timeout=2)
        advisor.results.put_nowait(result)
        return advisor.poll([self.item] if packets is None else packets, now=now)

    def test_confident_observation_can_challenge_lead_with_exact_records(self):
        result = td.interpret(response(self.request, contradiction=.98), self.item['state'])
        self.assertEqual([s['kind'] for s in result], ['contradiction'])
        self.assertEqual(result[0]['evidence'], {k: self.item['state']['events'][k] for k in ('r1', 'r2')})

    def test_paraphrase_notice_requires_three_reports_and_no_productivity_uncertainty(self):
        for productive, expected in ((.02, ['repetition']), (.5, []), (.98, [])):
            result = td.interpret(response(self.request, repetition=.98, productive=productive), self.item['state'])
            self.assertEqual([s['kind'] for s in result], expected)
        state = copy.deepcopy(self.item['state'])
        del state['events']['r3']
        request = {**self.request, 'questions': td.questions(state)}
        self.assertEqual(td.interpret(response(request, repetition=.98), state), [])

    def test_uncertain_missing_or_invalid_evidence_never_becomes_a_notice(self):
        variants = []
        low = response(self.request, contradiction=.98)
        low['answers']['contradiction_second']['confidence'] = .3
        variants.append(low)
        missing = response(self.request, contradiction=.98)
        missing['answers']['contradiction_second'].update(choice='none', probabilities={
            k: float(k == 'none') for k in self.request['questions']['contradiction_second']['criteria']})
        variants.append(missing)
        for value in variants:
            self.assertEqual(td.interpret(value, self.item['state']), [])
        for bad in (float('nan'), float('inf'), True, -.1, 1.1):
            value = response(self.request, contradiction=.98)
            value['answers']['contradiction']['noul'] = bad
            with self.assertRaises(ValueError):
                td.interpret(value, self.item['state'])
        value = response(self.request, contradiction=.98)
        value['answers']['contradiction_second']['choice'] = 'invented'
        with self.assertRaises(ValueError):
            td.interpret(value, self.item['state'])

    def test_shadow_records_answers_and_usage_without_notifying(self):
        advisor = self.advisor('shadow', contradiction=.98)
        self.assertEqual(advisor.poll([self.item], now=1000), [])
        self.assertEqual(self.finish(advisor), [])
        record = json.loads(self.audit.read_text().splitlines()[-1])
        self.assertTrue(record['signals'])
        self.assertFalse(record['notice'])
        self.assertEqual(record['response']['usage']['input_tokens'], 12)
        self.assertEqual(self.audit.stat().st_mode & 0o777, 0o600)
        self.assertNotIn('fake-test-key', self.audit.read_text())
        replayed = list(td.replay(self.audit))
        self.assertEqual(replayed[0]['proposed_signals'], record['signals'])

    def test_stale_revision_claim_and_terminal_step_discard_late_advice(self):
        for change in ('revision', 'claim', 'terminal'):
            with self.subTest(change=change):
                advisor = self.advisor(contradiction=.98)
                advisor.audit = self.root / (change + '.jsonl')
                advisor.seen.clear()
                advisor.poll([self.item], now=1000)
                newer = copy.deepcopy(self.item)
                if change == 'revision':
                    newer['revision'] += 1
                if change == 'claim':
                    newer['claim']['id'] = 'claim-2'
                self.assertEqual(self.finish(advisor, [] if change == 'terminal' else [newer]), [])

    def test_advice_is_once_and_durable_without_worker_acknowledgement(self):
        advisor = self.advisor(contradiction=.98)
        advisor.poll([self.item], now=1000)
        notices = self.finish(advisor)
        self.assertEqual(len(notices), 1)
        message = json.loads(throttle.render(throttle.observation_finding(notices[0])))
        self.assertEqual(message['kind'], 'workflow_observation')
        self.assertFalse(message['automatic_pause'])
        self.assertFalse(message['acknowledgement_required'])
        self.assertEqual(self.advisor(contradiction=.98).poll([self.item], now=5000), [])
        self.assertEqual(len(self.audit.read_text().splitlines()), 2)

    def test_hung_provider_never_blocks_poll_or_spawns_more_calls(self):
        release, entered = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def blocked(request, key):
            entered.set()
            release.wait(3)
            return response(request)
        advisor = td.Advisor(self.audit, 'advise', 'fake', transport=blocked)
        self.assertEqual(advisor.poll([self.item], now=1000), [])
        self.assertTrue(entered.wait(1))
        self.assertEqual(advisor.poll([self.item], now=1001), [])
        self.assertEqual(advisor.poll([self.item], now=1020), [])
        self.assertTrue(advisor.disabled)
        self.assertEqual(advisor.poll([self.item], now=5000), [])
        self.assertEqual(advisor.calls, 1)

    def test_provider_and_audit_errors_leave_work_unaffected(self):
        for kind in ('provider', 'response', 'storage'):
            advisor = self.advisor()
            advisor.audit = self.root / (kind + '.jsonl')
            if kind == 'provider':
                advisor.transport = mock.Mock(side_effect=RuntimeError('SECRET_PROVIDER_BODY'))
            if kind == 'response':
                advisor.transport = lambda *args: {'answers': {}}
            if kind == 'storage':
                advisor.record = mock.Mock(side_effect=OSError('disk full'))
            self.assertEqual(advisor.poll([self.item], now=1000), [])
            if kind != 'storage':
                self.assertEqual(self.finish(advisor), [])
                self.assertNotIn('SECRET_PROVIDER_BODY', advisor.audit.read_text())
            self.assertEqual(self.item, sample())

    def test_observation_budget_does_not_become_a_workflow_budget(self):
        advisor = self.advisor()
        advisor.token_budget = 1
        self.assertEqual(advisor.poll([self.item], now=1000), [])
        self.assertFalse(self.audit.exists())
        self.assertFalse(advisor.disabled)

    def test_new_evidence_runs_after_two_seconds_and_beyond_forty_calls(self):
        advisor = self.advisor()
        advisor.calls = 100
        advisor.poll([self.item], now=1000)
        self.finish(advisor)
        self.item['state']['events']['r4']['reported_evidence'] = 'New discriminating experiment'
        advisor.poll([self.item], now=1002)
        self.finish(advisor, now=1003)
        self.assertEqual(advisor.calls, 102)

    def test_budget_survives_restart_and_refills_after_hour(self):
        advisor = self.advisor()
        advisor.poll([self.item], now=1000)
        self.finish(advisor)
        restarted = self.advisor()
        restarted.token_budget = 20
        self.assertEqual(sum(v[1] for v in restarted.usage.values()), 20)
        self.item['revision'] += 1
        self.assertEqual(restarted.poll([self.item], now=1100), [])
        self.assertEqual(restarted.calls, 1)
        restarted.token_budget = 100_000
        restarted.poll([self.item], now=4700)
        self.finish(restarted, now=4701)
        self.assertEqual(restarted.calls, 2)

    def test_v2_revision_only_change_keeps_answer_but_changed_evidence_invalidates(self):
        self.item['snapshot'] = 'same-decision-inputs'
        advisor = self.advisor(contradiction=.98)
        advisor.poll([self.item], now=1000)
        self.item['revision'] += 1
        self.assertEqual(len(self.finish(advisor)), 1)
        advisor.poll([self.item], now=1002)
        self.assertEqual(advisor.calls, 1)

    def test_related_evidence_is_ranked_with_exact_source_and_no_gate(self):
        state = self.item['state']
        state.update(context_version=2, next_action='Retry server delivery', completion_claim=None,
                     retrieved={'e1': {'source': {'work_id': 'server', 'revision': 12},
                                       'reported_evidence': 'Server committed the request; client discarded ack.'}})
        request = {'questions': td.questions(state)}
        result = response(request)
        result['answers']['relevance_e1']['noul'] = .96
        selected = result['answers']['relation_e1']
        selected.update(choice='contradicts', confidence=.95,
                        probabilities={k: float(k == 'contradicts') for k in selected['probabilities']})
        signals = td.interpret(result, state)
        self.assertEqual(signals[0]['relationship'], 'contradicts')
        self.assertEqual(signals[0]['evidence']['e1'], state['retrieved']['e1'])
        result['answers']['relevance_e1']['noul'] = .1
        self.assertEqual(td.interpret(result, state), [])

    def test_completion_gap_requires_claim_and_cited_evidence_judgments(self):
        state = self.item['state']
        state.update(context_version=2, next_action=None,
                     completion_claim={'kind': 'step_ready', 'evidence': 'Device recording verified'}, retrieved={})
        request = {'questions': td.questions(state)}
        result = response(request)
        result['answers']['unsupported_claim']['noul'] = .95
        selection = result['answers']['unsupported_claim_evidence']
        selection.update(choice='r2', confidence=.95,
                         probabilities={k: float(k == 'r2') for k in selection['probabilities']})
        self.assertEqual(td.interpret(result, state)[0]['kind'], 'unsupported_claim')


    def test_http_transport_batches_all_questions_and_reads_real_wire_response(self):
        received = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                received.append((self.path, self.headers['Authorization'], body))
                raw = json.dumps(response(body, contradiction=.98)).encode()
                self.send_response(200)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with mock.patch.object(td, 'ENDPOINT', f'http://127.0.0.1:{server.server_port}/v1/systemone'):
                result = td.ask(self.request, 'fake-local-key')
            self.assertEqual(len(received), 1)
            self.assertEqual(received[0][:2], ('/v1/systemone', 'Bearer fake-local-key'))
            self.assertEqual(received[0][2]['state'], self.item['state'])
            self.assertEqual(len(received[0][2]['questions']), 8)
            self.assertEqual(td.interpret(result, self.item['state'])[0]['kind'], 'contradiction')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_notice_cooldown_does_not_request_ack_and_monitor_restart_keeps_call_count(self):
        advisor = self.advisor(contradiction=.98)
        advisor.poll([self.item], now=1000)
        self.assertEqual(len(self.finish(advisor)), 1)
        self.item['revision'] += 1
        advisor.poll([self.item], now=1200)
        self.assertEqual(self.finish(advisor, now=1201), [])
        restarted = self.advisor(contradiction=.98)
        self.assertEqual(restarted.calls, 2)
        self.assertEqual(restarted.poll([self.item], now=3000), [])

    def test_config_requires_explicit_project_and_key_and_tolerates_bad_config(self):
        config = self.root / 'config.json'
        for value in ({}, [], {'mode': 'advise', 'projects': [str(self.root)]}):
            config.write_text(json.dumps(value))
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertTrue(td.Advisor.configured(self.audit, self.root, config).disabled)
        config.write_text(json.dumps({'mode': 'shadow', 'projects': [str(self.root)]}))
        with mock.patch.dict(os.environ, {'TYPESAFE_API_KEY': 'fake'}, clear=True):
            self.assertFalse(td.Advisor.configured(self.audit, self.root, config).disabled)
            self.assertTrue(td.Advisor.configured(self.audit, self.root / 'other', config).disabled)

    def test_raw_output_is_complete_hash_bound_and_inside_owned_evidence(self):
        folder = self.root / 'evidence'
        folder.mkdir()
        path = folder / 'check.txt'
        raw = b'expected 4, observed 9\n'
        path.write_bytes(raw)
        check = {'output': str(path), 'output_sha256': hashlib.sha256(raw).hexdigest()}
        self.assertEqual(td.evidence_output(check, folder), {'available': True, 'text': raw.decode()})
        path.write_bytes(b'changed')
        self.assertFalse(td.evidence_output(check, folder)['available'])
        outside = self.root / 'private'
        outside.write_bytes(raw)
        self.assertFalse(td.evidence_output({**check, 'output': str(outside)}, folder)['available'])


class WorkflowIsolationTests(unittest.TestCase):
    setUp = direction_fixture.DirectionTests.setUp
    tearDown = direction_fixture.DirectionTests.tearDown
    register = direction_fixture.DirectionTests.register
    call = direction_fixture.DirectionTests.call
    claimed = direction_fixture.DirectionTests.claimed
    request = direction_fixture.DirectionTests.request
    decide = direction_fixture.DirectionTests.decide
    ack = direction_fixture.DirectionTests.ack
    sync_task = direction_fixture.DirectionTests.sync_task
    reports = direction_fixture.DirectionTests.reports
    def test_observer_never_writes_ledger_and_omits_live_commands(self):
        self.reports(['Trace shows no decoder loss', 'New trace locates loss after ack'])
        before = self.ledger.read('fix-answer')
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        packets = throttle.observation_packets(self.team, now)
        self.assertEqual(len(packets), 1)
        self.assertEqual(before, self.ledger.read('fix-answer'))
        self.assertEqual(packets[0]['state']['events'][f"r{before['revision']}"]['reported_evidence'],
                         'New trace locates loss after ack')
        step = throttle.ledger_steps(self.team)[0]
        step['activity'] = {'pid': 123, 'started': 'live'}
        with mock.patch.object(throttle, 'ledger_steps', return_value=[step]), \
             mock.patch.object(throttle, 'process_identity', return_value='live'):
            self.assertEqual(throttle.observation_packets(self.team, now), [])
        step['activity'] = None
        step['phase'] = 'completed'
        with mock.patch.object(throttle, 'ledger_steps', return_value=[step]):
            self.assertEqual(throttle.observation_packets(self.team, now), [])
        # Native completion can precede the next step snapshot. It must also
        # invalidate advice, even while the journal still says working.
        task_path = self.team / 'tasks/task-1.json'
        task = json.loads(task_path.read_text())
        task['status'] = 'completed'
        task_path.write_text(json.dumps(task))
        self.assertEqual(throttle.observation_packets(self.team, now), [])

    def test_context_retrieval_uses_older_and_other_work_original_records(self):
        self.reports(['Server committed the event before client lost acknowledgement'])
        self.call('progress', as_worker=True, evidence='Client retries still lose acknowledgement',
                  next_action='Inspect client acknowledgement state transition')
        before = self.ledger.read('fix-answer')
        self.assertEqual(before['progress']['next_action'], 'Inspect client acknowledgement state transition')
        # A completed, distinct work item remains available after its team is gone.
        other = copy.deepcopy(before)
        other.update(work_id='server-proof', phase='completed', revision=40)
        other['binding']['team'] = 'closed-server'
        other['progress'] = {'evidence': 'Server acknowledged and committed the same event; client lost acknowledgement.'}
        with self.ledger.transaction():
            self.ledger.save(other, 'progress')
        for i in range(10):
            self.call('progress', as_worker=True, evidence=f'Client acknowledgement trace {i}',
                      next_action='Inspect client acknowledgement state transition')
        current = self.ledger.read('fix-answer')
        packet = td.collect_packets([self.team], [self.ledger.root])[0]
        self.assertTrue(any(r['source']['work_id'] == 'server-proof' for r in packet['state']['retrieved'].values()))
        self.assertTrue(any('Server committed' in r.get('reported_evidence', '') for r in packet['state']['retrieved'].values()))
        self.assertEqual(packet['state']['next_action'], current['progress']['next_action'])
        self.assertEqual(self.ledger.read('fix-answer'), current)
        audit = self.root / 'context-audit.jsonl'
        advisor = td.Advisor(audit, 'advise', 'fake', transport=lambda req, key: response(req))
        advisor.poll([packet], now=__import__('time').time())
        result = advisor.results.get(timeout=2); advisor.results.put_nowait(result)
        advisor.poll([packet], now=__import__('time').time())
        context = td.read_context(self.ledger.root, current)
        self.assertIsNotNone(context)
        self.assertFalse(context['automatic_pause'])
        changed = copy.deepcopy(current)
        changed['claim']['token_hash'] = 'new-owner'
        self.assertIsNone(td.read_context(self.ledger.root, changed))
        self.assertEqual(self.ledger.read('fix-answer'), current)

    def test_no_progress_required_and_live_commands_do_not_hide_evidence(self):
        before = self.ledger.read('fix-answer')
        packets = td.collect_packets([self.team], [self.ledger.root])
        self.assertEqual(len(packets), 1)
        # Old collector suppresses live commands; the v2 reader still supplies prior evidence.
        before['activity'] = {'pid': 123, 'started': 'active'}
        with self.ledger.transaction():
            self.ledger.save(before, 'activity')
        self.assertEqual(len(td.collect_packets([self.team], [self.ledger.root])), 1)
        task_path = self.team / 'tasks/task-1.json'
        task = json.loads(task_path.read_text()); task['status'] = 'completed'
        task_path.write_text(json.dumps(task))
        self.assertEqual(td.collect_packets([self.team], [self.ledger.root]), [])


    def test_oversized_evidence_skips_observer_without_truncation(self):
        self.reports(['raw observation', 'x' * (td.MAX_STATE_BYTES + 1)])
        step = throttle.ledger_steps(self.team)[0]
        self.assertIsNone(td.packet(self.team, step))
        self.assertEqual(step['phase'], 'working')


if __name__ == '__main__':
    unittest.main()
