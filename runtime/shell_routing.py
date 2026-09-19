"""Install managed shell routing and subscription-only OMC entry functions.

Only a marked block is changed. Original bytes are saved before each change.
No aliases, security settings, or global npm executables are replaced.
"""
from pathlib import Path
import argparse
import os
import time
import sys

BEGIN = '# >>> OMC managed command routing >>>'
END = '# <<< OMC managed command routing <<<'
BLOCK = '''# >>> OMC managed command routing >>>
# .zshenv runs for IDE command shells too, before .zshrc's early return.
if [[ -x "$HOME/.local/bin/omc" ]]; then
  typeset -U path
  path=("$HOME/.local/bin" $path)
  if [[ -n "${OMC_TEAM_WORKER:-}" ]]; then
    path=("$HOME/.local/omc-worker-bin" $path)
  fi
  export PATH
fi
# <<< OMC managed command routing <<<
'''


BASH_BLOCK = '''# >>> OMC managed command routing >>>
# Keep API credentials available to SDKs; OMC uses the Claude subscription.
# Absolute managed paths avoid aliases, npm PATH order, and function recursion.
omc() { env -u ANTHROPIC_API_KEY "$HOME/.local/bin/omc" "$@"; }
omc-pair() { env -u ANTHROPIC_API_KEY "$HOME/.local/bin/omc-pair" "$@"; }
omc-check() { env -u ANTHROPIC_API_KEY "$HOME/.local/bin/omc-check" "$@"; }
# <<< OMC managed command routing <<<
'''


def render(source, block=BLOCK):
    if BEGIN in source or END in source:
        if source.count(BEGIN) != 1 or source.count(END) != 1:
            raise ValueError('Ambiguous OMC shell routing markers; preserve the file for review')
        start, end = source.index(BEGIN), source.index(END) + len(END)
        if start >= end:
            raise ValueError('Reversed OMC shell routing markers')
        return source[:start] + block.rstrip('\n') + source[end:]
    return source + ('\n' if source and not source.endswith('\n') else '') + block


def install_file(home, target, block=BLOCK):
    if target.is_symlink():
        raise ValueError(f'Symlinked {target.name} requires updating its managed source')
    before = target.read_bytes() if target.exists() else b''
    after = render(before.decode(), block).encode()
    if before == after:
        return {'changed': False, 'path': str(target)}
    backup = home / '.local/share/omc-shell-routing' / str(time.time_ns())
    backup.mkdir(parents=True, mode=0o700)
    saved = backup / (target.name.lstrip('.') + '.before')
    saved.write_bytes(before)
    saved.chmod(0o600)
    temporary = target.with_name(target.name + '.omc-tmp')
    with temporary.open('xb') as handle:
        handle.write(after)
    temporary.chmod(target.stat().st_mode & 0o777 if target.exists() else 0o644)
    temporary.replace(target)
    return {'changed': True, 'path': str(target), 'backup': str(backup)}


def install(home, zdotdir=None):
    # macOS /etc/zprofile runs path_helper after .zshenv. Reassert routing
    # after it as well, preserving the worker process-inspection helper.
    return [install_file(home, (zdotdir or home) / name)
            for name in ('.zshenv', '.zprofile')]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--install', action='store_true', required=True)
    parser.parse_args()
    if sys.platform == 'linux':
        print(install_file(Path.home(), Path.home() / '.bashrc', BASH_BLOCK))
    else:
        print(install(Path.home(), Path(os.environ['ZDOTDIR']) if os.environ.get('ZDOTDIR') else None))
