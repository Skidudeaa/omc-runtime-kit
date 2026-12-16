#!/usr/bin/env python3
"""Rebuild the omc-pair (B) runtime candidate from the installed plugin and runtime.patch.

The candidate is a patched copy of the installed OMC plugin. It lives outside git;
this script makes it reproducible: copy plugin -> apply patch -> build -> test -> pin hashes.
Activation refuses while a B session is live. --stage-only builds and tests a separate
immutable candidate without replacing the active manifest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import shlex
import subprocess
import sys
import time
import tarfile
import os
import fcntl
import uuid
from pathlib import Path
from candidate_source import freeze_source, source_identity
from workspace_preflight import linked_repository

HERE = Path(__file__).resolve().parent
HOME = Path.home()
STATE = HOME / ".local/share/omc-pair"
KIT = Path(os.environ.get("OMC_KIT", HERE.parent)).expanduser()
sys.path.insert(0, str(KIT / 'runtime'))
import storage
from python_runtime import pinned_interpreters, select_python
SOURCE_ARCHIVE = KIT / "vendor/omc-source-5.4.0.tar.gz"
PLUGIN = HOME / ".claude/plugins/cache/omc/oh-my-claudecode/5.4.0"
IGNORE = shutil.ignore_patterns("node_modules", ".git", ".omc", "__pycache__", ".DS_Store")
KOTH_MODULES = ("koth.py", "koth_journal.py", "koth_git.py", "koth_scorer.py", "koth_runner.py", "koth_constraints.py")
BUILD_MODULES = ("mod_bridge.py", "mod_transport.py", "build_worker.py", "build_observation.py", "build_storage.py", "build_evidence.py", "build_steering.py", "antigravity.py", "doctrine.py")
PINNED = [
    "src/team/governance.ts", "dist/team/governance.js", "src/cli/team.ts", "dist/cli/team.js",
    "src/cli/commands/team.ts", "dist/cli/commands/team.js", "src/cli/__tests__/multi-team-admission.test.ts",
    "src/cli/__tests__/team.test.ts", "src/cli/commands/__tests__/team.test.ts", "src/team/__tests__/governance-enforcement.test.ts",
    "src/team/codex-queue.ts", "dist/team/codex-queue.js", "src/team/__tests__/codex-queue.test.ts",
    "src/team/verification-receipts.ts", "dist/team/verification-receipts.js",
    "src/team/state/tasks.ts", "dist/team/state/tasks.js", "src/team/__tests__/verification-receipts.test.ts", "src/team/__tests__/api-interop.compatibility.test.ts",
    "src/team/worker-launch-ack.ts", "dist/team/worker-launch-ack.js",
    "src/team/worker-bootstrap.ts", "src/team/team-ops.ts", "src/team/monitor.ts", "src/team/team-evidence-archive.ts",
    "src/team/__tests__/worker-bootstrap.test.ts", "src/team/__tests__/recovery-reservation-claim.test.ts",
    "src/team/__tests__/team-cleanup-archive.test.ts", "src/utils/omc-cli-rendering.ts",
    "skill-bodies/team/SKILL.md", "skill-bodies/autopilot/SKILL.md",
    "bridge/cli.cjs", "bridge/team.js", "bridge/runtime-cli.cjs",
    "dist/team/worker-bootstrap.js", "dist/team/team-ops.js", "dist/team/monitor.js", "dist/team/team-evidence-archive.js", "dist/utils/omc-cli-rendering.js",
    "bin/omc-pair-runtime", "coordinator.txt", "conductor.py", "throttle.py", "typesafe_direction.py", "typesafe_service.py", "dispatch_budget.py", "pair_runtime.py", "host_runtime.py", "process_observer.py", "observer_session.py", "workspace_preflight.py", "tripwire.py", "cage.py", "codex_cage.py", "subscription_guard.py", "python_runtime.py", "STEP_PROTOCOL.md", "OPERATING_CHARTER.md",
    "src/team/__tests__/runtime-v2.shutdown.test.ts", "src/team/__tests__/runtime-v2.dispatch.test.ts",
    "src/team/runtime-v2.ts", "dist/team/runtime-v2.js", "src/team/__tests__/pair-startup.test.ts",
    "src/team/tmux-session.ts", "src/lib/worktree-paths.ts", "src/team/__tests__/tmux-session.test.ts", "dist/team/tmux-session.js",
    "dist/team/state-paths.js", "dist/lib/worktree-paths.js", "dist/utils/config-dir.js", "dist/utils/encode-project-path.js",
    *BUILD_MODULES,
    *KOTH_MODULES,
    "mods/omc/.claude-plugin/plugin.json", "mods/omc/hooks/hooks.json", "mods/omc/hooks/omc.mjs", "mods/omc/types/index.d.ts",
]
# Kit-only sources come from SOURCE_ARCHIVE; installed plugins (e.g. the droplet's) may lack them.
BASELINE_PINNED = [p for p in PINNED if p.startswith(("src/", "skill-bodies/")) and "team-cleanup-archive" not in p and "team-evidence-archive" not in p and "pair-startup" not in p and p not in {"src/team/verification-receipts.ts", "src/team/__tests__/verification-receipts.test.ts", "src/cli/__tests__/multi-team-admission.test.ts", "src/team/codex-queue.ts", "src/team/__tests__/codex-queue.test.ts"}]
VITEST = [
    "src/cli/__tests__/multi-team-admission.test.ts", "src/cli/__tests__/team.test.ts",
    "src/cli/commands/__tests__/team.test.ts", "src/team/__tests__/governance-enforcement.test.ts",
    "src/team/__tests__/codex-queue.test.ts", "src/team/__tests__/verification-receipts.test.ts", "src/team/__tests__/api-interop.compatibility.test.ts",
    "src/team/__tests__/runtime-v2.shutdown.test.ts", "src/team/__tests__/runtime-v2.dispatch.test.ts",
    "src/team/__tests__/pair-startup.test.ts",
    "src/team/__tests__/tmux-session.test.ts",
    "src/team/__tests__/worker-bootstrap.test.ts", "src/team/__tests__/team-cleanup-archive.test.ts",
    "src/team/__tests__/recovery-reservation-claim.test.ts", "src/team/__tests__/api-interop.dispatch.test.ts",
    "src/team/__tests__/mailbox-notification-guard.test.ts", "src/team/__tests__/task-recovery-checkpoint.test.ts",
    "src/team/__tests__/conductor-runtime.test.ts", "src/team/__tests__/mcp-comm.mailbox-notification.test.ts",
]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compiled_input_identity() -> dict[str, str]:
    """Inputs embedded in the native worker source and compiled bundles."""
    return {name: sha(HERE / name) for name in ("runtime.patch", "OPERATING_CHARTER.md")}


def run(args: list[str], cwd: Path) -> None:
    result = subprocess.run(args, cwd=cwd)
    if result.returncode:
        sys.exit(f"build_candidate: step failed ({result.returncode}): {' '.join(args)}")


def live_b_sessions() -> list[str]:
    out = subprocess.run(["tmux", "list-sessions", "-F", "#{session_name}"], capture_output=True, text=True)
    return [s for s in out.stdout.split() if s.startswith("omc-pair-")]


def restore_kit_source(candidate: Path) -> None:
    """Installed plugin source can lag its patched bundles. Rebuild from the
    kit's reviewed source archive, preserving startup and Git sandbox fixes."""
    expected = json.loads((KIT / "checksums.json").read_text())["vendor/omc-source-5.4.0.tar.gz"]
    if sha(SOURCE_ARCHIVE) != expected:
        raise ValueError("Kit source archive changed; review its checksum before rebuilding")
    with tarfile.open(SOURCE_ARCHIVE) as archive:
        members = [m for m in archive.getmembers() if m.name.startswith("src/")]
        if not members:
            raise ValueError("Kit source archive has no source tree")
        for member in members:
            relative = Path(member.name)
            if relative.is_absolute() or ".." in relative.parts or member.issym() or member.islnk():
                raise ValueError("Unsafe kit source archive member")
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError("Nonregular kit source archive member")
            target = candidate / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(member).read())


def runtime_python() -> str:
    """Interpreter for the candidate runtime wrapper: the installed omc launcher's, else the builder's."""
    return select_python([*pinned_interpreters(HOME / ".local/bin/omc"),
                          getattr(sys, "_base_executable", sys.executable), sys.executable])


def finalize_candidate(candidate: Path, baseline: Path) -> None:
    """Bind commands and both skill overlays to this candidate's frozen coordinator."""
    source = candidate / "src/utils/omc-cli-rendering.ts"
    text = source.read_text()
    marker = "'__OMC_PAIR_RUNTIME__'"
    if text.count(marker) != 1:
        raise ValueError("Candidate CLI rendering patch lacks its unique build parameter")
    source.write_text(text.replace(marker, json.dumps(shlex.quote(str(candidate / "bin/omc-pair-runtime")))))
    text = source.read_text()
    raw_marker = "'__OMC_PAIR_RUNTIME_PATH__'"
    if text.count(raw_marker) != 1:
        raise ValueError("Candidate cleanup gate lacks its unique build parameter")
    source.write_text(text.replace(raw_marker, json.dumps(str(candidate / "bin/omc-pair-runtime"))))
    wrapper = candidate / "bin/omc-pair-runtime"
    text = wrapper.read_text()
    if text.count("__OMC_PAIR_PYTHON__") != 1:
        raise ValueError("Candidate wrapper lacks its Python build parameter")
    wrapper.write_text(text.replace("__OMC_PAIR_PYTHON__", shlex.quote(runtime_python())))
    charter = (candidate / "OPERATING_CHARTER.md").read_text()
    worker = candidate / "src/team/worker-bootstrap.ts"
    worker_text = worker.read_text()
    marker = "'__OMC_EXECUTION_CHARTER__'"
    if worker_text.count(marker) != 1:
        raise ValueError("Candidate worker lacks its unique charter parameter")
    worker.write_text(worker_text.replace(marker, json.dumps(charter)))
    prompt = charter + "\n" + (candidate / "coordinator.txt").read_text()
    (candidate / "coordinator.txt").write_text(prompt)
    for name in ("team", "autopilot"):
        relative = Path("skill-bodies") / name / "SKILL.md"
        original = (baseline / relative).read_text()
        if not original.startswith("---\n") or "\n---\n" not in original[4:]:
            raise ValueError(f"Missing skill frontmatter: {relative}")
        boundary = original.index("\n---\n", 4) + len("\n---\n")
        (candidate / relative).write_text(original[:boundary] + "\n## OMC-pair supervised Codex override\n\n" + prompt + "\n" + original[boundary:])


def activate_candidate(manifest_path: Path) -> None:
    """Apply the shared maintenance gate and retain the previous selection."""
    import launcher
    release = launcher.release
    layout = release.production_layout()
    manifest = json.loads(manifest_path.read_text())
    launcher.verify_candidate(manifest, require_current_source=True)
    release.no_symlinks(layout.marker)
    release.no_symlinks(layout.lock)
    nonce = uuid.uuid4().hex
    marker = {"nonce": nonce, "pid": os.getpid(), "operation": "candidate-activation"}
    with release.maintenance_lock(layout.marker), layout.lock.open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        descriptor = os.open(layout.marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(descriptor, "w") as output:
                json.dump(marker, output)
            blockers = release.runtime_blockers(layout, KIT, release.inspect_runtime())
            if blockers:
                raise ValueError("Candidate activation refused: " + "; ".join(blockers))
            launcher.verify_candidate(manifest, require_current_source=True)
            active = STATE / "candidate.json"
            release.no_symlinks(active)
            backup = None
            if active.exists():
                backup = manifest_path.parent / ("previous-candidate-" + nonce + ".json")
                release.atomic_file(backup, active.read_bytes(), 0o600)
            release.atomic_file(active, manifest_path.read_bytes(), 0o600)
            release.atomic_file(manifest_path.parent / "activation-receipt.json",
                                release.encoded({"state": "active", "nonce": nonce,
                                    "root": manifest["root"], "previous_manifest": str(backup) if backup else None}), 0o600)
        finally:
            if layout.marker.exists() and json.loads(layout.marker.read_text()) == marker:
                layout.marker.unlink()


def publish_next(manifest_path: Path) -> None:
    """Select immutable code for future launches; never edit a running release.

    Shared binaries, profiles and settings remain untouched. Existing session
    launch scripts and workers retain absolute paths into their own candidate.
    Unknown session ownership refuses this narrower publication operation.
    """
    import launcher
    release = launcher.release
    manifest = json.loads(manifest_path.read_text())
    launcher.verify_candidate(manifest, require_current_source=True)
    layout = release.production_layout()
    with release.maintenance_lock(layout.marker), layout.lock.open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for session in live_b_sessions():
            record = STATE / "sessions" / (session + ".json")
            owner = json.loads(record.read_text())
            root = Path(owner["candidate_root"])
            if not root.is_absolute() or not root.is_dir() or root == Path(manifest["root"]):
                raise ValueError("Cannot preserve the frozen runtime for " + session)
            for suffix in (".sh", ".resume.sh"):
                script = record.with_suffix(suffix)
                if not script.is_file() or str(root) not in script.read_text():
                    raise ValueError("Session launch is not pinned to its frozen runtime: " + session)
        active = STATE / "candidate.json"
        release.no_symlinks(active)
        previous = active.read_bytes()
        backup = manifest_path.parent / "previous-candidate.json"
        release.atomic_file(backup, previous, 0o600)
        release.atomic_file(active, manifest_path.read_bytes(), 0o600)
        release.atomic_file(manifest_path.parent / "activation-receipt.json", release.encoded({
            "state": "selected_for_new_sessions", "root": manifest["root"], "previous_manifest": str(backup),
            "preserved_sessions": live_b_sessions(), "shared_runtime_changed": False}), 0o600)


def refresh_from_active(args) -> int:
    """Package Python/mod/prompt changes without rebuilding unchanged legacy JS.

    This performs no behavioral execution. Its manifest records that limit.
    Changes to native compiled inputs require the full build path.
    """
    import launcher
    old = json.loads((STATE / "candidate.json").read_text())
    launcher.verify_candidate(old, check_baseline=True)
    if old.get("compiled_inputs") != compiled_input_identity():
        raise ValueError("Native compiled-input proof is missing or changed; cannot reuse its compiled binaries. "
                         "Run python3 workflow/build_candidate.py --stage-only for a full rebuild.")
    identity = source_identity(KIT)
    stage = storage.base(HOME) / "runtimes" / (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
    candidate = stage / "candidate"
    original = Path(old["root"])
    shutil.copytree(original, candidate, ignore=shutil.ignore_patterns("node_modules", "kit", ".git", "__pycache__"))
    (candidate / "node_modules").symlink_to((original / "node_modules").resolve(), target_is_directory=True)
    # Existing generated bundles contain their own immutable runtime paths.
    for relative in old["files"]:
        path = candidate / relative
        if path.is_file():
            data = path.read_bytes()
            if str(original).encode() in data:
                path.write_bytes(data.replace(str(original).encode(), str(candidate).encode()))
    for name in (*BUILD_MODULES, *KOTH_MODULES,
                 "conductor.py", "throttle.py", "typesafe_direction.py", "typesafe_service.py",
                 "dispatch_budget.py", "pair_runtime.py", "host_runtime.py", "process_observer.py",
                 "workspace_preflight.py", "tripwire.py", "cage.py", "codex_cage.py",
                 "subscription_guard.py", "STEP_PROTOCOL.md", "OPERATING_CHARTER.md"):
        shutil.copyfile(HERE / name, candidate / name)
    freeze_source(KIT, candidate / "kit")
    shutil.rmtree(candidate / "mods/omc")
    shutil.copytree(candidate / "kit/mods/omc", candidate / "mods/omc")
    prompt = (HERE / "OPERATING_CHARTER.md").read_text() + "\n" + (HERE / "coordinator.txt").read_text()
    (candidate / "coordinator.txt").write_text(prompt)
    for name in ("team", "autopilot"):
        path = candidate / "skill-bodies" / name / "SKILL.md"
        previous = path.read_text()
        boundary = previous.index("\n---\n", 4) + len("\n---\n")
        path.write_text(previous[:boundary] + "\n" + prompt)
    if source_identity(KIT) != identity or source_identity(candidate / "kit") != identity:
        raise ValueError("Source changed during packaging")
    manifest = {**old, "root": str(candidate), "files": {p: sha(candidate / p) for p in PINNED},
                "coordinator_sha256": sha(candidate / "coordinator.txt"), "source_files": identity,
                "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "behavioral_acceptance": "not_run_by_packaging", "build_method": "reuse_unchanged_legacy_bundles",
                "activation_scope": "direct implementation; behavior unverified"}
    path = stage / "candidate.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n")
    launcher.verify_candidate(manifest, require_current_source=True)
    if args.publish_next:
        publish_next(path)
    print(json.dumps({"manifest": str(path), "root": str(candidate), "selected_for_new_sessions": args.publish_next,
                      "behavioral_execution": "not run"}))
    return 0


def build(args) -> int:
    # Review branches may build immutable candidates while the canonical
    # checkout and running sessions stay on their current release. Activation
    # still requires the canonical source and an idle runtime.
    source = linked_repository(KIT) if args.stage_only else None
    storage.canonical_source(HOME, source or KIT, register=source is None)
    if args.refresh_from_active:
        return refresh_from_active(args)
    if args.activate_staged:
        if args.stage_only:
            raise ValueError("--stage-only and --activate-staged are mutually exclusive")
        activate_candidate(args.activate_staged.resolve(strict=True))
        print(f"activated: {args.activate_staged}")
        return 0
    initial_source = source_identity(KIT)
    if not args.stage_only and not args.rebuild and (STATE / 'candidate.json').exists():
        import launcher
        current = json.loads((STATE / 'candidate.json').read_text())
        try:
            launcher.verify_candidate(current, require_current_source=True)
        except ValueError:
            pass
        else:
            print(f"reused verified active runtime: {current['root']}")
            return 0
    if not args.stage_only and live_b_sessions():
        sys.exit("build_candidate: a B session is live; finish it before rebuilding the runtime it executes from.")
    if not PLUGIN.is_dir():
        sys.exit(f"build_candidate: installed plugin not found at {PLUGIN}")
    stage = storage.base(HOME) / 'runtimes' / f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
    stage.mkdir(parents=True)
    # Baseline is provenance, not another executable installation. Keep only
    # the files actually compared or used to construct the skill overlays.
    for relative in set(BASELINE_PINNED) | {'skill-bodies/team/SKILL.md', 'skill-bodies/autopilot/SKILL.md'}:
        destination = stage / 'baseline' / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(PLUGIN / relative, destination)
    shutil.copytree(PLUGIN, stage / 'candidate', ignore=IGNORE)
    (stage / 'candidate/node_modules').symlink_to(PLUGIN / 'node_modules', target_is_directory=True)
    candidate = stage / "candidate"
    restore_kit_source(candidate)
    shutil.copyfile(KIT / "runtime/observer_session.py", candidate / "observer_session.py")
    shutil.copyfile(KIT / "runtime/python_runtime.py", candidate / "python_runtime.py")
    for name in ("coordinator.txt", "conductor.py", "throttle.py", "typesafe_direction.py", "typesafe_service.py", "dispatch_budget.py", "pair_runtime.py", "host_runtime.py", "process_observer.py", "workspace_preflight.py", "tripwire.py", "cage.py", "codex_cage.py", "subscription_guard.py", "STEP_PROTOCOL.md", "OPERATING_CHARTER.md"):
        shutil.copyfile(HERE / name, candidate / name)
    for name in (*BUILD_MODULES, *KOTH_MODULES):
        shutil.copyfile(HERE / name, candidate / name)
    if freeze_source(KIT, candidate / "kit") != initial_source:
        raise ValueError("OMC source changed while freezing it; candidate was not activated")
    shutil.copytree(candidate / "kit/mods/omc", candidate / "mods/omc")
    run(["claude", "plugin", "validate", str(candidate / "mods/omc")], candidate)
    run(["git", "apply", "--check", str(HERE / "runtime.patch")], candidate)
    run(["git", "apply", str(HERE / "runtime.patch")], candidate)
    finalize_candidate(candidate, stage / "baseline")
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
        "coordinator_sha256": sha(candidate / "coordinator.txt"),
        "baseline_files": {**{str(PLUGIN / p): sha(stage / "baseline" / p) for p in BASELINE_PINNED},
                           str(SOURCE_ARCHIVE): sha(SOURCE_ARCHIVE)},
        "source_archive_sha256": sha(SOURCE_ARCHIVE),
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "patch_sha256": sha(HERE / "runtime.patch"),
        "compiled_inputs": compiled_input_identity(),
        "source_files": initial_source,
    }
    if source_identity(KIT) != initial_source:
        raise ValueError("OMC source changed during build; candidate was not activated")
    STATE.mkdir(parents=True, exist_ok=True)
    temporary = stage / "candidate.json"
    temporary.write_text(json.dumps(manifest, indent=2) + "\n")
    if not args.stage_only:
        activate_candidate(temporary)
    manifest_path = temporary if args.stage_only else STATE / "candidate.json"
    print(f"candidate built at {candidate}\nmanifest: {manifest_path}\nactivated: {not args.stage_only}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage-only', action='store_true')
    parser.add_argument('--activate-staged', type=Path)
    parser.add_argument('--rebuild', action='store_true', help='Build again even when the active release already matches verified source')
    parser.add_argument('--refresh-from-active', action='store_true', help='Package Python/mod/prompt changes using unchanged legacy bundles; no behavioral execution')
    parser.add_argument('--publish-next', action='store_true', help='Select a refreshed immutable candidate for future sessions; preserve active sessions')
    args = parser.parse_args()
    if args.publish_next and not args.refresh_from_active:
        parser.error('--publish-next requires --refresh-from-active')
    with storage.storage_lock(HOME):
        result = build(args)
    if not args.stage_only and not args.refresh_from_active:
        report = storage.maintain(HOME, KIT, apply=True)
        print(f"retention: archived {len(report['archived_this_run'])} unreferenced trees")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
