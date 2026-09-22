from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
from python_runtime import entrypoints, pinned_interpreters, select_python


class PythonRuntimeTests(unittest.TestCase):
    def test_generated_launcher_survives_keg_removal_and_alias_upgrade(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'brew'
            old = root / 'Cellar/python@3.14/old/bin/python3'
            new = root / 'Cellar/python@3.14/new/bin/python3'
            for path in (old, new):
                path.parent.mkdir(parents=True)
                path.write_text('#!/bin/sh\nexec ' + shlex.quote(sys.executable) + ' "$@"\n')
                path.chmod(0o755)
            alias = root / 'bin/python3'
            alias.parent.mkdir()
            alias.symlink_to(old)
            selected = select_python([str(old)])
            self.assertEqual(selected, str(alias))
            launcher = root / 'omc-fixture'
            launcher.write_text('#!/bin/sh\nexec ' + shlex.quote(selected) + ' "$@"\n')
            launcher.chmod(0o755)
            alias.unlink()
            alias.symlink_to(new)
            old.unlink()
            result = subprocess.run([str(launcher), '-c', 'import sqlite3,tomllib; print("ready")'],
                                    check=True, capture_output=True, text=True)
            self.assertEqual(result.stdout.strip(), 'ready')

    def test_missing_candidate_falls_through_without_crashing(self):
        self.assertEqual(select_python(['/does-not-exist/python3', sys.executable]),
                         select_python([sys.executable]))

    def test_default_launcher_outlives_invoking_project_virtualenv(self):
        with tempfile.TemporaryDirectory() as temp:
            venv = Path(temp) / 'project-venv'
            subprocess.run([sys.executable, '-m', 'venv', '--without-pip', str(venv)], check=True)
            code = ('import sys; sys.path.insert(0, ' + repr(str(Path(__file__).resolve().parents[1] / 'runtime'))
                    + '); from python_runtime import select_python; print(select_python())')
            selected = subprocess.check_output([str(venv / 'bin/python'), '-c', code], text=True).strip()
            self.assertNotIn(str(venv), selected)
            (venv / 'bin/python').unlink()
            subprocess.run([selected, '-c', 'import sqlite3,tomllib'], check=True)

    def test_never_falls_back_to_disposable_cellar_path(self):
        with mock.patch('python_runtime.subprocess.run', side_effect=FileNotFoundError):
            with self.assertRaisesRegex(ValueError, 'stable Python'):
                select_python(['/brew/Cellar/python@3.14/removed/bin/python3'])

    def test_preserves_virtualenv_and_provider_symlinks(self):
        self.assertEqual(entrypoints('/opt/homebrew/bin/python3'), ['/opt/homebrew/bin/python3'])
        self.assertEqual(entrypoints('/work/venv/bin/python'), ['/work/venv/bin/python'])

    def test_reads_interpreter_pinned_by_installed_launcher_or_helper(self):
        with tempfile.TemporaryDirectory() as temp:
            launcher, helper, env = Path(temp) / 'omc', Path(temp) / 'ps', Path(temp) / 'tool'
            launcher.write_text('#!/bin/sh\nexec /opt/homebrew/opt/python@3.14/bin/python3.14 /kit/workflow/launcher.py "$@"\n')
            helper.write_text('#!/Library/Frameworks/Python.framework/Versions/3.11/bin/python3\nimport psutil\n')
            env.write_text('#!/usr/bin/env python3\nprint(1)\n')
            self.assertEqual(pinned_interpreters(launcher), ['/opt/homebrew/opt/python@3.14/bin/python3.14'])
            self.assertEqual(pinned_interpreters(helper), ['/Library/Frameworks/Python.framework/Versions/3.11/bin/python3'])
            self.assertEqual(pinned_interpreters(env), [])
            self.assertEqual(pinned_interpreters(Path(temp) / 'missing'), [])

    def test_version_manager_shims_are_never_pinned(self):
        with tempfile.TemporaryDirectory() as temp:
            shim = Path(temp) / '.pyenv/shims/python3'
            shim.parent.mkdir(parents=True)
            shim.write_text('#!/bin/sh\nexec pyenv exec python3 "$@"\n')
            shim.chmod(0o755)
            alias = Path(temp) / 'bin/python3'
            alias.parent.mkdir()
            alias.symlink_to(shim)
            self.assertEqual(entrypoints(str(shim)), [])
            self.assertEqual(entrypoints(str(alias)), [])
            with mock.patch('python_runtime.subprocess.run', return_value=subprocess.CompletedProcess([], 0)) as run:
                self.assertEqual(select_python([str(shim), str(alias), '/framework/python3'], psutil=True), '/framework/python3')
                self.assertEqual([call.args[0][0] for call in run.call_args_list], ['/framework/python3'])

    def test_process_helper_requires_psutil_and_uses_capable_alternative(self):
        with mock.patch('python_runtime.subprocess.run', side_effect=[
                subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], 0)]) as run:
            self.assertEqual(select_python(['/new/python3', '/framework/python3'], psutil=True), '/framework/python3')
            self.assertIn('import psutil', run.call_args.args[0][2])

    def test_timeout_or_incompatible_interpreter_is_rejected(self):
        for result in [subprocess.CompletedProcess([], 1), subprocess.TimeoutExpired('python', 10)]:
            with self.subTest(result=result), mock.patch('python_runtime.subprocess.run') as run:
                if isinstance(result, Exception): run.side_effect = result
                else: run.return_value = result
                with self.assertRaisesRegex(ValueError, 'stable Python'):
                    select_python(['/incompatible/python3'])
