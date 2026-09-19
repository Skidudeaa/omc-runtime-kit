"""Install minimal zsh routing before interactive startup's IDE fast return.

Only a marked block is changed. Original bytes are saved before each change.
No aliases, security settings, or global npm executables are replaced.
"""
from pathlib import Path
import argparse
import os
import time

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


def render(source):
    if BEGIN in source or END in source:
        if source.count(BEGIN) != 1 or source.count(END) != 1:
            raise ValueError('Ambiguous OMC shell routing markers; preserve the file for review')
        start, end = source.index(BEGIN), source.index(END) + len(END)
        if start >= end:
            raise ValueError('Reversed OMC shell routing markers')
        return source[:start] + BLOCK.rstrip('\n') + source[end:]
    return source + ('\n' if source and not source.endswith('\n') else '') + BLOCK


def install_file(home, target):
    if target.is_symlink():
        raise ValueError(f'Symlinked {target.name} requires updating its managed source')
    before = target.read_bytes() if target.exists() else b''
    after = render(before.decode()).encode()
    if before == after:
        return {'changed': False, 'path': str(target)}
    backup = home / '.local/share/omc-shell-routing' / str(time.time_ns())
    backup.mkdir(parents=True)
    (backup / (target.name.lstrip('.') + '.before')).write_bytes(before)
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
    print(install(Path.home(), Path(os.environ['ZDOTDIR']) if os.environ.get('ZDOTDIR') else None))
