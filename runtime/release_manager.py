#!/usr/bin/env python3
"""Prepare, inspect, activate, or roll back an exact OMC release while workers are stopped.

Activation requires a reviewed plan digest and a prebuilt expected runtime lock.
The marker excludes cooperating launchers; legacy launchers may ignore it. Liveness
is rechecked around replacement; arbitrary concurrent starts are not atomically excluded.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import Any, Iterator
from uuid import uuid4


JsonObject = dict[str, Any]
PROFILE_NAMES = ("omc-worker", "omc-routine", "omc-deep", "omc-review", "omc-pair")
IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")


class ReleaseError(RuntimeError):
    """Release validation, runtime exclusion, or transaction failed."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def encoded(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def no_symlinks(path: Path) -> None:
    for part in (path, *path.parents):
        try:
            if stat.S_ISLNK(part.lstat().st_mode):
                raise ReleaseError(f"Symlink is not an installation target or source: {part}")
        except FileNotFoundError:
            continue


def object_at(path: Path) -> JsonObject:
    no_symlinks(path)
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ReleaseError(f"Expected JSON object: {path}")
    return value


def relative_path(value: Any) -> Path:
    if not isinstance(value, str) or not value or "\\" in value or "\0" in value:
        raise ReleaseError("Expected a nonempty relative path")
    if value.startswith("/") or any(part in ("", ".", "..") for part in value.split("/")):
        raise ReleaseError(f"Unsafe relative path: {value!r}")
    return Path(value)


def file_state(path: Path) -> JsonObject:
    no_symlinks(path)
    try:
        metadata = path.stat()
    except FileNotFoundError:
        return {"exists": False, "sha256": None, "mode": None}
    if not stat.S_ISREG(metadata.st_mode):
        raise ReleaseError(f"Expected regular file: {path}")
    return {"exists": True, "sha256": sha256(path.read_bytes()), "mode": stat.S_IMODE(metadata.st_mode)}


def atomic_file(path: Path, data: bytes, mode: int, created_dirs: list[Path] | None = None) -> None:
    no_symlinks(path)
    missing: list[Path] = []
    parent = path.parent
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    for directory in reversed(missing):
        directory.mkdir(mode=0o700)
        if created_dirs is not None:
            created_dirs.append(directory)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".omc-release-", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            os.fchmod(output.fileno(), mode)
            output.flush()
            os.fsync(output.fileno())
        no_symlinks(path)
        temporary.replace(path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class Layout:
    home: Path
    npm: Path
    plugin: Path
    version: str
    test_only: bool = False

    @classmethod
    def for_tests(cls, root: Path, version: str = "5.4.0") -> Layout:
        """Explicit test-only installation layout; never available as CLI flags."""
        root = root.resolve()
        return cls(root / "home", root / "npm", root / "plugin", version, True)

    @property
    def lock(self) -> Path:
        return self.home / ".config/claude-omc/runtime-lock.json"

    @property
    def marker(self) -> Path:
        return self.home / ".config/claude-omc/release-in-progress.json"

    @property
    def checker(self) -> Path:
        return self.home / ".local/bin/omc-check"

    def target(self, artifact: JsonObject) -> Path:
        target = artifact.get("target")
        if target in ("npm", "plugin"):
            path = (self.npm if target == "npm" else self.plugin) / relative_path(artifact.get("path"))
        else:
            fixed = {
                "codex-wrapper": self.home / ".local/bin/codex", "omc-check": self.checker,
                "omc-launcher": self.home / ".local/bin/omc",
                "omc-legacy-launcher": self.home / ".local/bin/omc-legacy",
                "omc-pair-alias": self.home / ".local/bin/omc-pair",
                "runtime-lock": self.lock, "hud-config": self.home / ".claude/.omc/hud-config.json",
                "claude-instructions": self.home / ".claude/CLAUDE.md",
                "codex-instructions": self.home / ".codex/AGENTS.md",
                "claude-settings": self.home / ".claude/settings.json",
                "routing-config": self.home / ".config/claude-omc/config.jsonc",
                "process-helper": self.home / ".local/omc-worker-bin/ps",
                **{f"profile:{name}": self.home / ".codex" / f"{name}.config.toml" for name in PROFILE_NAMES},
            }
            if target not in fixed or artifact.get("path") is not None:
                raise ReleaseError(f"Unsupported installation target: {target!r}")
            path = fixed[target]
        no_symlinks(path)
        return path


def production_layout() -> Layout:
    home = Path.home().absolute()
    lock = object_at(home / ".config/claude-omc/runtime-lock.json")
    version = lock.get("omc_version")
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][\w.-]+)?", version):
        raise ReleaseError("Installed runtime lock has no supported OMC version")
    npm = shutil.which("npm")
    if npm is None:
        raise ReleaseError("npm installation inspection unavailable")
    result = subprocess.run([npm, "root", "-g"], check=True, capture_output=True, text=True, timeout=20)
    package = Path(result.stdout.strip()) / "oh-my-claude-sisyphus"
    plugin = home / ".claude/plugins/cache/omc/oh-my-claudecode" / version
    registry = object_at(home / ".claude/plugins/installed_plugins.json")
    entries = registry.get("plugins", {}).get("oh-my-claudecode@omc", [])
    entries = [entry for entry in entries if entry.get("scope") == "user"]
    if len(entries) != 1 or entries[0].get("installPath") != str(plugin) or entries[0].get("version") != version:
        raise ReleaseError("Claude plugin registry differs from the supported installation")
    if lock.get("paths", {}).get("omc_package") != str(package) or lock.get("paths", {}).get("omc_plugin") != str(plugin):
        raise ReleaseError("Installed lock paths differ from discovered package/plugin roots")
    return Layout(home, package, plugin, version)


@dataclass(frozen=True)
class Process:
    pid: int
    parent_pid: int
    command: str


@dataclass(frozen=True)
class Pane:
    session: str
    pane_id: str
    pid: int
    dead: bool
    command: str
    cwd: str
    start_command: str = ""


@dataclass(frozen=True)
class RuntimeSnapshot:
    processes: tuple[Process, ...]
    panes: tuple[Pane, ...]
    live_pids: frozenset[int] | None = None


def inspect_runtime() -> RuntimeSnapshot:
    """Read system processes and discoverable tmux sockets; inspection failure blocks mutation."""
    ps = subprocess.run(["/bin/ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True, timeout=10)
    if ps.returncode or not ps.stdout.strip():
        raise ReleaseError("Process inspection unavailable")
    processes: list[Process] = []
    for line in ps.stdout.splitlines():
        match = re.match(r"\s*(\d+)\s+(\d+)\s+(.+)$", line)
        if not match:
            raise ReleaseError("Process inspection returned an unparseable row")
        processes.append(Process(int(match[1]), int(match[2]), match[3]))
    tmux = shutil.which("tmux")
    if tmux is None:
        raise ReleaseError("tmux inspection unavailable")
    sockets: set[str | None] = {None}
    if os.environ.get("TMUX"):
        sockets.add(os.environ["TMUX"].split(",", 1)[0])
    for root in {Path("/tmp") / f"tmux-{os.getuid()}", Path(tempfile.gettempdir()) / f"tmux-{os.getuid()}"}:
        if root.exists():
            sockets.update(str(path) for path in root.iterdir() if stat.S_ISSOCK(path.stat().st_mode))
    panes: dict[tuple[str | None, str], Pane] = {}
    template = "#{session_name}\t#{pane_id}\t#{pane_pid}\t#{pane_dead}\t#{pane_current_command}\t#{pane_current_path}\t#{pane_start_command}"
    for socket in sorted(sockets, key=lambda item: item or ""):
        args = [tmux, *(["-S", socket] if socket else []), "list-panes", "-a", "-F", template]
        try:
            # Even read-only tmux clients reset stdin's file flags on exit.
            # Do not give inspection a descriptor shared with an attachment.
            result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
        except subprocess.TimeoutExpired as error:
            target = socket or os.environ.get("TMUX", "").split(",", 1)[0] or "default socket"
            raise ReleaseError(
                f"tmux server did not respond within 10 seconds ({target}). "
                "OMC cannot inspect live sessions; launch or maintenance was stopped. "
                "Check tmux from a separate terminal. No sessions were stopped; "
                "do not kill the server to clear this error."
            ) from error
        if result.returncode:
            if re.search(r"no server running|(?:error connecting to|failed to connect to).*No such file", result.stderr, re.I):
                continue
            raise ReleaseError("tmux pane inspection unavailable")
        for line in result.stdout.splitlines():
            parts = line.split("\t", 6)
            if len(parts) != 7 or not parts[2].isdigit() or parts[3] not in ("0", "1"):
                raise ReleaseError("tmux pane inspection returned an unparseable row")
            pane = Pane(parts[0], parts[1], int(parts[2]), parts[3] == "1", parts[4], parts[5], parts[6])
            panes[(socket, pane.pane_id)] = pane
    return RuntimeSnapshot(tuple(processes), tuple(panes.values()))


def known_team_roots(layout: Layout, project: Path, snapshot: RuntimeSnapshot) -> set[Path]:
    projects = {project, layout.home}
    jan25 = layout.home / "jan25"
    if jan25.is_dir():
        projects.update(path for path in jan25.iterdir() if path.is_dir())
    for pane in snapshot.panes:
        path = Path(pane.cwd)
        projects.update(parent for parent in (path, *path.parents) if (parent / ".omc").is_dir())
    roots = {path / ".omc/state/team" for path in projects}
    centralized = {os.environ.get("OMC_STATE_DIR")}
    settings = layout.home / ".claude/settings.json"
    if settings.exists():
        centralized.add(object_at(settings).get("env", {}).get("OMC_STATE_DIR"))
    for value in centralized - {None, ""}:
        if not isinstance(value, str):
            raise ReleaseError("Invalid centralized OMC state directory")
        root = Path(value).expanduser()
        if root.is_dir():
            roots.update(path / "state/team" for path in root.iterdir() if path.is_dir())
    return roots


def omc_owned_pane(pane: Pane) -> bool:
    return (pane.session.startswith("omc") or ".omc/" in pane.cwd
            or "oh-my-claudecode" in pane.start_command or "OMC_PAIR_ACTIVE=1" in pane.start_command)


def omc_owned_process(process: Process) -> bool:
    patterns = ("OMC_TEAM_WORKER=", "/.omc/team/", "/.omc/state/team/", "/bridge/runtime-cli.cjs", "/bridge/team-mcp.cjs",
                "/oh-my-claude-sisyphus/bridge/cli.cjs")
    pair_runtime = any(root in process.command for root in ("/omc-pair/", "/omc-runtime-kit/runtimes/")) and any(
        part in process.command for part in ("/bridge/cli.cjs", "/bridge/team", "/bin/omc-pair-runtime"))
    return any(pattern in process.command for pattern in patterns) or pair_runtime


def runtime_blockers(layout: Layout, project: Path, snapshot: RuntimeSnapshot,
                     *, team_roots: set[Path] | None = None) -> list[str]:
    pids = snapshot.live_pids if snapshot.live_pids is not None else {process.pid for process in snapshot.processes}
    blockers: set[str] = set()
    for pane in snapshot.panes:
        # Ordinary Claude/Codex sessions may share the checkout with OMC.
        relevant = omc_owned_pane(pane)
        shell = next((process for process in snapshot.processes if process.pid == pane.pid), None)
        # A retained tmux shell is not a running engine. Unknown commands or children
        # stay blocked; launch-attempt evidence below independently gates startup.
        quiet_shell = pane.command in ("zsh", "bash", "sh", "fish", "dash", "ksh") and shell is not None
        if quiet_shell:
            shell_words = shell.command.split()
            quiet_shell = bool(shell_words) and Path(shell_words[0]).name.lstrip("-") == pane.command
            quiet_shell = quiet_shell and "-c" not in shell_words and not any(process.parent_pid == pane.pid for process in snapshot.processes)
        if relevant and not pane.dead and not quiet_shell:
            blockers.add(f"Live OMC/agent tmux pane: {pane.session}:{pane.pane_id}")
    for process in snapshot.processes:
        if process.pid == os.getpid():
            continue
        if omc_owned_process(process):
            blockers.add(f"Live OMC/runtime owner process: pid {process.pid}")
    for root in known_team_roots(layout, project, snapshot) if team_roots is None else team_roots:
        if not root.exists():
            continue
        no_symlinks(root)
        for team in root.iterdir():
            if not team.is_dir():
                continue
            config_path = team / "config.json"
            if not config_path.exists():
                continue
            config = object_at(config_path)
            workers = config.get("workers")
            if not isinstance(workers, list):
                blockers.add(f"Unresolved team metadata: {team.name}")
                continue
            for worker in workers:
                if not isinstance(worker, dict) or not isinstance(worker.get("name"), str) or not IDENTIFIER.fullmatch(worker["name"]):
                    blockers.add(f"Unresolved worker metadata: {team.name}")
                    continue
                worker_root = team / "workers" / worker["name"]
                heartbeat = object_at(worker_root / "heartbeat.json") if (worker_root / "heartbeat.json").exists() else {}
                if worker.get("pid") in pids or heartbeat.get("pid") in pids:
                    blockers.add(f"Live registered worker: {team.name}/{worker['name']}")
                current_path = worker_root / "launch-attempts/current.json"
                if current_path.exists():
                    current = object_at(current_path)
                    attempt = current.get("attempt_id")
                    if not isinstance(attempt, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", attempt) or current.get("schema_version") != 1 or not current.get("nonce") or current.get("team_name") != team.name or current.get("worker_name") != worker["name"]:
                        blockers.add(f"Unresolved startup identity: {team.name}/{worker['name']}")
                        continue
                    attempt_root = current_path.parent / attempt
                    started_path = attempt_root / "provider-started.json"
                    started = object_at(started_path) if started_path.exists() else {}
                    if started.get("pid") in pids:
                        blockers.add(f"Live starting worker: {team.name}/{worker['name']}")
                    if not launch_cleanup_verified(attempt_root, current, started):
                        blockers.add(f"Unresolved team startup: {team.name}/{worker['name']}")
                elif worker.get("operational_state") == "starting":
                    blockers.add(f"Unresolved team startup: {team.name}/{worker['name']}")
            epochs = team / "recovery/owner-epochs"
            if epochs.is_dir():
                for epoch in epochs.glob("*.json"):
                    if object_at(epoch).get("pid") in pids:
                        blockers.add(f"Live team recovery owner: {team.name}")
    return sorted(blockers)


def launch_cleanup_verified(attempt_root: Path, identity: JsonObject, started: JsonObject) -> bool:
    """Match native provider-exit and forced-termination receipts to exact launch/process identity."""
    identity_keys = ("schema_version", "attempt_id", "nonce", "team_name", "worker_name", "pane_id", "provider", "created_at")
    for suffix, kind in (("terminal", "worker_launch_provider_terminal"), ("termination-complete", "worker_launch_termination_complete")):
        path = attempt_root / f"provider-started.json.{suffix}"
        if not path.exists():
            continue
        proof = object_at(path)
        matches = all(proof.get(key) == identity.get(key) for key in identity_keys)
        matches = matches and proof.get("kind") == kind and proof.get("cleanup_verified") is True
        matches = matches and type(proof.get("pid")) is int and proof["pid"] > 0
        matches = matches and isinstance(proof.get("process_start_identity"), str) and bool(re.fullmatch(r"(?:\d+|ticks:\d+|dmtf:\d{14}\.\d{6}[+-]\d{3})", proof["process_start_identity"]))
        if suffix == "terminal":
            matches = matches and proof.get("outcome") == "exit" and proof.get("child_reaped", True) is True
        if started:
            matches = matches and all(proof.get(key) == started.get(key) for key in ("pid", "process_start_identity"))
        if sys.platform != "win32":
            matches = matches and type(proof.get("process_group_id")) is int and proof["process_group_id"] > 0
            matches = matches and (not started or proof["process_group_id"] == started.get("process_group_id"))
        if matches:
            return True
    return False


@contextmanager
def maintenance_lock(marker: Path, *, shared: bool = False) -> Iterator[None]:
    """One stable inode excludes maintenance from in-flight session creation."""
    path = marker.with_name("maintenance.lock")
    no_symlinks(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


Checker = Callable[[str, Path, Path | None, str], bytes]


class ReleaseManager:
    """Exact-file release transaction; injected layouts/inspectors/checkers are test-only APIs."""

    def __init__(self, release_root: Path, *, _test_layout: Layout | None = None,
                 _test_inspector: Callable[[], RuntimeSnapshot] | None = None, _test_checker: Checker | None = None) -> None:
        if (_test_inspector or _test_checker) and (_test_layout is None or not _test_layout.test_only):
            raise ReleaseError("Test inspection/checker injection requires Layout.for_tests")
        if _test_layout is not None and not _test_layout.test_only:
            raise ReleaseError("Only the explicit test layout can be injected")
        self.root = release_root.absolute()
        no_symlinks(self.root)
        self.layout = _test_layout or production_layout()
        self.inspector = _test_inspector or inspect_runtime
        self.checker = _test_checker or self._run_checker
        self.plan_path = self.root / "prepared-plan.json"
        self.receipt_path = self.root / "activation-receipt.json"
        self.audit_path = self.root / "release-audit.jsonl"

    def _audit(self, operation: str, **details: Any) -> None:
        no_symlinks(self.audit_path)
        descriptor = os.open(self.audit_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "ab") as output:
            output.write((json.dumps({"at": now(), "operation": operation, **details}, sort_keys=True) + "\n").encode())
            output.flush()
            os.fsync(output.fileno())

    def _versions(self) -> None:
        if object_at(self.layout.npm / "package.json").get("version") != self.layout.version:
            raise ReleaseError("npm OMC version drifted")
        if object_at(self.layout.plugin / ".claude-plugin/plugin.json").get("version") != self.layout.version:
            raise ReleaseError("Claude OMC plugin version drifted")
        if object_at(self.layout.lock).get("omc_version") != self.layout.version:
            raise ReleaseError("Runtime lock version drifted")

    def _guard(self, project: Path, nonce: str | None = None) -> list[str]:
        try:
            no_symlinks(self.layout.marker)
            if self.layout.marker.exists():
                marker = object_at(self.layout.marker)
                if not nonce or marker.get("nonce") != nonce:
                    return ["An OMC release transaction is already active or unresolved"]
            return runtime_blockers(self.layout, project, self.inspector())
        except (OSError, ValueError, ReleaseError, subprocess.SubprocessError) as error:
            return [f"Runtime inspection unavailable: {type(error).__name__}: {error}"]

    def _require_stopped(self, project: Path, nonce: str | None = None) -> None:
        blockers = self._guard(project, nonce)
        if blockers:
            raise ReleaseError("Activation/rollback refused: " + "; ".join(blockers))

    def _source(self, value: Any) -> Path:
        path = self.root / relative_path(value)
        no_symlinks(path)
        if not path.is_file():
            raise ReleaseError(f"Staged source missing: {path}")
        return path

    def prepare(self, manifest_path: Path, project: Path) -> JsonObject:
        """Freeze exact source/installed bytes and private backups without changing installation."""
        self._versions()
        manifest = object_at(manifest_path.absolute())
        if set(manifest) - {"schemaVersion", "releaseId", "omcVersion", "artifacts", "assets"}:
            raise ReleaseError("Unsupported release manifest fields")
        if manifest.get("schemaVersion") != 1 or manifest.get("omcVersion") != self.layout.version:
            raise ReleaseError("Manifest schema or OMC version mismatch")
        if not isinstance(manifest.get("releaseId"), str) or not IDENTIFIER.fullmatch(manifest["releaseId"]):
            raise ReleaseError("Invalid release ID")
        artifacts = manifest.get("artifacts")
        if not isinstance(artifacts, list) or not artifacts:
            raise ReleaseError("Manifest must name installation artifacts")
        if self.plan_path.exists():
            existing = self._plan()
            if existing.get("manifestSha256") != sha256(manifest_path.read_bytes()):
                raise ReleaseError("A different release is already prepared")
            return self.plan()
        entries: list[JsonObject] = []
        seen: set[Path] = set()
        for index, artifact in enumerate(artifacts):
            if not isinstance(artifact, dict) or set(artifact) - {"source", "target", "path", "mode"}:
                raise ReleaseError("Unsupported artifact fields")
            source = self._source(artifact.get("source"))
            target = self.layout.target(artifact)
            if target in seen or target == source or self.root == target or self.root in target.parents:
                raise ReleaseError("Duplicate or overlapping staged/installed target")
            seen.add(target)
            before = file_state(target)
            mode = artifact.get("mode", before["mode"] if before["exists"] else stat.S_IMODE(source.stat().st_mode))
            if type(mode) is not int or not 0 <= mode <= 0o777:
                raise ReleaseError("Artifact mode must contain only ordinary permission bits")
            if artifact["target"] == "runtime-lock":
                if mode != 0o600 or source.read_bytes() != encoded(object_at(source)):
                    raise ReleaseError("Expected runtime lock must use canonical sorted JSON and mode 0600")
                if object_at(source).get("omc_version") != self.layout.version:
                    raise ReleaseError("Candidate runtime lock version mismatch")
                if before["mode"] != 0o600 or target.read_bytes() != encoded(object_at(target)):
                    raise ReleaseError("Existing runtime lock must be canonical JSON with mode 0600 for exact rollback")
            if artifact.get("path") in ("package.json", ".claude-plugin/plugin.json") and object_at(source).get("version") != self.layout.version:
                raise ReleaseError("Staged package/plugin version mismatch")
            backup = f"backups/{index:05d}.bin" if before["exists"] else None
            if backup:
                atomic_file(self.root / backup, target.read_bytes(), 0o600)
            entries.append({**artifact, "mode": mode, "before": before,
                            "after": {"exists": True, "sha256": sha256(source.read_bytes()), "mode": mode}, "backup": backup})
        if sum(entry["target"] == "runtime-lock" for entry in entries) != 1:
            raise ReleaseError("Exactly one reviewed expected runtime-lock artifact is required")
        if sum(entry["target"] == "omc-check" for entry in entries) != 1:
            raise ReleaseError("Exactly one staged omc-check artifact is required; it is installed first")
        assets: list[JsonObject] = []
        for value in manifest.get("assets", []):
            source = self._source(value)
            assets.append({"source": value, **file_state(source)})
        plan: JsonObject = {"schemaVersion": 1, "releaseId": manifest["releaseId"], "omcVersion": self.layout.version,
                            "manifestSha256": sha256(manifest_path.read_bytes()), "project": str(project.resolve(strict=True)),
                            "layout": {"home": str(self.layout.home), "npm": str(self.layout.npm), "plugin": str(self.layout.plugin)},
                            "artifacts": entries, "assets": assets, "preparedAt": now()}
        plan["planDigest"] = sha256(encoded(plan))
        atomic_file(self.plan_path, encoded(plan), 0o600)
        self._audit("prepare", planDigest=plan["planDigest"], files=len(entries))
        return self.plan()

    def _plan(self, reviewed_digest: str | None = None) -> JsonObject:
        plan = object_at(self.plan_path)
        unsigned = {key: value for key, value in plan.items() if key != "planDigest"}
        if plan.get("planDigest") != sha256(encoded(unsigned)) or (reviewed_digest is not None and reviewed_digest != plan["planDigest"]):
            raise ReleaseError("Prepared plan differs from the exact reviewed digest")
        if plan.get("schemaVersion") != 1 or plan.get("omcVersion") != self.layout.version:
            raise ReleaseError("Prepared plan schema/version mismatch")
        if plan.get("layout") != {"home": str(self.layout.home), "npm": str(self.layout.npm), "plugin": str(self.layout.plugin)}:
            raise ReleaseError("Prepared plan targets a different installation")
        for index, entry in enumerate(plan["artifacts"]):
            self.layout.target(entry)
            actual = file_state(self._source(entry["source"]))
            if actual["sha256"] != entry["after"]["sha256"]:
                raise ReleaseError(f"Staged artifact drifted: {entry['source']}")
            expected_backup = f"backups/{index:05d}.bin" if entry["before"]["exists"] else None
            if entry["backup"] != expected_backup:
                raise ReleaseError("Unexpected backup path")
            if expected_backup and file_state(self.root / expected_backup)["sha256"] != entry["before"]["sha256"]:
                raise ReleaseError("Backup bytes drifted")
        for asset in plan.get("assets", []):
            if file_state(self._source(asset["source"])) != {key: asset[key] for key in ("exists", "sha256", "mode")}:
                raise ReleaseError(f"Staged dependency drifted: {asset['source']}")
        self._versions()
        return plan

    def plan(self) -> JsonObject:
        plan = self._plan()
        return {"releaseId": plan["releaseId"], "planDigest": plan["planDigest"], "omcVersion": plan["omcVersion"],
                "files": [{"target": str(self.layout.target(entry)), "source": entry["source"], "before": entry["before"], "after": entry["after"]} for entry in plan["artifacts"]],
                "warning": "Legacy launchers may ignore the release marker; arbitrary concurrent starts are not atomically excluded."}

    def _expect(self, plan: JsonObject, side: str) -> None:
        for entry in plan["artifacts"]:
            if file_state(self.layout.target(entry)) != entry[side]:
                raise ReleaseError(f"Installed bytes/mode drifted: {entry['target']}:{entry.get('path', '')}")

    def check(self) -> JsonObject:
        plan = self._plan()
        receipt = object_at(self.receipt_path) if self.receipt_path.exists() else {}
        if receipt.get("state") in ("activating", "rolling-back", "recovery-required"):
            raise ReleaseError("Previous release transaction requires explicit recovery review")
        side = "after" if receipt.get("state") == "active" else "before"
        self._expect(plan, side)
        blockers = self._guard(Path(plan["project"]))
        if not self.layout.marker.exists():
            self.checker("check", Path(plan["project"]), None, "")
        result = {"ok": True, "planDigest": plan["planDigest"], "installedState": side,
                  "activationAllowed": not blockers, "blockers": blockers}
        self._audit("check", **result)
        return result

    def _run_checker(self, action: str, project: Path, candidate: Path | None, nonce: str) -> bytes:
        args = [str(self.layout.checker), "--project", str(project), "--lock", str(self.layout.lock)]
        if action == "propose":
            args += ["--propose-lock", "--omc-version", self.layout.version]
        elif action == "accept":
            if candidate is None:
                raise ReleaseError("Missing reviewed lock candidate")
            args += ["--accept-lock", str(candidate), "--omc-version", self.layout.version]
        else:
            args += ["--json"]
        result = subprocess.run(args, capture_output=True, timeout=120, env={**os.environ, "OMC_RELEASE_TRANSACTION": nonce})
        self._audit("runtime-check", action=action, exitCode=result.returncode, stdoutSha256=sha256(result.stdout), stderrSha256=sha256(result.stderr))
        if result.returncode:
            # omc-check emits allowlisted diagnostics with these prefixes; keep
            # them when rolling back instead of losing the only failure cause.
            diagnostics = [line for line in result.stderr.decode(errors="replace").splitlines()
                           if line.startswith(("FAIL ", "ERROR "))]
            detail = ": " + "; ".join(diagnostics)[:2000] if diagnostics else ""
            raise ReleaseError(f"omc-check {action} failed with exit {result.returncode}{detail}")
        return result.stdout

    def _accept_lock(self, entry: JsonObject, side: str, project: Path, nonce: str, expected_current: JsonObject) -> None:
        if file_state(self.layout.lock) != expected_current:
            raise ReleaseError("Refusing concurrent runtime-lock drift before proposal")
        expected_path = self._source(entry["source"]) if side == "after" else self.root / entry["backup"]
        expected = object_at(expected_path)
        observed = json.loads(self.checker("propose", project, None, nonce))
        if observed != expected:
            raise ReleaseError("Proposed runtime lock differs from the reviewed exact candidate")
        if file_state(self.layout.lock) != expected_current:
            raise ReleaseError("Refusing concurrent runtime-lock drift before acceptance")
        self.checker("accept", project, expected_path, nonce)
        if file_state(self.layout.lock) != entry[side]:
            raise ReleaseError("Accepted lock bytes/mode differ from the reviewed candidate")
        self.checker("check", project, None, nonce)

    @contextmanager
    def _transaction(self, plan: JsonObject, operation: str) -> Iterator[str]:
        with maintenance_lock(self.layout.marker):
            project = Path(plan["project"])
            self._require_stopped(project)
            no_symlinks(self.layout.lock)
            descriptor = os.open(self.layout.lock, os.O_RDONLY | os.O_NOFOLLOW)
            nonce = uuid4().hex
            marker: JsonObject = {"schemaVersion": 1, "releaseId": plan["releaseId"], "planDigest": plan["planDigest"],
                                  "nonce": nonce, "pid": os.getpid(), "operation": operation, "startedAt": now()}
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self._require_stopped(project)
                no_symlinks(self.layout.marker)
                marker_fd = os.open(self.layout.marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(marker_fd, "wb") as output:
                    output.write(encoded(marker))
                    output.flush()
                    os.fsync(output.fileno())
                yield nonce
            finally:
                try:
                    if self.layout.marker.exists() and object_at(self.layout.marker) == marker:
                        receipt = object_at(self.receipt_path) if self.receipt_path.exists() else {}
                        if receipt.get("nonce") == nonce and receipt.get("state") in ("active", "rolled-back"):
                            self.layout.marker.unlink()
                finally:
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
                    os.close(descriptor)

    def _apply(self, plan: JsonObject, desired: str, prior: str, nonce: str) -> None:
        project = Path(plan["project"])
        entries = sorted((entry for entry in plan["artifacts"] if entry["target"] != "runtime-lock"), key=lambda entry: entry["target"] != "omc-check")
        lock_entry = next(entry for entry in plan["artifacts"] if entry["target"] == "runtime-lock")
        applied: list[JsonObject] = []
        created_dirs: list[Path] = []
        state = "activating" if desired == "after" else "rolling-back"
        receipt: JsonObject = {"schemaVersion": 1, "planDigest": plan["planDigest"], "releaseId": plan["releaseId"],
                               "state": state, "nonce": nonce, "startedAt": now(), "applied": []}
        atomic_file(self.receipt_path, encoded(receipt), 0o600)
        try:
            self._require_stopped(project, nonce)
            self._expect(plan, prior)
            for index, entry in enumerate(entries):
                if index == 1 or (index == 0 and entry["target"] != "omc-check"):
                    self._require_stopped(project, nonce)
                target = self.layout.target(entry)
                if file_state(target) != entry[prior]:
                    raise ReleaseError("Installed artifact changed during activation/rollback")
                applied.append(entry)
                if entry[desired]["exists"]:
                    source = self._source(entry["source"]) if desired == "after" else self.root / entry["backup"]
                    data = source.read_bytes()
                    if sha256(data) != entry[desired]["sha256"]:
                        raise ReleaseError("Staged source or backup changed during replacement")
                    atomic_file(target, data, entry[desired]["mode"], created_dirs)
                else:
                    target.unlink()
                receipt["applied"].append({"target": entry["target"], "path": entry.get("path"), "sha256": entry[desired]["sha256"]})
                atomic_file(self.receipt_path, encoded(receipt), 0o600)
            self._require_stopped(project, nonce)
            if any(file_state(self.layout.target(entry)) != entry[desired] for entry in entries):
                raise ReleaseError("Installed artifact drifted before runtime validation")
            self._accept_lock(lock_entry, desired, project, nonce, lock_entry[prior])
            self._expect(plan, desired)
            receipt.update(state="active" if desired == "after" else "rolled-back", finishedAt=now())
            atomic_file(self.receipt_path, encoded(receipt), 0o600)
        except BaseException as original:
            try:
                for entry in reversed(applied):
                    target = self.layout.target(entry)
                    if file_state(target) not in (entry[prior], entry[desired]):
                        raise ReleaseError(f"Refusing to overwrite concurrent target drift: {target}")
                    if entry[prior]["exists"]:
                        source = self._source(entry["source"]) if prior == "after" else self.root / entry["backup"]
                        data = source.read_bytes()
                        if sha256(data) != entry[prior]["sha256"]:
                            raise ReleaseError("Recovery source or backup changed during compensation")
                        atomic_file(target, data, entry[prior]["mode"])
                    else:
                        target.unlink(missing_ok=True)
                lock_state = file_state(self.layout.lock)
                if lock_state != lock_entry[prior]:
                    if lock_state != lock_entry[desired]:
                        raise ReleaseError("Refusing to overwrite concurrent runtime-lock drift during compensation")
                    self._accept_lock(lock_entry, prior, project, nonce, lock_entry[desired])
                self._expect(plan, prior)
                for directory in reversed(created_dirs):
                    directory.rmdir()
                receipt.update(state="active" if prior == "after" else "rolled-back", failedOperation=state,
                               error=str(original), compensated=True, finishedAt=now())
                atomic_file(self.receipt_path, encoded(receipt), 0o600)
            except BaseException as compensation:
                receipt.update(state="recovery-required", error=str(original), recoveryError=str(compensation), compensated=False)
                atomic_file(self.receipt_path, encoded(receipt), 0o600)
                raise ReleaseError(f"Release failed and compensation needs review: {compensation}") from original
            raise ReleaseError(f"Release refused/failed; all installation bytes restored: {original}") from original

    def activate(self, reviewed_digest: str) -> JsonObject:
        plan = self._plan(reviewed_digest)
        if self.receipt_path.exists() and object_at(self.receipt_path).get("state") not in ("rolled-back",):
            raise ReleaseError("Release is active or has an unresolved transaction")
        self._expect(plan, "before")
        try:
            with self._transaction(plan, "activate") as nonce:
                self._apply(plan, "after", "before", nonce)
        except (OSError, ValueError, ReleaseError, subprocess.SubprocessError) as error:
            self._audit("activate", ok=False, error=str(error), planDigest=reviewed_digest)
            raise
        self._audit("activate", ok=True, planDigest=reviewed_digest)
        return object_at(self.receipt_path)

    def rollback(self, reviewed_digest: str) -> JsonObject:
        plan = self._plan(reviewed_digest)
        receipt = object_at(self.receipt_path)
        if receipt.get("planDigest") != plan["planDigest"] or receipt.get("state") != "active":
            raise ReleaseError("Rollback requires this release's completed activation receipt")
        self._expect(plan, "after")
        try:
            with self._transaction(plan, "rollback") as nonce:
                self._apply(plan, "before", "after", nonce)
        except (OSError, ValueError, ReleaseError, subprocess.SubprocessError) as error:
            self._audit("rollback", ok=False, error=str(error), planDigest=reviewed_digest)
            raise
        self._audit("rollback", ok=True, planDigest=reviewed_digest)
        return object_at(self.receipt_path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("prepare", "plan", "check", "activate", "rollback"))
    parser.add_argument("--release-dir", type=Path, default=Path(__file__).absolute().parent.parent)
    parser.add_argument("--manifest", type=Path, help="Manifest for prepare; artifact sources are relative to release-dir")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="Project whose settings omc-check must validate")
    parser.add_argument("--plan-digest", help="Exact prepared plan digest already reviewed for activation/rollback")
    options = parser.parse_args()
    if options.operation == "prepare" and options.manifest is None:
        parser.error("prepare requires --manifest")
    if options.operation in ("activate", "rollback") and not options.plan_digest:
        parser.error("activate/rollback require --plan-digest")
    try:
        manager = ReleaseManager(options.release_dir)
        if options.operation == "prepare":
            result = manager.prepare(options.manifest, options.project)
        elif options.operation in ("activate", "rollback"):
            result = getattr(manager, options.operation)(options.plan_digest)
        else:
            result = getattr(manager, options.operation)()
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, ReleaseError, subprocess.SubprocessError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, sort_keys=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
