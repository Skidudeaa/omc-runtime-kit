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
                # -i shells inheriting the runner's terminal are stopped by SIGTTIN/SIGTTOU
                # whenever the runner is not the foreground job, hanging the suite.
                found = subprocess.check_output(['zsh', option, 'command -v omc; print -r -- $path[1]; print -r -- $USER_SETTING'],
                                                env=env, text=True, stdin=subprocess.DEVNULL, start_new_session=True)
                self.assertEqual(found.splitlines(), [str(entry), str(home / '.local/omc-worker-bin'), 'preserved'])

    def test_ambiguous_markers_fail_without_rewriting(self):
        with self.assertRaises(ValueError):
            shell_routing.render(shell_routing.BEGIN + '\n')


@unittest.skipUnless(shutil.which('bash'), 'bash required')
class BashSubscriptionRoutingTests(unittest.TestCase):
    def test_source_twice_scopes_key_removal_preserves_arguments_and_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            managed = home / '.local/bin'
            managed.mkdir(parents=True)
            for name in ('omc', 'omc-check'):
                entry = managed / name
                entry.write_text('#!/bin/sh\n[ -z "${ANTHROPIC_API_KEY+x}" ] || exit 99\n[ "$1" = "argument with spaces" ] || exit 98\nexit 17\n')
                entry.chmod(0o755)
            # The legacy name must route through omc, never a separate managed entry.
            (managed / 'omc-pair').write_text('#!/bin/sh\nexit 55\n')
            (managed / 'omc-pair').chmod(0o755)
            rc = home / '.bashrc'
            rc.write_text('export ANTHROPIC_API_KEY=fixture-only\n')
            result = shell_routing.install_file(home, rc, shell_routing.BASH_BLOCK)
            self.assertEqual(Path(result['backup']).stat().st_mode & 0o777, 0o700)
            self.assertFalse(shell_routing.install_file(home, rc, shell_routing.BASH_BLOCK)['changed'])
            script = 'source "$HOME/.bashrc"; source "$HOME/.bashrc"; '
            for name in ('omc', 'omc-pair', 'omc-check'):
                script += name + ' "argument with spaces"; [ $? = 17 ] || exit 1; '
            script += '[ "$ANTHROPIC_API_KEY" = fixture-only ]'
            result = subprocess.run(['bash', '--noprofile', '--norc', '-ic', script],
                                    env={**os.environ, 'HOME': directory}, capture_output=True, text=True,
                                    stdin=subprocess.DEVNULL, start_new_session=True)
            self.assertEqual(result.returncode, 0, result.stderr)
