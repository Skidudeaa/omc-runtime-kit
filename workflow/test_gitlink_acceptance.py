import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from pair_runtime import GateError, Ledger, tree_hash
from process_observer import observe
from test_step_runtime import FakeNative


class GitlinkAcceptanceTests(unittest.TestCase):
    def git(self, root, *args):
        return subprocess.check_output(['git', '-C', str(root), *args], stderr=subprocess.PIPE)

    def commit(self, root):
        self.git(root, 'add', '.')
        self.git(root, '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
                 '-c', 'core.hooksPath=/dev/null', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source = self.root / 'module-source'
        self.source.mkdir()
        self.git(self.source, 'init', '-q')
        (self.source / 'value.txt').write_text('original')
        self.commit(self.source)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.git(self.repo, 'init', '-q')
        (self.repo / '.gitignore').write_text('.omc/\n')
        (self.repo / 'main.txt').write_text('before')
        (self.repo / 'accept.py').write_text('from pathlib import Path\nassert Path("main.txt").read_text() == "after"\n')
        self.git(self.repo, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', str(self.source), 'module')
        self.module = self.repo / 'module'
        self.commit(self.repo)

    def test_initialized_gitlink_fingerprints_actual_changes(self):
        original = tree_hash(self.repo)
        self.assertEqual(original, tree_hash(self.repo))
        (self.module / 'value.txt').write_text('modified')
        dirty = tree_hash(self.repo)
        self.assertNotEqual(original, dirty)
        (self.module / 'value.txt').write_text('modified again')
        self.assertNotEqual(dirty, tree_hash(self.repo), 'a dirty-status bit is not a content fingerprint')
        (self.module / 'value.txt').write_text('original')
        (self.module / 'new.txt').write_text('untracked')
        self.assertNotEqual(original, tree_hash(self.repo))
        (self.module / 'new.txt').unlink()
        self.assertEqual(original, tree_hash(self.repo))
        (self.module / 'value.txt').write_text('new commit')
        self.commit(self.module)
        checked_out = tree_hash(self.repo)
        self.assertNotEqual(original, checked_out)
        self.git(self.repo, 'add', 'module')
        self.assertNotEqual(checked_out, tree_hash(self.repo), 'staged gitlink identity must count')

    def test_empty_uninitialized_gitlink_in_real_linked_worktree(self):
        worktree = self.root / 'worker'
        self.git(self.repo, 'worktree', 'add', '--detach', str(worktree), 'HEAD')
        self.assertTrue((worktree / 'module').is_dir())
        empty = tree_hash(worktree)
        self.assertEqual(empty, tree_hash(worktree))
        self.assertNotEqual(empty, tree_hash(self.repo))
        (worktree / 'module').rmdir()
        self.assertNotEqual(empty, tree_hash(worktree))

    def test_nested_gitlink_change_is_detected(self):
        self.git(self.module, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', str(self.source), 'nested')
        self.commit(self.module)
        self.commit(self.repo)
        before = tree_hash(self.repo)
        (self.module / 'nested/value.txt').write_text('nested change')
        self.assertNotEqual(before, tree_hash(self.repo))

    def test_ordinary_directory_replacing_file_remains_rejected(self):
        (self.repo / 'main.txt').unlink()
        (self.repo / 'main.txt').mkdir()
        with self.assertRaisesRegex(GateError, 'unsupported acceptance input: main.txt'):
            tree_hash(self.repo)

    def test_step_check_and_completion_with_gitlink_and_post_check_mutation(self):
        native = FakeNative()
        with observe(self.repo), mock.patch.dict(os.environ, {'OMC_TEAM_WORKER': '', 'OMC_TEAM_LEADER_CWD': str(self.repo)}):
            ledger = Ledger(self.root / 'journal', native)
            self.addCleanup(ledger.db.close)
            ledger.execute('register', dict(work_id='gitlink-step', workspace=str(self.repo), scope=['main.txt'],
                acceptance_files=['accept.py'], acceptance_argv=[sys.executable, '-B', 'accept.py'],
                brief='Change main to after', rollback='Restore main.txt', external_effects=[]))
            def call(op, as_worker=False, **args):
                with mock.patch.dict(os.environ, {'OMC_TEAM_WORKER': 'fixture/worker-1' if as_worker else ''}):
                    return ledger.execute(op, dict(work_id='gitlink-step', revision=ledger.read('gitlink-step')['revision'], **args))
            call('bind', team='fixture', task='1', worker='worker-1', profile='omc-pair', workspace=str(self.repo))
            call('claim', as_worker=True, expected_version=1)
            (self.repo / 'main.txt').write_text('after')
            step = call('request', as_worker=True, kind='step_ready', evidence='ready')
            self.assertTrue(call('check')['proof']['ok'])
            # Even a Git configuration hiding submodule dirt cannot hide it from acceptance.
            self.git(self.repo, 'config', 'submodule.module.ignore', 'all')
            (self.module / 'value.txt').write_text('changed after acceptance')
            with self.assertRaisesRegex(GateError, 'workspace changed after acceptance'):
                call('decide', request_id=step['request']['id'], decision='finish', reason='reviewed', next_action='complete', expected_proof='pass')
            (self.module / 'value.txt').write_text('original')
            step = call('decide', request_id=step['request']['id'], decision='finish', reason='reviewed', next_action='complete', expected_proof='pass')
            call('ack', as_worker=True, decision_id=step['decision']['id'])
            self.assertEqual(call('complete', as_worker=True)['phase'], 'completed')
