"""Independent Redline scorer: one objective measurement and one smoke command.

Only declared evaluator inputs are pinned. Each candidate runs in an immutable
detached Git worktree under a shared host measurement lock. This module never
compares candidates, selects a champion, or invokes OMC lifecycle machinery.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import copy
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import stat
import subprocess
import time
import uuid


# Shared with Redline only for measurement serialization; no lifecycle state.
DEFAULT_LOCK = Path.home() / ".local/share/omc-runtime-kit/koth/scoring.lock"
_FIELDS = {"scope", "objective", "metric_files", "metric_argv", "smoke_files",
           "smoke_argv", "metrics", "timeout_seconds"}
_DEPRECATED = {"acceptance_files", "acceptance_argv", "acceptance", "falsifiers", "samples"}


def _stamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def _digest(contract: dict) -> str:
    data = {key: value for key, value in contract.items() if key != "contract_digest"}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def _environment() -> dict:
    environment = dict(os.environ)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        environment.pop(name, None)
    environment.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", PYTHONDONTWRITEBYTECODE="1")
    return environment


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", *args],
                            cwd=root, env=_environment(), capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise ValueError("Git " + args[0] + " failed: " + result.stderr.strip()[-1200:])
    return result.stdout.strip()


def _paths(value, field: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError(field + " must be a nonempty repository-relative path list")
    result = set()
    for name in value:
        if (not isinstance(name, str) or not name or "\0" in name
                or Path(name).is_absolute() or str(Path(name)) == "."
                or {"..", ".git"}.intersection(Path(name).parts)):
            raise ValueError(field + " must contain repository-relative paths outside .git")
        result.add(str(Path(name)))
    return sorted(result)


def _plain_file(root: Path, name: str) -> Path:
    path = root / name
    cursor = root
    for part in Path(name).parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise ValueError("fixed evaluator input is linked: " + name)
    if not path.is_file() or not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("fixed evaluator input must be a regular file: " + name)
    return path


def _overlaps(scope: list[str], files: list[str]) -> bool:
    return any(a == b or a.startswith(b + "/") or b.startswith(a + "/")
               for a in scope for b in files)


def _argv(root: Path, value, kind: str, files: list[str]) -> list[str]:
    if (not isinstance(value, list) or not value
            or any(not isinstance(argument, str) or not argument or "\0" in argument for argument in value)):
        raise ValueError(kind + "_argv must be a nonempty argv array")
    argv = list(value)
    for index, argument in enumerate(argv):
        prefix, path_value = "", argument
        if argument.startswith("--") and "=" in argument:
            flag, path_value = argument.split("=", 1)
            prefix = flag + "="
        path = Path(path_value)
        if path.is_absolute() and path.is_relative_to(root):
            argv[index] = prefix + "./" + str(path.relative_to(root))
        elif str(root) in path_value:
            raise ValueError("evaluator argv embeds the seed workspace; use relative candidate paths")
    executable = argv[0]
    if "/" in executable and not Path(executable).is_absolute():
        relative = str(Path(executable))
        if relative not in files:
            raise ValueError(kind + " executable must be a declared evaluator input")
        _plain_file(root, relative)
        if not os.access(root / relative, os.X_OK):
            raise ValueError(kind + " executable is not executable")
        argv[0] = "./" + relative
    elif shutil.which(executable) is None:
        raise ValueError(kind + " executable is unavailable")
    return argv


def prepare(workspace: Path, spec: dict) -> dict:
    """Freeze a clean Git baseline, ordered metrics, and the two command inputs.

    Required fields: scope, objective, metric_files/argv, smoke_files/argv,
    metrics [{name, direction: min|max}]. timeout_seconds defaults to 300 and
    bounds both commands together after acquisition of the host lock.
    """
    if not isinstance(spec, dict):
        raise ValueError("scorer specification must be an object")
    if set(spec).intersection(_DEPRECATED):
        raise ValueError("acceptance, falsifiers and repeated sampling are deprecated; use metric and smoke")
    if set(spec) - _FIELDS:
        raise ValueError("scorer specification contains unsupported fields")
    root = Path(workspace).resolve(strict=True)
    if _git(root, "rev-parse", "--show-toplevel") != str(root):
        raise ValueError("workspace must be the Git root")
    if _git(root, "status", "--porcelain=v1", "--untracked-files=all"):
        raise ValueError("prepare requires a clean committed workspace; preserve unrelated changes")
    scope = _paths(spec.get("scope"), "scope")
    metric_files = _paths(spec.get("metric_files"), "metric_files")
    smoke_files = _paths(spec.get("smoke_files"), "smoke_files")
    inputs = sorted(set(metric_files + smoke_files))
    if _overlaps(scope, inputs):
        raise ValueError("writable scope overlaps fixed evaluator inputs")
    hashes = {}
    for name in inputs:
        path = _plain_file(root, name)
        _git(root, "ls-files", "--error-unmatch", "--", name)
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    metrics, seen = copy.deepcopy(spec.get("metrics")), set()
    if not isinstance(metrics, list) or not metrics:
        raise ValueError("metrics must name at least one ordered objective")
    for metric in metrics:
        if (not isinstance(metric, dict) or set(metric) != {"name", "direction"}
                or not isinstance(metric["name"], str)
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}", metric["name"])
                or metric["name"] in seen or metric["direction"] not in {"min", "max"}):
            raise ValueError("metrics need unique names and direction min|max")
        words = re.sub(r"([a-z])([A-Z])", r"\1_\2", metric["name"]).lower()
        if {"test", "tests", "testing", "pytest", "unittest"}.intersection(re.split("[_-]", words)):
            raise ValueError("metric names must describe the actual outcome; suite counters are not objectives")
        seen.add(metric["name"])
    timeout = spec.get("timeout_seconds", 300)
    if type(timeout) is not int or not 1 <= timeout <= 3600:
        raise ValueError("timeout_seconds must be an integer from 1 to 3600")
    objective = spec.get("objective")
    if not isinstance(objective, str) or not objective.strip():
        raise ValueError("objective must be nonempty text")
    contract = {
        "schema": 2, "workspace": str(root),
        "repository": _git(root, "rev-parse", "--path-format=absolute", "--git-common-dir"),
        "seed": _git(root, "rev-parse", "HEAD"), "scope": scope, "objective": objective,
        "metric_files": metric_files, "metric_argv": _argv(root, spec.get("metric_argv"), "metric", metric_files),
        "smoke_files": smoke_files, "smoke_argv": _argv(root, spec.get("smoke_argv"), "smoke", smoke_files),
        "metrics": metrics, "timeout_seconds": timeout, "input_hashes": hashes,
    }
    contract["contract_digest"] = _digest(contract)
    return contract


def verify_inputs(root: Path, contract: dict) -> None:
    """Verify only frozen metadata and the explicitly declared evaluator files."""
    if contract.get("schema") != 2 or contract.get("contract_digest") != _digest(contract):
        raise ValueError("frozen scorer contract digest changed")
    root = Path(root).resolve(strict=True)
    for name, expected in contract["input_hashes"].items():
        if hashlib.sha256(_plain_file(root, name).read_bytes()).hexdigest() != expected:
            raise ValueError("fixed evaluator input changed: " + name)


def _cancelled(event):
    if event is not None and event.is_set():
        raise ValueError("objective evaluation cancelled")


@contextmanager
def _measurement_lock(path: Path, cancel_event=None):
    # The inode is permanent: unlinking a lock would split independent waiters.
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError("measurement lock must be a regular file")
        while True:
            _cancelled(cancel_event)
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if cancel_event is None:
                    time.sleep(.1)
                else:
                    cancel_event.wait(.1)
        yield descriptor
    finally:
        os.close(descriptor)


def host_lock(cancel_event=None):
    """The canonical host measurement lock shared only with Redline scoring."""
    return _measurement_lock(DEFAULT_LOCK, cancel_event)


def _source_snapshot(tree: Path) -> tuple[str, list[tuple[str, str]]]:
    index = Path(_git(tree, "rev-parse", "--git-path", "index"))
    if not index.is_absolute():
        index = tree / index
    files = []
    for name in _git(tree, "ls-files", "-z").split("\0"):
        if name:
            path = tree / name
            if path.is_symlink():
                value = b"link:" + os.fsencode(os.readlink(path))
            elif path.is_file():
                value = b"file:" + path.read_bytes()
            else:
                value = b"missing"
            files.append((name, hashlib.sha256(value).hexdigest()))
    return hashlib.sha256(index.read_bytes()).hexdigest(), files


def _pairs(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("metric JSON contains a duplicate field")
        result[name] = value
    return result


def _nonfinite(value):
    raise ValueError("metric JSON contains a non-finite number")


def _metrics(output: Path, names: list[str]) -> dict:
    value = json.loads(output.read_text(), object_pairs_hook=_pairs, parse_constant=_nonfinite)
    if not isinstance(value, dict) or set(value) != set(names):
        raise ValueError("metric JSON must contain exactly the frozen metric names")
    try:
        finite = all(type(number) in {int, float} and math.isfinite(number) for number in value.values())
    except OverflowError:
        finite = False
    if not finite:
        raise ValueError("metric values must be finite numbers; booleans and strings are invalid")
    return {name: value[name] for name in names}


def _run(kind: str, argv: list[str], tree: Path, folder: Path, deadline: float,
         started_child, cancel_event, lock_descriptor: int) -> dict:
    output = folder / (kind + ".txt")
    measure = {"ran": False, "returncode": None, "seconds": 0, "output": str(output), "error": None}
    child = None
    began = time.monotonic()
    try:
        _cancelled(cancel_event)
        if began >= deadline:
            raise TimeoutError(kind + " exceeded the shared evaluation deadline")
        with output.open("xb") as stream:
            child = subprocess.Popen(argv, cwd=tree, env=_environment(), stdout=stream,
                                     stderr=subprocess.STDOUT, start_new_session=True,
                                     pass_fds=(lock_descriptor,))
            measure["ran"] = True
            started_child(child)
            while child.poll() is None:
                _cancelled(cancel_event)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(kind + " exceeded the shared evaluation deadline")
                try:
                    child.wait(timeout=min(.1, remaining))
                except subprocess.TimeoutExpired:
                    pass
            _cancelled(cancel_event)
            measure["returncode"] = child.returncode
    except (OSError, ValueError, TimeoutError, subprocess.SubprocessError) as error:
        measure["error"] = str(error)
    finally:
        if child is not None:
            # Reap the whole owned process group, including background writers.
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()
            if measure["returncode"] is None:
                measure["returncode"] = child.returncode
        measure["seconds"] = time.monotonic() - began
        if output.exists():
            measure["output_sha256"] = hashlib.sha256(output.read_bytes()).hexdigest()
    return measure


def _write_receipt(path: Path, value: dict):
    """Publish a complete receipt without replacing an earlier invocation."""
    temporary = path.with_name(".score-" + uuid.uuid4().hex + ".tmp")
    try:
        with temporary.open("x") as handle:
            json.dump(value, handle, sort_keys=True, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def score(contract: dict, commit: str, evidence: Path, lock_path: Path | None = None,
          *, started_child=lambda child: None, cancel_event=None) -> dict:
    """Run metric once, then smoke once, and publish an immutable score receipt.

    Nonzero gate exits and malformed metric output are measured failures.
    Spawn/environment faults, cancellation, deadline exhaustion, and source or
    index mutation are infrastructure failures. Scope enforcement and champion
    selection belong to the engine. started_child receives each group leader.
    """
    contract = copy.deepcopy(contract)
    folder = Path(evidence).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    receipt, tree = folder / "score.json", folder / "tree"
    if receipt.exists() or receipt.is_symlink():
        raise ValueError("score evidence already has an immutable receipt")
    if tree.exists() or tree.is_symlink():
        raise ValueError("score worktree path already exists; preserve existing evidence")
    result = {
        "commit": commit, "eligible": False, "metrics": {}, "measures": None, "smoke": None,
        "infrastructure_error": False, "errors": [], "evidence": str(folder),
        "contract_digest": contract.get("contract_digest"), "host": platform.node(),
        "requested_at": _stamp(), "started_at": None, "ended_at": None, "at": None,
        "lock_wait_seconds": 0, "seconds": 0,
    }
    lock = Path(lock_path) if lock_path is not None else DEFAULT_LOCK
    requested = time.monotonic()
    try:
        with _measurement_lock(lock, cancel_event) as lock_descriptor:
            result["started_at"] = _stamp()
            result["lock_wait_seconds"] = time.monotonic() - requested
            started, attached, owner = time.monotonic(), False, None
            try:
                if contract.get("schema") != 2 or contract.get("contract_digest") != _digest(contract):
                    raise ValueError("frozen scorer contract digest changed")
                if not isinstance(commit, str) or not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", commit):
                    raise ValueError("score requires a full immutable Git commit SHA")
                owner = Path(contract["workspace"]).resolve(strict=True)
                if _git(owner, "rev-parse", "--path-format=absolute", "--git-common-dir") != contract["repository"]:
                    raise ValueError("scoring repository identity changed")
                if _git(owner, "rev-parse", commit + "^{commit}") != commit:
                    raise ValueError("score target is not the exact commit")
                _git(owner, "merge-base", "--is-ancestor", contract["seed"], commit)
                _cancelled(cancel_event)
                _git(owner, "worktree", "add", "--detach", "-q", str(tree), commit)
                attached = True
                source = _source_snapshot(tree)

                def unchanged():
                    _cancelled(cancel_event)
                    verify_inputs(tree, contract)
                    if (_git(tree, "rev-parse", "HEAD") != commit
                            or _git(tree, "status", "--porcelain=v1", "--untracked-files=all")
                            or _source_snapshot(tree) != source):
                        raise ValueError("evaluator changed source or index; score is invalid")

                unchanged()
                deadline = started + contract["timeout_seconds"]
                result["measures"] = _run("metric", contract["metric_argv"], tree, folder,
                                          deadline, started_child, cancel_event, lock_descriptor)
                unchanged()
                measure = result["measures"]
                if measure["error"] or measure["returncode"] != 0:
                    result["infrastructure_error"] = bool(measure["error"])
                    result["errors"].append(measure["error"] or "metric command failed")
                else:
                    try:
                        result["metrics"] = _metrics(Path(measure["output"]),
                                                     [metric["name"] for metric in contract["metrics"]])
                    except (OSError, ValueError) as error:
                        result["infrastructure_error"] = isinstance(error, OSError)
                        result["errors"].append(str(error))
                # The gate has exactly these two commands. A malformed metric
                # does not add a recovery command or bypass the smoke command.
                result["smoke"] = _run("smoke", contract["smoke_argv"], tree, folder,
                                       deadline, started_child, cancel_event, lock_descriptor)
                unchanged()
                smoke = result["smoke"]
                if smoke["error"] or smoke["returncode"] != 0:
                    result["infrastructure_error"] |= bool(smoke["error"])
                    result["errors"].append(smoke["error"] or "smoke command failed")
                result["eligible"] = bool(result["metrics"]) and smoke["returncode"] == 0
            except (OSError, ValueError, KeyError, TypeError, OverflowError, subprocess.SubprocessError) as error:
                result["infrastructure_error"] = True
                result["errors"].append(str(error))
            finally:
                if attached:
                    try:
                        _git(owner, "worktree", "remove", "--force", str(tree))
                    except (OSError, ValueError, subprocess.SubprocessError) as error:
                        result["infrastructure_error"] = True
                        result["errors"].append("evaluation cleanup failed: " + str(error))
                result["eligible"] = result["eligible"] and not result["infrastructure_error"]
                result["ended_at"] = result["at"] = _stamp()
                result["seconds"] = time.monotonic() - started
                _write_receipt(receipt, result)
    except (OSError, ValueError) as error:
        if receipt.exists():
            raise
        result.update(eligible=False, infrastructure_error=True)
        result["errors"].append(str(error))
        result["lock_wait_seconds"] = time.monotonic() - requested
        result["ended_at"] = result["at"] = _stamp()
        _write_receipt(receipt, result)
    return result
