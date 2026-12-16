#!@@PYTHON@@
"""Generate and enforce native, worker-only Codex profile overlays."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import time
import tomllib
from typing import Any
from observer_session import SESSION_ENV, descriptor as observer_descriptor


MODEL = "gpt-6.3-astra"
LEGACY_ASTRA = "gpt-6-astra"
ASTRA_MODELS = (MODEL, "gpt-6.2-astra", LEGACY_ASTRA)
MODELS = (*ASTRA_MODELS, "gpt-6.1-sol")
PROFILES = {"omc-worker": "xhigh", "omc-routine": "high", "omc-deep": "xhigh", "omc-review": "xhigh", "omc-pair": "medium"}
DEFAULT_PROFILE = "omc-worker"
PROFILE_ENV = "OMC_CODEX_WORKER_PROFILE"
RUNTIME_LOCK = Path.home() / ".config/claude-omc/runtime-lock.json"
NODE_BINARY = Path("@@NODE@@")
RESOLVER_FILES = (
    "dist/team/state-paths.js", "dist/lib/worktree-paths.js",
    "dist/utils/config-dir.js", "dist/utils/encode-project-path.js",
)

# Only the managed OMC process tree loses these values. SDK applications in the
# parent shell retain their credentials. This is not filesystem isolation.
API_ENV = (
    "OPENAI_API_KEY", "OPENAI_ADMIN_KEY", "OPENAI_BASE_URL", "OPENAI_API_BASE",
    "OPENAI_ORG_ID", "OPENAI_PROJECT_ID", "CODEX_API_KEY", "OPENAI_AUTH_TOKEN",
    "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
    "ANTHROPIC_CUSTOM_HEADERS", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY", "AWS_BEARER_TOKEN_BEDROCK",
)


def subscription_environment(env: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in env.items() if key not in API_ENV}


def validate_subscription_provider(codex_home: Path, cwd: Path) -> None:
    """Do not allow a redefined built-in provider to sidestep the login pin."""
    for path in config_paths(codex_home, cwd):
        if path.exists():
            config = tomllib.loads(path.read_text())
            if config.get("model_providers", {}).get("openai"):
                raise ValueError(f"OMC requires the built-in OpenAI subscription provider; custom openai provider in {path}")


def require_chatgpt_login(real: str, env: dict[str, str]) -> None:
    """Inspect before enforcing auth: avoid signing out a shared API login."""
    result = subprocess.run([real, "login", "status"], env=env, capture_output=True,
                            text=True, timeout=25)
    if result.returncode or "Logged in using ChatGPT" not in (result.stdout + result.stderr):
        raise ValueError("OMC requires a ChatGPT login; API-key or missing authentication is refused. Run codex login outside OMC.")


class ModelUnavailable(ValueError):
    """The authenticated catalog was read successfully and did not list the model."""


def require_model_available(real: str, env: dict[str, str], model: str) -> None:
    """Inspect the pinned client's account catalog without creating a thread or inference request."""
    if model not in MODELS:
        raise ValueError(f"OMC worker model must be one of {', '.join(MODELS)}")
    argv = [real, "-c", 'forced_login_method="chatgpt"', "-c", 'model_provider="openai"',
            "-c", "features.plugins=false", "-c", "features.hooks=false", "app-server"]
    child = subprocess.Popen(argv, env=subscription_environment(env), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    selector = selectors.DefaultSelector()
    selector.register(child.stdout, selectors.EVENT_READ)
    pending = b""

    def call(identity: int, method: str, params: dict) -> dict:
        nonlocal pending
        child.stdin.write((json.dumps({"id": identity, "method": method, "params": params}) + "\n").encode())
        child.stdin.flush()
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                item = json.loads(line)
                if item.get("id") == identity:
                    if "error" in item or not isinstance(item.get("result"), dict):
                        raise ValueError("Pinned Codex client could not inspect its model catalog")
                    return item["result"]
            if selector.select(.2):
                chunk = os.read(child.stdout.fileno(), 65536)
                if not chunk:
                    raise ValueError("Pinned Codex catalog inspection exited early")
                pending += chunk
        raise ValueError("Pinned Codex model catalog inspection timed out")

    try:
        call(1, "initialize", {"clientInfo": {"name": "omc-model-inspect", "version": "1"}})
        child.stdin.write(b'{"method":"initialized"}\n')
        child.stdin.flush()
        cursor = None
        for identity in range(2, 22):
            page = call(identity, "model/list", {"limit": 100, **({"cursor": cursor} if cursor else {})})
            if any(item.get("model") == model for item in page.get("data", [])):
                return
            cursor = page.get("nextCursor")
            if not cursor:
                break
        raise ModelUnavailable(f"{model} is absent from the pinned Codex client's account catalog; update the managed client or choose an available model. No worker launched and no fallback was selected.")
    finally:
        selector.close()
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        child.stdin.close()
        child.stdout.close()


def read_object(path: Path) -> dict[str, Any]:
    """Read a JSON object, raising on corrupt or incompatible plugin metadata."""
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"Expected object: {path}")
    return value


def config_paths(codex_home: Path, cwd: Path | None) -> list[Path]:
    """Find user and project TOML layers without launching Codex or trusting them."""
    paths = [codex_home / "config.toml"]
    if cwd is not None:
        current = cwd.resolve()
        while True:
            candidate = current / ".codex/config.toml"
            if candidate not in paths and candidate.exists():
                paths.append(candidate)
            if (current / ".git").exists() or current == current.parent:
                break
            current = current.parent
    return paths


def inventory(codex_home: Path, cwd: Path | None = None) -> dict[str, Any]:
    """Collect only server/plugin identities; never copy credentials or settings values."""
    servers: set[str] = set()
    plugins: dict[str, set[str]] = {}
    for path in config_paths(codex_home, cwd):
        if not path.exists():
            continue
        config = tomllib.loads(path.read_text())
        servers.update(config.get("mcp_servers", {}))
        for plugin, settings in config.get("plugins", {}).items():
            plugins.setdefault(plugin, set()).update(settings.get("mcp_servers", {}))

    cache = codex_home / "plugins/cache"
    manifests = sorted(set(cache.glob("*/*/*/.codex-plugin/plugin.json")) |
                       set(cache.glob("*/*/*/.claude-plugin/plugin.json")))
    for manifest in manifests:
        version_root = manifest.parent.parent
        marketplace = version_root.parent.parent.name
        data = read_object(manifest)
        name = data.get("name")
        if not isinstance(name, str) or not name or "@" in name:
            raise ValueError(f"Invalid installed plugin name: {manifest}")
        known = plugins.setdefault(f"{name}@{marketplace}", set())
        locations: list[Path] = [version_root / ".mcp.json"]
        embedded = data.get("mcpServers", {})
        if isinstance(embedded, str):
            locations.append(version_root / embedded)
        elif isinstance(embedded, dict):
            known.update(embedded.get("mcpServers", embedded))
        elif isinstance(embedded, list):
            locations.extend(version_root / item for item in embedded if isinstance(item, str))
        for location in set(locations):
            if location.exists():
                mcp = read_object(location)
                known.update(mcp.get("mcpServers", mcp))
    return {"mcp_servers": sorted(servers),
            "plugins": {key: sorted(value) for key, value in sorted(plugins.items())}}


def profile_settings(name: str, found: dict[str, Any], model: str = MODEL) -> dict[str, Any]:
    """Return explicit safety/model defaults and identity-specific tool disables."""
    if name not in PROFILES:
        raise ValueError(f"Unknown OMC worker profile: {name}")
    if model not in MODELS:
        raise ValueError(f"OMC worker model must be one of {', '.join(MODELS)}")
    settings: dict[str, Any] = {
        "model": model,
        "model_provider": "openai",
        "forced_login_method": "chatgpt",
        "model_reasoning_effort": PROFILES[name],
        "service_tier": "default",
        "sandbox_mode": "workspace-write",
        "approval_policy": "on-request",
        "approvals_reviewer": "auto_review",
        "disable_paste_burst": True,
        # Pinned workers cannot service interactive upgrade prompts during startup.
        "check_for_update_on_startup": False,
        "notify": [],
        # Per-plugin overrides do not suppress discovery in the desktop CLI.
        # Workers receive task-specific instructions from their lead instead.
        "features": {"fast_mode": False, "hooks": False, "plugin_hooks": False, "chronicle": False,
                     "plugins": False, "skill_search": False,
                     "skill_mcp_dependency_install": False},
        "skills": {"include_instructions": False, "bundled": {"enabled": False}},
        "tui": {"disable_paste_burst": True},
        "shell_environment_policy": {
            "inherit": "all", "exclude": list(API_ENV),
            # Codex applies explicit `set` values after exclusion. Override
            # personal/project settings so they cannot reintroduce API keys.
            "set": {key: "0" if key.startswith("CLAUDE_CODE_USE_") else "" for key in API_ENV},
        },
        # Never inherit an interactive user's unrelated writable directories.
        "sandbox_workspace_write": {"writable_roots": []},
    }
    if found["mcp_servers"]:
        settings["mcp_servers"] = {server: {"enabled": False} for server in found["mcp_servers"]}
    if found["plugins"]:
        settings["plugins"] = {
            plugin: {"enabled": False, **({"mcp_servers": {
                server: {"enabled": False} for server in servers}} if servers else {})}
            for plugin, servers in found["plugins"].items()
        }
    return settings


def flatten(settings: dict[str, Any], prefix: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], Any]]:
    """Flatten generated settings, retaining literal TOML key boundaries."""
    result: list[tuple[tuple[str, ...], Any]] = []
    for key, value in settings.items():
        if isinstance(value, dict):
            result.extend(flatten(value, (*prefix, key)))
        else:
            result.append(((*prefix, key), value))
    return result


def assignments(settings: dict[str, Any]) -> list[str]:
    """Serialize our scalar/list settings to TOML dotted assignments using stdlib only."""
    return [".".join(key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else
                     json.dumps(key, ensure_ascii=False) for key in keys) + "=" +
            json.dumps(value, ensure_ascii=False) for keys, value in flatten(settings)]


def generate(codex_home: Path, output_dir: Path) -> dict[str, Any]:
    """Write native overlays and a credential-free manifest to the requested directory."""
    output_dir.mkdir(parents=True, exist_ok=True)
    found = inventory(codex_home)
    files: dict[str, str] = {}
    for name in PROFILES:
        content = "# OMC worker-only overlay; interactive config.toml is unchanged.\n"
        settings = profile_settings(name, found)
        # Native profile writes validate each MCP transport independently. Keep
        # disables in the launch overrides, where complete base definitions exist.
        settings.pop("mcp_servers", None)
        content += "\n".join(assignments(settings)) + "\n"
        path = output_dir / f"{name}.config.toml"
        path.write_text(content)
        files[path.name] = hashlib.sha256(content.encode()).hexdigest()
    manifest = {"schema_version": 1, "model": MODEL, "allowed_models": list(MODELS), "default_profile": DEFAULT_PROFILE,
                "profiles": PROFILES, "selection_env": PROFILE_ENV, "inventory": found,
                "files": files, "production_effort_changed": False,
                "production_worker_count_changed": False}
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def validate_profile(path: Path, name: str) -> None:
    """Reject missing, altered, or permissive overlays before invoking the real CLI."""
    if not path.is_file():
        raise ValueError(f"Worker profile missing: {path}; activate the staged profiles first")
    settings = tomllib.loads(path.read_text())
    found = {"mcp_servers": list(settings.get("mcp_servers", {})),
             "plugins": {plugin: list(value.get("mcp_servers", {}))
                         for plugin, value in settings.get("plugins", {}).items()}}
    if settings != profile_settings(name, found):
        raise ValueError(f"Worker profile differs from the enforced profile contract: {path}")


def canonical_team_state_root(leader: Path, team: str, env: dict[str, str]) -> Path:
    """Read OMC's native storage path using integrity-pinned installed code and trusted executables."""
    if RUNTIME_LOCK.is_symlink() or not RUNTIME_LOCK.is_file():
        raise ValueError("Trusted OMC runtime lock is missing or symlinked")
    lock = read_object(RUNTIME_LOCK)
    package_value = lock.get("paths", {}).get("omc_package")
    if not isinstance(package_value, str) or not Path(package_value).is_absolute():
        raise ValueError("Trusted runtime lock lacks an absolute OMC package path")
    package = Path(package_value)
    if package.resolve(strict=True) != package or not package.is_dir():
        raise ValueError("Locked OMC package path is not a canonical directory")
    hashes = lock.get("integrity", {}).get("omc_runtime_sha256", {})
    for relative in RESOLVER_FILES:
        path = package / relative
        expected = hashes.get(f"npm/{relative}")
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError(f"Trusted runtime lock lacks resolver integrity: {relative}")
        if not path.is_file() or path.resolve(strict=True) != path:
            raise ValueError(f"Installed OMC resolver is missing or symlinked: {relative}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Installed OMC resolver integrity differs: {relative}")
    # Native resolution runs Git read operations. Do not inherit project-selected
    # executables, Node loaders, Git repository/config overrides, or shell startup.
    resolver_env = {"HOME": str(Path.home()), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                    "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
    # Native workspace anchoring excludes the OS temp root, so preserve its
    # location as well as the explicit OMC layout flags.
    for key in ("OMC_STATE_DIR", "OMC_DISABLE_MULTIREPO", "TMPDIR", "TMP", "TEMP"):
        if key in env:
            resolver_env[key] = env[key]
    script = ("const {teamStateRoot}=await import(process.argv[1]);"
              "const {resolve}=await import('node:path');"
              "process.stdout.write(JSON.stringify(resolve(teamStateRoot(process.argv[2],process.argv[3]))));")
    try:
        result = subprocess.run(
            [str(NODE_BINARY), "--input-type=module", "--eval", script,
             (package / RESOLVER_FILES[0]).as_uri(), str(leader), team],
            cwd=leader, env=resolver_env, capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError("Native OMC state resolver is unavailable") from error
    if result.returncode:
        raise ValueError(f"Native OMC state resolver failed with exit {result.returncode}")
    value = json.loads(result.stdout)
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError("Native OMC state resolver returned an invalid path")
    return Path(value)


def worker_state_root(env: dict[str, str]) -> list[str]:
    """Grant only the existing native team directory belonging to this worker's leader and team."""
    raw = env.get("OMC_TEAM_STATE_ROOT")
    if not raw:
        return []
    identity = env.get("OMC_TEAM_WORKER", "").split("/")
    leader = env.get("OMC_TEAM_LEADER_CWD")
    if (len(identity) != 2 or not leader
            or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", part) for part in identity)):
        raise ValueError("Worker state access requires team identity and OMC_TEAM_LEADER_CWD")
    if env.get("OMC_TEAM_NAME", identity[0]) != identity[0]:
        raise ValueError("Worker team identity differs from OMC_TEAM_NAME")
    leader_path = Path(leader).resolve(strict=True)
    if not leader_path.is_dir() or not Path(raw).is_absolute():
        raise ValueError("Worker state root requires an existing leader directory and absolute state path")
    expected = canonical_team_state_root(leader_path, identity[0], env)
    # The resolver determines the anchor; no layout is rebuilt here. Reject
    # redirected state/team components before turning the result into a grant.
    if (expected.name != identity[0] or expected.parent.name != "team" or expected.parent.parent.name != "state"
            or any(path.is_symlink() for path in (expected, expected.parent, expected.parent.parent, expected.parent.parent.parent))):
        raise ValueError("Native OMC state root escapes its team directory")
    if not expected.is_dir() or Path(raw).resolve(strict=True) != expected.resolve(strict=True):
        raise ValueError("Worker state root is not the leader's existing canonical team directory")
    roots = [str(expected.resolve(strict=True))]
    # The supervised B journal is deliberately outside per-team cleanup. Its
    # grant stays inside this leader's canonical state root, never a caller path.
    ledger = expected.parent.parent / "pair-ledger"
    if ledger.exists() or ledger.is_symlink():
        if ledger.is_symlink() or not ledger.is_dir():
            raise ValueError("Pair step ledger must be a real directory")
        roots.append(str(ledger.resolve(strict=True)))
    # The session Conductor launches teams from each registration workspace, so the
    # one session journal can live outside this team's state root. Grant exactly it.
    journal = env.get("OMC_PAIR_JOURNAL")
    if journal:
        path = Path(journal)
        if (not path.is_absolute() or path.name != "pair-ledger" or path.parent.name != "state"
                or not path.is_dir() or os.path.realpath(path) != str(path)):
            raise ValueError("OMC_PAIR_JOURNAL must be an absolute real state/pair-ledger directory")
        if str(path) not in roots:
            roots.append(str(path))
    if sys.platform == "linux" and env.get(SESSION_ENV):
        # Team cwd may differ from session launch cwd; grant only the validated
        # private mailbox, never the original project or a caller-selected path.
        observer = observer_descriptor(env, require_live=True)
        roots.append(observer["directory"])
    return roots


def requested_model(args: list[str]) -> str:
    """Read native routing's explicit model, rejecting ambiguous or unapproved selections."""
    selected = None
    index = 0
    while index < len(args) and args[index] != "--":
        option, separator, attached = args[index].partition("=")
        if option in ("--model", "-m"):
            if not separator:
                index += 1
                if index >= len(args):
                    raise ValueError(f"Missing value for {option}")
            value = attached if separator else args[index]
            if value not in MODELS or (selected and selected != value):
                raise ValueError(f"Worker model must be an unambiguous selection from {', '.join(MODELS)}")
            selected = value
        index += 1
    return selected or MODEL


def clean_args(args: list[str], profile: str, model: str = MODEL) -> list[str]:
    """Preserve task args but reject caller overrides of the worker safety/model contract."""
    result: list[str] = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            result.extend(args[index:])
            break
        option, separator, attached = arg.partition("=")
        if option == "--dangerously-bypass-approvals-and-sandbox":
            if separator:
                raise ValueError("Unexpected sandbox bypass argument form")
            index += 1
            continue
        if option in ("--model", "-m", "--profile", "-p"):
            if separator:
                value = attached
            else:
                index += 1
                if index >= len(args):
                    raise ValueError(f"Missing value for {option}")
                value = args[index]
            expected = model if option in ("--model", "-m") else profile
            if value != expected:
                raise ValueError(f"Worker {option} must be {expected}")
            index += 1
            continue
        if (option in ("--sandbox", "-s", "--ask-for-approval", "-a", "--config", "-c",
                       "--enable", "--disable", "--oss", "--local-provider", "--add-dir",
                       "--dangerously-bypass-hook-trust", "--remote", "--remote-auth-token-env",
                       "--cd", "-C", "--worktree", "--ignore-user-config")
                or re.match(r"^-[cmpsaC].+", arg)):
            raise ValueError(f"Worker launch override is not allowed: {option}; use {PROFILE_ENV}")
        if arg not in ("--approve-for-me", "--no-alt-screen"):
            result.append(arg)
        index += 1
    return result


def launch_args(codex_home: Path, cwd: Path, env: dict[str, str], args: list[str], real: str | None = None) -> tuple[list[str], dict[str, str]]:
    """Build pinned Codex argv and its process-helper PATH without running any model."""
    marker = Path.home() / ".config/claude-omc/release-in-progress.json"
    if marker.exists() or marker.is_symlink():
        nonce = read_object(marker).get("nonce")
        if not isinstance(nonce, str) or not nonce or env.get("OMC_RELEASE_TRANSACTION") != nonce:
            raise ValueError("OMC release transaction is in progress; wait for activation or rollback to finish")
    profile = env.get(PROFILE_ENV, DEFAULT_PROFILE)
    if profile not in PROFILES:
        raise ValueError(f"{PROFILE_ENV} must be one of {', '.join(PROFILES)}")
    validate_profile(codex_home / f"{profile}.config.toml", profile)
    validate_subscription_provider(codex_home, cwd)
    env = subscription_environment(env)
    model = requested_model(args)
    task_args = clean_args(args, profile, model)
    settings = profile_settings(profile, inventory(codex_home, cwd), model)
    # OMC reads the current tmux screen. Inline/raw mode retains a historical
    # "model: loading" banner even after the ready prompt appears, on Mac too.
    settings["tui"].update(alternate_screen="always", raw_output_mode=False)
    settings["sandbox_workspace_write"]["writable_roots"] = worker_state_root(env)
    # Project layers load after profiles; command-line overrides keep these pins effective.
    # Passing --profile makes Codex save project trust into that immutable preset.
    # Apply the validated preset as overrides so trust stays in the base config.
    pinned = ["--model", model, "--approve-for-me"]
    for assignment in assignments(settings):
        pinned.extend(["-c", assignment])
    # New managed sessions opt in through their immutable candidate. Existing
    # sessions and ordinary worker profiles keep their original hook behavior.
    if env.get('OMC_CAGE_RUNTIME'):
        if not real:
            raise ValueError('OMC cage admission needs the pinned Codex executable')
        candidate = Path(env['OMC_CAGE_RUNTIME'])
        manifest = read_object(candidate.parent / 'candidate.json')
        if not candidate.is_absolute() or candidate.resolve() != candidate or manifest.get('root') != str(candidate):
            raise ValueError('OMC cage candidate identity differs')
        for relative in ('codex_cage.py', 'cage.py', 'tripwire.py', 'pair_runtime.py', 'host_runtime.py',
                         'process_observer.py', 'workspace_preflight.py', *(['python_runtime.py'] if (candidate / 'python_runtime.py').exists() else [])):
            path = candidate / relative
            if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != manifest['files'].get(relative):
                raise ValueError('OMC cage candidate integrity differs: ' + relative)
        admission = subprocess.run([sys.executable, str(candidate / 'codex_cage.py'), real], cwd=cwd,
                                   env=env, capture_output=True, text=True, timeout=35)
        if admission.returncode:
            raise ValueError('OMC cage admission failed: ' + admission.stderr.strip())
        for assignment in json.loads(admission.stdout):
            pinned.extend(['-c', assignment])
    # The existing checker uses this documented unquoted spelling in its argv probe.
    pinned.extend(["-c", "shell_environment_policy.inherit=all"])
    worker_env = dict(env)
    if sys.platform == "darwin":
        helper = str(Path.home() / ".local/omc-worker-bin")
        worker_env["PATH"] = helper + os.pathsep + env.get("PATH", "")
    return pinned + task_args, worker_env


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("generate")
    build.add_argument("--codex-home", type=Path, default=Path.home() / ".codex")
    build.add_argument("--output-dir", type=Path, required=True)
    launch = commands.add_parser("launch")
    launch.add_argument("--real", required=True)
    launch.add_argument("args", nargs=argparse.REMAINDER)
    inspect = commands.add_parser("inspect")
    inspect.add_argument("--profile", choices=PROFILES, default=DEFAULT_PROFILE)
    args = parser.parse_args()
    try:
        if args.command == "generate":
            print(json.dumps(generate(args.codex_home, args.output_dir), indent=2))
        elif args.command == "inspect":
            print(json.dumps({"profile": args.profile, "model": MODEL,
                              "model_reasoning_effort": PROFILES[args.profile],
                              "sandbox_mode": "workspace-write", "approvals_reviewer": "auto_review"}))
        else:
            env = dict(os.environ)
            if not env.get("OMC_TEAM_WORKER"):
                raise ValueError("Worker launch requires OMC_TEAM_WORKER")
            home = Path(env.get("CODEX_HOME", str(Path.home() / ".codex")))
            trailing = args.args[1:] if args.args[:1] == ["--"] else args.args
            argv, worker_env = launch_args(home, Path.cwd(), env, trailing, args.real)
            require_chatgpt_login(args.real, worker_env)
            model = requested_model(trailing)
            if model != MODEL:
                require_model_available(args.real, worker_env, model)
            os.execve(args.real, [args.real, *argv], worker_env)
        return 0
    except (OSError, ValueError, TypeError) as error:
        print(f"OMC worker configuration failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
