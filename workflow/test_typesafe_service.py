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
