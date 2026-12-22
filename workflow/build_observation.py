"""One bounded project recipe, raw artifacts, and explicit source/runtime limits.

Recipes run with the task's existing authority. Their result is an attributed
claim about the named scenario, never an automatic deployment/acceptance gate.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path
import selectors
import signal
import subprocess
import tempfile
import threading
import time
import uuid

import koth_runner as runner

MAX_LOG_BYTES = 2 * 1024 * 1024
MAX_ARTIFACT_BYTES = 20 * 1024 * 1024
MAX_RESULT_BYTES = 64 * 1024
FINDINGS = {"supported", "contradicted", "inconclusive"}


class ObservationCancelled(Exception):
    """Do not use InterruptedError: selectors treats that as a retryable syscall."""


def summaries(root: Path) -> list[dict]:
    rows = []
    for path in sorted((root / "observations").glob("*/receipt.json")):
        try:
            value = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if value.get("status") == "running" and value.get("collector") and not runner._alive(value["collector"]):
            child = value.get("child")
            stopped = True
            if runner._alive(child):
                stopped = runner._stop_members(child["pid"])
            value.update(status="interrupted", finding="inconclusive", completed_at=time.time(),
                         elapsed_seconds=min(value.get("timeout_seconds", 60), max(0, time.time() - value["started_at"])),
                         error="Collector exited before finalizing; partial evidence retained"
                               + ("; process cleanup incomplete" if not stopped else ""))
            runner._write(path, value)
        keys = ("id", "outcome", "finding", "observed", "source", "runtime", "source_unchanged",
                "status", "error", "elapsed_seconds", "started_at", "timeout_seconds", "job_id", "attempt",
                "recipe_sha256", "inputs_sha256", "artifacts")
        rows.append({key: value[key] for key in keys if key in value} | {"receipt": str(path)})
    return rows


def seconds_used(root: Path) -> float:
    return sum(row.get("elapsed_seconds", 0) if row.get("status") != "running" else
               min(row.get("timeout_seconds", 60), max(0, time.time() - row["started_at"]))
               for row in summaries(root))


def _stop(child: subprocess.Popen) -> None:
    # A recipe may start a preview. The whole owned process group ends with it.
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    child.wait(timeout=5)


def _run(argv: list[str], workspace: Path, directory: Path, timeout: int, source_tree: str, spawned) -> dict:
    env = dict(os.environ)
    env.update(OMC_OBSERVATION_DIR=str(directory), OMC_OBSERVATION_RESULT=str(directory / "result.json"),
               OMC_OBSERVATION_SOURCE_TREE=source_tree, PYTHONDONTWRITEBYTECODE="1")
    child = None
    interrupted = None
    previous = {}
    total = 0
    code = None
    started = time.monotonic()

    def cancel(signum, _frame):
        raise ObservationCancelled(f"Observation interrupted by signal {signum}")

    try:
        if threading.current_thread() is threading.main_thread():
            for signum in (signal.SIGINT, signal.SIGTERM):
                previous[signum] = signal.signal(signum, cancel)
        with (directory / "stdout.log").open("wb") as stdout, (directory / "stderr.log").open("wb") as stderr:
            child = subprocess.Popen(argv, cwd=workspace, env=env, stdin=subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
            spawned({"pid": child.pid, "started": runner.process_identity(child.pid)})
            with selectors.DefaultSelector() as streams:
                streams.register(child.stdout, selectors.EVENT_READ, stdout)
                streams.register(child.stderr, selectors.EVENT_READ, stderr)
                while streams.get_map():
                    remaining = timeout - (time.monotonic() - started)
                    if remaining <= 0:
                        interrupted = "Observation timeout; partial output retained"
                        break
                    ready = streams.select(min(0.1, remaining))
                    if not ready and child.poll() is not None:
                        break
                    for key, _ in ready:
                        data = os.read(key.fileobj.fileno(), 65536)
                        if not data:
                            streams.unregister(key.fileobj)
                            continue
                        available = max(0, MAX_LOG_BYTES - total)
                        key.data.write(data[:available])
                        key.data.flush()
                        total += len(data)
                        if total > MAX_LOG_BYTES:
                            interrupted = "Observation output limit exceeded; partial output retained"
                            break
                    if interrupted:
                        break
            if interrupted is None:
                try:
                    code = child.wait(timeout=max(0.01, timeout - (time.monotonic() - started)))
                except subprocess.TimeoutExpired:
                    interrupted = "Observation timeout; partial output retained"
    except (OSError, ObservationCancelled) as error:
        interrupted = str(error)
    finally:
        if child is not None:
            _stop(child)
            child.stdout.close()
            child.stderr.close()
        for signum, handler in previous.items():
            signal.signal(signum, handler)
    return {"exit_code": code, "error": interrupted, "elapsed_seconds": round(time.monotonic() - started, 3)}


def _file(path: Path) -> dict:
    content = path.read_bytes()
    return {"path": str(path), "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}


def _result(directory: Path) -> tuple[dict, list[dict]]:
    path = directory / "result.json"
    if not path.is_file():
        raise ValueError("Recipe did not write OMC_OBSERVATION_RESULT; process exit alone does not establish the outcome")
    if path.is_symlink() or path.stat().st_size > MAX_RESULT_BYTES:
        raise ValueError("Recipe result must be a bounded regular JSON file")
    result = json.loads(path.read_text())
    if not isinstance(result, dict) or not isinstance(result.get("finding"), str) or result["finding"] not in FINDINGS:
        raise ValueError("Recipe result requires finding: supported, contradicted, or inconclusive")
    if not isinstance(result.get("observed"), str) or not result["observed"].strip() or len(result["observed"]) > 8000:
        raise ValueError("Recipe result requires a nonblank observed description of at most 8000 characters")
    runtime = result.get("runtime", {})
    if not isinstance(runtime, dict) or any(not isinstance(runtime.get(key, ""), str)
                                           or len(runtime.get(key, "")) > 2000
                                           for key in ("target", "build_id", "source_tree")):
        raise ValueError("Runtime identity fields must be bounded text")
    if runtime and not runtime.get("target", "").strip():
        raise ValueError("Runtime identity requires a nonblank target")
    names = result.get("artifacts", [])
    if not isinstance(names, list) or len(names) > 20 or any(not isinstance(name, str) for name in names):
        raise ValueError("Recipe artifacts must contain up to 20 relative paths")
    artifacts = []
    total = 0
    for name in dict.fromkeys(names):
        candidate = directory / name
        if Path(name).is_absolute() or ".." in Path(name).parts or not candidate.resolve().is_relative_to(directory.resolve()):
            raise ValueError("Observation artifact must stay inside OMC_OBSERVATION_DIR")
        if any((directory / Path(*Path(name).parts[:end])).is_symlink()
               for end in range(1, len(Path(name).parts) + 1)):
            raise ValueError("Observation artifacts cannot be symlinks")
        if not candidate.is_file():
            raise ValueError("Observation artifact is not a regular file: " + name)
        total += candidate.stat().st_size
        if total > MAX_ARTIFACT_BYTES:
            raise ValueError("Observation artifacts exceed the 20 MiB capture allowance")
        artifacts.append(_file(candidate))
    return {"finding": result["finding"], "observed": result["observed"],
            "runtime": {key: runtime[key] for key in ("target", "build_id", "source_tree") if key in runtime}}, artifacts


def checked_artifacts(receipt: dict, directory: Path) -> list[Path]:
    """Reopen only bounded, unchanged artifacts under the original observation directory."""
    paths: list[Path] = []
    total = 0
    for item in receipt.get("artifacts", []):
        path = Path(item["path"])
        relative = path.relative_to(directory)
        if (".." in relative.parts or path.resolve() != directory.resolve() / relative
                or not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1):
            raise ValueError("Observation artifact unavailable or outside its receipt")
        total += path.stat().st_size
        if total > MAX_ARTIFACT_BYTES or _file(path) != item:
            raise ValueError("Observation artifact changed")
        paths.append(path)
    return paths


def reusable(root: Path, workspace: Path, job: dict | None, request: dict) -> dict | None:
    """Reuse only the latest matching observation when the caller identifies all external inputs."""
    import build_worker as build
    candidates = [row for row in summaries(root) if row.get("outcome") == request["outcome"]
                  and row.get("source", {}).get("workspace") == str(workspace)]
    if not candidates:
        return None
    path = Path(max(candidates, key=lambda row: row["started_at"])["receipt"])
    receipt = build.read(path)
    runtime = receipt.get("runtime", {})
    if (receipt.get("status") != "complete" or receipt.get("finding") not in {"supported", "contradicted"}
            or receipt.get("exit_code") != 0 or receipt.get("error") or receipt.get("source_unchanged") is not True
            or receipt.get("argv") != request["argv"] or runtime.get("binding") != "reported"
            or receipt.get("inputs_sha256") != request["inputs_sha256"]
            or runtime.get("target") != request["runtime_target"] or runtime.get("build_id") != request["build_id"]):
        return None
    try:
        checked_artifacts(receipt, path.parent)
    except (ValueError, OSError, KeyError):
        return None
    with tempfile.TemporaryDirectory(dir=root) as scratch:
        context = ()
        if job:
            seed = job["seed"]
        else:
            repository, seed, mode = build.seed_repository(workspace, Path(scratch), None)
            if mode == "folder":
                context = ("--git-dir=" + str(repository), "--work-tree=" + str(workspace))
        tree = build.indexed_tree(workspace, seed, Path(scratch), context)
    if tree == receipt["source"]["tree"] == runtime.get("source_tree"):
        return {**receipt, "reused": True, "reused_at": time.time()}
    return None


def observe(request: dict, session: Path | None = None) -> dict:
    # Delayed import shares existing worktree ownership and content snapshots.
    import build_worker as build

    outcome, argv = request.get("outcome"), request.get("argv")
    if not isinstance(outcome, str) or not outcome.strip() or len(outcome) > 4000:
        raise ValueError("observe requires a nonblank outcome of at most 4000 characters")
    if not isinstance(argv, list) or not argv or any(not isinstance(arg, str) or not arg or "\0" in arg for arg in argv):
        raise ValueError("observe requires a nonempty argv array; no implicit shell is used")
    timeout = request.get("timeout_seconds", 60)
    if type(timeout) is not int or not 1 <= timeout <= 300:
        raise ValueError("timeout_seconds must be an integer from 1 to 300")
    if request.get("id") and request.get("workspace"):
        raise ValueError("observe takes a job id or a lead workspace, not both")
    if "inputs_sha256" in request and not re.fullmatch("[a-f0-9]{64}", str(request["inputs_sha256"])):
        raise ValueError("inputs_sha256 must be a lowercase SHA-256 of the relevant external inputs")
    if type(request.get("reuse", False)) is not bool or (request.get("reuse") and not all(
            isinstance(request.get(key), str) and request[key].strip()
            for key in ("runtime_target", "build_id", "inputs_sha256"))):
        raise ValueError("reuse requires runtime_target, build_id and inputs_sha256")
    job_folder = build.job_path(request["id"]) if request.get("id") else None
    root = job_folder or session or (build.jobs_root().parent / "lead")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with build.locked(root):
        job = build.read(job_folder / "job.json") if job_folder else None
        if job_folder and not job:
            raise ValueError("Observation job does not exist")
        if job:
            build.require_worktree(job_folder, job)
            build.require_stopped(job_folder, job)
        workspace = build.project_directory(job["workspace"] if job else request["workspace"])
        if root.resolve().is_relative_to(workspace):
            raise ValueError("Observation receipts must be stored outside the source workspace")
        if request.get("reuse") and (hit := reusable(root, workspace, job, request)):
            return hit
        if job:
            remaining = build.budget(job_folder, job)["seconds_remaining"]
            if remaining < 1:
                raise ValueError("Job allowance exhausted; observation does not reset it")
            timeout = min(timeout, remaining)
        identifier = uuid.uuid4().hex
        directory = root / "observations" / identifier
        directory.mkdir(parents=True, mode=0o700)
        started = time.time()
        if job:
            repository, seed, owner_mode = Path(job.get("repository", job["owner"])), job["seed"], "git"
        else:
            repository, seed, owner_mode = build.seed_repository(workspace, directory, None)
        context = ("--git-dir=" + str(repository), "--work-tree=" + str(workspace)) if owner_mode == "folder" else ()
        def capture(name):
            return build.capture_source(workspace, seed, directory / name,
                                        "refs/omc-build/observations/" + identifier + "/" + name, context)
        source = capture("before")
        receipt_path = directory / "receipt.json"
        candidate = os.environ.get("OMC_CAGE_RUNTIME")
        receipt = {"version": 1, "id": identifier, "outcome": outcome, "argv": argv,
                   "inputs_sha256": request.get("inputs_sha256"),
                   "recipe_sha256": hashlib.sha256(json.dumps({"argv": argv, "outcome": outcome,
                                                               "source_tree": source["tree"]}, sort_keys=True).encode()).hexdigest(),
                   "source": source, "source_unchanged": None, "runtime": {"binding": "unknown"},
                   "omc_candidate": candidate, "mission": build.read(session / "mission.json") if session else None,
                   "job_id": job["id"] if job else None, "attempt": job.get("attempt", 1) if job else None,
                   "assessment_actor": "project recipe", "status": "running", "finding": "inconclusive",
                   "observed": "Observation has not completed", "started_at": started, "elapsed_seconds": 0,
                   "collector": {"pid": os.getpid(), "started": runner.process_identity(os.getpid())},
                   "timeout_seconds": timeout, "receipt": str(receipt_path)}
        runner._write(receipt_path, receipt, exclusive=True)
        def spawned(child):
            receipt["child"] = child
            runner._write(receipt_path, receipt)
        available = min(timeout, math.floor(remaining - (time.time() - started))) if job else timeout
        execution = (_run(argv, workspace, directory, available, source["tree"], spawned) if available > 0 else
                     {"exit_code": None, "error": "Job allowance exhausted during source capture", "elapsed_seconds": 0})
        receipt.update(execution)
        receipt["status"] = "interrupted" if execution["error"] else "complete"
        receipt["completed_at"] = time.time()
        try:
            receipt["source_after"] = capture("after")
            receipt["source_unchanged"] = source["tree"] == receipt["source_after"]["tree"]
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            receipt["source_error"] = str(error)
        try:
            result, artifacts = _result(directory)
            receipt.update(result)
            receipt["artifacts"] = artifacts
        except (ValueError, OSError) as error:
            receipt["error"] = receipt.get("error") or str(error)
            receipt["observed"] = "No valid scenario result; inspect retained command output"
        if execution["error"] or (execution["exit_code"] != 0 and receipt["finding"] == "supported"):
            receipt["finding"] = "inconclusive"
            receipt["error"] = receipt.get("error") or "Recipe claimed support but exited unsuccessfully"
        reported = receipt["runtime"].get("source_tree")
        receipt["runtime"]["binding"] = "reported" if reported == source["tree"] else "mismatch" if reported else "unknown"
        receipt["limits"] = ["Recipe finding is scoped to the named scenario; runtime/source linkage is recipe-reported.",
                             "Source application, deployment and owner acceptance are separate facts."]
        if receipt["source_unchanged"] is not True:
            receipt["reported_finding"] = receipt["finding"]
            receipt["finding"] = "inconclusive"
            receipt["limits"].append("Source changed during collection or could not be recaptured; result cannot certify the starting source.")
        if receipt["runtime"]["binding"] == "mismatch":
            receipt.setdefault("reported_finding", receipt["finding"])
            receipt["finding"] = "inconclusive"
            receipt["limits"].append("The runtime reports different source; its result cannot establish this change's behavior.")
        if request.get("reuse") and (receipt["runtime"].get("target") != request["runtime_target"]
                                     or receipt["runtime"].get("build_id") != request["build_id"]):
            receipt.setdefault("reported_finding", receipt["finding"])
            receipt["finding"] = "inconclusive"
            receipt["limits"].append("The recipe did not confirm the requested runtime target and build.")
        receipt["logs"] = [_file(directory / name) for name in ("stdout.log", "stderr.log") if (directory / name).is_file()]
        receipt["recipe_elapsed_seconds"] = execution["elapsed_seconds"]
        receipt["elapsed_seconds"] = round(time.time() - started, 3)
        receipt["completed_at"] = time.time()
        runner._write(receipt_path, receipt)
        return receipt
