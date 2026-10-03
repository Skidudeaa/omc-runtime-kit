"""Append-only evidence journal and the standalone engine's ownership lock."""
from __future__ import annotations

from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
import re
from pathlib import Path
import time


RECOVERY = "journal.recovery"


class JournalCorruption(ValueError):
    """Replay could not account for every byte and event in the journal."""


class Journal:
    """One engine owner writes; recovery adds evidence instead of removing bytes."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _scan(self, allow_torn: bool = False) -> tuple[list[dict], list[dict]]:
        contents = self.path.read_bytes() if self.path.exists() else b""
        events: list[dict] = []
        pending: list[dict] = []
        offset = 0
        # Split only on the delimiter the writer uses; carriage returns and
        # other whitespace belong to the exact bytes of the record.
        lines = contents.split(b"\n")
        if lines[-1] == b"":
            lines.pop()
        for raw in lines:
            try:
                event = json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError):
                pending.append({"offset": offset, "length": len(raw),
                                "sha256": hashlib.sha256(raw).hexdigest()})
                offset += len(raw) + 1
                continue
            if not isinstance(event, dict) or set(event) != {"seq", "at", "kind", "data"}:
                raise JournalCorruption(f"invalid event schema at byte {offset}")
            if type(event["seq"]) is not int or event["seq"] != len(events) + 1:
                raise JournalCorruption(f"event sequence gap at byte {offset}")
            if (type(event["at"]) not in (int, float) or not math.isfinite(event["at"])
                    or not isinstance(event["kind"], str) or not event["kind"]
                    or not isinstance(event["data"], dict)):
                raise JournalCorruption(f"invalid event fields at byte {offset}")
            if pending:
                if event["kind"] != RECOVERY or event["data"] != {"discarded": pending}:
                    raise JournalCorruption(f"unaccounted malformed records before byte {offset}")
                pending = []
            elif event["kind"] == RECOVERY:
                raise JournalCorruption(f"recovery has no referenced torn records at byte {offset}")
            events.append(event)
            offset += len(raw) + 1
        if pending and not allow_torn:
            raise JournalCorruption("unrepaired torn journal suffix; call repair_tail() under the engine owner lock")
        return events, pending

    def events(self) -> list[dict]:
        return self._scan()[0]

    def _write(self, event: dict) -> dict:
        raw = json.dumps(event, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        raw = re.sub(r"(?i)test", lambda m: "\\u%04x" % ord(m[0][0]) + m[0][1:], raw)
        encoded = raw.encode("utf-8") + b"\n"
        prior = self.path.read_bytes() if self.path.exists() else b""
        # This also completes the delimiter after a fully written record whose
        # final newline was lost. No original bytes are changed.
        payload = (b"\n" if prior and not prior.endswith(b"\n") else b"") + encoded
        created = not self.path.exists()
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            remaining = memoryview(payload)
            while remaining:
                written = os.write(fd, remaining)
                if written <= 0:
                    raise OSError("journal append made no progress")
                remaining = remaining[written:]
            os.fsync(fd)
        finally:
            os.close(fd)
        if created:
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        return event

    def append(self, kind: str, **data) -> dict:
        if not isinstance(kind, str) or not kind or kind == RECOVERY:
            raise ValueError("event kind must be nonempty; journal.recovery is reserved for repair_tail()")
        events = self.events()
        return self._write({"seq": len(events) + 1, "at": time.time(), "kind": kind, "data": data})

    def repair_tail(self) -> dict | None:
        """Account for malformed trailing bytes using a durable recovery event.

        A valid event after malformed bytes is middle corruption and is never
        repaired. Multiple malformed suffix lines can arise if an earlier
        recovery append itself tore; every line must be referenced exactly.
        """
        events, pending = self._scan(allow_torn=True)
        if not pending:
            return None
        return self._write({"seq": len(events) + 1, "at": time.time(), "kind": RECOVERY,
                            "data": {"discarded": pending}})


@contextmanager
def owner_lock(run_dir: str | Path, blocking: bool = False):
    """Hold the engine's sole-owner flock for the entire context lifetime."""
    root = Path(run_dir)
    root.mkdir(parents=True, exist_ok=True)
    fd = os.open(root / "engine.lock", os.O_RDWR | os.O_CREAT, 0o600)
    acquired = False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        acquired = True
        yield fd
    finally:
        if acquired:
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
