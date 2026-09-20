"""Canonical, private Linux observer mailbox shared by the gate and worker wrapper."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
from collections.abc import Mapping
from typing import Any

SESSION_ENV = "OMC_PAIR_OBSERVER_SESSION"


def process_start(pid: int) -> str | None:
    """Read host start ticks; namespace-isolated callers must use the observer."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (FileNotFoundError, ProcessLookupError):
        return None


def session_path(session: str) -> Path:
    """Resolve only a UUID-named session under the fixed kit-owned directory."""
    if not re.fullmatch(r"[0-9a-f]{32}", session):
        raise ValueError("invalid process observer session identity")
    path = Path.home() / ".local/share/omc-pair/observers" / session
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError("process observer path must not be symlinked")
    return path


def descriptor(env: Mapping[str, str], *, require_live: bool = False) -> dict[str, Any]:
    """Validate the exact session mailbox, never an arbitrary environment path."""
    session = env.get(SESSION_ENV, "")
    if not session:
        raise ValueError("Linux process observer unavailable; restart through supervised OMC")
    root = session_path(session)
    mailbox = root / "mailbox"
    owner = root / "owner.json"
    for path, kind in ((root, stat.S_ISDIR), (mailbox, stat.S_ISDIR), (owner, stat.S_ISREG)):
        metadata = path.lstat()
        if not kind(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            raise ValueError("process observer requires private, owned, non-symlinked state")
    if owner.stat().st_size > 4096:
        raise ValueError("invalid process observer descriptor size")
    value = json.loads(owner.read_text())
    if (not isinstance(value, dict) or value.get("schema_version") != 1
            or value.get("session") != session or value.get("directory") != str(mailbox)
            or type(value.get("pid")) is not int or value["pid"] <= 0
            or not isinstance(value.get("started"), str) or not value["started"].isdigit()):
        raise ValueError("process observer descriptor identity mismatch")
    if require_live and process_start(value["pid"]) != value["started"]:
        raise ValueError("process observer session is stale; restart through supervised OMC")
    return value