#!/usr/bin/env python3
"""Launch the supervised B candidate without replacing the installed OMC runtime."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import uuid

# The kit's release_manager supplies runtime inspection (processes, tmux panes,
# live team blockers). omc-pair is a separate project that depends on it.
KIT = Path(os.environ.get("OMC_KIT", Path.home() / "jan25/omc-runtime-kit")).expanduser()
if not (KIT / "runtime/release_manager.py").is_file():
    sys.exit(f"omc-pair: OMC runtime kit not found at {KIT}; set OMC_KIT to its path.")
sys.path.insert(0, str(KIT / "runtime"))
import release_manager as release  # noqa: E402

HOME = Path.home()
STATE = HOME / ".local/share/omc-pair"
MANIFEST = STATE / "candidate.json"
BASELINE = Path("/opt/homebrew/bin/omc")
CLAUDE = HOME / ".local/bin/claude"
SUBCOMMANDS = {
    "ask", "config", "config-stop-callback", "config-notify-profile", "info",
    "test-prompt", "update", "update-reconcile", "version", "install", "wait",
    "teleport", "session", "sessions", "capabilities", "doctor", "setup", "hud",
    "mission-board", "verification", "native-queue", "alias-retirement", "graph",
    "checkpoint", "lookout",
}


def is_launch(args: list[str]) -> bool:
    if args and args[0] in {"--help", "-h", "--version", "-V", *SUBCOMMANDS}:
        return False
    if args[:1] == ["team"]:
        return len(args) < 2 or args[1] not in {
            "api", "status", "shutdown", "help", "--help", "-h",
        }
    return True


def pair_blockers(snapshot: release.RuntimeSnapshot) -> list[str]:
    """Include detached B panes and B runtimes surviving the lead."""
    blockers = [
        f"B session still active: {pane.session}:{pane.pane_id}"
        for pane in snapshot.panes
        if pane.session.startswith("omc-pair-") and not pane.dead
    ]
    for process in snapshot.processes:
        if process.pid != os.getpid() and "/omc-pair/" in process.command and any(
            part in process.command
            for part in ("/bridge/cli.cjs", "/bridge/runtime-cli.cjs", "/bridge/team")
        ):
            blockers.append(f"B runtime still active: pid {process.pid}")
    return sorted(set(blockers))


def verify_candidate(manifest: dict) -> None:
    root = Path(manifest["root"])
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("B runtime is missing; rebuild the staged candidate.")
    for relative, expected in manifest["files"].items():
        path = root / relative
        if Path(relative).is_absolute() or ".." in Path(relative).parts:
            raise ValueError("Invalid B manifest path.")
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"B candidate changed after validation: {relative}")
    prompt = Path(__file__).with_name("coordinator.txt")
    if hashlib.sha256(prompt.read_bytes()).hexdigest() != manifest["coordinator_sha256"]:
        raise ValueError("B coordinator instructions changed after validation.")
    for path_text, expected in manifest.get("baseline_files", {}).items():
        path = Path(path_text)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"A changed since B was staged: {path.name}. Reconcile the candidates before comparing.")


def blockers_for_b(snapshot: release.RuntimeSnapshot) -> list[str]:
    layout = release.production_layout()
    return release.runtime_blockers(layout, Path.cwd(), snapshot)


def describe() -> dict:
    snapshot = release.inspect_runtime()
    blockers = blockers_for_b(snapshot)
    result = {"A": "omc (installed runtime)", "B": "omc-pair (staged candidate)",
              "blockers": blockers, "live_comparison_run": False}
    if MANIFEST.exists():
        manifest = release.object_at(MANIFEST)
        verify_candidate(manifest)
        result.update(candidate_verified=True, behavioral_acceptance=manifest["behavioral_acceptance"],
                      activation_ready=manifest.get("activation_ready", False))
    else:
        result.update(candidate_verified=False, activation_ready=False)
    return result


def baseline(args: list[str]) -> int:
    if not is_launch(args):
        os.execv(str(BASELINE), [str(BASELINE), *args])
    if os.environ.get("OMC_PAIR_ACTIVE") == "1":
        raise ValueError("This is a B session. Use its supplied runtime; do not start A here.")
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "launch.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("Another comparison launch is active. Finish it first.") from error
        blockers = pair_blockers(release.inspect_runtime())
        if blockers:
            raise ValueError("\n".join(blockers) + "\nFinish B before starting A; nothing was stopped.")
        return subprocess.run([str(BASELINE), *args]).returncode


def live_pair_sessions(snapshot: release.RuntimeSnapshot) -> list[str]:
    return sorted({pane.session for pane in snapshot.panes
                   if pane.session.startswith("omc-pair-") and not pane.dead})


def launch_b(args: list[str]) -> int:
    # B supports a new interactive session and optional initial text, not arbitrary
    # Claude flags that could alter the experiment or resume the A work item.
    if any(arg.startswith("-") for arg in args):
        raise ValueError("Use omc-pair [new task text], --status, or --check. Do not resume A under B.")
    if os.environ.get("OMC_TEAM_WORKER") or os.environ.get("CLAUDECODE"):
        raise ValueError("Launch B from a normal shell, not inside an agent or worker.")
    child_env = {key: value for key, value in os.environ.items() if key not in {"TMUX", "TMUX_PANE"}}
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "launch.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("Another comparison launch is active. Finish it first.") from error
        snapshot = release.inspect_runtime()
        existing = live_pair_sessions(snapshot)
        if existing:
            # A B session is already running: rejoin it rather than starting a second one.
            if args:
                raise ValueError(f"B session {existing[0]} is already running; attach without a task to continue it.")
            if len(existing) > 1:
                raise ValueError("Multiple B sessions exist: " + ", ".join(existing) + ". Attach to one with tmux attach -t <name>.")
            print(f"Reattaching to running B session {existing[0]} (Ctrl-b d to detach).", file=sys.stderr)
            return subprocess.run(["tmux", "attach-session", "-t", existing[0]], env=child_env).returncode
        blockers = blockers_for_b(snapshot)
        if blockers:
            raise ValueError("\n".join(blockers) + "\nB was not started. Finish existing work first; nothing was stopped.")
        manifest = release.object_at(MANIFEST)
        verify_candidate(manifest)
        if not manifest.get("activation_ready"):
            raise ValueError("B is staged, not launchable yet: candidate checks or launch-guard setup remain pending.")
        check = subprocess.run([str(HOME / ".local/bin/omc-check")])
        if check.returncode:
            raise ValueError("The installed baseline check failed. No lock was changed and B was not started.")
        root = Path(manifest["root"])
        instructions = Path(__file__).with_name("coordinator.txt").read_text()
        instructions += (
            f"\nB runtime: {shlex.quote(str(root / 'bin/omc-pair-runtime'))}\n"
            f"B team instructions: {root / 'skill-bodies/team/SKILL.md'}\n"
            f"B autopilot instructions: {root / 'skill-bodies/autopilot/SKILL.md'}\n"
            "Read the B team instructions before delegation. Installed A skill examples "
            "do not authorize bypassing supervised consultation.\n"
        )
        name = "omc-pair-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        command = shlex.join([
            "env", "OMC_PAIR_ACTIVE=1", "SHELL=/bin/bash", "OMC_TEAM_NO_RC=1",
            "PATH=" + str(HOME / ".local/bin") + os.pathsep + os.environ.get("PATH", ""),
            str(CLAUDE), "--model", "claude-fable-5-1[1m]", "--effort", "high",
            "--append-system-prompt", instructions, *([" ".join(args)] if args else []),
        ])
        result = subprocess.run(["tmux", "new-session", "-d", "-s", name, "-c", str(Path.cwd()),
                                 "/bin/bash", "--noprofile", "--norc", "-c", "exec " + command], env=child_env)
        if result.returncode:
            raise ValueError("B tmux launch failed; no other session was touched.")
        subprocess.run(["tmux", "set-option", "-t", name, "mouse", "on"], check=True)
        # External check-in timer: a detached window in the same session so it dies with B.
        throttle = shlex.join([
            "/opt/homebrew/bin/python3", str(Path(__file__).with_name("throttle.py")),
            "--session", name, "--project", str(Path.cwd()),
            "--runtime", str(root / "bin/omc-pair-runtime"),
            "--log", str(STATE / "throttle" / f"{name}.jsonl"),
        ])
        subprocess.run(["tmux", "new-window", "-d", "-t", name, "-n", "throttle", throttle], env=child_env, check=True)
        subprocess.run(["tmux", "select-window", "-t", f"{name}:0"], env=child_env)
        # The pane remains discoverable after detach, so A stays blocked.
        return subprocess.run(["tmux", "attach-session", "-t", name], env=child_env).returncode


def main() -> int:
    args = sys.argv[1:]
    try:
        if args == ["--help"] or args == ["-h"]:
            print("omc-pair [new task text] — supervised B, after A has finished.\n"
                  "omc-pair (no args) — reattaches if a B session is already running.\n"
                  "omc-pair --status — inspect readiness and active-session blockers.\n"
                  "omc-pair --check — verify candidate files without launching.\n"
                  "A stays omc. Do not use both on the same work item.")
            return 0
        if args[:1] == ["--baseline"]:
            return baseline(args[1:])
        if args == ["--status"]:
            print(json.dumps(describe(), indent=2))
            return 0
        if args == ["--check"]:
            manifest = release.object_at(MANIFEST)
            verify_candidate(manifest)
            print("B candidate files verified; this does not certify live collaboration.")
            return 0
        return launch_b(args)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, release.ReleaseError, subprocess.SubprocessError) as error:
        print(f"omc-pair: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
