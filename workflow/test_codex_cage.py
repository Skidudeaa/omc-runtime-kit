import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import codex_cage


class CodexCageTests(unittest.TestCase):
    def setUp(self):
        self.python = mock.patch.object(codex_cage, 'select_python', return_value=codex_cage.sys.executable)
        self.python.start()
        self.addCleanup(self.python.stop)
        self.config = Path(tempfile.mkdtemp()) / 'abide.json'
        self.abide = mock.patch.object(codex_cage, 'ABIDE_CONFIG', self.config)
        self.abide.start()
        self.addCleanup(self.abide.stop)

    def inventory(self):
        return [dict(key='omc', source='sessionFlags', eventName='preToolUse',
                     command=codex_cage.shlex.join([codex_cage.sys.executable, '/frozen/cage.py']),
                     matcher='Bash|apply_patch', enabled=True, currentHash='sha256:exact', trustStatus='untrusted'),
                dict(key='unrelated', source='user', enabled=True),
                dict(key='admin', source='system', enabled=True, isManaged=True)]

    def test_only_exact_owned_hook_trusted_and_admin_policy_preserved(self):
        first = self.inventory()
        second = [dict(first[0], trustStatus='trusted'), dict(first[1], enabled=False), first[2]]
        with mock.patch.object(codex_cage, 'list_hooks', side_effect=[first, second]):
            result = codex_cage.overrides('/codex', Path('/project'), Path('/frozen'))
        self.assertEqual(result[0], 'features.hooks=true')
        self.assertIn('"omc"={"enabled"=true,"trusted_hash"="sha256:exact"}', result[-1])
        self.assertIn('"unrelated"={"enabled"=false}', result[-1])
        self.assertNotIn('admin', result[-1])
        self.assertNotIn('dangerously', ' '.join(result))

    def test_missing_hook_or_unaccepted_trust_fails_before_worker(self):
        for snapshots in [([],), (self.inventory(), self.inventory())]:
            with self.subTest(snapshots=snapshots), mock.patch.object(codex_cage, 'list_hooks', side_effect=snapshots):
                with self.assertRaisesRegex(ValueError, 'worker has not launched'):
                    codex_cage.overrides('/codex', Path('/project'), Path('/frozen'))

    def test_unrelated_enabled_hook_is_not_silently_reenabled(self):
        first = self.inventory()
        second = [dict(first[0], trustStatus='trusted'), *first[1:]]
        with mock.patch.object(codex_cage, 'list_hooks', side_effect=[first, second]):
            with self.assertRaisesRegex(ValueError, 'Unrelated Codex hooks'):
                codex_cage.overrides('/codex', Path('/project'), Path('/frozen'))

    def opt_in(self, project, node='/bin/sh', hook=codex_cage.__file__):
        self.config.write_text(json.dumps({'node': node, 'hook': hook, 'projects': [str(project)]}))

    def test_abide_hooks_trusted_only_for_opted_in_project_worktrees(self):
        root = Path(tempfile.mkdtemp()).resolve()
        project, worktree = root / 'project', root / 'worktree'
        for argv in (['git', 'init', '-q', str(project)],
                     ['git', '-C', str(project), 'commit', '-q', '--allow-empty', '-m', 'base'],
                     ['git', '-C', str(project), 'worktree', 'add', '-q', str(worktree)]):
            subprocess.run(argv, check=True, env={**os.environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t',
                                                  'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t'})
        self.opt_in(project)
        groups = codex_cage.abide_groups(worktree)
        self.assertEqual(list(groups), ['UserPromptSubmit', 'PostToolUse', 'Stop'])
        self.assertEqual(groups['PostToolUse'][0]['matcher'], 'apply_patch')
        self.assertNotIn('matcher', groups['Stop'][0])
        self.opt_in(root / 'elsewhere')
        self.assertEqual(codex_cage.abide_groups(worktree), {})

    def test_abide_hooks_join_cage_in_exact_trust(self):
        groups = {'Stop': [{'hooks': [{'type': 'command', 'command': 'node abide-hook.js stop', 'timeout': 30}]}]}
        first = [*self.inventory(), dict(key='abide', source='sessionFlags', eventName='stop', matcher=None,
                                         command='node abide-hook.js stop', enabled=True, currentHash='sha256:abide')]
        second = [dict(first[0], trustStatus='trusted'), dict(first[1], enabled=False), first[2],
                  dict(first[3], trustStatus='trusted')]
        with mock.patch.object(codex_cage, 'abide_groups', return_value=groups), \
                mock.patch.object(codex_cage, 'list_hooks', side_effect=[first, second]):
            result = codex_cage.overrides('/codex', Path('/project'), Path('/frozen'))
        self.assertIn('hooks.Stop=[{"hooks"=[{"type"="command","command"="node abide-hook.js stop","timeout"=30}]}]', result)
        self.assertIn('"abide"={"enabled"=true,"trusted_hash"="sha256:abide"}', result[-1])
        with mock.patch.object(codex_cage, 'abide_groups', return_value=groups), \
                mock.patch.object(codex_cage, 'list_hooks', side_effect=[first, [*second[:3], first[3]]]):
            with self.assertRaisesRegex(ValueError, 'exact OMC hook trust'):
                codex_cage.overrides('/codex', Path('/project'), Path('/frozen'))

    def test_opted_in_project_with_missing_abide_refuses_launch(self):
        project = Path(tempfile.mkdtemp()).resolve()
        subprocess.run(['git', 'init', '-q', str(project)], check=True)
        self.opt_in(project, node=str(project / 'missing-node'))
        with self.assertRaisesRegex(ValueError, 'Abide is enabled .* worker has not launched'):
            codex_cage.abide_groups(project)
