"""Attempt-local budget and lead decisions. Only the supervisor and lead write these receipts."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import time
import uuid

import mod_transport


LEAD_CHECKPOINT_POLICY = {"interval": 300, "grace": 120, "hold": 900}


def owned_file(name: str, scope: list[str]) -> bool:
    """Only literal files and subtrees in the assignment are writable by an Opus worker."""
    path = Path(name)
    if (path.is_absolute() or not path.parts or ".." in path.parts
            or {".git", ".claude", ".codex", ".gemini", ".omc", ".abide"}.intersection(path.parts)
            or path.name in {"AGENTS.md", "CLAUDE.md", "GEMINI.md", ".env"}):
        return False
    return any(not Path(item).is_absolute() and ".." not in Path(item).parts
               and path.is_relative_to(Path(item)) for item in scope)


def read(path, default=None):
    return json.loads(path.read_bytes()) if path.exists() else default


@contextmanager
def lock(directory):
    with (directory / 'race.lock').open('a+') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def prepare(directory, workspace, allowance):
    path = '.omc-scratch-' + uuid.uuid4().hex
    (workspace / path).mkdir(mode=0o700)
    mod_transport.write_json(directory / 'scratch.json', {'path': path})
    # A solo primary automatically claims the spare quarter when it needs it.
    # Once claimed, that share can never also authorize a live rival.
    mod_transport.write_json(directory / 'race-budget.json', {
        'state': 'available', 'tokens': allowance['max_tokens']//4,
        'seconds': allowance['max_seconds']//4})
    return path


def limits(directory, launch, elapsed, used):
    tokens, seconds = launch['token_allowance'], launch['timeout_seconds']
    path = directory / 'race-budget.json'
    info = read(path, {})
    if not info or info['state'] == 'primary':
        return tokens, seconds
    primary_tokens = tokens - info['tokens']
    primary_seconds = seconds - info['seconds']
    if info['state'] == 'available' and (used >= primary_tokens or elapsed >= primary_seconds):
        with lock(directory):
            info = read(path)
            if info['state'] == 'available':
                mod_transport.write_json(path, {**info, 'state': 'primary'})
                return tokens, seconds
            if info['state'] == 'primary':
                return tokens, seconds
    if info['state'] == 'rival':
        return tokens - info['tokens'], seconds - info['seconds']
    return primary_tokens, primary_seconds


def reserve(directory, identifier, tokens, seconds, target):
    path = directory / 'race-budget.json'
    with lock(directory):
        info = read(path)
        if not info:
            raise ValueError('This attempt predates live race reservations')
        if info.get('id') == identifier:
            if info.get('target') != target or any(v is not None and info[k] != v for k,v in [('tokens',tokens),('seconds',seconds)]):
                raise ValueError('Race id already bound to another request')
            return info
        if info['state'] != 'available':
            raise ValueError('This attempt already allocated its live race allowance')
        allocation = dict(info)
        for key, requested in (('tokens', tokens), ('seconds', seconds)):
            value = info[key] if requested is None else requested
            if type(value) is not int or not 0 < value <= info[key]:
                raise ValueError(f'Live race {key} must fit the available reservation of {info[key]}')
            allocation[key] = value
        allocation.update(state='rival', id=identifier, target=target, at=time.time())
        mod_transport.write_json(path, allocation)
        return allocation


def checkpoint_decision_path(directory, identifier):
    return directory / "checkpoint-decisions" / f"{identifier}.json"


def pending_checkpoint(directory):
    checkpoint = read(directory / "checkpoint.json")
    if checkpoint and not checkpoint_decision_path(directory, checkpoint["id"]).is_file():
        return checkpoint
    return None


class LeadCheckpoints:
    """The supervisor freezes a running Astra turn when a lead decision is overdue."""

    def __init__(self, directory, policy):
        self.directory = directory
        self.policy = policy
        self.next_elapsed = policy["interval"] if policy else None
        self.current = None
        self.direction = {}

    def accept(self, elapsed):
        decision = read(checkpoint_decision_path(self.directory, self.current["id"]))
        if decision:
            self.direction = decision
            self.current = None
            self.next_elapsed = elapsed + self.policy["interval"]
        return decision

    def overdue(self, elapsed, remaining):
        if self.current:
            if self.accept(elapsed):
                return False
            return elapsed >= self.current["elapsed_seconds"] + self.policy["grace"]
        if self.next_elapsed is not None and elapsed >= self.next_elapsed and remaining > self.policy["grace"]:
            now = time.time()
            self.current = {"id": uuid.uuid4().hex, "state": "due", "requested_at": now,
                            "elapsed_seconds": elapsed, "review_by": now + self.policy["grace"]}
            mod_transport.write_json(self.directory / "checkpoint.json", self.current)
        return False

    def wait(self, elapsed, cancelled):
        """Called after the provider process tree has stopped. Waiting costs no allowance."""
        if decision := self.accept(elapsed):
            return decision, 0.0
        start = time.monotonic()
        self.current = {**self.current, "state": "parked", "expires_at": time.time() + self.policy["hold"]}
        mod_transport.write_json(self.directory / "checkpoint.json", self.current)
        while not cancelled():
            if decision := self.accept(elapsed):
                return decision, time.monotonic() - start
            if time.monotonic() - start >= self.policy["hold"]:
                break
            time.sleep(.2)
        return None, time.monotonic() - start


def decision_window(launch, observed, activity, discovery, direction, phase, research, *, race=None, charged=0):
    if phase != 'running' or research or observed.get('error') or direction or (race or {}).get('state') == 'rival':
        return None
    if activity.get('commands', 0) < 8 and activity.get('messages', 0) < 2:
        return None
    elapsed = observed.get('elapsed_seconds', 0)
    started = launch.get('created_at', 0)
    # Productive source changes and actual published findings both buy uninterrupted work.
    last = started
    if observed.get('implementation_paths'):
        last = max(last, observed.get('last_change_at') or started)
    if discovery:
        last = max(last, discovery['captured_at'])
    if started + elapsed - last < 300:
        return None
    token_limit = launch.get('token_allowance')
    half_spent = elapsed >= launch.get('timeout_seconds', 1800) / 2 or (token_limit and charged * 2 >= token_limit)
    return 'half' if half_spent else 'first'
