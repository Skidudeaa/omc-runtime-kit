#!/usr/bin/env python3
"""Rebuild the omc-pair (B) runtime candidate from the installed plugin and runtime.patch.

The candidate is a patched copy of the installed OMC plugin. It lives outside git;
this script makes it reproducible: copy plugin -> apply patch -> build -> test -> pin hashes.
Refuses to run while a B session is live, because the live session executes from the candidate.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
HOME = Path.home()
STATE = HOME / ".local/share/omc-pair"
PLUGIN = HOME / ".claude/plugins/cache/omc/oh-my-claudecode/5.4.0"
IGNORE = shutil.ignore_patterns("node_modules", ".git", ".omc", "__pycache__", ".DS_Store")
PINNED = [
    "src/team/worker-bootstrap.ts", "src/team/team-ops.ts", "src/team/monitor.ts", "src/team/team-evidence-archive.ts",
    "src/team/__tests__/worker-bootstrap.test.ts", "src/team/__tests__/recovery-reservation-claim.test.ts",
    "src/team/__tests__/team-cleanup-archive.test.ts", "src/utils/omc-cli-rendering.ts",
    "skill-bodies/team/SKILL.md", "skill-bodies/autopilot/SKILL.md",
    "bridge/cli.cjs", "bridge/team.js", "bridge/runtime-cli.cjs",
    "dist/team/worker-bootstrap.js", "dist/team/team-ops.js", "dist/team/monitor.js", "dist/team/team-evidence-archive.js", "dist/utils/omc-cli-rendering.js",
    "bin/omc-pair-runtime",
]
BASELINE_PINNED = [p for p in PINNED if p.startswith(("src/", "skill-bodies/")) and "team-cleanup-archive" not in p and "team-evidence-archive" not in p]
VITEST = [
    "src/team/__tests__/worker-bootstrap.test.ts", "src/team/__tests__/team-cleanup-archive.test.ts",
    "src/team/__tests__/recovery-reservation-claim.test.ts", "src/team/__tests__/api-interop.dispatch.test.ts",
    "src/team/__tests__/mailbox-notification-guard.test.ts", "src/team/__tests__/task-recovery-checkpoint.test.ts",
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(args: list[str], cwd: Path) -> None:
    result = subprocess.run(args, cwd=cwd)
    if result.returncode:
        sys.exit(f"build_candidate: step failed ({result.returncode}): {' '.join(args)}")


def live_b_sessions() -> list[str]:
    out = subprocess.run(["tmux", "list-sessions", "-F", "#{session_name}"], capture_output=True, text=True)
    return [s for s in out.stdout.split() if s.startswith("omc-pair-")]


def main() -> int:
    if live_b_sessions():
        sys.exit("build_candidate: a B session is live; finish it before rebuilding the runtime it executes from.")
    if not PLUGIN.is_dir():
        sys.exit(f"build_candidate: installed plugin not found at {PLUGIN}")
    stage = STATE / f"staged-{time.strftime('%Y%m%d-%H%M%S')}"
    stage.mkdir(parents=True)
    for name in ("baseline", "candidate"):
        shutil.copytree(PLUGIN, stage / name, ignore=IGNORE)
        (stage / name / "node_modules").symlink_to(PLUGIN / "node_modules", target_is_directory=True)
    candidate = stage / "candidate"
    run(["git", "apply", "--check", str(HERE / "runtime.patch")], candidate)
    run(["git", "apply", str(HERE / "runtime.patch")], candidate)
    (candidate / "bin/omc-pair-runtime").chmod(0o755)
    run(["node", "scripts/build-cli.mjs"], candidate)
    run(["node", "scripts/build-runtime-cli.mjs"], candidate)
    run(["node", "node_modules/typescript/bin/tsc"], candidate)
    run(["node", "node_modules/vitest/vitest.mjs", "run", *VITEST], candidate)
    manifest = {
        "root": str(candidate), "variant": "B", "activation_ready": True,
        "activation_scope": "experimental trial only",
        "behavioral_acceptance": "not_run",
        "files": {p: sha(candidate / p) for p in PINNED},
        "coordinator_sha256": sha(HERE / "coordinator.txt"),
        "baseline_files": {str(PLUGIN / p): sha(stage / "baseline" / p) for p in BASELINE_PINNED},
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "patch_sha256": sha(HERE / "runtime.patch"),
    }
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "candidate.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"candidate built at {candidate}\nmanifest: {STATE / 'candidate.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
