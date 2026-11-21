"""Portable identity of the source that produces and operates a candidate."""
import hashlib
import shutil
from pathlib import Path


def source_paths(kit: Path) -> list[Path]:
    paths = [kit / "kit.py", kit / "config/pinned-runtime.json", kit / "config/coordinator.md"]
    paths += list((kit / "runtime").glob("*.py"))
    paths += list((kit / "runtime").glob("*.patch"))
    paths += [p for p in (kit / "workflow").glob("*.py") if not p.name.startswith("test_")]
    paths += [kit / "workflow" / name for name in ("runtime.patch", "coordinator.txt", "STEP_PROTOCOL.md", "OPERATING_CHARTER.md")]
    paths += [p for p in (kit / "mods/omc").rglob("*") if p.is_file()
              and ".claude-plugin/types" not in p.relative_to(kit / "mods/omc").as_posix()
              and "tests" not in p.relative_to(kit / "mods/omc").parts]
    return sorted(paths)


def source_identity(kit: Path) -> dict[str, str]:
    return {str(p.relative_to(kit)): hashlib.sha256(p.read_bytes()).hexdigest() for p in source_paths(kit)}


def freeze_source(kit: Path, destination: Path) -> dict[str, str]:
    """Copy exactly the identity file set into destination and return the copy's identity.

    The installed omc entry runs the active candidate's frozen copy, so edits to the source
    checkout never change a running installation until a candidate is rebuilt.
    Raises FileExistsError if destination already exists.
    """
    destination.mkdir(parents=True)
    for path in source_paths(kit):
        target = destination / path.relative_to(kit)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    return source_identity(destination)
