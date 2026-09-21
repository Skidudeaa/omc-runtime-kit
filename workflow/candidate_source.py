"""Portable identity of the source that produces and operates a candidate."""
import hashlib
from pathlib import Path


def source_identity(kit: Path) -> dict[str, str]:
    paths = [kit / "kit.py", kit / "config/pinned-runtime.json", kit / "config/coordinator.md"]
    paths += list((kit / "runtime").glob("*.py"))
    paths += [p for p in (kit / "workflow").glob("*.py") if not p.name.startswith("test_")]
    paths += [kit / "workflow" / name for name in ("runtime.patch", "coordinator.txt", "STEP_PROTOCOL.md", "OPERATING_CHARTER.md")]
    return {str(p.relative_to(kit)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}
