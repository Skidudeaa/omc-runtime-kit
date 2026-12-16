"""Keep the stable build-job namespace while storing bytes on a configured volume.

Relocation requires terminal writer receipts, process exclusion and the job's
existing locks. Bytes and links are verified before an atomic namespace swap.
Unknown or running work is never relocated. No job history is expired.
"""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import time
import uuid


def config_path() -> Path:
    return Path.home() / ".config/claude-omc/build-storage.json"


def logical_root() -> Path:
    return Path.home() / ".local/share/omc-build/jobs"


def low_space(directory: Path) -> bool:
    """Use the same reserve for local worktrees and dedicated build volumes."""
    usage = shutil.disk_usage(directory)
    return usage.free < max(2 * 1024**3, usage.total // 20)


def configuration() -> dict | None:
    path = config_path()
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    volume, directory = (Path(data[key]) for key in ("volume", "directory"))
    if not volume.is_absolute() or not directory.is_absolute() or volume not in directory.parents:
        raise ValueError("Build storage must be an absolute directory inside its volume")
    # A missing mount must never turn into another directory on the root disk.
    if not volume.is_mount() or volume.stat().st_dev == Path.home().stat().st_dev:
        raise ValueError(f"Build storage volume is not mounted separately: {volume}")
    directory.mkdir(parents=True, exist_ok=True)
    if directory.resolve() != directory or directory.stat().st_dev != volume.stat().st_dev:
        raise ValueError("Build storage directory leaves its configured volume")
    if low_space(directory):
        raise ValueError(f"Build storage has insufficient free space: {directory}")
    return {"volume": volume, "directory": directory}


def create(folder: Path) -> None:
    config = configuration()
    folder.parent.mkdir(parents=True, exist_ok=True)
    if config is None:
        if low_space(folder.parent):
            raise ValueError(f"Build storage has insufficient free space: {folder.parent}. Run omc build retire.")
        folder.mkdir(exist_ok=False, mode=0o700)
        return
    destination = config["directory"] / folder.name
    destination.mkdir(mode=0o700, exist_ok=False)
    try:
        folder.symlink_to(destination, target_is_directory=True)
    except BaseException:
        destination.rmdir()
        raise


def fingerprint(root: Path) -> tuple[str, int]:
    """Hash relative names, modes, file bytes and symlink targets, without following links."""
    digest, count = hashlib.sha256(), 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted([*dirs, *files]):
            path = Path(directory) / name
            info = path.lstat()
            row = [str(path.relative_to(root)), stat.S_IMODE(info.st_mode)]
            if stat.S_ISLNK(info.st_mode):
                row += ["link", os.readlink(path)]
            elif stat.S_ISDIR(info.st_mode):
                row += ["directory"]
            elif stat.S_ISREG(info.st_mode):
                value = hashlib.sha256()
                with path.open("rb") as file:
                    for chunk in iter(lambda: file.read(1024**2), b""):
                        value.update(chunk)
                row += ["file", info.st_size, value.hexdigest()]
            else:
                raise ValueError(f"Special file cannot be relocated: {path}")
            digest.update(json.dumps(row, separators=(",", ":")).encode() + b"\n")
            count += 1
    return digest.hexdigest(), count


def processes_using(root: Path) -> list[int]:
    """Include stopped processes, open files, mappings and explicit command paths."""
    prefix = str(root) + "/"
    found = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        try:
            paths = []
            for path in [proc / "cwd", proc / "exe", *(proc / "fd").iterdir()]:
                try:
                    paths.append(os.readlink(path).removesuffix(" (deleted)"))
                except OSError:
                    pass
            text = (proc / "maps").read_text() + (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            if any(p == str(root) or p.startswith(prefix) for p in paths) or prefix in text:
                found.append(int(proc.name))
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError as error:
            raise ValueError(f"Cannot exclude process ownership: {proc.name}") from error
    return found


def exchange(left: Path, right: Path) -> None:
    libc = ctypes.CDLL(None, use_errno=True)
    rename = libc.renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(left), -100, os.fsencode(right), 2):
        raise OSError(ctypes.get_errno(), "Atomic build-storage exchange failed")


def relocate(folder: Path, destination: Path) -> dict:
    before = fingerprint(folder)
    temporary = destination.with_name(destination.name + ".copy-" + uuid.uuid4().hex[:8])
    alias = folder.with_name("." + folder.name + ".relocate-" + uuid.uuid4().hex[:8])
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"Relocation destination already exists: {destination}")
    usage = shutil.disk_usage(destination.parent)
    size = int(subprocess.check_output(["du", "-sx", "-B1", str(folder)], timeout=30).split()[0])
    if usage.free - size < max(2 * 1024**3, usage.total * .05):
        raise ValueError("Insufficient destination space for verified relocation")
    shutil.copytree(folder, temporary, symlinks=True)
    if fingerprint(temporary) != before or fingerprint(folder) != before:
        raise ValueError(f"Relocation copy changed or failed verification; original retained: {folder}")
    if processes_using(folder):
        raise ValueError(f"A process acquired the workspace; original retained: {folder}")
    temporary.rename(destination)
    descriptor = os.open(destination, os.O_RDONLY | os.O_DIRECTORY)
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.syncfs(descriptor):
            raise OSError(ctypes.get_errno(), "Relocation destination could not be flushed")
    finally:
        os.close(descriptor)
    alias.symlink_to(destination, target_is_directory=True)
    exchange(folder, alias)
    descriptor = os.open(folder.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    # The public path now addresses the verified copy. The exchanged directory
    # contains the original bytes; deleting it cannot affect the destination.
    shutil.rmtree(alias)
    return {"source": str(folder), "destination": str(destination),
            "sha256": before[0], "entries": before[1], "bytes_relocated": size}


def collect() -> dict:
    config = configuration()
    if config is None:
        raise ValueError("No build storage volume configured")
    report = {"at": time.time(), "relocated": [], "held": [], "errors": []}
    for folder in sorted(logical_root().glob("*")):
        if folder.is_symlink() or not folder.is_dir():
            continue
        try:
            with ExitStack() as stack:
                lock = stack.enter_context((folder / "control.lock").open("a+"))
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                job = json.loads((folder / "job.json").read_text())
                if not (folder / "tree").is_dir():
                    report["held"].append({"id": folder.name, "reason": "worktree already retired"})
                    continue
                runners = [folder / "runner", *folder.glob("attempts/*/runner")]
                if not (folder / "runner/launch.json").exists():
                    report["held"].append({"id": folder.name, "reason": "unknown launch"})
                    continue
                for runner in runners:
                    if not (runner / "launch.json").exists():
                        continue
                    result = json.loads((runner / "result.json").read_text()) if (runner / "result.json").exists() else {}
                    if result.get("done") is not True or result.get("writers_stopped") is not True:
                        break
                    handle = stack.enter_context((runner / "execution.lock").open("a+"))
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                else:
                    owners = processes_using(folder)
                    if owners:
                        report["held"].append({"id": folder.name, "reason": "process ownership", "pids": owners})
                        continue
                    report["relocated"].append(relocate(folder, config["directory"] / folder.name))
                    print(json.dumps({"relocated": folder.name,
                                      "gib": round(report["relocated"][-1]["bytes_relocated"] / 1024**3, 3)}), flush=True)
                    continue
                report["held"].append({"id": folder.name, "reason": "writers not proven stopped"})
        except BlockingIOError:
            report["held"].append({"id": folder.name, "reason": "job lock held"})
        except Exception as error:
            report["errors"].append({"id": folder.name, "error": str(error)})
    report["bytes_relocated"] = sum(r["bytes_relocated"] for r in report["relocated"])
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["collect"])
    parser.parse_args()
    report = collect()
    path = Path.home() / ".local/share/omc-build/storage-last.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, indent=2) + "\n")
    temporary.replace(path)
    print(json.dumps({"relocated": len(report["relocated"]), "held": len(report["held"]),
                      "errors": report["errors"], "gib_relocated": round(report["bytes_relocated"] / 1024**3, 3),
                      "report": str(path)}), flush=True)
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
