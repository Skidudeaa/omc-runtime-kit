import unittest
from pathlib import Path
from unittest import mock
import codex_cage


class CodexCageTests(unittest.TestCase):
    def setUp(self):
        self.python = mock.patch.object(codex_cage, 'select_python', return_value=codex_cage.sys.executable)
        self.python.start()
        self.addCleanup(self.python.stop)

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
