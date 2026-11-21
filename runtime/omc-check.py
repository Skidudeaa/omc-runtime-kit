#!@@PYTHON@@
"""Check launch compatibility and managed integrity; report client updates as notices."""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import tomllib
from typing import Any


DEFAULT_LOCK = Path.home() / ".config/claude-omc/runtime-lock.json"
RELEASE_MARKER = DEFAULT_LOCK.with_name("release-in-progress.json")
WORKER_PROFILE_HELPER = Path("@@WORKER_HELPER@@")
WORKER_MODEL = "gpt-6.2-astra"
LEAD_MODEL = "claude-fable-5-1[1m]"
PROFILE_EFFORTS = {"omc-worker": "medium", "omc-routine": "high", "omc-deep": "xhigh", "omc-review": "xhigh", "omc-pair": "medium"}


class CheckFailure(RuntimeError):
    """A known prerequisite failure with a safe, actionable diagnostic."""


def run(args: list[str], env: dict[str, str] | None = None) -> str:
    """Run a local inspection command; raise without echoing possibly sensitive output."""
    result = subprocess.run(args, capture_output=True, text=True, env=env, timeout=25)
    if result.returncode:
        raise RuntimeError(f"{Path(args[0]).name} inspection exited {result.returncode}")
    return result.stdout.strip()


def inspect_claude_auth(binary: str, env: dict[str, str]) -> dict[str, Any]:
    """Claude uses exit 1 for a valid signed-out status; inspect that JSON first."""
    try:
        result = subprocess.run([binary, "auth", "status"], capture_output=True,
                                text=True, env=env, timeout=25)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Claude auth status timed out; run `claude auth status` in this terminal") from None
    try:
        raw = json.loads(result.stdout)
    except ValueError:
        raw = None
    if not isinstance(raw, dict) or type(raw.get("loggedIn")) is not bool or result.returncode not in (0, 1):
        raise RuntimeError(f"Claude auth status inspection failed (exit {result.returncode}); "
                           "run `claude auth status` in this terminal")
    if raw["loggedIn"] is False:
        raise CheckFailure("Claude is not signed in. Run `claude auth login` in this terminal, "
                           "then retry `omc`. If already signed in elsewhere, check CLAUDE_CONFIG_DIR.")
    if result.returncode:
        raise RuntimeError(f"Claude auth status inspection failed (exit {result.returncode}); "
                           "run `claude auth status` in this terminal")
    expected = {"loggedIn": True, "authMethod": "claude.ai", "apiProvider": "firstParty", "subscriptionType": "max"}
    # Never retain account identities, credentials or arbitrary subprocess output.
    if any(raw.get(key) != value for key, value in expected.items()):
        raise CheckFailure("Claude is not using the expected Max subscription. Run `claude auth status` "
                           "in this terminal and `claude auth login` with the Max account.")
    return expected


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return value


def check(condition: bool, message: str, failures: list[str]) -> None:
    if not condition:
        failures.append(message)


def merged_settings(project: Path) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for path in (Path.home() / ".claude/settings.json", project / ".claude/settings.json",
                 project / ".claude/settings.local.json"):
        if not path.exists():
            continue
        current = read_object(path)
        for key, value in current.items():
            if isinstance(value, dict) and isinstance(result.get(key), dict):
                result[key] = {**result[key], **value}
            else:
                result[key] = value
    return result


def selected_lead_model(settings: dict[str, Any], env: dict[str, str]) -> str:
    """Resolve the user's Claude selection; the launcher passes it explicitly."""
    model = env.get("ANTHROPIC_MODEL") or settings.get("model") or LEAD_MODEL
    if not isinstance(model, str) or not model or model.startswith("-") or any(char.isspace() for char in model):
        raise CheckFailure("Invalid Claude lead model selection; choose a model in Claude settings or ANTHROPIC_MODEL")
    return model


def effective_settings_env(settings: dict[str, Any], process_env: dict[str, str]) -> dict[str, str]:
    """Keep managed provider routing while honoring an explicit model override."""
    env = {**process_env, **{str(k): str(v) for k, v in settings.get("env", {}).items()}}
    if "ANTHROPIC_MODEL" in process_env:
        env["ANTHROPIC_MODEL"] = process_env["ANTHROPIC_MODEL"]
    return env


def wrapper_target(source: str) -> tuple[str, Path, bool]:
    """Recognize the installed shell/macOS or Python/Linux wrapper target assignment."""
    shell = re.findall(r"(?m)^REAL=(.+)$", source)
    if len(shell) == 1 and len(shlex.split(shell[0])) == 1:
        return "REAL=" + shell[0], Path(shlex.split(shell[0])[0]), False
    python = re.findall(r"(?m)^(real = str\(Path\.home\(\) / (.+)\))$", source)
    if len(python) == 1:
        return python[0][0], Path.home() / ast.literal_eval(python[0][1]), True
    raise RuntimeError("Cannot identify the installed worker wrapper target assignment")


def wrapper_probe(wrapper: Path, env: dict[str, str], profile: str = "omc-worker") -> dict[str, Any]:
    """Exercise the actual wrapper text with an inert executable substituted for REAL."""
    source = wrapper.read_text()
    with tempfile.TemporaryDirectory(prefix="omc-check-") as directory:
        temp = Path(directory)
        recorder = temp / "record-argv"
        recorder.write_text(
            f"#!{sys.executable}\nimport json, os, sys\n"
            "if sys.argv[1:] == ['login', 'status']:\n"
            " print('Logged in using ChatGPT'); sys.exit(0)\n"
            "print(json.dumps({'argv': sys.argv[1:], 'path': os.environ['PATH'], "
            "'api_keys_present': [k for k in ['OPENAI_API_KEY', 'ANTHROPIC_API_KEY'] if os.environ.get(k)]}))\n"
        )
        recorder.chmod(0o700)
        assignment, _, is_python = wrapper_target(source)
        replacement = "real = " + repr(str(recorder)) if is_python else "REAL=" + shlex.quote(str(recorder))
        substituted = source.replace(assignment, replacement, 1)
        probe = temp / "codex-probe"
        probe.write_text(substituted)
        worker_env = {**env, "OMC_TEAM_WORKER": "omc-check/worker-1",
                      "OPENAI_API_KEY": "omc-inert-probe", "ANTHROPIC_API_KEY": "omc-inert-probe"}
        # The inert probe is not a worker in the caller's live team.
        for key in ("OMC_TEAM_STATE_ROOT", "OMC_TEAM_LEADER_CWD", "OMC_CODEX_WORKER_PROFILE",
                    "OMC_PAIR_OBSERVER_SESSION", "OMC_PAIR_ACTIVE"):
            worker_env.pop(key, None)
        worker_env["OMC_CODEX_WORKER_PROFILE"] = profile
        return json.loads(run([sys.executable if is_python else "/bin/sh", str(probe),
                               "--dangerously-bypass-approvals-and-sandbox",
                               "--model", WORKER_MODEL, "--version"], worker_env))


def inspect_worker_isolation(binary: Path, probe_args: list[str], env: dict[str, str]) -> dict[str, Any]:
    """Inspect the effective worker prompt and MCP inventory without a model request."""
    if probe_args[-1:] != ["--version"]:
        raise RuntimeError("Worker argv probe no longer ends with --version")
    args = [str(binary), *probe_args[:-1]]
    prompt = json.loads(run([*args, "debug", "prompt-input", "OMC isolation diagnostic."], env))
    servers = json.loads(run([*args, "mcp", "list", "--json"], env))
    if not isinstance(prompt, list) or not prompt or not all(isinstance(item, dict) for item in prompt):
        raise RuntimeError("Codex prompt inspection returned an unsupported shape")
    if not isinstance(servers, list) or not all(
        isinstance(item, dict) and isinstance(item.get("name"), str)
        and isinstance(item.get("enabled"), bool) for item in servers
    ):
        raise RuntimeError("Codex MCP inspection returned an unsupported shape")
    # Codex 0.171 mentions the heading in normal instructions on every run.
    # Mounted catalogs are separate message blocks on both current and older clients.
    blocks = [block for item in prompt if item.get("type") == "message"
              for block in item.get("content", []) if isinstance(block, dict) and isinstance(block.get("text"), str)]
    if not blocks:
        raise RuntimeError("Codex prompt inspection returned no text message blocks")
    catalog = re.compile(r"^[ \t]*(?:### Available skills|<skills_instructions>)[ \t]*$", re.MULTILINE)
    return {"automatic_skill_catalogs": sum(bool(catalog.search(block["text"])) for block in blocks),
            "enabled_mcp_servers": sorted(item["name"] for item in servers if item["enabled"])}


def inspect_runtime(project: Path) -> tuple[dict[str, Any], list[str]]:
    """Collect allowlisted local facts and reject invalid auth, routing, or safeguards."""
    failures: list[str] = []
    clis: dict[str, str] = {}
    for name in ("omc", "claude", "codex", "tmux", "node", "npm", "git"):
        path = shutil.which(name)
        if not path:
            raise RuntimeError(f"Required CLI missing: {name}")
        clis[name] = path
    npm_root = Path(run([clis["npm"], "root", "-g"]))
    package = npm_root / "oh-my-claude-sisyphus"
    package_info = read_object(package / "package.json")
    check(package_info.get("name") == "oh-my-claude-sisyphus", "omc resolves to an unexpected package", failures)
    installed = read_object(Path.home() / ".claude/plugins/installed_plugins.json")
    records = installed.get("plugins", {}).get("oh-my-claudecode@omc", [])
    user_records = [item for item in records if item.get("scope") == "user"]
    if len(user_records) != 1:
        raise RuntimeError("Expected exactly one user-scope OMC plugin installation")
    plugin = user_records[0]
    plugin_path = Path(plugin["installPath"])
    manifest = read_object(plugin_path / ".claude-plugin/plugin.json")
    settings = merged_settings(project)
    env = effective_settings_env(settings, dict(os.environ))
    check(settings.get("enabledPlugins", {}).get("oh-my-claudecode@omc") is True,
          "OMC plugin is not enabled", failures)
    check(env.get("CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS") == "1", "Claude native teams are not enabled", failures)
    for key in ("CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY"):
        check(env.get(key, "0").lower() in ("0", "false", ""), f"{key} selects a non-Max provider", failures)
    for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
        check(not env.get(key), f"{key} is set and can override Max routing", failures)
    check(not settings.get("apiKeyHelper"), "apiKeyHelper can override Max authentication", failures)
    for key in ("OPENAI_API_KEY", "OPENAI_ADMIN_KEY", "CODEX_API_KEY", "OPENAI_AUTH_TOKEN"):
        check(not settings.get("env", {}).get(key), f"Claude settings inject {key} into OMC tools", failures)
    if failures:
        raise CheckFailure("\n".join(failures))
    auth = inspect_claude_auth(clis["claude"], env)
    lead_model = selected_lead_model(settings, env)
    node_code = """
const {loadConfig, getConfigPaths, loadJsoncFile} = await import(process.argv[1]);
const {normalizeClaudeLaunchArgs} = await import(new URL('../cli/launch.js', process.argv[1]));
const paths = getConfigPaths();
for (const path of [paths.user, paths.project]) {
  const fs = await import('node:fs');
  if (fs.existsSync(path) && loadJsoncFile(path) === null) throw new Error('Invalid OMC config');
}
const c = loadConfig();
console.log(JSON.stringify({paths, leadLaunchDefaults: normalizeClaudeLaunchArgs([]), model: c.externalModels?.defaults?.codexModel,
  worktree: process.env.OMC_TEAM_WORKTREE_MODE ?? c.team?.ops?.worktreeMode,
  agent: c.team?.ops?.defaultAgentType, roles: c.team?.roleRouting,
  autopilot: {execution: c.autopilot?.execution, agentTypes: c.autopilot?.team?.agentTypes}}));
"""
    config = json.loads(run([clis["node"], "--input-type=module", "-e", node_code,
                             (package / "dist/config/loader.js").as_uri()], env))
    check(config.get("model") == WORKER_MODEL,
          f"Effective OMC Codex model must be {WORKER_MODEL}; check OMC_EXTERNAL_MODELS_DEFAULT_CODEX_MODEL "
          "in Claude settings and the OMC routing configuration", failures)
    check(config.get("leadLaunchDefaults") == ["--effort", "high"],
          "OMC lead launch does not default to high effort", failures)
    check(config.get("worktree") in ("branch", "named", "detached"), "Worker worktree isolation is disabled", failures)
    check(config.get("agent") == "codex", "Default external worker provider is not codex", failures)
    check(config.get("autopilot") == {"execution": "team", "agentTypes": ["codex"]},
          "Autopilot execution is not routed to a Codex team", failures)
    check(config.get("roles", {}).get("orchestrator") == {"model": LEAD_MODEL},
          "OMC orchestrator route is not explicitly Fable 5.1", failures)
    for role in ("planner", "analyst", "architect", "executor", "debugger", "critic",
                 "code-reviewer", "security-reviewer", "test-engineer", "designer",
                 "writer", "code-simplifier", "explore", "document-specialist"):
        check(config.get("roles", {}).get(role) == {"provider": "codex", "model": WORKER_MODEL},
              f"Worker role {role} is not explicitly routed to Astra", failures)
    direct_config = tomllib.loads((Path.home() / ".codex/config.toml").read_text())
    # The personal Codex default does not select OMC workers. The wrapper and
    # effective OMC role routes are checked independently below and above.
    wrapper = Path.home() / ".local/bin/codex"
    _, worker_target, _ = wrapper_target(wrapper.read_text())
    npm_codex = npm_root / "@openai/codex/bin/codex.js"
    # Clap wraps help to the TTY width; normalize whitespace so line breaks cannot split the phrase.
    worker_help = " ".join(run([str(worker_target), "--help"]).split())
    check("--approve-for-me" in worker_help and "workspace-write sandbox" in worker_help,
          "Worker Codex no longer documents sandboxed automatic review", failures)
    probe = wrapper_probe(wrapper, env)
    args = probe["argv"]
    check("--approve-for-me" in args, "Wrapper does not enable sandboxed automatic review", failures)
    check("--dangerously-bypass-approvals-and-sandbox" not in args,
          "Wrapper passes the dangerous sandbox bypass to Codex", failures)
    check(not any("danger-full-access" in arg for arg in args), "Wrapper requests unrestricted access", failures)
    for value in ("features.hooks=false", "features.plugin_hooks=false", "features.plugins=false",
                  "features.skill_search=false", "features.skill_mcp_dependency_install=false",
                  "skills.include_instructions=false", "skills.bundled.enabled=false", "disable_paste_burst=true",
                  "check_for_update_on_startup=false",
                  "tui.disable_paste_burst=true", "shell_environment_policy.inherit=all"):
        check(value in args, f"Wrapper startup safeguard missing: {value}", failures)
    profile_efforts: dict[str, str] = {}
    for name, effort in PROFILE_EFFORTS.items():
        profile_probe = probe if name == "omc-worker" else wrapper_probe(wrapper, env, name)
        expected_args = [value.replace('model_reasoning_effort="medium"',
                                      f'model_reasoning_effort="{effort}"') for value in args]
        check(profile_probe["argv"] == expected_args and profile_probe["path"] == probe["path"],
              f"Worker profile {name} differs from its expected effort/safeguards", failures)
        check(f'model_reasoning_effort="{effort}"' in profile_probe["argv"],
              f"Worker profile {name} did not apply {effort} effort", failures)
        profile_efforts[name] = effort
    # Exercise Codex itself: argv-only checks previously missed ignored overrides.
    worker_isolation = inspect_worker_isolation(worker_target, args, env)
    check(worker_isolation["automatic_skill_catalogs"] == 0,
          "Worker still receives an automatic skills catalog", failures)
    check(not worker_isolation["enabled_mcp_servers"],
          "Worker still has enabled MCP servers: " + ", ".join(worker_isolation["enabled_mcp_servers"]), failures)
    feature_rows = run([str(worker_target), *args[:-1], "features", "list"], env).splitlines()
    check(any(row.split()[0:1] == ["fast_mode"] and row.split()[-1:] == ["false"] for row in feature_rows),
          "Worker Fast mode is not disabled in effective Codex features", failures)
    integrity: dict[str, Any] = {"worker_wrapper_sha256": digest(wrapper), "omc_entry_sha256": digest(Path(clis["omc"]))}
    if sys.platform == "linux" and (Path.home() / ".local/bin/omc-legacy").is_file():
        integrity["legacy_omc_entry_sha256"] = digest(Path.home() / ".local/bin/omc-legacy")
    if sys.platform == "darwin":
        integrity["codex_worker_sha256"] = digest(worker_target)
        if worker_target.parts[-4:] == ("CodexCLI.app", "Contents", "MacOS", "codex"):
            # Distinct name: `package` is the OMC npm root used below for runtime pins and paths.
            worker_package = worker_target.parents[3]
            companions = {}
            for path in worker_package.rglob("*"):
                if path.is_symlink():
                    raise CheckFailure("Linked file or directory in pinned Mac worker package")
                if path != worker_target and path.is_file():
                    companions[str(path.relative_to(worker_package))] = digest(path)
            integrity["codex_worker_companions_sha256"] = companions
            helpers = [worker_package / "bin/codex-code-mode-host", worker_package / "bin/codex-exec-server"]
        else:
            host = worker_target.with_name("codex-code-mode-host")
            integrity["codex_worker_companions_sha256"] = {host.name: digest(host)}
            helpers = [host]
        for helper in helpers:
            check(helper.is_file() and not helper.is_symlink() and os.access(helper, os.X_OK),
                  f"Pinned {helper.name} is missing, linked or not executable", failures)
            check(f"Usage: {helper.name}" in run([str(helper), "--help"]),
                  f"Pinned {helper.name} failed its startup probe", failures)
    integrity["worker_profile_helper_sha256"] = digest(WORKER_PROFILE_HELPER)
    integrity["observer_session_sha256"] = digest(WORKER_PROFILE_HELPER.with_name("observer_session.py"))
    entry_policy = WORKER_PROFILE_HELPER.with_name("entry_policy.py")
    integrity["entry_policy_sha256"] = digest(entry_policy)
    global_hooks = read_object(Path.home() / ".claude/settings.json").get("hooks", {})
    for event, mode in (("PreToolUse", "tool"), ("UserPromptSubmit", "prompt")):
        commands = [h.get("command", "") for group in global_hooks.get(event, []) for h in group.get("hooks", [])
                    if h.get("command", "").startswith("# omc-entry-policy")]
        check(len(commands) == 1 and str(entry_policy) in commands[0] and commands[0].endswith(" " + mode),
              f"OMC entry policy {event} hook is missing or points outside the pinned helper", failures)
    integrity["worker_profiles_sha256"] = {
        name: digest(Path.home() / ".codex" / f"{name}.config.toml")
        for name in PROFILE_EFFORTS
    }
    for value in (f'model="{WORKER_MODEL}"', 'model_reasoning_effort="medium"',
                  'forced_login_method="chatgpt"', 'model_provider="openai"',
                  'sandbox_mode="workspace-write"', 'approvals_reviewer="auto_review"',
                  'service_tier="default"', 'features.fast_mode=false',
                  'features.chronicle=false', 'sandbox_workspace_write.writable_roots=[]'):
        check(value in args, f"Worker profile safeguard missing: {value}", failures)
    check(probe.get("api_keys_present") == [], "Worker inherited API credentials", failures)
    if sys.platform == "darwin":
        check("--no-alt-screen" not in args, "macOS worker retains stale inline startup banners", failures)
        helper = Path.home() / ".local/omc-worker-bin/ps"
        check(probe["path"].split(os.pathsep)[0] == str(helper.parent), "Worker process-identity helper is not first in PATH", failures)
        expected_start = run(["/bin/ps", "-o", "lstart=", "-p", str(os.getpid())])
        check(run([str(helper), "-o", "lstart=", "-p", str(os.getpid())]) == expected_start,
              "Process-identity helper disagrees with system ps", failures)
        owned = json.loads(run([str(helper), "--omc-ancestors", str(os.getpid()), str(os.getpid())]))
        check(any(row["pid"] == os.getpid() and row["started"] == expected_start for row in owned),
              "Owned process-tree inspection failed", failures)
        integrity["process_helper_sha256"] = digest(helper)
    check('tui.alternate_screen="always"' in args and "tui.raw_output_mode=false" in args,
          "Worker terminal can retain stale startup banners", failures)
    check(shutil.which("codex", path=probe["path"]) == str(wrapper),
          "Launch PATH selects a Codex binary that bypasses the worker wrapper; run from the configured interactive shell", failures)
    # Version strings alone cannot detect an update removing a local runtime repair.
    runtime_files = ("bridge/cli.cjs", "bridge/runtime-cli.cjs", "bridge/team-bridge.cjs",
                     "bridge/team-mcp.cjs", "bridge/mcp-server.cjs", "bridge/team.js",
                     "dist/team/worker-bootstrap.js", "dist/team/tmux-session.js", "dist/lib/worktree-paths.js",
                     "dist/cli/commands/team.js", "dist/cli/index.js", "dist/cli/launch.js",
                     "dist/team/model-contract.js", "dist/team/codex-queue.js",
                     "dist/team/verification-receipts.js", "dist/hud/mission-board.js",
                     "dist/team/state-paths.js", "dist/utils/config-dir.js",
                     "dist/utils/encode-project-path.js")
    integrity["omc_runtime_sha256"] = {
        f"{name}/{relative}": digest(root / relative)
        for name, root in (("npm", package), ("plugin", plugin_path)) for relative in runtime_files
    }
    # Full skill bodies also carry the dispatch protocol used by the lead model.
    integrity["omc_prompt_sha256"] = {
        f"npm/skills/{name}/SKILL.md": digest(package / "skills" / name / "SKILL.md")
        for name in ("team", "autopilot")
    } | {
        f"plugin/skill-bodies/{name}/SKILL.md": digest(plugin_path / "skill-bodies" / name / "SKILL.md")
        for name in ("team", "autopilot")
    }
    codex_auth: dict[str, str] = {}
    for name, path in (("npm", npm_codex), ("worker", worker_target)):
        status = run([str(path), "login", "status"], env)
        # Login status writes to stderr on some releases; inspect separately without printing it.
        if not status:
            result = subprocess.run([str(path), "login", "status"], capture_output=True, text=True, env=env, timeout=25)
            status = result.stderr.strip()
        codex_auth[name] = "ChatGPT" if "Logged in using ChatGPT" in status else "unexpected"
        check(codex_auth[name] == "ChatGPT", f"{name} Codex is not logged in with ChatGPT", failures)
    versions = {
        "omc_cli": run([clis["omc"], "--version"]),
        "omc_package": str(package_info.get("version")),
        "omc_plugin_registry": str(plugin.get("version")),
        "omc_plugin_manifest": str(manifest.get("version")),
        "codex_npm": run([str(npm_codex), "--version"]),
        "codex_worker": run([str(worker_target), "--version"]),
        "tmux": run([clis["tmux"], "-V"]),
    }
    # Claude Code auto-updates; its version is reported as evidence but never locked.
    claude_client = run([clis["claude"], "--version"])
    locked = {
        "schema_version": 2,
        "platform": sys.platform,
        "versions": versions,
        "config": {"lead_model": lead_model, "worker_model": config.get("model"),
                   "lead_effort_default": "high", "worker_effort_default": "medium",
                   "worker_profile_efforts": profile_efforts,
                   "direct_codex_model": direct_config.get("model"),
                   "worktree_mode": config.get("worktree"), "worker_provider": config.get("agent"),
                   "autopilot": config.get("autopilot"), "roles": config.get("roles")},
        "integrity": integrity,
        "paths": {"omc_package": str(package), "omc_plugin": str(plugin_path),
                  "codex_npm": str(npm_codex), "worker_wrapper": str(wrapper),
                  "codex_worker": str(worker_target)},
    }
    return {"lock_values": locked, "auth": auth, "codex_auth": codex_auth, "claude_client": claude_client,
            "config_paths": config["paths"], "project": str(project), "worker_isolation": worker_isolation,
            "worker_safeguards": {"sandbox": "workspace-write", "approval": "automatic-review",
                                  "bypass_removed": "--dangerously-bypass-approvals-and-sandbox" not in args}}, failures


def differences(expected: Any, actual: Any, prefix: str = "") -> list[str]:
    if isinstance(expected, dict) and isinstance(actual, dict):
        result: list[str] = []
        for key in sorted(expected.keys() | actual.keys()):
            result.extend(differences(expected.get(key), actual.get(key), f"{prefix}.{key}".lstrip(".")))
        return result
    return [] if expected == actual else [f"{prefix}: locked={expected!r}, observed={actual!r}"]


def runtime_differences(saved: dict, observed: dict) -> tuple[list[str], list[str]]:
    """Release labels are evidence; inspect_runtime probes actual CLI compatibility.

    Keep managed hashes, worker configuration and paths strict, including immutable Mac worker
    bytes. Never rewrite the saved lock just because an external updater ran.
    """
    expected = {**saved, "versions": dict(saved.get("versions", {})), "config": dict(saved.get("config", {}))}
    notices = []
    # Lead selection is a user preference, not a worker/integrity invariant.
    # Keep it visible while allowing temporary quota-driven model switches.
    if "lead_model" in observed.get("config", {}):
        actual = observed["config"]["lead_model"]
        selected_lead_model({"model": actual}, {})
        before = expected["config"].get("lead_model")
        if before != actual:
            notices.append(f"config.lead_model: locked={before!r}, selected={actual!r}; user-selected Claude lead")
        expected["config"]["lead_model"] = actual
    if "direct_codex_model" in observed.get("config", {}):
        actual = observed["config"]["direct_codex_model"]
        before = expected["config"].get("direct_codex_model")
        if before != actual:
            notices.append(f"config.direct_codex_model: locked={before!r}, observed={actual!r}; personal Codex default, OMC worker route checked separately")
        expected["config"]["direct_codex_model"] = actual
    for key in ("codex_npm", "codex_worker"):
        actual = observed.get("versions", {}).get(key)
        if not isinstance(actual, str) or not re.fullmatch(r"codex-cli \d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", actual):
            return [f"versions.{key}: Codex client version could not be identified"], notices
        before = expected["versions"].get(key)
        if before != actual:
            notices.append(f"versions.{key}: locked={before!r}, observed={actual!r}; client update, compatibility checked separately")
        expected["versions"][key] = actual
    return differences(expected, observed), notices


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Quick check performs no model requests, updates, or worker launches. Run in the
project's configured interactive shell so its PATH and project overrides are checked.
Exit codes: 0 healthy, 1 drift/failed check, 2 invalid invocation or inspection error.
The Claude Code client auto-updates and is not locked (reported under --json only);
Codex client version changes are advisory: worker CLI capabilities and safeguards
are checked directly. Normal checks never rewrite the lock. Managed OMC versions,
worker configuration, paths, and integrity (including pinned Mac worker bytes) stay exact.
The Claude lead model follows your settings or ANTHROPIC_MODEL; changes are notices.
Your personal Codex default is a notice; OMC worker model and safeguards remain strict.
Run this check before new sessions; never use it to veto continuation or cleanup.

Deliberate lock review/update (never automatic):
  omc-check --show-lock
  omc-check --propose-lock --omc-version 5.4.0 > /tmp/omc-lock.candidate.json
  diff -u ~/.config/claude-omc/runtime-lock.json /tmp/omc-lock.candidate.json
  omc-check --accept-lock /tmp/omc-lock.candidate.json --omc-version 5.4.0

--accept-lock validates the reviewed candidate against the current installation;
it changes only the lock. Install/upgrade CLIs and plugins separately. A passing
quick check does not certify code integration, recovery, or model availability.
""")
    parser.add_argument("--lock", type=Path, default=DEFAULT_LOCK)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--json", action="store_true", help="print allowlisted evidence and failures as JSON")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--show-lock", action="store_true", help="print the saved lock without probing")
    action.add_argument("--propose-lock", action="store_true", help="print a candidate; does not modify the saved lock")
    action.add_argument("--accept-lock", type=Path, help="explicitly accept a reviewed candidate matching the live runtime")
    parser.add_argument("--omc-version", help="explicit version required when proposing or accepting a lock")
    options = parser.parse_args()
    if (options.propose_lock or options.accept_lock) and not options.omc_version:
        parser.error("lock proposal/acceptance requires --omc-version VERSION")
    try:
        if RELEASE_MARKER.exists() or RELEASE_MARKER.is_symlink():
            marker = read_object(RELEASE_MARKER)
            nonce = marker.get("nonce")
            if not isinstance(nonce, str) or not nonce or os.environ.get("OMC_RELEASE_TRANSACTION") != nonce:
                raise RuntimeError("OMC release transaction is in progress; wait for activation or rollback to finish")
        if options.show_lock:
            print(json.dumps(read_object(options.lock), indent=2, sort_keys=True))
            return 0
        project = options.project.expanduser().resolve(strict=True)
        os.chdir(project)
        facts, failures = inspect_runtime(project)
        observed = facts["lock_values"]
        notices: list[str] = []
        if options.propose_lock or options.accept_lock:
            pin = options.omc_version
        else:
            saved = read_object(options.lock)
            # Legacy locks pinned the Claude Code client; ignore it rather than fail forever.
            if isinstance(saved.get("versions"), dict):
                saved["versions"].pop("claude", None)
            pin = saved.get("omc_version")
            check(isinstance(pin, str) and bool(pin), "Lock has no explicit OMC version", failures)
        for key, value in observed["versions"].items():
            if key.startswith("omc_"):
                check(value == pin, f"{key}={value} differs from pinned OMC {pin}", failures)
        observed["omc_version"] = pin
        if options.accept_lock:
            failures.extend(differences(read_object(options.accept_lock), observed))
        elif not options.propose_lock:
            drift, notices = runtime_differences(saved, observed)
            failures.extend(drift)
        if options.propose_lock and not failures:
            print(json.dumps(observed, indent=2, sort_keys=True))
        elif options.accept_lock and not failures:
            options.lock.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile("w", dir=options.lock.parent, delete=False) as handle:
                json.dump(observed, handle, indent=2, sort_keys=True)
                handle.write("\n")
                temporary = Path(handle.name)
            temporary.replace(options.lock)
            print(f"Accepted reviewed runtime lock: {options.lock}")
        elif options.json:
            print(json.dumps({"ok": not failures, "failures": failures, "notices": notices, **facts}, indent=2, sort_keys=True))
        else:
            for item in notices:
                print(f"NOTICE {item}", file=sys.stderr)
            for item in failures:
                print(f"FAIL {item}", file=sys.stderr)
            if not failures:
                versions = observed["versions"]
                print(f"PASS OMC {pin} CLI/plugin; Max; Fable lead; Astra workers; {observed['config']['worktree_mode']} worktrees")
                print(f"PASS npm {versions['codex_npm']}; worker {versions['codex_worker']}; sandboxed automatic review; wrapper intact")
                print("PASS effective worker prompt: no automatic skills catalog; no enabled MCP servers")
                print(f"Lock: {options.lock} | Project: {project}")
        return 1 if failures else 0
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
        # Never include command output, settings contents, or auth data in errors.
        message = str(error) if isinstance(error, (RuntimeError, FileNotFoundError)) else "invalid local inspection data"
        if options.json:
            print(json.dumps({"ok": False, "failures": [message]}, indent=2))
        else:
            print(f"{'FAIL' if isinstance(error, CheckFailure) else 'ERROR'} {message}", file=sys.stderr)
        return 1 if isinstance(error, CheckFailure) else 2


if __name__ == "__main__":
    raise SystemExit(main())
