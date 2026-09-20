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


def overrides(real, cwd, runtime):
    command = shlex.join([select_python(), str(runtime / 'cage.py')])
    groups = [{'matcher':'Bash|apply_patch', 'hooks':[{'type':'command', 'command':command, 'timeout':10}]}]
    base = ['hooks.PreToolUse=' + toml(groups)]
    hooks = list_hooks(real, cwd, base)
    owned = [h for h in hooks if h.get('source') == 'sessionFlags' and h.get('eventName') == 'preToolUse'
             and h.get('command') == command and h.get('matcher') == 'Bash|apply_patch']
    if len(owned) != 1:
        raise ValueError('Installed Codex did not load the exact OMC cage; worker has not launched')
    own = owned[0]
    state = {h['key']: {'enabled':False} for h in hooks if not h.get('isManaged')}
    state[own['key']] = {'enabled':True, 'trusted_hash':own['currentHash']}
    result = [*base, 'hooks.state=' + toml(state)]
    verified = list_hooks(real, cwd, result)
    if not any(h['key'] == own['key'] and h.get('enabled') and h.get('trustStatus') == 'trusted'
               and h.get('currentHash') == own['currentHash'] for h in verified):
        raise ValueError('Codex did not accept exact OMC hook trust; worker has not launched')
    if any(h.get('enabled') and not h.get('isManaged') and h['key'] != own['key'] for h in verified):
        raise ValueError('Unrelated Codex hooks remain enabled; worker has not launched')
    return ['features.hooks=true', *result]


if __name__ == '__main__':
    try:
        print(json.dumps(overrides(sys.argv[1], Path.cwd(), Path(__file__).resolve().parent)))
    except (OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(2)
