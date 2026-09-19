#!/usr/bin/env python3
"""Scope OMC orchestration to managed sessions or explicit user invocation."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

EXECUTION_SKILLS = {'team','autopilot','ralph','ultragoal','execute','launch','harbor','loft','autoresearch'}
REASON = ('OMC orchestration is not enabled in this ordinary session. Continue the user task with normal tools; do not retry via another CLI, change settings, or clean/stash/commit user files to satisfy OMC. The user can explicitly invoke /oh-my-claudecode:team or launch omc/omc-pair. Reading an OMC skill, generic delegation, or an agent-authored plan is not authorization.')


def managed(env: dict[str, str]) -> bool:
    if env.get('OMC_USER_REQUESTED') == '1':
        return True
    pane = env.get('TMUX_PANE')
    if not pane:
        return False
    result = subprocess.run(['tmux','display-message','-p','-t',pane,'#{session_name}'],capture_output=True,text=True,timeout=3)
    name = result.stdout.strip()
    return result.returncode == 0 and (name == 'omc' or name.startswith('omc-'))


def requests_orchestration(tool: str, payload: dict) -> bool:
    if tool == 'Skill':
        skill = str(payload.get('skill',''))
        parts = skill.split(':')
        return parts[-1] in EXECUTION_SKILLS and (len(parts) == 1 or any('omc' in p or 'claudecode' in p for p in parts[:-1]))
    if tool != 'Bash':
        return False
    command = str(payload.get('command',''))
    try:
        lexer = shlex.shlex(command,posix=True,punctuation_chars=';&|()')
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError:
        return bool(re.search(r'\bomc(?:-pair)?(?:\s|$)',command))
    for index, token in enumerate(tokens):
        name = Path(token).name
        if name not in {'omc','omc-pair','omc-pair-runtime','cli.cjs'}:
            continue
        if name == 'cli.cjs' and not any(s in token for s in ('omc','candidate','bridge/')):
            continue
        tail = tokens[index+1:]
        if name in {'omc', 'omc-pair'} and tail[:1] in (["--legacy"], ["--baseline"]):
            tail = tail[1:]
        first = tail[0] if tail else ''
        if first in {'--help','-h','--version','--check','--status','status','doctor','mission-board','cancel','verification','step','version','info','config','sessions','session','capabilities','hud'}:
            continue
        if first == 'team' and len(tail)>1 and tail[1] in {'api','status','shutdown','--help','-h'}:
            continue
        if name in {'omc', 'omc-pair'} or first in {'','team','autopilot','launch','ralph','ultragoal'}:
            return True
    return False


def grant_path(data: dict, root: Path) -> Path | None:
    identity = data.get('session_id')
    cwd = data.get('cwd')
    if not isinstance(identity,str) or not identity or not isinstance(cwd,str) or not cwd:
        return None
    key = hashlib.sha256((identity+'\0'+str(Path(cwd).resolve())).encode()).hexdigest()
    return root / (key+'.json')


def evaluate(event: str, data: dict, env: dict[str,str], root: Path) -> dict:
    path = grant_path(data,root)
    if event == 'prompt':
        # Only a direct user invocation creates consent. Do not guess from mentions,
        # quoted text, a plan, or natural language containing the word "team".
        match = re.match(r'^\s*/(?:(?:oh-my-claudecode|omc):)?([a-z-]+)(?:\s|$)',str(data.get('prompt','')))
        direct = re.match(r'^\s*(?:please\s+)?(?:use|run|start|launch)\s+(?:omc-pair|omc|oh-my-claudecode)(?:\s|$)',str(data.get('prompt','')),re.IGNORECASE)
        if path and ((match and match[1] in EXECUTION_SKILLS) or direct):
            root.mkdir(parents=True,exist_ok=True,mode=0o700)
            path.write_text(json.dumps({'source':'explicit_user_invocation','at':time.time()}))
            path.chmod(0o600)
        return {}
    if not requests_orchestration(str(data.get('tool_name','')),data.get('tool_input') or {}):
        return {}
    if managed(env) or (path and path.is_file() and not path.is_symlink()):
        return {}
    return {'hookSpecificOutput':{'hookEventName':'PreToolUse','permissionDecision':'deny','permissionDecisionReason':REASON}}


def main() -> int:
    data = json.load(sys.stdin)
    result = evaluate(sys.argv[1],data,dict(os.environ),Path.home()/'.local/share/omc-runtime-kit/entry-grants')
    print(json.dumps(result))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
