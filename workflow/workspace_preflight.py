"""Read-only admission checks before allocating a supervised worker."""
import os
from pathlib import Path
import tomllib
import tempfile


def linked_repository(root):
    """Resolve a registered linked worktree, never a clone or copied .git file.

    Match Codex's main-checkout trust boundary, including the backlink and
    common-directory checks. Read metadata only; do not run repository hooks.
    """
    def metadata(path):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            raise ValueError('invalid Git metadata')
        return path.read_text().strip()
    try:
        pointer = metadata(root / '.git')
        if not pointer.startswith('gitdir:'):
            return None
        directory = root / pointer[len('gitdir:'):].strip()
        if directory.is_symlink():
            return None
        directory = directory.resolve(strict=True)
        common = directory.parent.parent
        main = common.parent
        backlink = directory / metadata(directory / 'gitdir')
        if (directory.parent.name != 'worktrees' or common.name != '.git'
                or backlink.name != '.git' or backlink.parent.resolve(strict=True) != root
                or (directory / metadata(directory / 'commondir')).resolve(strict=True) != common
                or (main / '.git').is_symlink() or not (main / '.git').is_dir()):
            return None
        return main
    except (OSError, ValueError, UnicodeError):
        return None


def require_workspace_trust(workspace, codex_home=None):
    """Conservative trust check; never writes config or answers a trust prompt.

    Explicit user-config trust on the workspace or its verified main Git
    checkout counts. An explicit workspace denial always wins.
    A separately cloned repository does not inherit its parent's trust.
    Conflicting aliases and explicit distrust fail
    closed. Project-local TOML cannot grant itself trust.
    """
    root = Path(workspace).resolve(strict=True)
    home = Path(codex_home or os.environ.get('CODEX_HOME', Path.home() / '.codex')).expanduser()
    config = home / 'config.toml'
    projects = tomllib.loads(config.read_text()).get('projects', {}) if config.exists() else {}
    matches = []
    main_matches = []
    main = linked_repository(root)
    for name, settings in projects.items():
        path = Path(name).expanduser()
        if not path.is_absolute():
            continue
        canonical = path.resolve()
        if root == canonical:
            matches.append((len(canonical.parts), settings.get('trust_level'), name))
        if main == canonical:
            main_matches.append((len(canonical.parts), settings.get('trust_level'), name))
    nearest = matches or main_matches
    broad = {Path('/').resolve(), Path('/tmp').resolve(), Path('/private/tmp').resolve(), Path(tempfile.gettempdir()).resolve()}
    if not nearest or any(level != 'trusted' or Path(name).expanduser().resolve() in broad for _, level, name in nearest):
        raise ValueError(
            f'workspace_trust_required: {root}. No worker was started. Open Codex interactively '
            'in this exact repository and review its trust prompt, then rerun step preflight. '
            'For new work, prefer a Git linked worktree of an explicitly trusted checkout; '
            'a new clone never inherits parent trust. '
            'Do not trust /tmp, /private/tmp, or another broad parent to bypass this check; '
            'do not reset the ledger or spend a worker attempt on a trust prompt.')
    return {'workspace': str(root), 'codex_trust': 'trusted',
            'trust_boundary': str(root if matches else main),
            'trust_source': [name for _, _, name in nearest]}


def is_team_start(args):
    return bool(args and args[0] == 'team' and (len(args) == 1 or args[1] not in {
        'api', 'status', 'shutdown', 'help', '--help', '-h'}))
