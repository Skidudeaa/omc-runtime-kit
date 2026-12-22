"""Durable session-local notices for Claude's native prompt queue.

The Conductor publishes; the mod acknowledges only after prompt.submit accepts.
Delivery is at least once across a crash between submission and acknowledgement.
The notice ID travels with the text so the lead can recognize a replay.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".write-")
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(value, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def publish(root: Path, key: str, work_id: str | None, text: str, *, checkpoint: dict | None = None) -> bool:
    notice_id = hashlib.sha256(key.encode()).hexdigest()
    path = root / "notices" / f"{notice_id}.json"
    if not path.exists():
        write_json(path, {"id": notice_id, "work_id": work_id, "text": text, "created_at": time.time(),
                          **({"checkpoint": checkpoint} if checkpoint else {})})
    return (root / "acks" / notice_id).is_file()


def pending(root: Path, builds: list[dict] | None = None) -> list[dict]:
    notices = [json.loads(path.read_text()) for path in (root / "notices").glob("*.json")
               if not (root / "acks" / path.stem).is_file()]
    if builds is not None:
        # A queued "due" can already be parked, decided or terminal by delivery.
        live = {row["id"]: row.get("checkpoint") for row in builds}
        notices = [n for n in notices if not n.get("checkpoint") or live.get(n["work_id"]) == n["checkpoint"]]
    def priority(n: dict) -> tuple:
        cp = n.get("checkpoint", {})
        return (not cp, cp.get("expires_at") or cp.get("review_by") or n["created_at"], n["id"])
    return sorted(notices, key=priority)[:8]


def acknowledge(root: Path, ids: list[str]) -> None:
    if not isinstance(ids, list) or not all(isinstance(i, str) and re.fullmatch(r"[a-f0-9]{64}", i)
                                          and (root / "notices" / f"{i}.json").is_file() for i in ids):
        raise ValueError("ack requires existing notice IDs")
    for notice_id in ids:
        write_json(root / "acks" / notice_id, {"accepted_at": time.time()})
