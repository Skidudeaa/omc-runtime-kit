"""Fast-forward the registered Mac checkout after its reviewed release has been packed."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


BASELINE = "config/rollout-base.json"
OPERATIONS = (
    "index.lock", "MERGE_HEAD", "MERGE_AUTOSTASH", "CHERRY_PICK_HEAD", "REVERT_HEAD",
    "rebase-merge", "rebase-apply", "sequencer", "BISECT_START",
)


def git(root, *args, input=None, check=True):
    return subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.hooksPath=/dev/null", *args],
        cwd=root, input=input, capture_output=True, check=check,
    )


def eligible(root, git_dir, head, target):
    if git(root, "symbolic-ref", "-q", "HEAD", check=False).stdout.strip() != b"refs/heads/main":
        return "the checked-out branch is not main"
    if git(root, "rev-parse", "--symbolic-full-name", "@{upstream}", check=False).stdout.strip() != b"refs/remotes/origin/main":
        return "main is not tracking origin/main"
    if git(root, "rev-parse", "--verify", "refs/remotes/origin/main", check=False).stdout.strip() != target.encode():
        return "origin/main differs from the reviewed release commit"
    if git(root, "rev-parse", "HEAD").stdout.strip() != head.encode():
        return "HEAD changed during checkout verification"
    for operation in OPERATIONS:
        if os.path.lexists(git_dir / operation):
            return f"Git operation in progress ({operation})"
    if git(root, "diff", "--cached", "--quiet", "--ignore-submodules=none", "--ita-visible-in-index",
           "HEAD", "--", check=False).returncode:
        return "Git index contains staged work or cannot be verified"
    return None


def verify_paths(root, bundle, paths):
    members = set(bundle.getnames())
    for name in paths:
        path = root / name
        if name not in members:
            raise ValueError(f"upstream path is outside the verified release: {name}")
        member = bundle.getmember(name)
        if path.resolve() != path or not path.is_file() or not member.isfile():
            raise ValueError(f"upstream path is not a regular release file: {name}")
        if stat.S_IMODE(path.stat().st_mode) != stat.S_IMODE(member.mode) or path.read_bytes() != bundle.extractfile(member).read():
            raise ValueError(f"upstream path differs from the verified release: {name}")


def align(root, bundle):
    if BASELINE not in bundle.getnames():
        return "release has no checkout alignment"
    evidence = json.load(bundle.extractfile(BASELINE))
    if "checkout_from" not in evidence:
        return "release has no checkout alignment"
    before, target = evidence["checkout_from"], evidence["commit"]
    if not all(isinstance(x, str) and re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", x) for x in (before, target)):
        raise ValueError("invalid reviewed checkout revisions")
    layout = Path.home() / ".local/share/omc-runtime-kit/layout.json"
    if Path(json.loads(layout.read_bytes())["canonical_source"]).resolve() != root:
        return "this path is not the installed canonical source"
    if any(name in os.environ for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_NAMESPACE")):
        return "Git repository or index is overridden by the environment"
    if Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel").stdout).strip()).resolve() != root:
        return "canonical source is not the checkout root"
    git_dir = Path(os.fsdecode(git(root, "rev-parse", "--absolute-git-dir").stdout).strip())
    head = git(root, "rev-parse", "HEAD").stdout.decode().strip()
    reason = eligible(root, git_dir, head, target)
    if reason:
        return reason
    if head == target:
        return f"main is already at {target[:12]}"
    if git(root, "merge-base", "--is-ancestor", before, target, check=False).returncode:
        return "the reviewed checkout revisions are unavailable or diverged"
    reviewed = git(root, "rev-list", "--first-parent", f"{before}..{target}").stdout.decode().splitlines()
    if head != before and head not in reviewed:
        return "HEAD is outside the reviewed fast-forward range"

    # This enrollment covers upstream changes to existing regular release files.
    if git(root, "diff", "--no-renames", "--diff-filter=ADTR", "--name-only", before, target).stdout:
        return "reviewed range includes a path addition, deletion or type change"
    changed = git(root, "diff", "--no-renames", "--name-only", "-z", before, target).stdout
    paths = [os.fsdecode(x) for x in changed.split(b"\0") if x]
    verify_paths(root, bundle, paths)
    with tempfile.TemporaryDirectory(prefix="omc-checkout-") as temp:
        # Git owns the real index, ref locks and reflogs. Its checkout, filters and
        # merge writes see only this disposable working tree. Hooks stay disabled.
        work = ["--git-dir", str(git_dir), "--work-tree", temp, "-c", "submodule.recurse=false",
                "-c", "core.fsmonitor=false"]
        git(temp, *work, "checkout-index", "-z", "--stdin", input=changed)
        reason = eligible(root, git_dir, head, target)
        if reason:
            return reason
        git(temp, *work, "-c", "branch.main.mergeOptions=", "merge", "--ff-only", "--no-autostash",
            "--no-stat", "--no-edit", target)
    if git(root, "rev-parse", "HEAD").stdout.decode().strip() != target:
        raise ValueError("main did not reach the reviewed release commit")
    verify_paths(root, bundle, paths)
    return f"fast-forwarded main from {head[:12]} to {target[:12]} and verified the release files"


def align_mac_checkout(root, bundle):
    if sys.platform != "darwin":
        return "Mac checkout alignment skipped on this platform"
    try:
        result = align(root.resolve(), bundle)
    except subprocess.CalledProcessError as error:
        result = error.stderr.decode(errors="replace").strip() or f"Git exited {error.returncode}"
    except (KeyError, OSError, ValueError) as error:
        result = str(error)
    return f"Mac checkout: {result}"
