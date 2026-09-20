import contextlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import effort_eval


class EvaluationObserverTests(unittest.TestCase):
    def test_lead_inherits_live_observer_and_subscription_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / 'STEP_PROTOCOL.md').write_text('protocol')
            (folder / 'coordinator.txt').write_text('coordinator')
            spec = folder / 'spec.json'
            spec.write_text(json.dumps(dict(candidate=directory, workspace=directory,
                brief='fixture', profile='omc-pair', fixture='events', scope=['normalize.py'])))

            @contextlib.contextmanager
            def observer(*args):
                with mock.patch.dict(os.environ, {'OMC_PAIR_OBSERVER_SESSION': '/private/live-observer'}):
                    yield

            process = mock.Mock(returncode=0)
            with mock.patch.dict(os.environ, {'TMUX_PANE': '%1', 'CLAUDECODE': '1', 'ANTHROPIC_API_KEY': 'test-key'}), \
                 mock.patch.object(effort_eval, 'observe', observer), \
                 mock.patch.object(effort_eval, 'executable', return_value='/fake/claude'), \
                 mock.patch.object(effort_eval, 'command', return_value=mock.Mock(stdout='fixture-session')), \
                 mock.patch.object(effort_eval.subprocess, 'Popen', return_value=process) as popen:
                effort_eval.lead(str(spec))
            child_env = popen.call_args.kwargs['env']
            self.assertEqual(child_env['OMC_PAIR_OBSERVER_SESSION'], '/private/live-observer')
            self.assertNotIn('CLAUDECODE', child_env)
            self.assertNotIn('ANTHROPIC_API_KEY', child_env)
            self.assertEqual(json.loads((folder / 'lead-exit.json').read_text())['returncode'], 0)
