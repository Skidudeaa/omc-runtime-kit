"""OMC's fixed verification contract and bounded, evidence-producing runner.

An integrity/provenance guard for cooperating agents, not a hostile-code sandbox.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time
import uuid


CONFIG_NAMES = {'conftest.py', 'pytest.ini', 'tox.ini', 'setup.cfg', 'pyproject.toml',
                'sitecustomize.py', 'usercustomize.py', 'jest.config.js', 'jest.config.ts',
                'vitest.config.ts', 'vitest.config.js', 'package.json', 'package-lock.json',
                'uv.lock', 'requirements.txt'}
INFRA = ('.githooks', '.claude/hooks', '.claude/settings.json', '.claude/settings.local.json',
         '.codex/hooks.json', '.codex/config.toml', 'scripts/tripwire.sh')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relative_file(root, name):
    if not isinstance(name, str) or not name or Path(name).is_absolute() or {'..', '.git', '.omc'} & set(Path(name).parts):
        raise ValueError('verification files must be repository-relative')
    path = root / name
    if not path.is_file() or any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('verification file is missing or linked: ' + name)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('verification file escapes workspace')
    return str(Path(name))


def names(root):
    data = subprocess.check_output(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard'], cwd=root)
    return sorted({os.fsdecode(n) for n in data.split(b'\0') if n and not {'.git', '.omc'} & set(Path(os.fsdecode(n)).parts)})


def infrastructure(name):
    return Path(name).name in CONFIG_NAMES or any(name == p or name.startswith(p + '/') for p in INFRA)


def protections(root):
    return {n for n in names(root) if infrastructure(n) or n.startswith('tests/adversarial/')}


def command(argv):
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a and '\0' not in a for a in argv):
        raise ValueError('verification argv must be a nonempty string array')
    return list(argv)


def validate_falsifiers(falsifiers):
    """Diagnose request fields before filesystem inspection or running checks."""
    if not isinstance(falsifiers, list):
        raise ValueError('falsifiers must be a list')
    seen = {'acceptance'}
    for index, item in enumerate(falsifiers):
        field = f'falsifiers[{index}]'
        if not isinstance(item, dict):
            raise ValueError(f'{field} must be an object')
        name = item.get('name')
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}', name):
            raise ValueError(f'{field}.name must be 1..80 letters, digits, underscores or hyphens, starting with a letter or digit')
        if name in seen:
            raise ValueError(f'{field}.name duplicates {name!r}; check names must be unique and acceptance is reserved')
        seen.add(name)
        if not isinstance(item.get('invariant'), str) or not item['invariant'].strip():
            raise ValueError(f'{field}.invariant must describe the behavior this check proves')
        files = item.get('files')
        if not isinstance(files, list) or not files or not all(isinstance(f, str) and f.strip() for f in files):
            raise ValueError(f'{field}.files must name the existing repository-relative test files and expectation helpers '
                             'to pin; [] is invalid even for npm test. Correct this request field and retry work add; '
                             'rerunning the suite does not repair the payload. Keep the check and its invariant.')
        try:
            command(item.get('argv'))
        except ValueError as error:
            raise ValueError(f'{field}.argv: {error}') from error


def prepare(root, acceptance_files, acceptance_argv, falsifiers, brief):
    validate_falsifiers(falsifiers)
    checks = [{'name': 'acceptance', 'invariant': brief, 'argv': command(acceptance_argv), 'files': acceptance_files}]
    for item in falsifiers:
        checks.append({'name': item['name'], 'invariant': item['invariant'], 'files': item['files'], 'argv': command(item.get('argv'))})
    pinned = protections(root)
    for check in checks:
        check['files'] = sorted({relative_file(root, f) for f in check['files']})
        pinned.update(check['files'])
        # Freeze executable selection before a worker can alter PATH. Repo scripts
        # must themselves be in the fixed inputs; shell argv remains reviewable.
        executable = check['argv'][0]
        resolved = os.path.abspath(root / executable) if '/' in executable else shutil.which(executable)
        if not resolved or not Path(resolved).is_file():
            raise ValueError('verification executable unavailable: ' + executable)
        check['argv'][0] = resolved  # Preserve provider symlinks across updates.
        if Path(resolved).is_relative_to(root) and str(Path(resolved).relative_to(root)) in names(root):
            relative = relative_file(root, str(Path(resolved).relative_to(root)))
            pinned.add(relative)
            # Run repository scripts in the bound worker, not the old baseline.
            check['argv'][0] = './' + relative
    sentinels = set(CONFIG_NAMES) | set(INFRA)
    for check in checks:
        for name in check['files']:
            parent = Path(name).parent
            while str(parent) != '.':
                sentinels.update(str(parent / n) for n in CONFIG_NAMES)
                parent = parent.parent
    pinned.update(n for n in sentinels if (root / n).is_file() or (root / n).is_symlink())
    hashes = {p: sha(root / relative_file(root, p)) for p in sorted(pinned)}
    return {'schema': 1, 'checks': checks, 'protected_hashes': hashes,
            'infrastructure': sorted(n for n in pinned if infrastructure(n)),
            'absent_configuration': sorted(n for n in sentinels if not (root / n).exists())}


def verify(root, contract):
    if not contract:
        return
    for name, expected in contract['protected_hashes'].items():
        if sha(root / relative_file(root, name)) != expected:
            raise ValueError('fixed verification input changed: ' + name)
    added = {n for n in names(root) if infrastructure(n)} - set(contract['infrastructure'])
    added.update(n for n in contract.get('absent_configuration', []) if (root / n).exists() or (root / n).is_symlink())
    if added:
        raise ValueError('new verification configuration requires contract review: ' + ', '.join(sorted(added)))


def environment(source=None):
    env = dict(os.environ if source is None else source)
    for key in list(env):
        if key.startswith(('PYTEST_', 'PYTHON', 'TRIPWIRE_', 'GIT_')) or key in {'NODE_OPTIONS', 'BASH_ENV', 'ENV'}:
            env.pop(key)
    env.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTHONDONTWRITEBYTECODE='1', GIT_TERMINAL_PROMPT='0')
    return env


def probe_pytest_harness(check, root, timeout=30):
    """Exercise pytest setup with a trivial test before freezing a worker contract.

    The real acceptance test may correctly fail on the baseline because the
    feature is missing. A sibling test instead checks plugin loading, package
    import and collection without executing that feature's assertions.
    """
    argv = check['argv']
    executable = Path(argv[0]).name
    module = len(argv) > 2 and argv[1:3] == ['-m', 'pytest']
    if not (module or executable in {'pytest', 'py.test'}):
        return None
    targets = []
    for index, arg in enumerate(argv[3:] if module else argv[1:], start=3 if module else 1):
        name = arg.split('::', 1)[0]
        if name.endswith('.py') and name in check['files']:
            targets.append((index, name))
    if not targets:
        return None
    parent = (root / targets[0][1]).parent
    if not parent.is_dir() or parent.is_symlink():
        raise ValueError('pytest harness target directory is missing or linked')
    path = parent / f'test_omc_harness_{uuid.uuid4().hex}.py'
    if path.exists():
        raise ValueError('pytest harness probe path already exists')
    path.write_text('def test_omc_harness_probe():\n    assert True\n')
    try:
        positions = {index for index, _ in targets}
        probe_argv = [arg for index, arg in enumerate(argv) if index not in positions]
        probe_argv.append(str(path.relative_to(root)))
        # Keep pytest from leaving a cache in the clean registration workspace.
        probe_argv.extend(['-p', 'no:cacheprovider'])
        try:
            result = subprocess.run(probe_argv, cwd=root, env=environment(), capture_output=True,
                                    text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise ValueError('pytest harness probe timed out before worker registration') from exc
        if result.returncode:
            detail = (result.stdout + result.stderr).strip()[-1200:]
            raise ValueError(f'pytest harness failed before worker registration (exit {result.returncode}): {detail}')
        return {'argv': probe_argv, 'returncode': 0}
    finally:
        path.unlink()


def run_checks(checks, root, folder, identity, timeout, started_child, verify_inputs=lambda: None, clean_environment=True):
    """One process group per check, one total deadline, fresh environment each time."""
    results = []
    deadline = time.monotonic() + timeout
    for check in checks:
        output = folder / f"check-{identity}-{check['name']}.txt"
        began = time.monotonic()
        rc, error = 125, None
        with output.open('xb') as handle:
            try:
                verify_inputs()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(check['argv'], timeout)
                child = subprocess.Popen(check['argv'], cwd=root, env=environment() if clean_environment else dict(os.environ), stdout=handle,
                                         stderr=subprocess.STDOUT, start_new_session=True)
                try:
                    started_child(child)
                    rc = child.wait(timeout=remaining)
                finally:
                    # A returned parent must not leave background writers alive.
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    child.wait()
                verify_inputs()
            except subprocess.TimeoutExpired:
                rc, error = 124, 'verification deadline exceeded'
            except (OSError, ValueError) as exc:
                rc, error = 125, str(exc)
            if error:
                handle.write(('\nOMC TRIPPED: ' + error + '\n').encode())
        results.append({'name': check['name'], 'invariant': check['invariant'], 'argv': check['argv'],
                        'ok': rc == 0, 'returncode': rc, 'error': error, 'output': str(output),
                        'output_sha256': sha(output), 'seconds': time.monotonic() - began})
        if rc:
            break
    return results
