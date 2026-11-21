from pathlib import Path
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
import storage
import release_manager as release


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name).resolve()
        self.source = self.home / 'jan25/omc'
        self.source.mkdir(parents=True)
        self.base = storage.base(self.home)
        self.pair = self.home / '.local/share/omc-pair'
        self.layout = release.Layout.for_tests(self.home / 'installation')
        # Use the home under inspection, with an isolated installation layout.
        self.layout = release.Layout(self.home, self.home / 'npm', self.home / 'plugin', '5.4.0', True)
        self.patches = [patch.object(release, 'production_layout', return_value=self.layout),
                        patch.object(release, 'inspect_runtime', return_value=release.RuntimeSnapshot((), ())),
                        patch.object(release, 'runtime_blockers', return_value=[])]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def write(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data) if not isinstance(data, str) else data)
        return path

    def runtime(self, name):
        p = self.pair / ('staged-' + name)
        self.write(p / 'candidate/file', 'runtime bytes')
        self.write(p / 'candidate.json', {'root': str(p / 'candidate'), 'baseline_files': {}})
        return p

    def select(self, active, previous):
        self.write(self.pair / 'candidate.json', {'root': str(active / 'candidate')})
        backup = self.write(active / 'previous.json', {'root': str(previous / 'candidate')})
        self.write(active / 'activation-receipt.json', {'previous_manifest': str(backup)})

    def test_retention_keeps_active_previous_session_and_transitive_rollback_dependencies(self):
        old, previous, active, recovery = [self.runtime(x) for x in ['old', 'previous', 'active', 'recovery']]
        self.select(active, previous)
        self.write(self.pair / 'sessions/s.json', {'candidate_root': str(recovery / 'candidate')})
        helper = self.base / 'releases/old-helper'
        self.write(helper / 'worker_profiles.py', 'helper')
        for number in range(4):
            transaction = self.base / f'transactions/t{number}'
            self.write(transaction / 'activation-receipt.json', {'state': 'active', 'finishedAt': str(number)})
        self.write(self.base / 'transactions/t3/backups/00000.bin', str(helper / 'worker_profiles.py'))
        plan = storage.plan(self.home, self.source)
        kept = {i['path'] for i in plan['retained']}
        self.assertTrue({str(active), str(previous), str(recovery), str(helper)} <= kept)
        self.assertIn(str(old), {i['path'] for i in plan['archive']})
        self.assertEqual({str(self.base / f'transactions/t{i}') for i in [2, 3]}, set(plan['installation_transactions']))
        report = storage.maintain(self.home, self.source, apply=True)
        self.assertFalse(old.exists())
        self.assertTrue((active / 'candidate/file').exists())
        self.assertEqual(len(report['archived_this_run']), 3)
        self.assertEqual(storage.maintain(self.home, self.source, apply=True)['archived_this_run'], [])
        self.assertEqual(json.loads((self.base / 'active.json').read_text())['previous_runtime'], str(previous / 'candidate'))

    def test_retention_reads_a_selected_for_new_sessions_receipt_without_previous_manifest(self):
        # The live-session activation wrote receipts with no previous_manifest until
        # 2026-11-03; retention crashed with KeyError on the first install after one.
        previous, active = self.runtime('previous'), self.runtime('active')
        self.write(self.pair / 'candidate.json', {'root': str(active / 'candidate')})
        self.write(active / 'previous-candidate.json', {'root': str(previous / 'candidate')})
        self.write(active / 'activation-receipt.json', {'state': 'selected_for_new_sessions', 'root': str(active / 'candidate'),
                                                         'preserved_sessions': [], 'shared_runtime_changed': False})
        kept = {i['path'] for i in storage.plan(self.home, self.source)['retained']}
        self.assertIn(str(previous), kept)
        (active / 'previous-candidate.json').unlink()
        with self.assertRaisesRegex(ValueError, 'no readable previous manifest'):
            storage.maintain(self.home, self.source, apply=True)
        self.assertTrue(previous.exists())

    def test_unresolved_and_prepared_transactions_and_new_stage_are_not_collected(self):
        for name, state in [('broken', 'recovery-required'), ('busy', 'activating')]:
            self.write(self.base / f'transactions/{name}/activation-receipt.json', {'state': state})
        prepared = self.write(self.base / 'transactions/prepared/prepared-plan.json', {})
        stage = self.write(self.base / 'runtimes/new/candidate.json', {})
        self.assertEqual(storage.plan(self.home, self.source)['archive'], [])
        old_time = 1
        os.utime(prepared.parent, (old_time, old_time))
        os.utime(stage.parent, (old_time, old_time))
        self.assertEqual(len(storage.plan(self.home, self.source)['archive']), 2)

    def test_first_activation_records_no_predecessor(self):
        active = self.runtime('first')
        self.write(self.pair / 'candidate.json', {'root': str(active / 'candidate')})
        self.write(active / 'activation-receipt.json', {'state': 'active', 'previous_manifest': None})
        plan = storage.plan(self.home, self.source)
        self.assertIsNone(plan['previous_runtime'])
        self.assertEqual(plan['archive'], [])

    def test_invalid_session_json_fails_without_removing_anything(self):
        old = self.runtime('old')
        self.write(self.pair / 'sessions/bad.json', '{bad')
        with self.assertRaises(ValueError):
            storage.maintain(self.home, self.source, apply=True)
        self.assertTrue(old.exists())

    def test_legacy_session_without_runtime_retains_all_candidates(self):
        self.runtime('one')
        self.runtime('two')
        self.write(self.pair / 'sessions/legacy.json', {'repository': '/old/repo/.git'})
        plan = storage.plan(self.home, self.source)
        self.assertEqual(plan['archive'], [])
        self.assertEqual(len(plan['retained']), 2)
        self.assertTrue(all('unknown runtime' in item['reasons'][0] for item in plan['retained']))

    def test_archive_round_trip_preserves_bytes_modes_and_external_link_without_following(self):
        tree = self.runtime('retired')
        file = tree / 'candidate/file'
        file.chmod(0o751)
        external = self.write(self.home / 'external', 'untouched')
        (tree / 'external-link').symlink_to(external)
        before = storage.tree_manifest(tree)
        record = storage.archive_tree(self.home, tree, 'runtime')
        self.assertFalse(tree.exists())
        self.assertEqual(external.read_text(), 'untouched')
        self.assertEqual(storage.restore(self.home, record['id'])['activated'], False)
        self.assertEqual(storage.tree_manifest(tree), before)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            storage.restore(self.home, record['id'])

    def test_corrupt_archive_preserves_original_and_refuses_restore(self):
        tree = self.runtime('retired')
        with patch.object(storage, 'verify_archive', side_effect=ValueError('corrupt')):
            with self.assertRaises(ValueError):
                storage.archive_tree(self.home, tree, 'runtime')
        self.assertTrue(tree.exists())
        record = storage.archive_tree(self.home, tree, 'runtime')
        Path(record['archive']).write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            storage.restore(self.home, record['id'])
        self.assertFalse(tree.exists())

    def test_failed_index_write_preserves_original(self):
        tree = self.runtime('retired')
        original = release.atomic_file
        def fail(path, *args, **kwargs):
            if path.name == 'index.json':
                raise OSError('disk full')
            return original(path, *args, **kwargs)
        with patch.object(release, 'atomic_file', side_effect=fail):
            with self.assertRaises(OSError):
                storage.archive_tree(self.home, tree, 'runtime')
        self.assertTrue(tree.exists())
        storage.archive_tree(self.home, tree, 'runtime')
        self.assertFalse(tree.exists())

    def test_running_runtime_and_inflight_launch_block_collection(self):
        tree = self.runtime('old')
        with patch.object(release, 'runtime_blockers', return_value=['live worker']):
            with self.assertRaisesRegex(ValueError, 'live worker'):
                storage.maintain(self.home, self.source, apply=True)
        with release.maintenance_lock(self.layout.marker, shared=True):
            with self.assertRaises(BlockingIOError):
                storage.maintain(self.home, self.source, apply=True)
        self.assertTrue(tree.exists())

    def test_build_storage_lock_excludes_retention(self):
        with storage.storage_lock(self.home):
            with self.assertRaises(BlockingIOError):
                storage.maintain(self.home, self.source, apply=True)

    def test_canonical_source_rejects_install_from_an_old_copy(self):
        storage.canonical_source(self.home, self.source, register=True)
        copy = self.home / 'old-copy'
        copy.mkdir()
        with self.assertRaisesRegex(ValueError, 'canonical OMC source'):
            storage.canonical_source(self.home, copy, register=True)

    def test_symlinked_archive_source_is_rejected(self):
        tree = self.runtime('old')
        link = self.home / 'alias'
        link.symlink_to(tree)
        with self.assertRaises(release.ReleaseError):
            storage.archive_tree(self.home, link, 'runtime')
        self.assertTrue(tree.exists())

    def test_recoverable_evaluation_protects_its_runtime_reference(self):
        old = self.runtime('evaluation-runtime')
        evaluation = self.pair / 'evaluations/unfinished'
        self.write(evaluation / 'repo/.omc/state/team/demo/config.json', {'runtime': str(old / 'candidate')})
        plan = storage.plan(self.home, self.source)
        self.assertEqual(plan['archive'], [])

    def test_sqlite_ledger_without_native_team_preserves_its_evaluation_and_runtime(self):
        old = self.runtime('durable-runtime')
        evaluation = self.pair / 'evaluations/durable'
        ledger = evaluation / 'repo/.omc/state/pair-ledger/steps.sqlite3'
        ledger.parent.mkdir(parents=True)
        with sqlite3.connect(ledger) as db:
            db.execute('CREATE TABLE steps(body TEXT)')
            db.execute('INSERT INTO steps VALUES (?)', (json.dumps({'phase': 'held', 'runtime': str(old)}),))
        self.assertEqual(storage.plan(self.home, self.source)['archive'], [])

    def test_session_retires_only_with_native_cleanup_and_terminal_ledger_proof(self):
        old = self.runtime('completed')
        teams = self.home / 'project/.omc/state/team'
        archived = teams.parent / 'team-archive/demo-time'
        record = self.write(self.pair / 'sessions/session.json', {'candidate_root': str(old / 'candidate'), 'team_root': str(teams)})
        self.write(archived / 'config.json', {'tmux_session': 'session:0', 'lifecycle_state': 'stopped'})
        self.write(archived / 'archived.json', {'team': 'demo', 'source': str(teams / 'demo')})
        self.write(archived / 'tasks/task-1.json', {'status': 'completed'})
        database = teams.parent / 'pair-ledger/steps.sqlite3'
        database.parent.mkdir(parents=True)
        with sqlite3.connect(database) as db:
            db.execute('CREATE TABLE steps(body TEXT)')
            db.execute('INSERT INTO steps VALUES (?)', (json.dumps({'phase': 'held', 'binding': {'team': 'demo'}}),))
        self.assertEqual(storage.plan(self.home, self.source)['archive'], [])
        with sqlite3.connect(database) as db:
            db.execute('UPDATE steps SET body=?', (json.dumps({'phase': 'completed', 'binding': {'team': 'demo'}}),))
        result = storage.maintain(self.home, self.source, apply=True)
        self.assertFalse(old.exists())
        self.assertTrue(record.exists())
        self.assertIn(str(record), result['retired_sessions'])
        # The archived proof remains sufficient after the runtime is collected.
        self.assertEqual(storage.plan(self.home, self.source)['archive'], [])


if __name__ == '__main__':
    unittest.main()
