"""Owned Git allocations and immutable source evidence for koth.py."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import subprocess
import uuid

from koth_scorer import verify_inputs


def git(root, *args, data=None, env=None):
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                           "-c", "user.name=OMC Hill", "-c", "user.email=omc-hill@localhost", *args],
                          cwd=root, input=data, env=env, check=True, capture_output=True).stdout


def text(root, *args):
    return git(root, *args).decode().strip()


def changed(root):
    raw = git(root, "diff", "HEAD", "--name-only", "-z")
    return {os.fsdecode(p) for p in raw.split(b"\0") if p}


def fingerprint(root, scope):
    h = hashlib.sha256(git(root, "rev-parse", "HEAD") + git(root, "diff", "HEAD", "--binary"))
    for raw in sorted(git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", *scope).split(b"\0")):
        if not raw:
            continue
        p = root / os.fsdecode(raw)
        if not p.is_file() or p.is_symlink():
            raise ValueError("untracked source must be a regular file: " + str(p))
        h.update(raw + b"\0" + str(p.stat().st_mode).encode() + b"\0" + p.read_bytes())
    return h.hexdigest()


def allocate(run, c, entry):
    folder = run / "candidates" / entry["id"]
    folder.mkdir(parents=True, exist_ok=True)
    tree = folder / "tree"; owner = Path(c["workspace"])
    if not tree.exists():
        ref = subprocess.run(["git", "rev-parse", "--verify", entry["branch"]], cwd=owner, capture_output=True, text=True)
        if ref.returncode == 0:
            if ref.stdout.strip() != entry["baseline"]:
                raise ValueError("owned branch changed during allocation")
            git(owner, "worktree", "add", "-q", str(tree), entry["branch"].removeprefix("refs/heads/"))
        else:
            git(owner, "worktree", "add", "-q", "-b", entry["branch"].removeprefix("refs/heads/"), str(tree), entry["baseline"])
    if text(tree, "rev-parse", "--path-format=absolute", "--git-common-dir") != c["repository"]:
        raise ValueError("owned worktree repository differs")
    return tree


def capture(run, c, entry, provider):
    from koth_constraints import fingerprint as mechanism_fingerprint
    folder = run / "candidates" / entry["id"]; root = folder / "tree"
    if text(root, "rev-parse", "HEAD") != entry["baseline"]:
        raise ValueError("challenger moved HEAD; the engine owns publication")
    # Untracked build/cache files outside source scope are disposable worktree
    # artifacts. Capture ignores them; tracked edits still enforce ownership.
    if any(not any(p == s or p.startswith(s + "/") for s in c["scope"]) for p in changed(root)):
        raise ValueError("challenger changed files outside registered scope")
    verify_inputs(root, c)
    structured = provider.get("structured") or {}
    mechanism = structured.get("mechanism")
    if not isinstance(mechanism, str) or not mechanism.strip():
        raise ValueError("entry has no declared mechanism")
    before = fingerprint(root, c["scope"]); index = folder / ("index-" + uuid.uuid4().hex)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}; env["GIT_INDEX_FILE"] = str(index)
    try:
        git(root, "read-tree", entry["baseline"], env=env)
        paths = [p for p in c["scope"] if (root / p).exists() or git(root, "ls-files", "--", p).strip()]
        if paths:
            git(root, "add", "-A", "--", *paths, env=env)
        tree = git(root, "write-tree", env=env).decode().strip()
        commit = git(root, "commit-tree", tree, "-p", entry["baseline"],
                     data=f"OMC hill {run.name}: {entry['id']}\n".encode(), env=env).decode().strip()
    finally:
        index.unlink(missing_ok=True)
    if fingerprint(root, c["scope"]) != before:
        raise ValueError("challenger changed during immutable capture")
    patch = folder / "candidate.patch"
    patch.write_bytes(git(root, "diff", "--binary", c["seed"], commit))
    ref = entry["snapshot_ref"]
    git(root, "update-ref", ref, commit)
    structured = provider.get("structured") or {}
    value = {"id": entry["id"], "commit": commit, "tree": tree, "baseline": entry["baseline"],
             "spawn_epoch": entry["spawn_epoch"], "patch": str(patch), "fingerprint": before,
             "mechanism": mechanism, "mechanism_fingerprint": mechanism_fingerprint(mechanism),
             "summary": structured.get("summary", ""),
             "observed_models": provider.get("observed_models", []), "rival_receipt": entry["rival_receipt"]}
    (folder / "capture.json").write_text(json.dumps(value, indent=2) + "\n")
    return value


def promote(c, ref, commit, previous):
    owner = Path(c["workspace"])
    current = subprocess.run(["git", "rev-parse", "--verify", ref], cwd=owner, capture_output=True, text=True)
    existing = current.stdout.strip() if current.returncode == 0 else "0" * 40
    if existing not in {previous, commit}:
        raise ValueError("champion ref changed outside this engine")
    if existing != commit:
        git(owner, "update-ref", ref, commit, existing)


def retire(run, c, entry):
    """Call only after the runner has verified termination of its owned process group."""
    folder = run / "candidates" / entry["id"]; tree = folder / "tree"; owner = Path(c["workspace"])
    ref = entry["branch"]
    current = subprocess.run(["git", "rev-parse", "--verify", ref], cwd=owner, capture_output=True, text=True)
    if current.returncode == 0 and current.stdout.strip() != entry["baseline"]:
        raise ValueError("candidate branch changed; retain it and its source")
    if tree.exists():
        if text(tree, "rev-parse", "--path-format=absolute", "--git-common-dir") != c["repository"]:
            raise ValueError("retirement repository differs")
        candidate = entry.get("candidate")
        if candidate:
            if fingerprint(tree, c["scope"]) != candidate["fingerprint"]:
                raise ValueError("source changed after immutable capture; retain worktree")
        git(owner, "worktree", "remove", "--force", str(tree))
    if current.returncode == 0:
        git(owner, "update-ref", "-d", ref, entry["baseline"])
    candidate = entry.get("candidate")
    if candidate:
        git(owner, "update-ref", "-d", entry["snapshot_ref"], candidate["commit"])


def delivery(run, c, champion, branch):
    root = run / "delivery"
    if not root.exists():
        git(Path(c["workspace"]), "worktree", "add", "-q", "-b", branch, str(root), champion["commit"])
    if text(root, "rev-parse", "HEAD") != champion["commit"]:
        raise ValueError("delivery checkout differs from champion")
    return {"workspace": str(root), "commit": champion["commit"], "branch": branch}
