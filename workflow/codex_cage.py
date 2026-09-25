"""Trust exactly OMC's frozen hook for this worker invocation, without global edits.

Ask the installed CLI for hook identities/hashes instead of copying a changing
hash algorithm. Discovery starts no model/thread and executes no session hooks.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import selectors
import shlex
import subprocess
import sys
import time
try:
    from python_runtime import select_python
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime'))
    from python_runtime import select_python


ABIDE_CONFIG = Path.home() / '.config/claude-omc/abide.json'
EVENT_NAMES = {'PreToolUse':'preToolUse', 'PostToolUse':'postToolUse', 'UserPromptSubmit':'userPromptSubmit', 'Stop':'stop'}


def toml(value):
    if isinstance(value, dict):
        return '{' + ','.join(json.dumps(k) + '=' + toml(v) for k, v in value.items()) + '}'
    if isinstance(value, list):
        return '[' + ','.join(toml(v) for v in value) + ']'
    return json.dumps(value)


def list_hooks(real, cwd, overrides):
    argv = [real, '-c', 'features.hooks=true', '-c', 'features.plugins=false']
    for assignment in overrides:
        argv += ['-c', assignment]
    child = subprocess.Popen([*argv, 'app-server'], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, start_new_session=True)
    selector = selectors.DefaultSelector()
    selector.register(child.stdout, selectors.EVENT_READ)
    def call(identity, method, params):
        child.stdin.write(json.dumps({'id': identity, 'method': method, 'params': params}) + '\n')
        child.stdin.flush()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if not selector.select(.2):
                continue
            line = child.stdout.readline()
            if not line:
                raise ValueError('Codex hook discovery exited without a response')
            item = json.loads(line)
            if item.get('id') == identity:
                if 'error' in item:
                    raise ValueError('Installed Codex cannot describe its hook configuration')
                return item['result']
        raise ValueError('Codex hook discovery timed out before worker launch')
    try:
        call(1, 'initialize', {'clientInfo': {'name':'omc-cage-admission','version':'1'},
                               'capabilities': {'experimentalApi':True}})
        child.stdin.write('{"method":"initialized"}\n')
        child.stdin.flush()
        data = call(2, 'hooks/list', {'cwds':[str(cwd)]})['data']
        if len(data) != 1 or data[0].get('errors'):
            raise ValueError('Codex hook configuration contains errors; worker has not launched')
        return data[0]['hooks']
    finally:
        selector.close()
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        child.stdin.close()
        child.stdout.close()


def project_root(cwd):
    """Main checkout of cwd's repository, so a linked worker worktree resolves to its project."""
    result = subprocess.run(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir'], cwd=cwd,
                            capture_output=True, text=True, timeout=5)
    return Path(result.stdout.strip()).parent.resolve() if result.returncode == 0 else None


def abide_install(cwd):
    """(node, hook) when this host opted cwd's project into Abide, else None.

    ABIDE_CONFIG is {"node": path, "hook": path to abide-hook.js, "projects": [main checkout paths]}.
    Raises ValueError when an opted-in project's node or hook is missing.
    """
    if not ABIDE_CONFIG.is_file():
        return None
    config = json.loads(ABIDE_CONFIG.read_text())
    if str(project_root(cwd)) not in config['projects']:
        return None
    node, hook = Path(config['node']), Path(config['hook'])
    if not (node.is_file() and hook.is_file()):
        raise ValueError('Abide is enabled for this project but its node or hook is missing; worker has not launched')
    return node, hook


def abide_groups(cwd):
    """Abide's Codex hook groups for an opted-in project, else {}.

    SessionStart is left out: its rubric-compile request would take over a worker's step.
    """
    install = abide_install(cwd)
    if install is None:
        return {}
    node, hook = install
    def group(name, timeout, matcher=None):
        entry = {'hooks': [{'type':'command', 'command':shlex.join([str(node), str(hook), name]), 'timeout':timeout}]}
        return [{'matcher':matcher, **entry} if matcher else entry]
    return {'UserPromptSubmit': group('turn-start', 10), 'PostToolUse': group('post-tool-use', 20, 'apply_patch'),
            'Stop': group('stop', 30)}


def overrides(real, cwd, runtime):
    command = shlex.join([select_python(), str(runtime / 'cage.py')])
    groups = {'PreToolUse': [{'matcher':'Bash|apply_patch', 'hooks':[{'type':'command', 'command':command, 'timeout':10}]}],
              **abide_groups(cwd)}
    base = [f'hooks.{event}=' + toml(value) for event, value in groups.items()]
    hooks = list_hooks(real, cwd, base)
    owned = []
    for event, value in groups.items():
        for group in value:
            found = [h for h in hooks if h.get('source') == 'sessionFlags' and h.get('eventName') == EVENT_NAMES[event]
                     and h.get('command') == group['hooks'][0]['command'] and h.get('matcher') == group.get('matcher')]
            if len(found) != 1:
                raise ValueError(f'Installed Codex did not load the exact OMC {event} hook; worker has not launched')
            owned.append(found[0])
    keys = {own['key'] for own in owned}
    state = {h['key']: {'enabled':False} for h in hooks if not h.get('isManaged')}
    for own in owned:
        state[own['key']] = {'enabled':True, 'trusted_hash':own['currentHash']}
    result = [*base, 'hooks.state=' + toml(state)]
    verified = list_hooks(real, cwd, result)
    for own in owned:
        if not any(h['key'] == own['key'] and h.get('enabled') and h.get('trustStatus') == 'trusted'
                   and h.get('currentHash') == own['currentHash'] for h in verified):
            raise ValueError('Codex did not accept exact OMC hook trust; worker has not launched')
    if any(h.get('enabled') and not h.get('isManaged') and h['key'] not in keys for h in verified):
        raise ValueError('Unrelated Codex hooks remain enabled; worker has not launched')
    return ['features.hooks=true', *result]


if __name__ == '__main__':
    try:
        print(json.dumps(overrides(sys.argv[1], Path.cwd(), Path(__file__).resolve().parent)))
    except (OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(2)
