"""Host executable discovery shared by source tools and frozen candidates."""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import sys
import subprocess


def prefer_managed_commands():
    """Direct wrapper invocations must not inherit npm-first IDE PATH order."""
    preferred = [str(Path.home() / '.local/bin')]
    if os.environ.get('OMC_TEAM_WORKER'):
        preferred.insert(0, str(Path.home() / '.local/omc-worker-bin'))
    existing = os.environ.get('PATH', '').split(os.pathsep)
    os.environ['PATH'] = os.pathsep.join(preferred + [p for p in existing if p not in preferred])


def executable(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"Required OMC executable missing from PATH: {name}")
    return str(Path(path).absolute())


def legacy_entry() -> Path:
    # Linux's reviewed wrapper supplies root-compatible permissions; never
    # resolve `omc` through PATH here, which would recurse into this launcher.
    if sys.platform == 'linux':
        return Path.home() / '.local/bin/omc-legacy'
    return Path('/opt/homebrew/bin/omc')


def lead_permissions() -> list[str]:
    # Claude rejects bypassPermissions under root. Keep ordinary Mac behavior
    # and use the already-reviewed Linux acceptance mode, not sandbox bypass.
    return ['--permission-mode', 'acceptEdits'] if sys.platform == 'linux' and os.geteuid() == 0 else []


def process_cwd(pid: int) -> str | None:
    if sys.platform == 'linux':
        try:
            return str(Path(f'/proc/{pid}/cwd').resolve(strict=True))
        except (OSError, RuntimeError):
            return None
    result = subprocess.run([executable('lsof'), '-a', '-p', str(pid), '-d', 'cwd', '-Fn'],
                            capture_output=True, text=True, timeout=10)
    return next((line[1:] for line in result.stdout.splitlines() if line.startswith('n/')), None)


def linux_descendants(root: int, proc: Path = Path('/proc')) -> list[dict]:
    # Tmux sets COLUMNS, which truncates `ps ... args=` before worker overrides.
    # Read exact NUL-delimited argv from procfs; ps is used only for numeric IDs.
    output = subprocess.check_output(['ps', '-axo', 'pid=,ppid='], text=True)
    rows = [tuple(map(int, line.split())) for line in output.splitlines() if line.strip()]
    owned = {root}
    for _ in range(64):
        found = {pid for pid, parent in rows if parent in owned}
        if found <= owned:
            break
        owned |= found
    result = []
    for pid, _ in rows:
        if pid not in owned:
            continue
        try:
            argv = [os.fsdecode(part) for part in (proc / str(pid) / 'cmdline').read_bytes().split(b'\0') if part]
        except (FileNotFoundError, ProcessLookupError):
            continue
        if argv:
            result.append({'pid': pid, 'argv': argv})
    return result
