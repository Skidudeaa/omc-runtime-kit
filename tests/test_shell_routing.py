import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
import shell_routing


@unittest.skipUnless(shutil.which('zsh'), 'zsh required')
class ShellRoutingTests(unittest.TestCase):
    def test_command_shells_use_managed_entry_without_losing_worker_helper(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            managed = home / '.local/bin'
            managed.mkdir(parents=True)
            entry = managed / 'omc'
            entry.write_text('#!/bin/sh\nexit 0\n')
            entry.chmod(0o755)
            original = '# unrelated user setting\nexport USER_SETTING=preserved\n'
            (home / '.zshenv').write_text(original)
            (home / '.zshrc').write_text('[[ -n "$ZSH_EXECUTION_STRING" ]] && return\n')
            result = shell_routing.install(home)
            self.assertEqual((Path(result[0]['backup']) / 'zshenv.before').read_text(), original)
            self.assertTrue(all(not entry['changed'] for entry in shell_routing.install(home)))
            for option in ('-c', '-ic', '-lc'):
                env = {**os.environ, 'HOME': directory, 'ZDOTDIR': directory, 'PATH': '/usr/bin:/bin', 'OMC_TEAM_WORKER': 'fixture/worker-1'}
                found = subprocess.check_output(['zsh', option, 'command -v omc; print -r -- $path[1]; print -r -- $USER_SETTING'], env=env, text=True)
                self.assertEqual(found.splitlines(), [str(entry), str(home / '.local/omc-worker-bin'), 'preserved'])

    def test_ambiguous_markers_fail_without_rewriting(self):
        with self.assertRaises(ValueError):
            shell_routing.render(shell_routing.BEGIN + '\n')
