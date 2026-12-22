#!/usr/bin/env python3
"""Durable subprocess runners for KOTH; no team runtime or model fallback.

The detached supervisor owns its process group and leaves immutable launch and
completion receipts. The engine owns reservations, scoring and promotion. Token
limits are observed event limits: a response can exceed its reservation before
Codex reports usage, and that overshoot is retained in the receipt.
"""
from __future__ import annotations

import argparse
import ctypes
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import shutil
import signal
import subprocess
import sys
import time
import threading
from typing import Any
import uuid
import antigravity
import build_steering
import build_evidence
import build_storage

try:
    import worker_profiles as profiles
except ModuleNotFoundError:
    source = Path(__file__).resolve()
    roots = (source.with_name("kit") / "runtime", source.parents[1] / "runtime")
    runtime = next((root for root in roots if (root / "worker_profiles.py").is_file()), None)
    if runtime is None:
        raise
    sys.path.insert(0, str(runtime))
    import worker_profiles as profiles

VERSION = 1
OPUS_MODEL = "claude-opus-5-6"
CHALLENGER_SCHEMA = {"type": "object", "properties": {"mechanism": {"type": "string"},
                     "summary": {"type": "string"}}, "required": ["mechanism", "summary"],
                     "additionalProperties": False}
FOLLOW_UP_TEXT = ("discovery", "decision", "experiment")
FOLLOW_UP_SCHEMA = {
    "type": "object",
    "properties": {**{key: {"type": "string"} for key in FOLLOW_UP_TEXT}, "max_seconds": {"type": "integer"}},
    "required": [*FOLLOW_UP_TEXT, "max_seconds"],
    "additionalProperties": False,
}
# A required nullable field works with strict provider output schemas. An
# empty proposal is explicit on the wire, and old receipts have no such field.
BUILD_SCHEMA = {
    **CHALLENGER_SCHEMA,
    "properties": {**CHALLENGER_SCHEMA["properties"],
                   "follow_up": {"anyOf": [FOLLOW_UP_SCHEMA, {"type": "null"}]}},
    "required": [*CHALLENGER_SCHEMA["required"], "follow_up"],
}

REFEREE_SCHEMA = {"type": "object", "properties": {"winner": {"type": "string", "enum": ["candidate", "champion"]},
                  "reason": {"type": "string"}}, "required": ["winner", "reason"], "additionalProperties": False}
RATE_LIMIT = re.compile(r"rate[ _-]?limit|usage limit|too many requests|\b429\b", re.I)
ANTIGRAVITY_QUOTA = re.compile(r"\bresource[_ -]exhausted\b|quota[_ -](?:exhausted|exceeded|limit)\b"
                              r"|\bquota\b.{0,40}\b(?:exhausted|exceeded|depleted|reached)\b"
                              r"|\b(?:exhausted|exceeded|depleted|reached)\b.{0,40}\bquota\b"
                              r"|\bexhausted your capacity on this model\b", re.I)
RETRY_DELAY = re.compile(r"(?:retry[- _]?after|try again in|quota (?:will )?resets? (?:after|in))\D{0,10}(?=\d)", re.I)
DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)\s*(milliseconds?|ms|seconds?|s|minutes?|m|hours?|h|days?|d)?\s*", re.I)
RECONNECT = re.compile(r"Reconnecting\.\.\. \d+/\d+\b")
# A provider-side failure worth one more try: capacity, outages, dropped streams.
TRANSIENT = re.compile(r"at capacity|overloaded|temporarily unavailable|service unavailable|\b50[234]\b"
                       r"|stream disconnected|connection (?:reset|closed|refused)|request timed out", re.I)
# Retrying cannot fix these; they need the owner (login) or time (quota).
NOT_TRANSIENT = re.compile(r"\blog ?in\b|\bauth(?:entication|orization)?\b|unauthori[sz]ed|forbidden|\b40[13]\b"
                           r"|usage limit|rate[ _-]?limit|quota", re.I)
RETRY_BACKOFF_SECONDS = 30
USAGE_KEYS = ("tokens", "processed_tokens", "input_tokens", "output_tokens", "cached_input_tokens", "thinking_tokens")


def valid_follow_up(value: Any) -> bool:
    return (isinstance(value, dict) and set(value) == set(FOLLOW_UP_SCHEMA["required"])
            and all(isinstance(value[k], str) and value[k].strip() and len(value[k]) <= 2000
                    for k in FOLLOW_UP_TEXT)
            and type(value["max_seconds"]) is int and value["max_seconds"] > 0)


def valid_implementation_result(value: dict, direct_build: bool) -> bool:
    fields = set(value)
    if direct_build and "follow_up" in fields:
        if value["follow_up"] is not None and not valid_follow_up(value["follow_up"]):
            return False
        fields.remove("follow_up")
    return fields == {"mechanism", "summary"} and all(isinstance(value[key], str) and value[key].strip()
                                                    for key in ("mechanism", "summary"))


def _write(path: Path, value: Any, *, exclusive: bool = False) -> None:
    data = (json.dumps(value, sort_keys=True) + "\n").encode()
    if exclusive:
        with path.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    else:
        temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
        with temporary.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _read(path: Path) -> dict:
    return json.loads(path.read_text())


def process_identity(pid: int) -> str | None:
    """PID plus kernel start identity; reused PIDs never authorize a signal."""
    try:
        if sys.platform == "linux":
            stat = Path(f"/proc/{pid}/stat").read_text()
            fields = stat[stat.rfind(")") + 2:].split()
            if fields[0] == "Z":
                return None
            return "linux:" + fields[19]
        if sys.platform == "darwin":
            # proc_bsdinfo includes the process start time with microseconds.
            # ps lstart rounds to seconds, which is too weak for PID reuse.
            library = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
            info = ctypes.create_string_buffer(136)
            size = library.proc_pidinfo(pid, 3, 0, ctypes.byref(info), len(info))
            if size == len(info):
                seconds = int.from_bytes(info.raw[120:128], sys.byteorder)
                micros = int.from_bytes(info.raw[128:136], sys.byteorder)
                status = int.from_bytes(info.raw[4:8], sys.byteorder)
                if status == 5:  # SZOMB
                    return None
                if seconds:
                    return f"darwin:{seconds}:{micros}"
            return None
        result = subprocess.run(["ps", "-p", str(pid), "-o", "lstart=,stat="],
                                capture_output=True, text=True, timeout=5,
                                env={**os.environ, "LC_ALL": "C", "LANG": "C"})
        parts = result.stdout.strip().split()
        if result.returncode or len(parts) < 6 or parts[-1].startswith("Z"):
            return None
        return sys.platform + ":" + " ".join(parts[:-1])
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def _owner(job: Path) -> dict | None:
    owner = _read(job / "supervisor.json") if (job / "supervisor.json").exists() else None
    dispatch = _read(job / "dispatch.json") if (job / "dispatch.json").exists() else None
    if _alive(owner):
        return owner
    if _alive(dispatch):
        return dispatch
    return owner or dispatch


def _alive(identity: dict | None) -> bool:
    return bool(identity and identity.get("started") and
                process_identity(int(identity["pid"])) == identity["started"])


def _group_members(group: int) -> list[dict]:
    result = subprocess.run(["ps", "-axo", "pid=,pgid=,stat="], capture_output=True, text=True, timeout=5)
    if result.returncode:
        raise RuntimeError("Cannot inspect runner process group")
    members = []
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 3 and int(fields[1]) == group and not fields[2].startswith("Z"):
            pid = int(fields[0])
            identity = process_identity(pid)
            if identity:
                members.append({"pid": pid, "started": identity})
    return members


def _stop_members(group: int, *, exclude: int | None = None) -> bool:
    """Called by the live group owner, or after an exact child identity check."""
    for sig, delay in ((signal.SIGTERM, 1.0), (signal.SIGKILL, 1.0)):
        members = [p for p in _group_members(group) if p["pid"] != exclude]
        for member in members:
            if _alive(member):
                try:
                    os.kill(member["pid"], sig)
                except ProcessLookupError:
                    pass
        deadline = time.monotonic() + delay
        while time.monotonic() < deadline:
            if not [p for p in _group_members(group) if p["pid"] != exclude]:
                return True
            time.sleep(.05)
    return not [p for p in _group_members(group) if p["pid"] != exclude]


def runner_environment(env: dict[str, str]) -> dict[str, str]:
    clean = profiles.subscription_environment(env)
    clean = antigravity.environment(clean)
    # The standalone hill has no Conductor lease. Inheriting the operator's
    # identity would send its user hooks to an unrelated pair ledger.
    for key in list(clean):
        if key.startswith(("OMC_PAIR_", "OMC_TEAM_", "OMC_CAGE_", "OMC_MOD_")) or key in {
                "OMC_CODEX_WORKER_PROFILE", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"}:
            clean.pop(key, None)
    return clean


def _binary(runner: str) -> str:
    if runner == "antigravity":
        return antigravity.binary()
    if runner == "codex":
        lock = Path.home() / ".config/claude-omc/runtime-lock.json"
        if lock.exists():
            value = _read(lock).get("paths", {}).get("codex_worker")
            if not value or not os.access(value, os.X_OK):
                raise ValueError("Pinned OMC Codex worker is missing; repair the runtime before launching a hill")
            return str(Path(value).resolve())
    value = shutil.which(runner)
    if not value:
        raise ValueError(f"{runner} executable is unavailable")
    return value


def _workspace(path: Path) -> Path:
    path = path.expanduser().resolve(strict=True)
    if not path.is_dir():
        raise ValueError("Challenger workspace must be a directory")
    result = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=path, capture_output=True, text=True, timeout=10)
    if result.returncode or Path(result.stdout.strip()).resolve() != path:
        raise ValueError("Challenger workspace must be the supplied Git worktree root")
    return path


def _codex_argv(real: str, workspace: Path, job: Path, model: str, read_only: bool,
                effort: str = "xhigh") -> list[str]:
    if not model or not re.fullmatch(r"[A-Za-z0-9_.:/-]+", model):
        raise ValueError("Invalid Codex model")
    if effort not in {"medium", "high", "xhigh"}:
        raise ValueError("Codex effort must be medium, high or xhigh")
    found = profiles.inventory(Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")), workspace)
    settings = {
        "forced_login_method": "chatgpt", "model_provider": "openai", "model_reasoning_effort": effort,
        # Global memories inject other projects' sessions into an isolated
        # worker and its writes to ~/.codex/memories fail in the sandbox; ChatGPT
        # app connectors are remote MCP endpoints a build never needs.
        "service_tier": "default", "features": {"fast_mode": False, "memories": False, "apps": False},
        "approval_policy": "on-request", "approvals_reviewer": "auto_review",
        "skills": {"include_instructions": False, "bundled": {"enabled": False}},
        "sandbox_workspace_write": {"writable_roots": []},
        "shell_environment_policy": {"set": {key: "0" if key.startswith("CLAUDE_CODE_USE_") else "" for key in profiles.API_ENV}},
    }
    # MCP startup can write project metadata before the model's first tool.
    # Disable connectors only in this invocation; native tools, plugin hooks,
    # security rules and every on-disk configuration remain unchanged.
    if found["mcp_servers"]:
        settings["mcp_servers"] = {server: {"enabled": False} for server in found["mcp_servers"]}
    plugin_servers = {plugin: {"mcp_servers": {server: {"enabled": False} for server in servers}}
                      for plugin, servers in found["plugins"].items() if servers}
    if plugin_servers:
        settings["plugins"] = plugin_servers
    argv = [real, "exec", "--json", "--color", "never", "--model", model,
            "--sandbox", "read-only" if read_only else "workspace-write", "--cd", str(workspace),
            "--output-schema", str(job / "schema.json"), "--output-last-message", str(job / "last-message.json")]
    # The CLI splits override paths on literal dots; TOML quotes in a path
    # become part of its key. Plugin identities such as name@marketplace must
    # therefore stay unquoted. Values are still parsed as TOML.
    for keys, value in profiles.flatten(settings):
        if any(not key or "." in key or "=" in key for key in keys):
            raise ValueError("Codex CLI cannot address this connector identity without changing its key")
        argv.extend(["-c", ".".join(keys) + "=" + json.dumps(value, ensure_ascii=False)])
    return [*argv, "-"]


def _codex_resume_argv(argv: list[str], thread_id: str) -> list[str]:
    """Continue `thread_id` with the exact settings of a frozen `_codex_argv` launch.

    `codex exec resume` has no --sandbox/--cd/--color, so the sandbox travels as
    `sandbox_mode` config and the caller runs it with the worktree as cwd. Every
    -c override (subscription login, effort, isolation features, connector
    shut-offs) is carried over unchanged. Raises ValueError on a non-codex argv.
    """
    if argv[1:2] != ["exec"] or argv[-1] != "-" or not thread_id:
        raise ValueError("Only a codex exec launch with a recorded thread can be resumed")
    options = {flag: argv[argv.index(flag) + 1] for flag in ("--model", "--sandbox", "--output-schema", "--output-last-message")}
    overrides = [argv[i + 1] for i, token in enumerate(argv) if token == "-c"]
    resumed = [argv[0], "exec", "resume", "--json", "--model", options["--model"],
               "--output-schema", options["--output-schema"], "--output-last-message", options["--output-last-message"],
               "-c", "sandbox_mode=" + json.dumps(options["--sandbox"])]
    for assignment in overrides:
        resumed += ["-c", assignment]
    return [*resumed, thread_id, "-"]


def _claude_argv(real: str, job: Path) -> list[str]:
    # Read-only built-ins and no connector tools. Existing settings hooks remain
    # enabled; no user settings or trust files are rewritten.
    return [real, "--print", "--model", "opus", "--output-format", "stream-json", "--verbose",
            "--tools", "Read,Glob,Grep", "--allowedTools", "Read,Glob,Grep",
            "--strict-mcp-config", "--mcp-config", "{}", "--permission-mode", "acceptEdits",
            "--permission-prompts", "none", "--settings", '{"forceLoginMethod":"claudeai"}',
            "--json-schema", json.dumps(REFEREE_SCHEMA, separators=(",", ":"))]


def opus_environment(env: dict[str, str]) -> dict[str, str]:
    """Require local subscription auth and an explicit model, with no inherited provider overrides."""
    clean = runner_environment(env)
    return {key: value for key, value in clean.items()
            if not key.startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_", "CLAUDE_CODE_OAUTH_TOKEN", "OMC_BUILD_"))
            and key not in {"OMC_EXECUTION_MODE", "CLAUDE_CODE_EFFORT_LEVEL", "CLAUDE_CODE_SUBAGENT_MODEL", "CLAUDE_CODE_API_KEY_HELPER_TTL_MS"}}


def check_opus(real: str, env: dict[str, str]) -> None:
    """Check the installed CLI and signed-in plan without starting inference."""
    clean = opus_environment(env)
    version = subprocess.run([real, "--version"], env=clean, text=True, capture_output=True, timeout=20)
    match = re.match(r"(\d+)\.(\d+)\.(\d+)", version.stdout)
    if version.returncode or not match or tuple(map(int, match.groups())) < (2, 1, 354):
        raise ValueError("Opus 5.6 needs Claude Code 2.1.354 or newer")
    status = subprocess.run([real, "auth", "status"], env=clean, text=True, capture_output=True, timeout=25)
    try:
        auth = json.loads(status.stdout)
    except ValueError:
        auth = None
    if (status.returncode or not isinstance(auth, dict) or auth.get("loggedIn") is not True
            or auth.get("authMethod") != "claude.ai" or auth.get("apiProvider") != "firstParty"
            or auth.get("subscriptionType") != "max"):
        raise ValueError("Opus workers require the signed-in first-party Claude Max account")


def opus_argv(real: str, job: Path, effort: str, read_only: bool) -> list[str]:
    """Restrict Claude to built-in file tools. The lead runs builds and render recipes."""
    tools = "Read" if read_only else "Read,Glob,Grep,Edit,Write"
    guard = shlex.join([sys.executable, str(Path(__file__).with_name("cage.py")), "--opus-worker", str(job)])
    hook = {"matcher": "Read" if read_only else "Write|Edit",
            "hooks": [{"type": "command", "command": guard, "timeout": 10}]}
    settings = {"forceLoginMethod": "claudeai", "hooks": {"PreToolUse": [hook]}}
    if read_only:
        settings["hooks"]["PostToolUse"] = [hook]
    return [real, "--print", "--restricted", "--model", OPUS_MODEL, "--effort", effort,
            "--output-format", "stream-json", "--verbose", "--no-session-persistence",
            "--tools", tools, "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--disable-slash-commands", "--permission-mode", "default" if read_only else "acceptEdits",
            "--permission-prompts", "none", "--settings", json.dumps(settings),
            "--json-schema", json.dumps(BUILD_SCHEMA, separators=(",", ":"))]


def _admit(job_dir: Path, *, runner: str, workspace: Path, prompt: str, model: str,
           token_allowance: int, timeout_seconds: int, read_only: bool, referee: bool, effort: str,
           direct_build: bool = False, lead_supervision: bool = False) -> dict:
    if type(token_allowance) is not int or token_allowance <= 0 or type(timeout_seconds) is not int or timeout_seconds <= 0:
        raise ValueError("Runner token allowance and timeout must be positive integers")
    if effort not in ({"low", "medium", "high", "xhigh"} if runner == "antigravity" else {"medium", "high", "xhigh"}):
        raise ValueError("Runner effort must be medium, high or xhigh")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("Runner prompt must be nonempty")
    # Cover every build attempt, hill challenger and read-only referee before
    # its immutable prompt is hashed, written and dispatched to the provider.
    from doctrine import compose
    prompt = compose(prompt)
    workspace = _workspace(workspace)
    if direct_build and build_storage.low_space(workspace):
        raise ValueError("Build storage has insufficient free space. Run omc build retire before resuming.")
    job = job_dir.expanduser().resolve()
    if job == workspace or job.is_relative_to(workspace):
        raise ValueError("Runner receipts must be outside the writable challenger worktree")
    job.mkdir(parents=True, exist_ok=True)
    expected = {"runner": runner, "model": model, "effort": effort, "workspace": str(workspace),
                "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "token_allowance": token_allowance,
                "timeout_seconds": timeout_seconds, "read_only": read_only, "referee": referee}
    supervised = direct_build and lead_supervision and runner == "codex" and model in profiles.ASTRA_MODELS
    if (job / "launch.json").exists():
        previous = _read(job / "launch.json")
        if (previous.get("direct_build", False) != direct_build
                or bool(previous.get("lead_checkpoints")) != supervised
                or any(previous.get(key, "high" if key == "effort" else None) != value for key, value in expected.items())):
            raise ValueError("Cannot reuse a runner job with different launch inputs")
        if (job / "result.json").exists():
            return {"job_id": previous["job_id"], "runner": runner, "job_dir": str(job), "done": True}
        owner = _owner(job)
        if _alive(owner):
            return {**owner, "job_id": previous["job_id"], "runner": runner, "job_dir": str(job)}
        if runner == "claude" and direct_build:
            check_opus(previous["argv"][0], dict(os.environ))
        return _dispatch(job, previous, runner_environment(dict(os.environ)))
    if cooldown(runner) > time.time():
        raise ValueError(f"{runner} is in shared rate-limit cooldown")
    env = runner_environment(dict(os.environ))
    real = _binary(runner)
    if runner == "codex":
        profiles.validate_subscription_provider(Path(env.get("CODEX_HOME", Path.home() / ".codex")), workspace)
        profiles.require_chatgpt_login(real, env)
    elif runner == "antigravity":
        antigravity.preflight(real, model, env, workspace)
    elif runner == "claude" and direct_build:
        check_opus(real, env)
    else:
        status = subprocess.run([real, "auth", "status"], env=env, capture_output=True, text=True, timeout=25)
        try:
            auth = json.loads(status.stdout)
        except ValueError:
            auth = {}
        if status.returncode or not auth.get("loggedIn") or auth.get("authMethod") != "claude.ai":
            raise ValueError("KOTH referee requires Claude subscription login; run claude auth login outside OMC")
    # Persist input before the supervisor can launch any provider process.
    prompt_path = job / "prompt.txt"
    if prompt_path.exists():
        if prompt_path.read_text() != prompt:
            raise ValueError("Partially admitted runner prompt differs")
    else:
        with prompt_path.open("x") as stream:
            stream.write(prompt)
            stream.flush()
            os.fsync(stream.fileno())
    schema = BUILD_SCHEMA if direct_build else REFEREE_SCHEMA if referee else CHALLENGER_SCHEMA
    if (job / "schema.json").exists():
        if _read(job / "schema.json") != schema:
            raise ValueError("Partially admitted runner schema differs")
    else:
        _write(job / "schema.json", schema, exclusive=True)
    argv = (antigravity.argv(real, job, model, effort, timeout_seconds, read_only) if runner == "antigravity"
            else _claude_argv(real, job) if referee else opus_argv(real, job, effort, read_only)
            if runner == "claude" else _codex_argv(real, workspace, job, model, read_only, effort))
    if runner == "antigravity":
        _write(job / "input.jsonl", {"event": "user", "message": {"content": prompt}})
    launch = {"version": VERSION, "job_id": uuid.uuid4().hex, "runner": runner, "model": model, "effort": effort,
              "workspace": str(workspace), "argv": argv, "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
              "token_allowance": token_allowance, "timeout_seconds": timeout_seconds,
              "read_only": read_only, "referee": referee, "direct_build": direct_build, "created_at": time.time(),
              "resilience": _resilience(runner, referee, timeout_seconds)}
    if supervised:
        launch["lead_checkpoints"] = build_steering.LEAD_CHECKPOINT_POLICY
    _write(job / "launch.json", launch, exclusive=True)
    return _dispatch(job, launch, env)


def _dispatch(job: Path, launch: dict, env: dict) -> dict:
    with (job / "supervisor.log").open("ab", buffering=0) as log:
        child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "_supervise", str(job)],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log, cwd=launch["workspace"],
                                 env=env, start_new_session=True)
    descriptor = {"job_id": launch["job_id"], "runner": launch["runner"], "job_dir": str(job), "pid": child.pid,
                  "started": process_identity(child.pid), "created_at": launch["created_at"]}
    _write(job / "dispatch.json", descriptor)
    threading.Thread(target=child.wait, daemon=True).start()
    return descriptor


def _start(job_dir: Path, **kwargs) -> dict:
    job = job_dir.expanduser().resolve()
    job.mkdir(parents=True, exist_ok=True)
    with (job / "admission.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _admit(job, **kwargs)


def start(job_dir: Path, *, runner: str, workspace: Path, prompt: str, model: str = profiles.MODEL,
          token_allowance: int, timeout_seconds: int, read_only: bool = False, effort: str = "xhigh",
          direct_build: bool = False, lead_supervision: bool = False) -> dict:
    if runner == "claude":
        if not direct_build or model != OPUS_MODEL:
            raise ValueError("Claude implementation requires a direct build pinned to Opus 5.6")
    elif runner not in {"codex", "antigravity"}:
        raise ValueError("Build runner must be codex, antigravity or claude")
    return _start(job_dir, runner=runner, workspace=workspace, prompt=prompt, model=model,
                  token_allowance=token_allowance, timeout_seconds=timeout_seconds, read_only=read_only, referee=False,
                  effort=effort, direct_build=direct_build, lead_supervision=lead_supervision)


def start_referee(job_dir: Path, *, workspace: Path, prompt: str, timeout_seconds: int,
                  token_allowance: int = 50000) -> dict:
    return _start(job_dir, runner="claude", workspace=workspace, prompt=prompt, model="opus",
                  token_allowance=token_allowance, timeout_seconds=timeout_seconds, read_only=True, referee=True, effort="high")


def _usage(usage: dict, *, claude: bool = False) -> dict[str, int]:
    def count(key: str) -> int:
        value = usage.get(key, 0)
        return value if type(value) is int and value >= 0 else 0
    cached = count("cache_read_input_tokens") if claude else count("cached_input_tokens")
    inputs = count("input_tokens") + (cached + count("cache_creation_input_tokens") if claude else 0)
    outputs = count("output_tokens")
    return charged({"input_tokens": inputs, "output_tokens": outputs, "cached_input_tokens": cached,
                    "processed_tokens": max(inputs + outputs, count("total_tokens"))})


def charged(usage: dict) -> dict:
    """Set allowance-charged `tokens` to processed tokens minus cache re-reads.

    Agent loops resend their whole context every turn; across 53 recorded build
    attempts 95% of input was cache reads, and every token_limit stop happened at
    4-12% of the cap in fresh work. `processed_tokens` keeps the raw total.
    """
    return {**usage, "tokens": max(0, usage["processed_tokens"] - usage.get("cached_input_tokens", 0))}


def charged_tokens(record: dict) -> int:
    """Allowance charge of a stored progress/result receipt, including pre-split receipts."""
    if "processed_tokens" in record or "input_tokens" not in record:
        return record.get("tokens", 0)
    return max(0, record.get("tokens", 0) - record.get("cached_input_tokens", 0))


class Events:
    """Decode actual CLI JSON events, keeping raw and cached input distinct."""
    def __init__(self, runner: str):
        self.runner = runner
        self.responses: dict[str, dict] = {}
        self.turns: list[dict] = []
        self.cumulative: dict = {}
        self.models: set[str] = set()
        self.errors: list[str] = []
        self.retries: list[str] = []
        self.result = ""
        self.structured = None
        self.thread_id = None
        self.rate_limited = False
        self.retry_after_seconds = 0.0
        self.events = 0
        self.usage_observed = False
        self.usage_complete = False
        self.terminal_status = None
        self.completed_steps: set[tuple] = set()
        self.activity = {"messages": 0, "commands": 0, "file_changes": 0}

    def is_rate_limit(self, message: str) -> bool:
        return bool(RATE_LIMIT.search(message) or self.runner == "antigravity" and ANTIGRAVITY_QUOTA.search(message))

    def model_issue(self, expected: str) -> str | None:
        if self.runner == "claude" and expected == OPUS_MODEL:
            if any(name.removesuffix("[1m]") != expected for name in self.models):
                return "model_mismatch"
            if self.terminal_status == "success" and not self.models:
                return "model_unverified"
        if self.runner == "antigravity":
            if self.models - {expected}:
                return "model_mismatch"
            if self.terminal_status == "SUCCESS" and not self.models and not self.errors:
                return "model_unverified"
        return None

    def error(self, message: str) -> None:
        if message and message not in self.errors:
            self.errors.append(message[:4000])
        if self.is_rate_limit(message):
            self.rate_limited = True
            match = RETRY_DELAY.search(message)
            if match:
                # Antigravity can report a complete weekly reset, e.g. 155h14m1s.
                position, seconds = match.end(), 0.0
                while part := DURATION_PART.match(message, position):
                    unit = (part[2] or "s").lower()
                    factor = .001 if unit == "ms" or unit.startswith("milli") else {"m": 60, "h": 3600, "d": 86400}.get(unit[0], 1)
                    seconds += float(part[1]) * factor
                    position = part.end()
                self.retry_after_seconds = max(self.retry_after_seconds, seconds)

    def feed(self, event: dict) -> None:
        self.events += 1
        if self.runner == "antigravity":
            self._antigravity(event)
            return
        kind = event.get("type")
        for node in (event, event.get("payload", {}), event.get("message", {}), event.get("item", {})):
            if isinstance(node, dict) and isinstance(node.get("model"), str):
                self.models.add(node["model"])
        if kind == "thread.started":
            self.thread_id = event.get("thread_id")
        if kind == "token_usage_record":
            payload = event.get("payload", {})
            if isinstance(payload.get("response_id"), str) and isinstance(payload.get("usage"), dict):
                self.responses[payload["response_id"]] = _usage(payload["usage"])
                self.usage_observed = True
        elif kind == "event_msg" and event.get("payload", {}).get("type") == "token_count":
            total = (event["payload"].get("info") or {}).get("total_token_usage")
            if isinstance(total, dict):
                self.cumulative = _usage(total)
                self.usage_observed = True
        elif kind == "turn.completed" and isinstance(event.get("usage"), dict):
            self.turns.append(_usage(event["usage"]))
            self.usage_observed = self.usage_complete = True
        elif kind == "error" and RECONNECT.match(str(event.get("message", ""))):
            # Codex's own transport retry. A retry that never recovers ends in
            # turn.failed or a non-retry error, which still records the failure.
            self.retries.append(str(event["message"])[:300])
        elif kind in ("error", "turn.failed"):
            error = event.get("error", event)
            self.error(str(error.get("message", error)) if isinstance(error, dict) else str(error))
        elif kind == "item.completed":
            item = event.get("item", {})
            counter = {"agent_message": "messages", "command_execution": "commands", "file_change": "file_changes"}.get(item.get("type"))
            if counter:
                self.activity[counter] += 1
            if item.get("type") == "agent_message":
                self.result = item.get("text", "")
        elif kind == "assistant" and self.runner == "claude":
            message = event.get("message", {})
            self.activity["messages"] += 1
            for block in message.get("content", []):
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    self.activity["commands"] += 1
                    if block.get("name") in ("Edit", "Write"):
                        self.activity["file_changes"] += 1
            if isinstance(message.get("usage"), dict):
                key = str(message.get("id", self.events))
                self.responses[key] = _usage(message["usage"], claude=True)
                self.usage_observed = True
        elif kind == "result" and self.runner == "claude":
            self.terminal_status = event.get("subtype")
            self.result = event.get("result", "")
            self.structured = event.get("structured_output")
            if isinstance(event.get("usage"), dict):
                self.cumulative = _usage(event["usage"], claude=True)
                self.usage_observed = self.usage_complete = True
            self.models.update(event.get("modelUsage", {}))
            if event.get("is_error") or event.get("subtype") not in (None, "success"):
                self.error(str(event.get("errors") or self.result or event.get("subtype")))
        if isinstance(event.get("error"), dict):
            retry = event["error"].get("retry_after_seconds")
            if isinstance(retry, (int, float)) and retry > 0:
                self.retry_after_seconds = max(self.retry_after_seconds, retry)

    def _antigravity(self, event: dict) -> None:
        kind = event.get("event")
        if kind == "init":
            self.thread_id = event.get("conversation_id")
            model = event.get("init", {}).get("model")
            if isinstance(model, str):
                self.models.add(model)
        elif kind == "step_update":
            step = event.get("step_update", {})
            key = (step.get("conversation_id") or self.thread_id, step.get("step_index"))
            if step.get("state") == "DONE" and key not in self.completed_steps:
                self.completed_steps.add(key)
                # Current CLI groups commands and edits under "tool". Older
                # versions emitted the operation directly as the step type.
                operation = step.get("step_type")
                if operation == "tool":
                    operation = step.get("tool_name") or (step.get("tool_info") or {}).get("name")
                counter = {"agent_response": "messages", "run_command": "commands",
                           "write_to_file": "file_changes", "replace_file_content": "file_changes",
                           "multi_replace_file_content": "file_changes"}.get(operation)
                if counter:
                    self.activity[counter] += 1
                if isinstance(step.get("usage"), dict):
                    self.responses[str(key)] = antigravity.usage(step["usage"])
                    self.usage_observed = True
        elif kind == "result":
            result = event.get("result", {})
            self.thread_id = result.get("conversation_id") or self.thread_id
            self.terminal_status = result.get("status")
            self.result = result.get("response", "")
            self.structured = result.get("structured_output")
            if isinstance(result.get("usage"), dict):
                self.cumulative = antigravity.usage(result["usage"])
                self.usage_observed = True
                self.usage_complete = all(type(result["usage"].get(key)) is int and result["usage"][key] >= 0
                                          for key in ("input_tokens", "output_tokens", "total_tokens"))
            if self.terminal_status != "SUCCESS":
                self.error(str(result.get("error") or result.get("response") or self.terminal_status or "Missing terminal status"))

    def snapshot(self) -> dict:
        # CLI versions expose either response records, cumulative totals or the
        # exec turn total. These are overlapping views, never additive streams.
        count = {key: max(sum(r.get(key, 0) for r in self.responses.values()),
                          sum(t.get(key, 0) for t in self.turns), self.cumulative.get(key, 0)) for key in USAGE_KEYS}
        structured = self.structured
        if structured is None and self.result:
            try:
                structured = json.loads(self.result)
            except ValueError:
                pass
        return {**count, "usage_source": f"{self.runner} JSON events", "observed_models": sorted(self.models),
                "structured": structured, "result": self.result, "thread_id": self.thread_id,
                "rate_limited": self.rate_limited, "retry_after_seconds": self.retry_after_seconds,
                "transport_retries": len(self.retries),
                "error": ("Provider rate limit" if self.rate_limited else "Provider reported a failure") if self.errors else "",
                "events": self.events, "activity": dict(self.activity),
                "usage_observed": self.usage_observed, "usage_complete": self.usage_complete,
                "terminal_status": self.terminal_status}


def _recover_events(job: Path, provider: str) -> Events:
    events = Events(provider)
    path = job / "events.jsonl"
    if path.exists():
        for line in path.read_bytes().splitlines():
            try:
                value = json.loads(line)
                if isinstance(value, dict):
                    events.feed(value)
            except ValueError:
                pass
    if (job / "last-message.json").exists():
        events.result = (job / "last-message.json").read_text()
    return events


def _supervise(job: Path) -> int:
    # An engine can die immediately after spawning us. A retried dispatch may
    # start a second wrapper; only one can own the provider invocation.
    with (job / "execution.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        if (job / "result.json").exists():
            return 0
        return _supervise_owned(job)


def _resilience(runner: str, referee: bool, timeout_seconds: int) -> dict:
    """Admission-time end-of-run policy, frozen into launch.json.

    landing_reserve_seconds: time kept back for one wrap-up turn (10%, 120-600 s),
    only for Codex build/hill workers, which `exec resume` can continue, and only
    for jobs of at least 10 minutes. A retry needs its backoff plus
    retry_min_remaining_seconds still left. Launches without this key (admitted
    before it existed) get neither behavior.
    """
    reserve = (int(min(600, max(120, timeout_seconds * .1)))
               if runner == "codex" and not referee and timeout_seconds >= 600 else None)
    return {"landing_reserve_seconds": reserve, "retry_backoff_seconds": RETRY_BACKOFF_SECONDS,
            "retry_min_remaining_seconds": 120}


def _landing_prompt(seconds: float) -> str:
    return (f"Time is nearly up: about {max(1, int(seconds // 60))} minutes remain in this job's time allowance, "
            "and the run is stopped when they end. Start no new work. Finish or back out the edit in progress so the "
            "worktree is coherent, then return your final mechanism and summary. State plainly what is done, what is "
            "unfinished, and what you did not verify.")


def _retry_prompt(failure: str) -> str:
    return ("The previous run stopped on a provider failure, not on anything in this task: " + failure[:300].strip()
            + ". Continue the same task from the current state of the worktree. The original instructions and "
            "allowance still apply. Return your mechanism and summary when done.")


def _direction_prompt(decision):
    if not decision.get("brief"):
        return decision["target"]
    return ("Continue the original assignment in this worktree and keep its objective and scope.\n"
            f"Lead decision ({decision['action']}): {decision['target']}\n"
            f"Evidence for this decision: {decision['brief']}")


def _transient(events: "Events", exit_code: int | None, reason: str | None) -> str | None:
    """Return the failure text when one retry can plausibly succeed, else None.

    Qualifies: a provider outage/capacity/dropped-stream error, or a run that died
    before any model work. Never: a runner stop (cancel, limits), a structured
    result, rate or usage limits, login or permission failures.
    """
    if reason or events.rate_limited or isinstance(events.snapshot()["structured"], dict):
        return None
    message = " ".join(events.errors)
    if NOT_TRANSIENT.search(message):
        return None
    if TRANSIENT.search(message):
        return message
    if exit_code not in (0, None) and not any(events.activity.values()) and not events.usage_observed:
        return message or f"provider exited {exit_code} before any model work"
    return None


def _merge_usage(phases: list[dict]) -> dict:
    """Charge across turns: a resumed Codex turn reports the conversation's
    cumulative usage (measured: its turn.completed equals the rollout total), so it
    replaces earlier counts; a fresh relaunch adds to them."""
    usage, complete = {key: 0 for key in USAGE_KEYS}, True
    for phase in phases:
        snap = phase["events"].snapshot()
        if phase["resumed"] and phase["events"].usage_observed:
            usage, complete = {key: snap[key] for key in USAGE_KEYS}, snap["usage_complete"]
        else:
            usage = {key: usage[key] + snap[key] for key in USAGE_KEYS}
            complete = complete and snap["usage_complete"]
    return {**usage, "usage_complete": complete}


def _phase(job: Path, launch: dict, mine: dict, *, name: str, argv: list[str], stdin: Path, events: "Events",
           begun: float, prior: dict, resumed: bool, soft_deadline: float | None, checkpoints, cancelled) -> tuple:
    """Run one provider turn to its end; return (exit_code, reason, safe).

    reason is a stop the runner imposed (cancelled, model_mismatch,
    wall_clock_limit, token_limit), "checkpoint_due" for a missing lead decision,
    or "landing_due" at the soft deadline. The first turn writes provider.json, so a restarted
    supervisor never launches again; later turns leave provider-<name>.json.
    """
    suffix = "" if name == "main" else "-" + name
    reason, safe, exit_code = None, True, None
    if launch["runner"] == "antigravity":
        antigravity.check_settings(Path.home(), launch["model"])
        overrides = antigravity.session_settings(launch["model"])
        if overrides and (argv[1:3] != overrides or argv.count("--settings") != 1):
            raise ValueError("Missing Neon subscription-only settings on provider launch")
    env = runner_environment(dict(os.environ))
    if launch["runner"] == "claude" and launch.get("direct_build"):
        if launch["model"] != OPUS_MODEL or argv != opus_argv(argv[0], job, launch["effort"], launch["read_only"]):
            raise ValueError("Opus worker launch protections changed")
        env = opus_environment(env)
    with stdin.open("rb") as incoming:
        child = subprocess.Popen(argv, cwd=launch["workspace"], env=env,
                                 stdin=incoming, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
    _write(job / f"provider{suffix}.json", {"pid": child.pid, "started": process_identity(child.pid),
                                            "group": mine["group"], "phase": name}, exclusive=True)
    selector = selectors.DefaultSelector()
    pending = {"stdout": b"", "stderr": b""}
    selector.register(child.stdout, selectors.EVENT_READ, "stdout")
    selector.register(child.stderr, selectors.EVENT_READ, "stderr")
    streams = {stream: (job / f"{'events' if stream == 'stdout' else 'stderr'}{suffix}.{'jsonl' if stream == 'stdout' else 'log'}").open("ab", buffering=0)
               for stream in ("stdout", "stderr")}

    def charged_now() -> int:
        tokens = events.snapshot()["tokens"]
        return tokens if resumed and events.usage_observed else prior["tokens"] + tokens

    try:
        last_snapshot = last_capture = 0.0
        next_space_check = 0.0
        controlled = (job / "scratch.json").is_file() and launch.get("direct_build")
        folder = job.parents[2] if job.parent.parent.name == "attempts" else job.parent
        build = build_steering.read(folder / "job.json", {}) if controlled else {}
        while True:
            now = time.monotonic()
            elapsed = now - begun
            usage = charged_now()
            tokens, seconds = launch["token_allowance"], launch["timeout_seconds"]
            direction = {}
            checkpoint_overdue = False
            phase_deadline = soft_deadline
            if controlled and not reason:
                tokens, seconds = build_steering.limits(job, launch, elapsed, usage)
                if soft_deadline and build_steering.read(job / "race-budget.json", {}).get("state") == "rival":
                    reserve = _resilience(launch["runner"], False, seconds)["landing_reserve_seconds"]
                    phase_deadline = begun + seconds - reserve if reserve else None
                if now - last_capture >= 2:
                    build_evidence.checkpoint(folder, job, build)
                    last_capture = now
                direction = build_steering.read(job / "direction.json", {})
                if name != "landing" and child.poll() is None:
                    remaining = min(seconds - elapsed, phase_deadline - now) if phase_deadline else seconds - elapsed
                    checkpoint_overdue = checkpoints.overdue(elapsed, remaining)
                    if checkpoints.direction.get("at", 0) > direction.get("at", 0):
                        direction = checkpoints.direction
            if not reason:
                if cancelled():
                    reason = "cancelled"
                elif controlled and now >= next_space_check and build_storage.low_space(job):
                    reason = "disk_space_limit"
                elif issue := events.model_issue(launch["model"]):
                    reason = issue
                elif elapsed >= seconds:
                    reason = "wall_clock_limit"
                elif usage >= tokens:
                    reason = "token_limit"
                elif (direction.get("action") == "redirect" and name != "landing" and events.thread_id
                      and (launch["runner"] == "codex" or events.usage_observed)
                      and not (job / ("provider-redirect-" + direction["id"] + ".json")).exists()):
                    reason = "redirect:" + direction["id"]
                    _write(job / (reason.replace(":", "-") + ".json"), direction)
                elif checkpoint_overdue:
                    reason = "checkpoint_due"
                elif phase_deadline is not None and time.monotonic() >= phase_deadline and events.thread_id:
                    reason = "landing_due"
                if reason:
                    safe = _stop_members(mine["group"], exclude=mine["pid"])
                if now >= next_space_check:
                    next_space_check = now + 5
            for key, _ in selector.select(.1):
                stream = key.data
                chunk = os.read(key.fileobj.fileno(), 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    continue
                streams[stream].write(chunk)
                pending[stream] += chunk
                while b"\n" in pending[stream]:
                    line, pending[stream] = pending[stream].split(b"\n", 1)
                    if stream == "stdout":
                        try:
                            event = json.loads(line)
                            if isinstance(event, dict):
                                events.feed(event)
                        except ValueError:
                            pass  # Raw diagnostics remain in the events file.
                    elif events.is_rate_limit(line.decode(errors="replace")):
                        events.error(line.decode(errors="replace"))
            now = time.monotonic()
            if now - last_snapshot >= .5:
                next_check = checkpoints.next_elapsed
                due_at = (time.time() + max(0, next_check - (now - begun))
                          if next_check is not None and not checkpoints.current and name != "landing"
                          and next_check + checkpoints.policy["grace"] < min(
                              seconds, phase_deadline - begun if phase_deadline else seconds) else None)
                _write(job / "progress.json", {"done": False, "ok": False, "job_id": launch["job_id"], "phase": name,
                                              "next_checkpoint_at": due_at,
                                              **events.snapshot(), "tokens": charged_now(),
                                              "elapsed_seconds": now - begun})
                last_snapshot = now
            if child.poll() is not None:
                exit_code = child.returncode
                safe = _stop_members(mine["group"], exclude=mine["pid"])
                if not selector.get_map():
                    break
            if reason and not safe:
                break
        for stream, remaining in pending.items():
            if remaining and stream == "stdout":
                try:
                    value = json.loads(remaining)
                    if isinstance(value, dict):
                        events.feed(value)
                except ValueError:
                    pass
            elif remaining and events.is_rate_limit(remaining.decode(errors="replace")):
                events.error(remaining.decode(errors="replace"))
        for handle in streams.values():
            os.fsync(handle.fileno())
    finally:
        selector.close()
        for handle in streams.values():
            handle.close()
        child.stdout.close()
        child.stderr.close()
        if child.poll() is not None:
            exit_code = child.wait()
    if (job / "last-message.json").exists():
        events.result = (job / "last-message.json").read_text()
    # The child's last bytes may arrive at EOF after the loop's model check.
    return exit_code, reason or events.model_issue(launch["model"]), safe


def _supervise_owned(job: Path) -> int:
    launch = _read(job / "launch.json")
    previous_owner = _read(job / "supervisor.json") if (job / "supervisor.json").exists() else None
    mine = {"pid": os.getpid(), "started": process_identity(os.getpid()), "group": os.getpgrp()}
    _write(job / "supervisor.json", mine)
    cancel_requested = False

    def request_cancel(signum, frame):
        nonlocal cancel_requested
        cancel_requested = True

    def cancelled() -> bool:
        return cancel_requested or (job / "cancel.json").exists()

    signal.signal(signal.SIGTERM, request_cancel)
    signal.signal(signal.SIGINT, request_cancel)
    events = _recover_events(job, launch["runner"])
    phases = [{"name": "main", "events": events, "resumed": False, "exit_code": None, "reason": None}]
    checkpoints = build_steering.LeadCheckpoints(job, launch.get("lead_checkpoints"))
    begun = time.monotonic()
    reason = None
    safe = True
    exit_code = None
    try:
        if (job / "provider.json").exists():
            previous = _read(job / "provider.json")
            safe = _stop_members(previous["group"]) if _alive(previous) else not _group_members(previous["group"])
            raise RuntimeError("Previous supervisor exited after provider launch; this job will not launch twice")
        if previous_owner and _group_members(previous_owner["group"]):
            safe = False
            raise RuntimeError("Previous supervisor group remains without a provider receipt; retain this worktree for recovery")
        if cancelled():
            reason = "cancelled"
            raise RuntimeError("Runner cancelled before provider launch")
        prompt = (job / "prompt.txt").read_bytes()
        if hashlib.sha256(prompt).hexdigest() != launch["prompt_sha256"]:
            raise ValueError("Runner prompt changed after admission")
        incoming_path = job / ("input.jsonl" if launch["runner"] == "antigravity" else "prompt.txt")
        if launch["runner"] == "antigravity":
            incoming_value = json.loads(incoming_path.read_text())
            if incoming_value != {"event": "user", "message": {"content": prompt.decode()}}:
                raise ValueError("Antigravity input changed after admission")
        policy = launch.get("resilience") or {}
        reserve = policy.get("landing_reserve_seconds")
        soft_deadline = begun + launch["timeout_seconds"] - reserve if reserve else None
        exit_code, reason, safe = _phase(job, launch, mine, name="main", argv=launch["argv"], stdin=incoming_path,
                                         events=events, begun=begun, prior=_merge_usage([]), resumed=False,
                                         soft_deadline=soft_deadline, checkpoints=checkpoints, cancelled=cancelled)
        phases[0].update(exit_code=exit_code, reason=reason)
        retried = False
        while safe:
            failure = None
            current = phases[-1]["events"]
            remaining = launch["timeout_seconds"] - (time.monotonic() - begun)
            if reason == "checkpoint_due":
                elapsed = time.monotonic() - begun
                # Update the parked budget from the drained stream before publishing the hold.
                _write(job / "progress.json", {**current.snapshot(), **_merge_usage(phases),
                       "done": False, "ok": False, "job_id": launch["job_id"], "phase": phases[-1]["name"],
                       "elapsed_seconds": elapsed})
                decision, waited = checkpoints.wait(elapsed, cancelled)
                begun += waited
                if soft_deadline is not None:
                    soft_deadline += waited
                if cancelled() or not decision:
                    reason = "cancelled" if cancelled() else "lead_checkpoint_expired"
                    break
                resumed_thread = current.thread_id
                if not resumed_thread:
                    reason = "checkpoint_resume_unavailable"
                    break
                used = _merge_usage(phases)["tokens"]
                tokens, seconds = build_steering.limits(job, launch, elapsed, used)
                if used >= tokens or elapsed >= seconds:
                    reason = "token_limit" if used >= tokens else "wall_clock_limit"
                    break
                name, text = "checkpoint-" + decision["checkpoint"]["id"], _direction_prompt(decision)
                next_deadline = soft_deadline
                if decision["action"] == "redirect":
                    # The resumed turn already carries this direction.
                    _write(job / ("provider-redirect-" + decision["id"] + ".json"), decision, exclusive=True)
            elif reason and reason.startswith("redirect:") and current.thread_id and not cancelled():
                key = reason.split(":", 1)[1]
                decision = _read(job / ("redirect-" + key + ".json"))
                name, text, resumed_thread = "redirect-" + key, _direction_prompt(decision), current.thread_id
                next_deadline = soft_deadline
                if launch["runner"] == "antigravity" and not current.usage_complete:
                    reason = "redirect_usage_unknown"
                    break
            elif reason == "landing_due":
                # The worker hit its soft deadline mid-turn. Resume the same
                # conversation once with the reserve, so the run ends coherent
                # and summarized instead of killed mid-edit.
                name, text, resumed_thread = "landing", _landing_prompt(remaining), current.thread_id
                next_deadline = None
            elif (not retried and policy.get("retry_backoff_seconds") is not None
                  and (failure := _transient(current, exit_code, reason))
                  and remaining > policy["retry_backoff_seconds"] + policy["retry_min_remaining_seconds"]):
                deadline = time.monotonic() + policy["retry_backoff_seconds"]
                while time.monotonic() < deadline and not cancelled():
                    time.sleep(1)
                if cancelled():
                    reason = "cancelled"
                    break
                retried, name = True, "retry"
                text, resumed_thread = _retry_prompt(failure), current.thread_id
                # A retry that starts inside the reserve runs to the hard limit;
                # landing it at once would waste the retry.
                next_deadline = soft_deadline if soft_deadline and time.monotonic() < soft_deadline else None
            else:
                break
            argv = _codex_resume_argv(launch["argv"], resumed_thread) if resumed_thread and launch["runner"] == "codex" else launch["argv"]
            stdin = job / f"followup-{name}.txt"
            if name.startswith("redirect-") and launch["runner"] == "antigravity":
                # A fresh turn gets the existing workspace and a measured prior charge.
                # Never assume the interrupted process left a resumable Gemini conversation.
                _write(stdin, {"event": "user", "message": {"content": prompt.decode() +
                    "\nLead redirect (takes precedence over the prior approach):\n" + text}})
            elif argv is launch["argv"]:
                stdin = incoming_path  # No resumable conversation: relaunch the admitted prompt unchanged.
            else:
                with stdin.open("x") as handle:
                    handle.write(text)
            phase_events = Events(launch["runner"])
            phases.append({"name": name, "events": phase_events, "resumed": argv is not launch["argv"],
                           "exit_code": None, "reason": None, "after": failure or (
                               "lead checkpoint" if name.startswith("checkpoint-") else
                               "lead redirect" if name.startswith("redirect-") else "soft deadline")})
            exit_code, reason, safe = _phase(job, launch, mine, name=name, argv=argv, stdin=stdin, events=phase_events,
                                             begun=begun, prior=_merge_usage(phases[:-1]), resumed=phases[-1]["resumed"],
                                             soft_deadline=next_deadline, checkpoints=checkpoints, cancelled=cancelled)
            phases[-1].update(exit_code=exit_code, reason=reason)
            if name == "landing" and reason in (None, "landing_due"):
                reason = "wall_clock_limit"  # The job still ended at its time allowance, now with a landed summary.
                break
        if reason == "landing_due":
            reason = "wall_clock_limit"  # Soft deadline passed but the writers could not be stopped for a landing.
    except Exception as error:
        print(f"Runner supervisor: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
        phases[-1]["events"].error(f"Runner supervisor: {type(error).__name__}: {error}")
        reason = reason or "runner_error"
    finally:
        safe = _stop_members(mine["group"], exclude=mine["pid"]) and safe
    final = phases[-1]["events"]
    reason = reason or final.model_issue(launch["model"])
    snapshot = {**final.snapshot(), **_merge_usage(phases),
                "rate_limited": any(p["events"].rate_limited for p in phases),
                "retry_after_seconds": max(p["events"].retry_after_seconds for p in phases),
                "transport_retries": sum(len(p["events"].retries) for p in phases),
                "thread_id": next((p["events"].thread_id for p in phases if p["events"].thread_id), None)}
    structured = snapshot["structured"]
    if (launch.get("direct_build") and isinstance(structured, dict)
            and structured.get("follow_up") is not None and not valid_follow_up(structured["follow_up"])):
        # A follow-up is optional and independently validated. The provider's
        # original response stays in the event log and last-message file.
        structured = {**structured, "follow_up": None}
        snapshot["structured"] = structured
        snapshot["follow_up_warning"] = "Ignored an invalid optional follow-up proposal"
    shape_ok = isinstance(structured, dict)
    if shape_ok and launch["referee"]:
        shape_ok = set(structured) == {"winner", "reason"} and structured.get("winner") in {"candidate", "champion"} and isinstance(structured.get("reason"), str) and bool(structured["reason"].strip())
    elif shape_ok:
        shape_ok = valid_implementation_result(structured, launch.get("direct_build", False))
    terminal_ok = launch["runner"] != "antigravity" or snapshot["terminal_status"] == "SUCCESS"
    if launch["runner"] == "claude" and launch.get("direct_build"):
        terminal_ok = snapshot["terminal_status"] == "success" and snapshot["usage_complete"]
        if launch["read_only"]:
            renders = _read(job.parent / "job.json").get("critique", {}).get("renders", {})
            seen = {p.stem: _read(p)["sha256"] for p in (job / "viewed").glob("*.json")}
            snapshot["viewed_renders"] = seen
            if not renders or renders != seen:
                reason = reason or "renders_unverified"
    ok = exit_code == 0 and not reason and not snapshot["error"] and shape_ok and terminal_ok
    result = {"version": VERSION, "job_id": launch["job_id"], "runner": launch["runner"],
              "model": launch["model"], "effort": launch.get("effort"),
              "done": True, "ok": ok and safe, "writers_stopped": safe, "exit_code": exit_code,
              "stop_reason": reason, "elapsed_seconds": time.monotonic() - begun, "completed_at": time.time(),
              "token_allowance": launch["token_allowance"],
              "token_overshoot": max(0, snapshot["tokens"] - launch["token_allowance"]), **snapshot,
              "landed": any(p["name"] == "landing" for p in phases) and shape_ok,
              "phases": [{"name": p["name"], "exit_code": p["exit_code"], "reason": p["reason"],
                          "error": p["events"].snapshot()["error"], "after": p.get("after"),
                          "resumed": p["resumed"]} for p in phases]}
    if len(phases) > 1:
        result["retried_errors"] = [e for p in phases[:-1] for e in p["events"].errors]
    if reason and result["error"]:
        # The runner's own stop decision explains the exit; a provider message
        # seen earlier in the stream is kept as evidence, not as the cause.
        result["provider_error"], result["error"] = result["error"], reason
    if not ok and not result["error"]:
        result["error"] = reason or f"Provider exited {exit_code} without a structured result"
    if launch["runner"] == "antigravity" and result["rate_limited"]:
        try:
            result["cooldown_until"] = note_rate_limit("antigravity", result)
        except (ValueError, OSError) as error:
            result["cooldown_error"] = str(error)
    if launch.get("direct_build") and (job / "scratch.json").is_file() and safe:
        import build_worker
        folder = job.parents[2] if job.parent.parent.name == "attempts" else job.parent
        metadata = _read(folder / "job.json")
        handoff = {"stop_reason": reason, "worker_claim": structured, "events": str(job / "events.jsonl"),
                   "uncertainty": "Behavior beyond the retained measurements remains unverified."}
        try:
            build_evidence.checkpoint(folder, job, metadata)
            handoff["discovery"] = build_steering.read(job / "latest-discovery.json")
            if not result["ok"]:
                handoff["last_worker_statement"] = str(final.result or "")[-3000:]
                handoff["scratch_outputs"] = build_evidence.salvage(folder, job, Path(metadata["workspace"]))
                ref = "interrupted-" + launch["job_id"]
                handoff["source"] = build_worker.capture_source(Path(metadata["workspace"]), metadata["seed"],
                    folder / "evidence" / ref, "refs/omc-build/" + metadata["id"] + "/snapshots/" + ref)
            citations = build_evidence.collect_attempt(folder, job, metadata, result=result)
            if not result["ok"]:
                handoff["open_evidence"] = {"requested_outcomes": metadata.get("outcomes", []),
                    "unresolved_citations": citations["unresolved"],
                    "publication_error": build_steering.read(job / "publication-error.json"),
                    "provider_usage_complete": result["usage_complete"]}
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            handoff["capture_error"] = str(error)
        _write(job / "handoff.json", handoff)
    _write(job / "result.json", result, exclusive=True)
    return 0 if result["ok"] else 1

def poll(job_dir: Path) -> dict:
    job = job_dir.expanduser().resolve()
    launch = _read(job / "launch.json")
    if (job / "result.json").exists():
        return _read(job / "result.json")
    progress_path = job / "progress.json"
    progress = _read(progress_path) if progress_path.exists() else Events(launch["runner"]).snapshot()
    # Healthy wrappers publish progress at least twice per second, including
    # while the remote model is thinking. The normal read path has no process
    # inspection. Identity checks are reserved for genuinely stale recovery.
    fresh = progress_path.exists() and time.time() - progress_path.stat().st_mtime < 3
    starting = not progress_path.exists() and time.time() - launch["created_at"] < 5
    if fresh or starting:
        return {**progress, "job_id": launch["job_id"], "done": False, "ok": False}
    owner = _owner(job)
    if _alive(owner) or (owner is None and time.time() - launch["created_at"] < 5):
        return {**progress, "job_id": launch["job_id"], "done": False, "ok": False}
    # No completion receipt means an unclean supervisor exit. Keep this a runner
    # fault even if it had emitted a plausible final answer before disappearing.
    return {**progress, **_recover_events(job, launch["runner"]).snapshot(), "job_id": launch["job_id"], "done": True, "ok": False,
            "error": "Runner supervisor exited without a durable completion receipt",
            "stop_reason": "supervisor_lost", "writers_stopped": cancel(job)}


def cancel(job_dir: Path) -> bool:
    job = job_dir.expanduser().resolve()
    if not (job / "launch.json").exists():
        return True
    if not (job / "cancel.json").exists():
        try:
            _write(job / "cancel.json", {"at": time.time()}, exclusive=True)
        except FileExistsError:
            pass
    for _ in range(70):
        if (job / "result.json").exists():
            return bool(_read(job / "result.json").get("writers_stopped"))
        owner = _owner(job)
        if owner and _alive(owner):
            try:
                os.kill(owner["pid"], signal.SIGTERM)
            except ProcessLookupError:
                pass
            time.sleep(.1)
            continue
        provider = _read(job / "provider.json") if (job / "provider.json").exists() else None
        if provider and _alive(provider):
            return _stop_members(provider["group"])
        group = owner.get("group", owner["pid"]) if owner else None
        # An unexplained orphan group cannot authorize destructive cleanup. The
        # engine retains its worktree and surfaces this recovery requirement.
        return bool(group is not None and not _group_members(group))
    return False


def _rate_root() -> Path:
    return Path(os.environ.get("OMC_KOTH_RUNNER_STATE", str(Path.home() / ".local/share/omc-runtime-kit/koth/runners")))


@contextmanager
def _rate_journal(runner: str):
    if runner not in {"codex", "claude", "antigravity"}:
        raise ValueError("Unknown runner")
    root = _rate_root()
    root.mkdir(parents=True, exist_ok=True)
    with (root / f"{runner}.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root / f"{runner}.jsonl"
        rows = []
        if path.exists():
            for line in path.read_text().splitlines():
                if line:
                    rows.append(json.loads(line))
        yield path, rows


def cooldown(runner: str) -> float:
    """Shared subscription retry deadline, independent of the hill identity."""
    with _rate_journal(runner) as (_, rows):
        deadline = max((r["blocked_until"] for r in rows), default=0.0)
        return deadline if deadline > time.time() else 0.0


def note_rate_limit(runner: str, result: dict) -> float:
    if not result.get("rate_limited"):
        return cooldown(runner)
    now = time.time()
    with _rate_journal(runner) as (path, rows):
        identity = result.get("job_id")
        if identity and any(row.get("job_id") == identity for row in rows):
            return max((r["blocked_until"] for r in rows), default=0.0)
        recent = [r for r in rows if r["at"] >= now - 600]
        delay = min(900, 15 * 2 ** min(len(recent), 6))
        retry = result.get("retry_after_seconds", 0)
        if isinstance(retry, (int, float)) and retry > 0:
            max_delay = 7 * 86400 if runner == "antigravity" else 86400
            delay = max(delay, min(float(retry), max_delay))
        until = max(now + delay, max((r["blocked_until"] for r in rows), default=0))
        row = {"at": now, "runner": runner, "job_id": identity, "blocked_until": until,
               "retry_after_seconds": retry, "consecutive_recent_limits": len(recent) + 1}
        with path.open("a") as stream:
            stream.write(json.dumps(row, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        return until


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["_supervise"])
    parser.add_argument("job", type=Path)
    arguments = parser.parse_args()
    raise SystemExit(_supervise(arguments.job.resolve()))
