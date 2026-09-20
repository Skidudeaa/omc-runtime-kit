from pathlib import Path
import json
import tempfile
import unittest
import os
import subprocess
import sys
import process_observer
from workspace_preflight import require_workspace_trust, is_team_start


class WorkspacePreflightTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.home = self.root / 'codex-home'
        self.home.mkdir()
        self.repo = self.root / 'new-clone'
        self.repo.mkdir()

    def config(self, entries):
        source = ''.join(f'[projects.{json.dumps(str(path))}]\ntrust_level={json.dumps(level)}\n' for path, level in entries)
        (self.home / 'config.toml').write_text(source)
        return source

    def test_fresh_clone_rejected_without_writing_trust(self):
        with self.assertRaisesRegex(ValueError, 'workspace_trust_required'):
            require_workspace_trust(self.repo, self.home)
        self.assertFalse((self.home / 'config.toml').exists())

    def test_trusted_parent_does_not_admit_a_new_clone(self):
        before = self.config([(self.root, 'trusted')])
        with self.assertRaisesRegex(ValueError, 'workspace_trust_required'):
            require_workspace_trust(self.repo, self.home)
        self.assertEqual((self.home/'config.toml').read_text(), before)

    def test_exact_repository_trust_is_read_only(self):
        before = self.config([(self.repo, 'trusted')])
        result = require_workspace_trust(self.repo, self.home)
        self.assertEqual(result['trust_source'], [str(self.repo)])
        self.assertEqual((self.home/'config.toml').read_text(), before)

    def test_broad_temporary_directory_trust_is_not_workspace_admission(self):
        self.config([(Path(tempfile.gettempdir()).resolve(),'trusted')])
        with self.assertRaisesRegex(ValueError,'workspace_trust_required'):
            require_workspace_trust(self.repo,self.home)
        self.config([(Path(tempfile.gettempdir()).resolve(),'trusted'),(self.repo,'trusted')])
        self.assertEqual(require_workspace_trust(self.repo,self.home)['codex_trust'],'trusted')

    def test_specific_distrust_overrides_trusted_parent(self):
        self.config([(self.root,'trusted'),(self.repo,'untrusted')])
        with self.assertRaisesRegex(ValueError,'workspace_trust_required'):
            require_workspace_trust(self.repo,self.home)

    def test_path_aliases_cannot_hide_conflicting_trust(self):
        alias = self.root/'alias'
        alias.symlink_to(self.repo,target_is_directory=True)
        self.config([(alias,'trusted')])
        self.assertEqual(require_workspace_trust(self.repo,self.home)['codex_trust'],'trusted')
        self.config([(alias,'trusted'),(self.repo,'untrusted')])
        with self.assertRaisesRegex(ValueError,'workspace_trust_required'):
            require_workspace_trust(self.repo,self.home)

    def test_project_config_cannot_trust_itself_or_a_sibling(self):
        (self.repo/'.codex').mkdir()
        (self.repo/'.codex/config.toml').write_text(f'[projects.{json.dumps(str(self.repo))}]\ntrust_level="trusted"\n')
        self.config([(self.root/'new-clone-other','trusted')])
        with self.assertRaisesRegex(ValueError,'workspace_trust_required'):
            require_workspace_trust(self.repo,self.home)

    def linked_worktree(self):
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
                        '-c', 'commit.gpgsign=false', 'commit', '--allow-empty', '-qm', 'baseline'], check=True)
        worktree = self.root / 'isolated'
        subprocess.run(['git', '-C', str(self.repo), 'worktree', 'add', '--detach', str(worktree)],
                       check=True, capture_output=True)
        return worktree

    def test_registered_worktree_uses_main_checkout_trust_without_config_edits(self):
        worktree = self.linked_worktree()
        before = self.config([(self.repo, 'trusted')])
        result = require_workspace_trust(worktree, self.home)
        self.assertEqual(result['trust_boundary'], str(self.repo))
        self.assertEqual(result['trust_source'], [str(self.repo)])
        self.assertEqual((self.home / 'config.toml').read_text(), before)

    def test_worktree_explicit_denial_overrides_main_checkout(self):
        worktree = self.linked_worktree()
        self.config([(self.repo, 'trusted'), (worktree, 'untrusted')])
        with self.assertRaisesRegex(ValueError, 'workspace_trust_required'):
            require_workspace_trust(worktree, self.home)

    def test_copied_or_symlinked_git_pointer_cannot_inherit_trust(self):
        worktree = self.linked_worktree()
        self.config([(self.repo, 'trusted')])
        fake = self.root / 'fake'
        fake.mkdir()
        (fake / '.git').write_bytes((worktree / '.git').read_bytes())
        with self.assertRaisesRegex(ValueError, 'workspace_trust_required'):
            require_workspace_trust(fake, self.home)
        (fake / '.git').unlink()
        (fake / '.git').symlink_to(worktree / '.git')
        with self.assertRaisesRegex(ValueError, 'workspace_trust_required'):
            require_workspace_trust(fake, self.home)

    def test_real_clone_does_not_inherit_source_trust(self):
        self.linked_worktree()
        clone = self.root / 'clone'
        subprocess.run(['git', 'clone', '-q', str(self.repo), str(clone)], check=True)
        self.config([(self.repo, 'trusted')])
        with self.assertRaisesRegex(ValueError, 'workspace_trust_required'):
            require_workspace_trust(clone, self.home)

    def test_only_launches_need_trust_not_diagnostics_or_shutdown(self):
        for args in [['team'],['team','1:codex:executor','brief']]:self.assertTrue(is_team_start(args))
        for args in [[],['version'],['team','api','read-task'],['team','shutdown','fixture'],['team','status','fixture'],['team','--help']]:self.assertFalse(is_team_start(args))

    @unittest.skipUnless(sys.platform == 'linux', 'Linux observer admission')
    def test_cli_rejects_missing_observer_before_state_and_accepts_cross_directory_session(self):
        self.config([(self.repo, 'trusted')])
        cli = Path(__file__).with_name('pair_runtime.py')
        env = {**os.environ, 'CODEX_HOME': str(self.home)}
        env.pop('OMC_PAIR_OBSERVER_SESSION', None)
        for args in (['step', 'preflight', '--input', json.dumps({'workspace': str(self.repo)})],
                     ['team', '1:codex:executor', 'never dispatched']):
            result = subprocess.run([sys.executable, '-B', str(cli), *args], cwd=self.repo,
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn('process_observer_unavailable', result.stdout)
            self.assertFalse((self.repo / '.omc').exists())
        with process_observer.observe(self.root):
            env['OMC_PAIR_OBSERVER_SESSION'] = os.environ['OMC_PAIR_OBSERVER_SESSION']
            result = subprocess.run([sys.executable, '-B', str(cli), 'step', 'preflight',
                                     '--input', json.dumps({'workspace': str(self.repo)})],
                                    cwd=self.repo, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(json.loads(result.stdout)['data']['process_observer'], 'ready')
