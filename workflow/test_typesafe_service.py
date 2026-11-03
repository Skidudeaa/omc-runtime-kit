import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

import typesafe_service as service
import throttle


class CompanionTests(unittest.TestCase):
    def test_attachments_use_launcher_project_and_existing_runtime_only(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp)
            (state / 'sessions').mkdir()
            project = (state / 'project').resolve()
            runtime = state / 'frozen/bin/omc-pair-runtime'
            runtime.parent.mkdir(parents=True); runtime.touch()
            record = {'team_root': str(project / '.omc/state/team'), 'candidate_root': str(runtime.parents[1])}
            (state / 'sessions/omc-pair-fixture.json').write_text(json.dumps(record))
            found = service.attachments(state, ['omc-pair-fixture', 'unrelated'], {project})
            self.assertEqual(found, [('omc-pair-fixture', project, runtime)])
            self.assertEqual(service.attachments(state, ['omc-pair-fixture'], {state / 'other'}), [])

    def test_jev_window_does_not_keep_an_exited_lead_alive(self):
        with mock.patch.object(throttle.subprocess, 'run', return_value=SimpleNamespace(
                returncode=0, stdout='throttle\t0\njev\t0\nlead\t1\n')):
            self.assertFalse(throttle.lead_alive('session'))
        with mock.patch.object(throttle.subprocess, 'run', return_value=SimpleNamespace(
                returncode=0, stdout='throttle\t0\njev\t0\nlead\t0\n')):
            self.assertTrue(throttle.lead_alive('session'))

    def runaway_fixture(self, temp, panes):
        """A session the service can attach to; `panes` is what list-panes reports."""
        home = Path(temp)
        (home / '.config/omc').mkdir(parents=True)
        project = (home / 'project').resolve()
        (home / '.config/omc/typesafe-direction.json').write_text(json.dumps({'mode': 'shadow', 'projects': [str(project)]}))
        spawned = []

        def tmux(argv, **_):
            if argv[1] == 'list-sessions':
                return SimpleNamespace(returncode=0, stdout='omc-pair-x\n')
            if argv[1] == 'list-windows':
                return SimpleNamespace(returncode=0, stdout='omc-worker-1\n')
            if argv[1] == 'list-panes':
                return SimpleNamespace(returncode=0, stdout=panes())
            if argv[1] == 'new-window':
                spawned.append(argv)
                return SimpleNamespace(returncode=0, stdout='')
            raise AssertionError(argv)
        self.enterContext(mock.patch.object(service.Path, 'home', return_value=home))
        self.enterContext(mock.patch.object(service.subprocess, 'run', side_effect=tmux))
        self.enterContext(mock.patch.object(throttle.subprocess, 'run', side_effect=tmux))
        self.enterContext(mock.patch.object(service, 'attachments', return_value=[
            ('omc-pair-x', project, home / 'bin/omc-pair-runtime')]))
        return home / 'state', spawned

    def test_session_held_open_by_dead_worker_panes_is_never_attached(self):
        # The 2026-10-03 runaway: lead and conductor gone, a remain-on-exit
        # worker pane kept the session alive, the service attached every tick.
        with tempfile.TemporaryDirectory() as temp:
            state, spawned = self.runaway_fixture(temp, lambda: 'omc-worker-1\t1\n')
            history = {}
            for second in range(0, 3600, 10):
                self.assertEqual(service.tick(state, history, now=1000 + second), [])
            self.assertEqual(spawned, [])

    def test_observer_that_dies_immediately_backs_off_exponentially(self):
        with tempfile.TemporaryDirectory() as temp:
            state, spawned = self.runaway_fixture(temp, lambda: 'lead\t0\n')
            history, events = {}, []
            for second in range(0, 600, 10):
                events += service.tick(state, history, now=1000 + second)
            kinds = [e['event'] for e in events]
            self.assertEqual(kinds[:2], ['attached', 'suppressed'])
            self.assertLessEqual(len(spawned), 4)  # attach at 0s, then only after 60s, 120s, 240s waits
            self.assertEqual([e['retry_in_seconds'] for e in events if e['event'] == 'suppressed'][:3], [60, 120, 240])

    def test_observer_that_survived_reattaches_without_penalty(self):
        with tempfile.TemporaryDirectory() as temp:
            state, spawned = self.runaway_fixture(temp, lambda: 'lead\t0\n')
            history = {}
            self.assertEqual(service.tick(state, history, now=1000)[0]['event'], 'attached')
            # Lived 10 minutes, then exited normally: no suppression.
            self.assertEqual(service.tick(state, history, now=1600)[0]['event'], 'attached')
            self.assertEqual(len(spawned), 2)

    def test_observer_only_entry_does_not_start_supervision(self):
        with tempfile.TemporaryDirectory() as temp, \
             mock.patch.object(throttle, 'observe') as observer, \
             mock.patch.object(throttle, 'evaluate') as evaluate, \
             mock.patch.object(throttle, 'shutdown_completed') as shutdown, \
             mock.patch.object(throttle.threading, 'Thread') as thread, \
             mock.patch('sys.argv', ['throttle.py', '--observer-only', '--session', 'omc-pair-test',
                        '--project', temp, '--runtime', temp + '/bin/omc-pair-runtime', '--log', temp + '/audit.jsonl']):
            self.assertEqual(throttle.main(), 0)
            observer.assert_called_once()
            evaluate.assert_not_called()
            shutdown.assert_not_called()
            thread.assert_not_called()


if __name__ == '__main__':
    unittest.main()
