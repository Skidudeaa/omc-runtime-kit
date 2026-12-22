#!/usr/bin/env python3
"""Launch supervised OMC by default; keep the native runtime as an explicit fallback."""
from __future__ import annotations

import fcntl
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time
import uuid
import antigravity
import dispatch_budget
from candidate_source import source_identity
from host_runtime import executable, legacy_entry, lead_permissions, process_cwd, prefer_managed_commands
from collections.abc import Iterator

# The kit's release_manager supplies runtime inspection (processes, tmux panes,
# live team blockers). Both components live in the same repository.
prefer_managed_commands()
KIT = Path(os.environ.get("OMC_KIT", Path(__file__).resolve().parents[1])).expanduser()
if not (KIT / "runtime/release_manager.py").is_file():
    sys.exit(f"omc: OMC runtime kit not found at {KIT}; set OMC_KIT to its path.")
sys.path.insert(0, str(KIT / "runtime"))
import release_manager as release  # noqa: E402
from python_runtime import select_python
import worker_profiles as profiles  # noqa: E402
from koth_runner import OPUS_MODEL, check_opus  # noqa: E402

profiles.NODE_BINARY = Path(executable("node"))

HOME = Path.home()
STATE = HOME / ".local/share/omc-pair"
MANIFEST = STATE / "candidate.json"
BASELINE = legacy_entry()
CLAUDE = Path(executable("claude"))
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


def project_scope(path: Path) -> tuple[str, str]:
    """Identify shared Git and native OMC state, including symlinks and worktrees."""
    path = path.resolve(strict=True)
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    result = subprocess.run(["/usr/bin/git", "-C", str(path), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            env=env, capture_output=True, text=True, timeout=10)
    if result.returncode:
        if any((parent / ".git").exists() for parent in (path, *path.parents)):
            raise ValueError(f"Cannot resolve repository identity: {path}")
        repository = str(path)
    else:
        repository = str(Path(result.stdout.strip()).resolve(strict=True))
    state = profiles.canonical_team_state_root(path, "launch-scope", dict(os.environ)).parent
    return repository, str(state.resolve())


def shared_scope(left: tuple[str, str], right: tuple[str, str]) -> bool:
    return left[0] == right[0] or left[1] == right[1]


@contextmanager
def project_lock(scope: tuple[str, str]) -> Iterator[None]:
    """Reserve both resources; unrelated projects acquire different locks."""
    with release.maintenance_lock(HOME / ".config/claude-omc/release-in-progress.json", shared=True):
        directory = STATE / "launch-locks"
        directory.mkdir(parents=True, exist_ok=True)
        handles = []
        try:
            for value in sorted(set(scope)):
                handle = (directory / (hashlib.sha256(value.encode()).hexdigest() + ".lock")).open("a")
                handles.append(handle)
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError as error:
                    raise ValueError("Another OMC launch/session owns this repository or team-state directory.") from error
            marker = HOME / ".config/claude-omc/release-in-progress.json"
            if marker.exists() or marker.is_symlink():
                raise ValueError("A shared runtime release is in progress; wait for it to finish.")
            yield
        finally:
            for handle in reversed(handles):
                handle.close()


def scoped_snapshot(snapshot: release.RuntimeSnapshot, scope: tuple[str, str]) -> release.RuntimeSnapshot:
    """Select local owners; unclassifiable live runtimes fail closed."""
    cache: dict[str, tuple[str, str]] = {}
    def belongs(path: str) -> bool:
        if path not in cache:
            cache[path] = project_scope(Path(path))
        return shared_scope(scope, cache[path])

    panes = []
    process_owners: dict[int, bool] = {}
    for pane in snapshot.panes:
        record = STATE / "sessions" / (pane.session + ".json")
        if record.exists():
            data = release.object_at(record)
            if not all(isinstance(data.get(key), str) and Path(data[key]).is_absolute()
                       for key in ("repository", "team_root")):
                raise ValueError(f"Invalid project ownership record: {pane.session}")
            owned = shared_scope(scope, (data["repository"], data["team_root"]))
        else:
            if not release.omc_owned_pane(pane):
                continue
            owned = belongs(pane.cwd)
        if owned:
            panes.append(pane)
        if not pane.dead:
            # Preserve foreign ownership too. An observer may run from the
            # shared runtime directory; its cwd cannot override its session.
            if pane.pid in process_owners and process_owners[pane.pid] != owned:
                raise ValueError(f"Conflicting session ownership for runtime pid {pane.pid}")
            process_owners[pane.pid] = owned
    while True:
        children = {p.pid: process_owners[p.parent_pid] for p in snapshot.processes
                    if p.pid not in process_owners and p.parent_pid in process_owners}
        if not children:
            break
        process_owners.update(children)
    owned_pids = {pid for pid, owned in process_owners.items() if owned}
    for process in snapshot.processes:
        if process.pid in process_owners or process.pid == os.getpid():
            continue
        if not release.omc_owned_process(process):
            continue
        cwd = process_cwd(process.pid)
        if not cwd:
            try:
                os.kill(process.pid, 0)
            except ProcessLookupError:
                continue
            raise ValueError(f"Cannot establish project ownership for live runtime pid {process.pid}")
        if belongs(cwd):
            owned_pids.add(process.pid)
    # Registered owners remain live even after changing directories or losing a pane.
    live_pids = snapshot.live_pids if snapshot.live_pids is not None else frozenset(p.pid for p in snapshot.processes)
    return release.RuntimeSnapshot(tuple(p for p in snapshot.processes if p.pid in owned_pids), tuple(panes), live_pids)


def pair_blockers(snapshot: release.RuntimeSnapshot) -> list[str]:
    """Include detached B panes and B runtimes surviving the lead."""
    blockers = [
        f"B session still active: {pane.session}:{pane.pane_id}"
        for pane in snapshot.panes
        if pane.session.startswith("omc-pair-") and not pane.dead
    ]
    for process in snapshot.processes:
        if process.pid != os.getpid() and any(root in process.command for root in ("/omc-pair/", "/omc-runtime-kit/runtimes/")) and any(
            part in process.command
            for part in ("/bridge/cli.cjs", "/bridge/runtime-cli.cjs", "/bridge/team")
        ):
            blockers.append(f"B runtime still active: pid {process.pid}")
    return sorted(set(blockers))


def verify_candidate(manifest: dict, *, require_current_source: bool = False, check_baseline: bool = True) -> None:
    root = Path(manifest["root"])
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("B runtime is missing; rebuild the staged candidate.")
    for relative, expected in manifest["files"].items():
        path = root / relative
        if Path(relative).is_absolute() or ".." in Path(relative).parts:
            raise ValueError("Invalid B manifest path.")
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"B candidate changed after validation: {relative}")
    prompt = root / "coordinator.txt"
    if not prompt.is_file() or hashlib.sha256(prompt.read_bytes()).hexdigest() != manifest["coordinator_sha256"]:
        raise ValueError("B coordinator instructions changed after validation.")
    for path_text, expected in (manifest.get("baseline_files", {}) if check_baseline else {}).items():
        path = Path(path_text)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"A changed since B was staged: {path.name}. Reconcile the candidates before comparing.")
    if require_current_source and manifest.get("source_files") != source_identity(KIT):
        raise ValueError("Active candidate does not match OMC source. Finish OMC sessions, then run "
                         "python3 workflow/build_candidate.py from the OMC repository before starting new work.")


def inspect_shared_runtime(lead_model_override: str | None = None) -> dict:
    """Require installed profile behavior, not merely a source-level effort declaration."""
    env = {**os.environ, "ANTHROPIC_MODEL": lead_model_override} if lead_model_override else None
    result = subprocess.run([str(HOME / ".local/bin/omc-check"), "--json"],
                            capture_output=True, text=True, timeout=120, **({"env": env} if env else {}))
    try:
        facts = json.loads(result.stdout)
    except ValueError:
        facts = None
    if not isinstance(facts, dict):
        raise ValueError("Shared worker runtime check returned no diagnostic; run `omc-check` in this terminal.")
    if result.returncode or facts.get("ok") is not True:
        failures = facts.get("failures")
        if isinstance(failures, list) and failures and all(isinstance(item, str) for item in failures):
            # Only forward the checker's sanitized diagnostics, never raw stderr.
            raise ValueError("Shared runtime check failed:\n" + "\n".join(failures))
        raise ValueError("Shared worker runtime check failed; run `omc-check` in this terminal.")
    expected = profiles.PROFILES
    if facts.get("ok") is not True or facts.get("lock_values", {}).get("config", {}).get("worker_profile_efforts") != expected:
        raise ValueError("Installed runtime lacks verified worker profiles; activate the kit before launching.")
    model = facts.get("lock_values", {}).get("config", {}).get("lead_model")
    if not isinstance(model, str) or not model or any(char.isspace() for char in model):
        raise ValueError("Shared runtime check did not resolve a valid Claude lead model.")
    return facts


def blockers_for_b(snapshot: release.RuntimeSnapshot) -> list[str]:
    layout = release.production_layout()
    scope = project_scope(Path.cwd())
    return release.runtime_blockers(layout, Path.cwd(), snapshot, team_roots={Path(scope[1])})


def describe() -> dict:
    scope = project_scope(Path.cwd())
    snapshot = scoped_snapshot(release.inspect_runtime(), scope)
    blockers = blockers_for_b(snapshot)
    result = {"default": "omc (supervised workflow)", "fallback": "omc --legacy",
              "blockers": blockers, "project_scope": scope, "live_comparison_run": False}
    result["leads"] = []
    for name in live_pair_sessions(snapshot):
        record = STATE / "sessions" / (name + ".json")
        if record.exists():
            launch = release.object_at(record)
            observed = record.with_suffix(".mod") / "lead.json"
            result["leads"].append({"session": name, "requested_model": launch.get("lead_model"),
                                    "requested_effort": launch.get("lead_effort"),
                                    "observed": release.object_at(observed) if observed.exists() else None})
    if MANIFEST.exists():
        manifest = release.object_at(MANIFEST)
        verify_candidate(manifest, require_current_source=True)
        result.update(candidate_verified=True, behavioral_acceptance=manifest["behavioral_acceptance"],
                      activation_ready=manifest.get("activation_ready", False))
    else:
        result.update(candidate_verified=False, activation_ready=False)
    return result


def baseline(args: list[str]) -> int:
    if not is_launch(args):
        if args[:1] and args[0] in {"update", "update-reconcile", "install", "setup"}:
            blockers = release.runtime_blockers(release.production_layout(), Path.cwd(), release.inspect_runtime())
            if blockers:
                raise ValueError("\n".join(blockers) + "\nShared runtime maintenance requires all sessions to finish.")
        os.execv(str(BASELINE), [str(BASELINE), *args])
    if os.environ.get("OMC_PAIR_ACTIVE") == "1":
        raise ValueError("This is a B session. Use its supplied runtime; do not start A here.")
    scope = project_scope(Path.cwd())
    with project_lock(scope):
        snapshot = scoped_snapshot(release.inspect_runtime(), scope)
        blockers = pair_blockers(snapshot) + blockers_for_b(snapshot)
        if blockers:
            raise ValueError("\n".join(blockers) + "\nFinish B before starting A; nothing was stopped.")
        return subprocess.run([str(BASELINE), *args]).returncode


def live_pair_sessions(snapshot: release.RuntimeSnapshot) -> list[str]:
    return sorted({pane.session for pane in snapshot.panes
                   if pane.session.startswith("omc-pair-") and not pane.dead})


def worker_model_selection(value: str, effort: str | None = None) -> str:
    model = antigravity.resolve_model({"astra": profiles.MODEL, "sol": "gpt-6.1-sol", "opus": OPUS_MODEL}.get(value, value), effort)
    if model not in profiles.MODELS and not antigravity.supports(model) and model != OPUS_MODEL:
        raise ValueError("--worker-model requires astra, sol, opus, argon or neon (or their full model IDs)")
    return model


WORKER_POLICIES = {"medium-first": "omc-pair", "high-first": "omc-routine", "deep-first": "omc-deep"}
REVIEW_ROLES = {"critic", "code-reviewer", "security-reviewer"}


def default_worker_policy(model: str) -> str:
    if model in antigravity.NEON_EFFORTS:
        # Native Codex roles still need a profile even for a low-effort direct build.
        return {"low": "medium-first", "medium": "medium-first", "high": "high-first",
                "xhigh": "deep-first"}[antigravity.NEON_EFFORTS[model]]
    if model in profiles.ASTRA_MODELS:
        return "deep-first"
    return "high-first" if model == OPUS_MODEL or antigravity.supports(model) else "medium-first"


def worker_routing(model: str, facts: dict, review_model: str | None = None) -> dict[str, str]:
    """Use native role overrides so persisted worker descriptors match the actual CLI model."""
    model = worker_model_selection(model)
    native_model = profiles.MODEL if model == OPUS_MODEL or antigravity.supports(model) else model
    review_model = worker_model_selection(review_model or native_model)
    if review_model == OPUS_MODEL or antigravity.supports(review_model):
        raise ValueError("Non-Codex models are available only for direct builds; choose a Codex reviewer")
    roles = facts["lock_values"]["config"]["roles"]
    overrides = {role: {"provider": "codex", "model": review_model if role in REVIEW_ROLES else native_model}
                 for role in roles if role != "orchestrator"}
    return {"OMC_TEAM_ROLE_OVERRIDES": json.dumps(overrides, separators=(",", ":")),
            "OMC_EXTERNAL_MODELS_DEFAULT_CODEX_MODEL": native_model, "OMC_CODEX_DEFAULT_MODEL": native_model,
            "OMC_BUILD_PROVIDER": "claude" if model == OPUS_MODEL else "antigravity" if antigravity.supports(model) else "codex", "OMC_BUILD_MODEL": model}


def inspect_worker_model(model: str, facts: dict, env: dict[str, str], *, check_default: bool = False) -> None:
    """Verify the requested catalog slug using the worker's own signed-in CLI."""
    if model == OPUS_MODEL:
        if env.get("OMC_EXECUTION_MODE", "build") != "build":
            raise ValueError("Opus workers require --workflow build")
        check_opus(str(CLAUDE), env)
        return
    if antigravity.supports(model):
        if env.get("OMC_EXECUTION_MODE", "build") != "build":
            raise ValueError("Antigravity workers require --workflow build; managed and hill remain Codex workflows")
        antigravity.preflight(antigravity.binary(), model, profiles.subscription_environment(env), Path.cwd())
        return
    if check_default or model != profiles.MODEL:
        real = facts["lock_values"]["paths"]["codex_worker"]
        profiles.require_chatgpt_login(real, profiles.subscription_environment(env))
        profiles.require_model_available(real, env, model)


LEAD_EFFORTS = ("low", "medium", "high", "xhigh", "max")


def launch_b(args: list[str], worker_policy: str | None = None, lead_model_override: str | None = None,
             worker_model_override: str | None = None, review_model_override: str | None = None,
             lead_effort: str | None = None) -> int:
    if lead_effort is not None and lead_effort not in LEAD_EFFORTS:
        raise ValueError("Invalid lead effort")
    if worker_policy is not None and worker_policy not in WORKER_POLICIES:
        raise ValueError("Worker policy must be medium-first, high-first, or deep-first")
    # B supports a new interactive session and optional initial text, not arbitrary
    # Claude flags that could alter the experiment or resume the A work item.
    if any(arg.startswith("-") for arg in args):
        raise ValueError("Use omc [new task text], --status, or --check. Do not resume A under B.")
    if os.environ.get("OMC_TEAM_WORKER") or os.environ.get("CLAUDECODE"):
        raise ValueError("Launch B from a normal shell, not inside an agent or worker.")
    child_env = profiles.subscription_environment(
        {key: value for key, value in os.environ.items() if key not in {"TMUX", "TMUX_PANE"}})
    if lead_model_override:
        child_env["ANTHROPIC_MODEL"] = lead_model_override
    scope = project_scope(Path.cwd())
    with project_lock(scope):
        snapshot = scoped_snapshot(release.inspect_runtime(), scope)
        existing = live_pair_sessions(snapshot)
        if existing:
            # A B session is already running: rejoin it rather than starting a second one.
            if args or worker_policy is not None or lead_model_override or worker_model_override or review_model_override or lead_effort:
                raise ValueError(f"B session {existing[0]} is already running; attach without a task or model selection to continue it.")
            if len(existing) > 1:
                raise ValueError("Multiple B sessions exist: " + ", ".join(existing) + ". Attach to one with tmux attach -t <name>.")
            print(f"Reattaching to running B session {existing[0]} (Ctrl-b d to detach).", file=sys.stderr)
            name = existing[0]
        else:
            name = start_b(args, snapshot, scope, child_env, worker_policy, lead_model_override, worker_model_override, review_model_override, lead_effort)
    # Attachment must not hold the launch lock: another terminal may reattach.
    return attach_session(name, child_env)


def attach_session(name: str, env: dict[str, str]) -> int:
    """Keep tmux's nonblocking input independent of the invoking shell."""
    args = ["tmux", "attach-session", "-t", name]
    if not os.isatty(0):
        return subprocess.run(args, env=env).returncode
    # tmux passes stdin's open file description to its server. Inheriting the
    # shell's descriptor lets a suspended job or another tmux client clear
    # O_NONBLOCK and freeze the entire server in readv. dup() also shares it;
    # opening the same terminal gives the attachment independent file flags.
    terminal = os.open(os.ttyname(0), os.O_RDWR | os.O_NOCTTY)
    try:
        return subprocess.run(args, stdin=terminal, env=env).returncode
    finally:
        os.close(terminal)


def start_b(args: list[str], snapshot: release.RuntimeSnapshot, scope: tuple[str, str], child_env: dict[str, str],
            worker_policy: str | None = None, lead_model_override: str | None = None,
            worker_model_override: str | None = None, review_model_override: str | None = None,
            lead_effort: str | None = None) -> str:
    """Create a project-owned B session while its launch resources are locked."""
    blockers = blockers_for_b(snapshot)
    if blockers:
        raise ValueError("\n".join(blockers) + "\nB was not started. Finish existing work first; nothing was stopped.")
    manifest = release.object_at(MANIFEST)
    verify_candidate(manifest, require_current_source=True)
    if not manifest.get("activation_ready"):
        raise ValueError("B is staged, not launchable yet: candidate checks or launch-guard setup remain pending.")
    runtime_facts = inspect_shared_runtime(lead_model_override) if lead_model_override else inspect_shared_runtime()
    lead_model = runtime_facts["lock_values"]["config"]["lead_model"]
    explicit_effort = lead_effort is not None
    lead_effort = lead_effort or "high"
    worker_model = worker_model_selection(worker_model_override or profiles.MODEL,
                                          profiles.PROFILES[WORKER_POLICIES[worker_policy]] if worker_policy else None)
    inspect_worker_model(worker_model, runtime_facts, child_env)
    review_model = worker_model_selection(review_model_override or (profiles.MODEL if worker_model == OPUS_MODEL or antigravity.supports(worker_model) else worker_model))
    if review_model == OPUS_MODEL or antigravity.supports(review_model):
        raise ValueError("Non-Codex models are available only for direct builds; choose a Codex reviewer")
    if review_model != worker_model:
        inspect_worker_model(review_model, runtime_facts, child_env)
    routing_env = worker_routing(worker_model, runtime_facts, review_model)
    worker_policy = worker_policy or default_worker_policy(worker_model)
    worker_profile = WORKER_POLICIES[worker_policy]
    root = Path(manifest["root"])
    instructions = (root / "coordinator.txt").read_text()
    workflow = child_env.get("OMC_EXECUTION_MODE", "build")
    build_routing = "auto" if workflow == "build" and worker_model_override is None else "fixed"
    effort = antigravity.NEON_EFFORTS.get(worker_model, profiles.PROFILES[worker_profile])
    instructions += f"\nSelected workflow: {workflow}. Primary build model: {routing_env['OMC_BUILD_PROVIDER']}/{worker_model}/{effort}.\n"
    if workflow == "build":
        instructions += ("Automatic routing is active. Leave model, provider and effort unset for ordinary dispatches. "
                         "Use Opus for delegated visual implementation via assignment=visual. "
                         "Concurrent implementation alongside Astra in this project routes to Neon XHigh. "
                         "Research and rivals to Codex work use Neon XHigh. Rivals to Gemini use Astra. "
                         "For an independent rival to lead-authored source with no job, explicitly select model=neon.\n"
                         if build_routing == "auto" else "Worker selection is pinned for this session.\n")
        instructions += "Use build wait for supervision and build status for current state. Never poll worker files or sleep through a decision.\n"
    else:
        instructions += (f"Explicit {workflow} mode: its protocol supersedes the default direct-build routing. "
                         f"Runtime: {root / 'bin/omc-pair-runtime'}; protocol: {root / 'STEP_PROTOCOL.md'}. "
                         "Use mcp__omc__hill for hill controls or mcp__omc__work for managed assignments.\n")
    name = "omc-pair-" + hashlib.sha256(scope[0].encode()).hexdigest()[:10] + "-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    # Retain launch ownership even if the lead later changes directories.
    record = STATE / "sessions" / (name + ".json")
    record.parent.mkdir(parents=True, exist_ok=True)
    release.atomic_file(record, release.encoded({"repository": scope[0], "team_root": scope[1],
        "lead_model": lead_model, "worker_model": worker_model, "review_model": review_model, "worker_policy": worker_policy, "worker_profile": worker_profile,
        "effective_effort": effort, "lead_effort": lead_effort, "worker_effort": effort,
        "candidate_root": str(root), "workflow": workflow, "build_routing": build_routing}), 0o600)
    budget_file = STATE / "budgets" / (name + ".json")
    dispatch_budget.create(budget_file, Path.cwd(), name)
    # One journal per session (C1). The Conductor launches every team from its
    # registration workspace; workers reach this journal through the same variable.
    journal = Path(scope[1]).parent / "pair-ledger"
    journal.mkdir(parents=True, exist_ok=True)
    lead_session = str(uuid.uuid4())
    session_env = [
        "env", *[arg for key in profiles.API_ENV for arg in ("-u", key)],
        *(["-u", "CLAUDE_CODE_EFFORT_LEVEL"] if explicit_effort else []),
        "OMC_PAIR_ACTIVE=1", "OMC_RUNTIME_V2=1",
        "OMC_EXECUTION_MODE=" + workflow, "OMC_BUILD_EFFORT=" + effort,
        "OMC_BUILD_ROUTING=" + build_routing, "OMC_BUILD_SUPERVISION=" + ("1" if workflow == "build" else "0"),
        "OMC_PAIR_JOURNAL=" + str(journal),
        "OMC_PAIR_BUDGET_FILE=" + str(budget_file),
        "OMC_PAIR_BUDGET_SCRIPT=" + str(root / "dispatch_budget.py"),
        "OMC_PAIR_BUDGET_PYTHON=" + select_python(),
        "SHELL=/bin/bash", "OMC_TEAM_NO_RC=1",
        "OMC_CODEX_WORKER_PROFILE=" + worker_profile,
        *[key + "=" + value for key, value in routing_env.items()],
        "OMC_CAGE_LEADER=" + str(Path.cwd()),
        "OMC_CAGE_RUNTIME=" + str(root),
        "OMC_MOD_SESSION=" + str(record.with_suffix(".mod")),
        "OMC_MOD_PYTHON=" + select_python(),
        "OMC_MOD_BRIDGE=" + str(root / "mod_bridge.py"),
        "OMC_CAGE_LEDGER_INDEX=" + str(record.with_suffix(".ledgers.jsonl")),
        "PATH=" + str(HOME / ".local/bin") + os.pathsep + os.environ.get("PATH", ""),
        *([sys.executable, str(root / "process_observer.py")] if sys.platform == "linux" else []),
    ]

    hook = {"type": "command", "command": shlex.join([select_python(), str(root / "cage.py")]), "timeout": 10}
    settings = {"forceLoginMethod": "claudeai", "hooks": {
        "PreToolUse": [{"matcher": "Bash|Edit|Write|MultiEdit|NotebookEdit|apply_patch|mcp__omc__build", "hooks": [hook]}],
        "Stop": [{"hooks": [hook]}],
    }}

    def lead_command(session_flag: list[str], prompt: list[str]) -> str:
        return shlex.join([
            *session_env, str(CLAUDE), *lead_permissions(), *session_flag, "--model", lead_model, "--effort", lead_effort,
            *(["--disallowedTools", "Agent"] if workflow == "build" else []),
            "--plugin-dir", str(root / "mods/omc"),
            # MCP bootstrap commands can source credentials after env scrubbing.
            # OMC uses its native CLI and subscription-backed built-in lead tools.
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--settings", json.dumps(settings),
            "--append-system-prompt", instructions, *prompt,
        ])
    # tmux has a bounded command-message size. Keep the full prompt/settings in
    # a private session launch file rather than sending them through its socket.
    launch_file = record.with_suffix('.sh')
    release.atomic_file(launch_file, ('#!/bin/bash\nexec ' + lead_command(
        ["--session-id", lead_session], [" ".join(args)] if args else []) + '\n').encode(), 0o700)
    # The Conductor resumes this exact conversation if the lead pane dies while work is live.
    resume_file = record.with_suffix('.resume.sh')
    release.atomic_file(resume_file, ('#!/bin/bash\nexec ' + lead_command(
        ["--resume", lead_session], []) + ' "$@"\n').encode(), 0o700)
    result = subprocess.run(["tmux", "new-session", "-d", "-s", name, "-c", str(Path.cwd()), "-P", "-F", "#{pane_id}",
                             "/bin/bash", "--noprofile", "--norc", str(launch_file)], env=child_env,
                            capture_output=True, text=True)
    if result.returncode:
        raise ValueError("B tmux launch failed; no other session was touched.")
    lead_pane = (result.stdout or "").strip() or f"{name}:0.0"
    subprocess.run(["tmux", "set-option", "-t", name, "mouse", "on"], check=True)
    if workflow != "managed":
        subprocess.run(["tmux", "select-window", "-t", f"{name}:0"], env=child_env)
        return name
    # The session Conductor: a detached window in the same session so it dies with B.
    conductor = shlex.join([
        *session_env, sys.executable, str(root / "conductor.py"),
        "--session", name, "--project", str(Path.cwd()),
        "--runtime", str(root / "bin/omc-pair-runtime"),
        "--log", str(STATE / "conductor" / f"{name}.jsonl"),
        "--budget-file", str(budget_file),
        "--lead-pane", lead_pane, "--lead-session-id", lead_session, "--lead-resume-script", str(resume_file),
    ])
    conductor_file = record.with_suffix('.conductor.sh')
    release.atomic_file(conductor_file, ('#!/bin/bash\nexec ' + conductor + '\n').encode(), 0o700)
    subprocess.run(["tmux", "new-window", "-d", "-t", name, "-n", "conductor",
                    shlex.join(["/bin/bash", "--noprofile", "--norc", str(conductor_file)])], env=child_env, check=True)
    subprocess.run(["tmux", "select-window", "-t", f"{name}:0"], env=child_env)
    return name


def budget_command(args: list[str]) -> int:
    import argparse
    import re
    parser = argparse.ArgumentParser(prog="omc budget")
    parser.add_argument("operation", nargs="?", choices=("status", "decide", "extend", "limit"), default="status")
    parser.add_argument("--session", help="exact session name; required for owner limit changes")
    parser.add_argument("--evidence", default="")
    parser.add_argument("--next-action", default="")
    parser.add_argument("--reason", default="")
    for name in ("teams", "worker-launches", "raw-tokens", "host-raw-tokens"):
        parser.add_argument("--" + name, type=int, help="new absolute ceiling, not an increment")
    parsed = parser.parse_args(args)
    limits = {key: getattr(parsed, key) for key in
              ("teams", "worker_launches", "raw_tokens", "host_raw_tokens")
              if getattr(parsed, key) is not None}
    if parsed.operation not in {"extend", "limit"} and (limits or parsed.reason):
        raise ValueError("new limits and reason require budget extend or limit")
    if parsed.operation in {"extend", "limit"} and not parsed.session:
        raise ValueError(f"budget {parsed.operation} requires --session NAME")
    if parsed.session:
        if not re.fullmatch(r"omc-pair-[A-Za-z0-9_-]+", parsed.session):
            raise ValueError("invalid budget session name")
        path = STATE / "budgets" / (parsed.session + ".json")
    elif os.environ.get("OMC_PAIR_BUDGET_FILE"):
        path = Path(os.environ["OMC_PAIR_BUDGET_FILE"])
    else:
        # Status caches are snapshots, never authoritative session ledgers.
        files = sorted((STATE / "budgets").glob("omc-pair-*.json"),
                       key=lambda p: p.stat().st_mtime, reverse=True)
        path = next((p for p in files if not p.name.endswith(".status.json")
                     and release.object_at(p).get("project") == str(Path.cwd().resolve())), None)
        if path is None:
            raise ValueError(f"No supervised OMC budget for {Path.cwd()}")
    if parsed.operation == "extend":
        view = dispatch_budget.extend(path, limits=limits, reason=parsed.reason)
    elif parsed.operation == "limit":
        view = dispatch_budget.set_limit(path, limits=limits, reason=parsed.reason)
    else:
        view = dispatch_budget.run(path, parsed.operation, evidence=parsed.evidence, next_action=parsed.next_action)
    print(json.dumps(view, indent=2))
    return 0


def main() -> int:
    args = sys.argv[1:]
    try:
        if args == ["--help"] or args == ["-h"]:
            print("omc [task text] — direct feature implementation with bounded outcome observation.\n"
                  "omc --workflow build|hill|managed [task] — build is the default; other modes require explicit selection.\n"
                  "omc build start|steer|race|push|challenge|diff|observe|evidence|integrate|status|wait|critique|stop|retire|restore --input JSON — use --input - for stdin.\n"
                  "omc (no args) — start or reattach to this project's supervised session.\n"
                  "omc --worker-policy medium-first|high-first|deep-first [task] — medium, high, or xhigh implementation (defaults: Astra xhigh, Sol medium, Neon xhigh).\n"
                  "omc --model MODEL [--lead-effort low|medium|high|xhigh|max] [task] — select the Claude lead for one new session.\n"
                  "omc --worker-model astra|sol|argon|neon|opus [task] — choose workers for one new session; Gemini uses the signed-in Antigravity CLI in build mode.\n"
                  "Plain omc uses Astra for primary implementation. Neon XHigh handles delegated research and rivals to Codex.\n"
                  "omc --review-model astra|sol [task] — independently select critic and reviewer roles (defaults to worker model).\n"
                  "omc --status — inspect readiness and active-session blockers.\n"
                  "omc --budget — show this supervised session's raw worker usage and remaining launches.\n"
                  "omc budget decide --evidence TEXT --next-action TEXT — lead authorizes the next phase within the same objective.\n"
                  "omc budget limit --session NAME --teams N --worker-launches N --reason TEXT — set explicit user ceilings outside OMC.\n"
                  "omc budget extend --session NAME --teams N --worker-launches N --reason TEXT — owner raises explicit ceilings.\n"
                  "omc --check — verify the runtime without launching.\n"
                  "omc work status|add|decide|amend|cancel — the lead's verbs; the session Conductor does the lifecycle.\n"
                  "omc team status/shutdown ...; omc step ... — supervised inspection and recovery.\n"
                  "omc --legacy [args] — explicit unsupervised fallback.\n"
                  "omc-pair is a legacy alias that runs omc. Fast mode is disabled for all workers.")
            return 0
        lead_effort = None
        lead_model_override = None
        worker_model_override = None
        review_model_override = None
        worker_policy = None
        seen = set()
        while args and args[0] in {"--model", "--lead-effort", "--worker-model", "--review-model", "--worker-policy", "--workflow"}:
            option = args[0]
            if option in seen or len(args) < 2 or not args[1] or args[1].startswith("-") or any(char.isspace() for char in args[1]):
                raise ValueError(f"{option} requires one value and may be specified once.")
            seen.add(option)
            value, args = args[1], args[2:]
            if option == "--workflow":
                if value not in {"build", "hill", "managed"}:
                    raise ValueError("--workflow requires build, hill or managed")
                os.environ["OMC_EXECUTION_MODE"] = value
            elif option == "--model":
                lead_model_override = value
            elif option == "--lead-effort":
                if value not in LEAD_EFFORTS:
                    raise ValueError("--lead-effort requires low, medium, high, xhigh or max")
                lead_effort = value
            elif option == "--worker-model":
                worker_model_override = value
            elif option == "--review-model":
                review_model_override = worker_model_selection(value)
                if review_model_override == OPUS_MODEL or antigravity.supports(review_model_override):
                    raise ValueError("Non-Codex models are available only for direct builds; choose a Codex reviewer")
            else:
                if value not in WORKER_POLICIES:
                    raise ValueError("--worker-policy requires medium-first, high-first, or deep-first")
                worker_policy = value
        if worker_model_override:
            worker_model_override = worker_model_selection(worker_model_override,
                profiles.PROFILES[WORKER_POLICIES[worker_policy]] if worker_policy else None)
        if seen:
            if (args[:1] in (["--legacy"], ["--baseline"], ["team"], ["step"], ["work"], ["--status"], ["budget"], ["--budget"])
                    or (args != ["--check"] and not is_launch(args))):
                raise ValueError("Model and worker policy options apply to new supervised sessions or --check.")
        if args[:1] in (["--legacy"], ["--baseline"]):
            return baseline(args[1:])
        if args == ["--status"]:
            print(json.dumps(describe(), indent=2))
            return 0
        if args == ["--budget"]:
            return budget_command([])
        if args[:1] == ["budget"]:
            return budget_command(args[1:])
        if args == ["--check"]:
            manifest = release.object_at(MANIFEST)
            verify_candidate(manifest, require_current_source=True)
            facts = inspect_shared_runtime(lead_model_override) if lead_model_override else inspect_shared_runtime()
            worker_model = worker_model_override or profiles.MODEL
            inspect_worker_model(worker_model, facts, dict(os.environ), check_default=True)
            review_model = review_model_override or (profiles.MODEL if worker_model == OPUS_MODEL or antigravity.supports(worker_model) else worker_model)
            if review_model != worker_model:
                inspect_worker_model(review_model, facts, dict(os.environ))
            selected_profile = WORKER_POLICIES[worker_policy or default_worker_policy(worker_model)]
            effort = antigravity.NEON_EFFORTS.get(worker_model, profiles.PROFILES[selected_profile])
            print("Supervised OMC runtime and shared worker profiles verified. "
                  + "Claude lead: " + facts["lock_values"]["config"]["lead_model"]
                  + "; lead launch effort: " + (lead_effort or "high") + "; build model: " + worker_model + "; Codex reviewers: " + review_model
                  + "; implementation effort: " + effort)
            if worker_model_override is None and os.environ.get("OMC_EXECUTION_MODE", "build") == "build":
                print("Automatic routing uses Opus 5.6 High for visual work and Neon XHigh for parallel implementation alongside Astra, research and rivals to Codex. Accounts are checked at dispatch.")
            return 0
        if args[:1] == ["build"]:
            manifest = release.object_at(MANIFEST)
            verify_candidate(manifest, check_baseline=False)
            if not os.environ.get("OMC_MOD_SESSION"):
                os.environ.setdefault("OMC_BUILD_ROUTING", "auto")
            script = str(Path(manifest["root"]) / "build_worker.py")
            os.execv(sys.executable, [sys.executable, script, *args[1:]])
            return 0
        if args[:1] == ["team"] and is_launch(args):
            raise ValueError("Start supervised work with omc [task text]; raw team launch requires omc --legacy team [...].")
        if os.environ.get("OMC_EXECUTION_MODE") == "build" and args[:2] == ["work", "add"]:
            raise ValueError("Direct build mode has no acceptance registration. Use omc build start.")
        if args[:1] in (["team"], ["step"], ["work"]):
            # Cleanup must use the same lifecycle gate as supervised execution.
            # Source edits or signed-out clients must not strand existing teams:
            # verify frozen runtime integrity, without new-launch prerequisites.
            manifest = release.object_at(MANIFEST)
            verify_candidate(manifest, check_baseline=False)
            runtime = str(Path(manifest["root"]) / "bin/omc-pair-runtime")
            os.execv(runtime, [runtime, *args])
            return 0
        if not is_launch(args):
            return baseline(args)
        if args[:1] == ["launch"]:
            args = args[1:]
        options = {}
        if lead_effort:
            options["lead_effort"] = lead_effort
        if lead_model_override:
            options["lead_model_override"] = lead_model_override
        if worker_model_override:
            options["worker_model_override"] = worker_model_override
        if review_model_override:
            options["review_model_override"] = review_model_override
        return launch_b(args, worker_policy, **options) if worker_policy else launch_b(args, **options)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, KeyError, release.ReleaseError, subprocess.SubprocessError) as error:
        print(f"omc: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
