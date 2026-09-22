"""Choose a capability-checked Python entry point that survives package upgrades."""
from pathlib import Path
import shlex
import subprocess
import sys


def entrypoints(executable):
    path = Path(executable).absolute()  # Preserve provider/venv symlinks.
    # Version-manager shims (pyenv, asdf, mise) choose an interpreter from the
    # caller's directory and environment at run time. A pinned shim is not a
    # stable entry point, including when reached through a symlink.
    if 'shims' in (path.parent.name, path.resolve().parent.name):
        return []
    if 'Cellar' not in path.parts:
        return [str(path)]
    index = path.parts.index('Cellar')
    prefix = Path(*path.parts[:index])
    formula = path.parts[index + 1]
    # A resolved Homebrew keg is disposable. Neither launchers nor shebangs
    # may pin it, even when it happens to exist during installation.
    return [str(prefix / 'bin/python3'), str(prefix / 'opt' / formula / 'bin' / path.name)]


def pinned_interpreters(script):
    """Interpreters an installed launcher already runs, from its #! or `exec PYTHON ...` line.

    Returns [] when the script is absent or names no absolute Python path.
    """
    path = Path(script)
    if not path.is_file():
        return []
    found = []
    for line in path.read_text(errors='replace').splitlines():
        if line.startswith('#!'):
            words = line[2:].split()[:1]
        elif line.strip().startswith('exec '):
            words = shlex.split(line)[1:2]
        else:
            continue
        found.extend(w for w in words if Path(w).is_absolute() and 'python' in Path(w).name)
    return found


def select_python(candidates=None, *, psutil=False):
    probe = 'import sys, sqlite3, tomllib; assert sys.version_info >= (3, 11)'
    if psutil:
        probe += '; import psutil; psutil.Process().pid'
    defaults = [getattr(sys, '_base_executable', sys.executable), sys.executable]
    choices = [p for c in (candidates or defaults) if c for p in entrypoints(c)]
    for path in dict.fromkeys(choices):
        try:
            result = subprocess.run([path, '-c', probe], capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0:
            return path
    capability = ' with psutil process inspection' if psutil else ''
    raise ValueError(f'No stable Python 3.11+ entry point{capability}; checked: {choices}')
