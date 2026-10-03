"""Direct implementation jobs using the subscription-backed Codex runner.

No acceptance registration or evaluator. Worktrees and receipts remain available
for the operator to inspect and integrate the actual source changes.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

import koth_runner as runner

POLICY = """Build the requested feature in this worktree. Read the relevant source,
then edit the implementation. Your deliverable is usable product source.
Do not start a development server. Do not write or run tests, acceptance
harnesses, mutation suites, smoke suites, or throwaway reference implementations.
Do not delegate planning or verification. Do not run project check suites.
Read your diff for obvious mistakes and finish the implementation. Report
unexercised behavior as unverified. Preserve existing security settings and
unrelated work. Do not commit, merge, deploy, or push; the operator integrates.
If the requested route is weak, implement the stronger route within the scope
and explain the concrete difference. Do not wait for a design approval.
"""


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=root, text=True,
                                   stderr=subprocess.PIPE).strip()


def jobs_root() -> Path:
    return Path.home() / ".local/share/omc-build/jobs"


def job_path(identifier: str) -> Path:
    if not isinstance(identifier, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", identifier):
        raise ValueError("Invalid build id")
    return jobs_root() / identifier


def view(folder: Path) -> dict:
    job = json.loads((folder / "job.json").read_text())
    receipt = folder / "runner/result.json"
    launch = folder / "runner/launch.json"
    if receipt.exists():
        result = json.loads(receipt.read_text())
        phase = "ready" if result.get("ok") else "interrupted"
    elif launch.exists():
        # Reading status never invokes the runner's recovery/cancellation path.
        progress = folder / "runner/progress.json"
        result = json.loads(progress.read_text()) if progress.exists() else {}
        phase = "running"
    else:
        result = {}
        phase = "launch_failed"
    return {**job, "phase": phase, "tokens": result.get("tokens", 0),
            "result": result.get("structured"), "error": result.get("error"),
            "receipt": str(receipt), "verification": "not run"}


def summaries(session: Path | None = None) -> list[dict]:
    rows = []
    for path in jobs_root().glob("*/job.json"):
        job = json.loads(path.read_text())
        if session is None or job.get("session") == str(session):
            rows.append(view(path.parent))
    return sorted(rows, key=lambda row: row["id"])


def control(operation: str, request: dict, session: Path | None = None) -> dict | list:
    if operation == "status":
        return view(job_path(request["id"])) if request.get("id") else summaries(session)
    if operation == "stop":
        folder = job_path(request["id"])
        stopped = runner.cancel(folder / "runner")
        return {"stopped": stopped, "job": view(folder)}
    if operation != "start":
        raise ValueError("Build operations: start, status, stop")
    objective = request.get("objective", "")
    scope = request.get("scope", [])
    if not isinstance(objective, str) or not objective.strip():
        raise ValueError("Build requires the feature objective")
    if not isinstance(scope, list) or not scope or any(not isinstance(p, str) or not p.strip() for p in scope):
        raise ValueError("Build requires owned source paths")
    owner = runner._workspace(Path(request["workspace"]))
    seed = git(owner, "rev-parse", "--verify", request.get("seed", "HEAD") + "^{commit}")
    model = request.get("model") or os.environ.get("OMC_CODEX_DEFAULT_MODEL", "gpt-6-astra")
    model = {"astra": "gpt-6-astra", "sol": "gpt-6.1-sol"}.get(model, model)
    effort = request.get("effort") or os.environ.get("OMC_BUILD_EFFORT", "medium")
    if effort not in {"medium", "high", "xhigh"}:
        raise ValueError("Effort must be medium, high or xhigh")
    identifier = request.get("id") or uuid.uuid4().hex[:12]
    folder = job_path(identifier)
    folder.mkdir(parents=True, exist_ok=False)
    tree = folder / "tree"
    branch = "codex/omc-build-" + identifier
    git(owner, "worktree", "add", "-b", branch, str(tree), seed)
    job = {"id": identifier, "objective": objective, "scope": scope,
           "owner": str(owner), "workspace": str(tree), "branch": branch,
           "seed": seed, "model": model, "effort": effort,
           "session": str(session) if session else None,
           "baseline": "Committed seed; existing uncommitted owner changes are preserved and not copied."}
    runner._write(folder / "job.json", job, exclusive=True)
    prompt = (POLICY + "\nUser objective:\n" + objective + "\nOwned source paths:\n"
              + json.dumps(scope) + "\nImplementation brief and rival evidence:\n"
              + request.get("brief", "") + "\nReturn a mechanism summary and the concrete implemented result.")
    runner.start(folder / "runner", runner="codex", workspace=tree, prompt=prompt,
                 model=model, effort=effort,
                 token_allowance=request.get("max_tokens", 2_000_000),
                 timeout_seconds=request.get("max_seconds", 1800))
    return view(folder)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("start", "status", "stop"))
    parser.add_argument("--input", default="{}", help="JSON request; use - for stdin")
    args = parser.parse_args()
    try:
        request = json.load(sys.stdin) if args.input == "-" else json.loads(args.input)
        session = os.environ.get("OMC_MOD_SESSION")
        result = control(args.operation, request, Path(session) if session else None)
        print(json.dumps({"ok": True, "data": result}))
        return 0
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
