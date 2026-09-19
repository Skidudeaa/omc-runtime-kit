from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest import mock
import process_observer as observer


class ProcessObserverTests(unittest.TestCase):
    def test_mac_uses_existing_process_path(self):
        with mock.patch.object(observer.sys, 'platform', 'darwin'):
            self.assertIsNone(observer.request('caller'))
            with observer.observe('/not-created'):
                pass

    @unittest.skipUnless(sys.platform == 'linux', 'Linux PID namespaces')
    def test_real_metadata_and_session_lifetime(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(os.environ, {'OMC_TEAM_LEADER_CWD': directory, 'OMC_TEAM_WORKER': 'test/worker-1'}):
            with observer.observe(directory, journal=Path(directory)/'journal'):
                caller = observer.request('caller')['data']
                self.assertEqual(caller['pid'], os.getpid())
                self.assertEqual(caller['started'], observer.identity(os.getpid()))
                self.assertEqual(observer.request('resolve', pid=os.getpid())['data'], os.getpid())
                self.assertTrue(observer.request('descendant', pid=os.getpid(), root=os.getppid())['data'])
                self.assertIsNone(observer.request('identity', pid=2147483647)['data'])
                with self.assertRaisesRegex(RuntimeError, 'unsupported metadata'):
                    observer.request('execute', command='false')
                with self.assertRaisesRegex(RuntimeError, 'already has a live'):
                    with observer.observe(directory, journal=Path(directory)/'journal'):
                        pass
            self.assertFalse(observer.marker().exists())
            self.assertEqual(list((Path(directory)/'.omc').iterdir()), [])
            with self.assertRaisesRegex(RuntimeError, 'unavailable'):
                observer.request('caller')

    @unittest.skipUnless(sys.platform == 'linux', 'Linux PID namespaces')
    def test_wrong_namespace_or_start_cannot_resolve_caller(self):
        data = dict(operation='caller', caller=os.getpid(), namespace=os.readlink('/proc/self/ns/pid'), caller_started='wrong')
        with self.assertRaisesRegex(ValueError, 'not live'):
            observer.dispatch(data)
        data.update(caller_started=observer.identity(os.getpid()),namespace='pid:[wrong]')
        with self.assertRaisesRegex(ValueError, 'not live'):
            observer.dispatch(data)
