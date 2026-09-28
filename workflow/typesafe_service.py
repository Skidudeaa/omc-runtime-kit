#!/usr/bin/env python3
"""Attach the frozen Jev observer to opted-in OMC sessions, including older runtimes.

This companion never replaces a running runtime. It only opens one observation
window per session. Lifecycle and workers remain owned by the original monitor.
"""
from __future__ import annotations
import argparse
import fcntl
import json
from pathlib import Path
import shlex
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
STATE = Path.home() / '.local/share/omc-pair'


def attachments(state, sessions, projects):
    result = []
    for session in sessions:
        if not session.startswith('omc-pair-'):
            continue
        try:
            record = json.loads((state / 'sessions' / (session + '.json')).read_text())
            # Session metadata is created by the launcher, not inferred from shell prompts.
            project = Path(record['team_root']).parents[2].resolve()
            runtime = Path(record['candidate_root']) / 'bin/omc-pair-runtime'
            if project in projects and runtime.is_file():
                result.append((session, project, runtime))
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            continue
    return result


def tick(state=STATE):
    config = json.loads((Path.home() / '.config/omc/typesafe-direction.json').read_text())
    if config.get('mode') not in {'shadow', 'advise'}:
        return []
    projects = {Path(p).expanduser().resolve() for p in config.get('projects', [])}
    listing = subprocess.run(['tmux', 'list-sessions', '-F', '#{session_name}'], capture_output=True, text=True)
    if listing.returncode:
        return []
    attached = []
    for session, project, runtime in attachments(state, listing.stdout.splitlines(), projects):
        lock_path = state / 'throttle' / (session + '.jev.lock')
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue  # The integrated or companion observer is already alive.
        windows = subprocess.run(['tmux', 'list-windows', '-t', session, '-F', '#{window_name}'],
                                 capture_output=True, text=True)
        if windows.returncode or 'jev' in windows.stdout.splitlines():
            continue
        command = shlex.join([sys.executable, str(HERE / 'throttle.py'), '--observer-only',
                              '--session', session, '--project', str(project), '--runtime', str(runtime),
                              '--log', str(state / 'throttle' / (session + '.jev.jsonl'))])
        child = subprocess.run(['tmux', 'new-window', '-d', '-t', session, '-n', 'jev', command],
                               capture_output=True, text=True)
        if child.returncode == 0:
            attached.append({'session': session, 'project': str(project), 'observer': str(HERE)})
    return attached


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / 'jev-service.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        while True:
            try:
                for item in tick():
                    print(json.dumps({'event': 'attached', 'at': time.time(), **item}), flush=True)
            except Exception as error:
                print(json.dumps({'event': 'error', 'at': time.time(), 'error': type(error).__name__}), flush=True)
            if args.once:
                return 0
            time.sleep(10)


if __name__ == '__main__':
    raise SystemExit(main())
