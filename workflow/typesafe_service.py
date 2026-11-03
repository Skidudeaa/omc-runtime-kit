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

import throttle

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


SURVIVAL_SECONDS = 60
MAX_BACKOFF_SECONDS = 3600


def tick(state=STATE, history: dict | None = None, now=None) -> list[dict]:
    """Attach one observer per eligible session; return attach and suppression events.

    An observer runs only while throttle.lead_alive() holds, so attaching uses that
    same predicate. Without it, a session kept open by dead remain-on-exit worker
    panes was re-attached every tick for 42 hours (2026-10-03, ~15k observers that
    each exited in 75 ms). `history` remembers attaches across ticks: an observer
    gone within SURVIVAL_SECONDS backs its session off exponentially.
    """
    history = {} if history is None else history
    now = time.time() if now is None else now
    config = json.loads((Path.home() / '.config/omc/typesafe-direction.json').read_text())
    if config.get('mode') not in {'shadow', 'advise'}:
        return []
    projects = {Path(p).expanduser().resolve() for p in config.get('projects', [])}
    listing = subprocess.run(['tmux', 'list-sessions', '-F', '#{session_name}'], capture_output=True, text=True)
    if listing.returncode:
        return []
    live = listing.stdout.splitlines()
    for session in [s for s in history if s not in live]:
        del history[session]
    events = []
    for session, project, runtime in attachments(state, live, projects):
        entry = history.setdefault(session, {'attached_at': None, 'delay': 0, 'until': 0})
        if now < entry['until']:
            continue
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
        if not throttle.lead_alive(session):
            continue
        if entry['attached_at'] is not None and now - entry['attached_at'] < SURVIVAL_SECONDS:
            entry['delay'] = min(MAX_BACKOFF_SECONDS, max(SURVIVAL_SECONDS, entry['delay'] * 2))
            entry['until'], entry['attached_at'] = now + entry['delay'], None
            events.append({'event': 'suppressed', 'session': session, 'retry_in_seconds': entry['delay'],
                           'reason': 'observer exited within %ds of attach' % SURVIVAL_SECONDS})
            continue
        if entry['attached_at'] is not None:
            entry['delay'] = 0  # The previous observer lived; its exit was ordinary.
        command = shlex.join([sys.executable, str(HERE / 'throttle.py'), '--observer-only',
                              '--session', session, '--project', str(project), '--runtime', str(runtime),
                              '--log', str(state / 'throttle' / (session + '.jev.jsonl'))])
        child = subprocess.run(['tmux', 'new-window', '-d', '-t', session, '-n', 'jev', command],
                               capture_output=True, text=True)
        if child.returncode == 0:
            entry['attached_at'] = now
            events.append({'event': 'attached', 'session': session, 'project': str(project), 'observer': str(HERE)})
    return events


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
        history: dict = {}
        while True:
            try:
                for item in tick(history=history):
                    print(json.dumps({'at': time.time(), **item}), flush=True)
            except Exception as error:
                print(json.dumps({'event': 'error', 'at': time.time(), 'error': type(error).__name__}), flush=True)
            if args.once:
                return 0
            time.sleep(10)


if __name__ == '__main__':
    raise SystemExit(main())
