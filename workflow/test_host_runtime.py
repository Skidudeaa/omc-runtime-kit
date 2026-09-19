from pathlib import Path
import unittest
import tempfile
from unittest import mock
import host_runtime


class HostRuntimeTests(unittest.TestCase):
    def test_direct_wrapper_repairs_path_without_shadowing_worker_helper(self):
        with mock.patch.object(host_runtime.Path, 'home', return_value=Path('/test-home')), \
             mock.patch.dict(host_runtime.os.environ, {'PATH': '/opt/homebrew/bin:/test-home/.local/bin:/bin', 'OMC_TEAM_WORKER': 'test/worker-1'}):
            host_runtime.prefer_managed_commands()
            host_runtime.prefer_managed_commands()
            self.assertEqual(host_runtime.os.environ['PATH'], '/test-home/.local/omc-worker-bin:/test-home/.local/bin:/opt/homebrew/bin:/bin')

    def test_executables_follow_host_path_and_missing_tools_fail(self):
        for path in ('/usr/bin/node', '/opt/homebrew/bin/node'):
            with mock.patch.object(host_runtime.shutil, 'which', return_value=path):
                self.assertEqual(host_runtime.executable('node'), path)
        with mock.patch.object(host_runtime.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(RuntimeError, 'missing from PATH'):
                host_runtime.executable('node')

    def test_root_permission_mode_is_linux_only(self):
        for platform, uid, expected in [('linux',0,['--permission-mode','acceptEdits']), ('linux',1000,[]), ('darwin',501,[]), ('darwin',0,[])]:
            with self.subTest(platform=platform, uid=uid), mock.patch.object(host_runtime.sys,'platform',platform), mock.patch.object(host_runtime.os,'geteuid',return_value=uid):
                self.assertEqual(host_runtime.lead_permissions(),expected)

    def test_legacy_never_resolves_to_supervised_command(self):
        with mock.patch.object(host_runtime.Path,'home',return_value=Path('/test-home')):
            for platform, expected in [('linux','/test-home/.local/bin/omc-legacy'),('darwin','/opt/homebrew/bin/omc')]:
                with mock.patch.object(host_runtime.sys,'platform',platform):
                    self.assertEqual(str(host_runtime.legacy_entry()),expected)

    def test_process_cwd_on_running_host(self):
        self.assertEqual(host_runtime.process_cwd(host_runtime.os.getpid()), str(Path.cwd().resolve()))
        self.assertIsNone(host_runtime.process_cwd(2147483647))

    def test_linux_process_argv_preserves_long_paths_and_excludes_other_trees(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            argv = ['/very/' + 'long-path/' * 30 + 'codex', '-c', 'model_reasoning_effort="medium"', 'prompt with spaces']
            for pid, args in [(10, ['/bin/sh']), (11, argv), (12, ['/unrelated/codex'])]:
                (proc / str(pid)).mkdir()
                (proc / str(pid) / 'cmdline').write_bytes(b'\0'.join(s.encode() for s in args) + b'\0')
            with mock.patch.object(host_runtime.subprocess,'check_output',return_value='10 1\n11 10\n12 1\n13 11\n') as ps:
                result = host_runtime.linux_descendants(10,proc)
            self.assertEqual([p['pid'] for p in result],[10,11])
            self.assertEqual(result[1]['argv'],argv)
            ps.assert_called_once_with(['ps','-axo','pid=,ppid='],text=True)
