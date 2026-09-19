"""Read-only admission checks before allocating a supervised worker."""
import os
from pathlib import Path
import tomllib
import tempfile


def require_workspace_trust(workspace, codex_home=None):
    """Conservative trust check; never writes config or answers a trust prompt.

    Only explicit user-config trust on the canonical workspace or its nearest
    configured ancestor counts. Conflicting aliases and explicit distrust fail
    closed. Project-local TOML cannot grant itself trust.
    """
    root = Path(workspace).resolve(strict=True)
    home = Path(codex_home or os.environ.get('CODEX_HOME', Path.home() / '.codex')).expanduser()
    config = home / 'config.toml'
    projects = tomllib.loads(config.read_text()).get('projects', {}) if config.exists() else {}
    matches = []
    for name, settings in projects.items():
        path = Path(name).expanduser()
        if not path.is_absolute():
            continue
        canonical = path.resolve()
        if root == canonical or canonical in root.parents:
            matches.append((len(canonical.parts), settings.get('trust_level'), name))
    nearest = [row for row in matches if row[0] == max((r[0] for r in matches), default=-1)]
    broad = {Path('/').resolve(), Path('/tmp').resolve(), Path('/private/tmp').resolve(), Path(tempfile.gettempdir()).resolve()}
    if not nearest or any(level != 'trusted' or Path(name).expanduser().resolve() in broad for _, level, name in nearest):
        raise ValueError(
            f'workspace_trust_required: {root}. No worker was started. Open Codex interactively '
            'in this exact repository and review its trust prompt, then rerun step preflight. '
            'Do not trust /tmp, /private/tmp, or another broad parent to bypass this check; '
            'do not reset the ledger or spend a worker attempt on a trust prompt.')
    return {'workspace': str(root), 'codex_trust': 'trusted', 'trust_source': [name for _, _, name in nearest]}


def is_team_start(args):
    return bool(args and args[0] == 'team' and (len(args) == 1 or args[1] not in {
        'api', 'status', 'shutdown', 'help', '--help', '-h'}))
