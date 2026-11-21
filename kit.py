#!/usr/bin/env python3
"""Verify, plan, restore, and roll back a pinned OMC installation on macOS or Linux."""
from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import platform
import re
import runpy
import shlex
import shutil
import subprocess
import sys
import tarfile
import tomllib
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "runtime"))
import release_manager as release
import storage
from python_runtime import pinned_interpreters, select_python

BEGIN = "<!-- amo-omc-kit:begin -->"
END = "<!-- amo-omc-kit:end -->"
MAC_INTERACTIVE_CODEX = (
    "/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
    "/Applications/Codex.app/Contents/Resources/codex-cli/bin/codex",
    "/Applications/ChatGPT.app/Contents/Resources/codex",
    "/Applications/Codex.app/Contents/Resources/codex",
)


def read_json(path: Path, default: dict[str, Any] | None = None) -> dict[str, Any]:
    if not path.exists() and default is not None:
        return copy.deepcopy(default)
    return release.object_at(path)


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Replace only recipe-owned keys, preserving unrelated configuration."""
    result = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def merge_settings(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    result = deep_merge(base, {k: v for k, v in patch.items() if k != "hooks" and not (k == "model" and "model" in base)})
    hooks = copy.deepcopy(base.get("hooks", {}))
    markers = ("# omc-native-session", "# omc-runtime-lock-gate", "# omc-entry-policy")
    for event, additions in patch.get("hooks", {}).items():
        retained = []
        for group in hooks.get(event, []):
            items = [h for h in group.get("hooks", []) if not h.get("command", "").startswith(markers)]
            if items:
                retained.append({**group, "hooks": items})
        hooks[event] = retained + copy.deepcopy(additions)
    result["hooks"] = hooks
    return result


def installation_lead_model(project: Path) -> str:
    # The reviewed lock must describe the selection preserved by this install,
    # including project overrides, rather than reinstalling the default pin.
    checker = runpy.run_path(str(ROOT / "runtime/omc-check.py"))
    settings = checker["merged_settings"](project)
    return checker["selected_lead_model"](settings, checker["effective_settings_env"](settings, dict(os.environ)))


def installation_direct_codex_model(home: Path) -> str | None:
    # OMC workers override this personal default. Keep the reviewed install
    # candidate equal to the observed value so advisory drift does not veto it.
    return tomllib.loads((home / ".codex/config.toml").read_text()).get("model")


def merge_instructions(existing: str, block: str) -> str:
    replacement = f"{BEGIN}\n{block.strip()}\n{END}\n"
    if BEGIN in existing or END in existing:
        if existing.count(BEGIN) != 1 or existing.count(END) != 1 or existing.index(END) < existing.index(BEGIN):
            raise ValueError("Malformed existing OMC kit instruction markers")
        start, end = existing.index(BEGIN), existing.index(END) + len(END)
        return existing[:start] + replacement.rstrip() + existing[end:]
    title = "# oh-my-claudecode: Claude orchestrates, Codex codes"
    if title in existing:
        start = existing.index(title)
        next_heading = existing.find("\n# ", start + len(title))
        end = len(existing) if next_heading < 0 else next_heading + 1
        return existing[:start] + replacement + "\n" + existing[end:]
    return replacement + "\n" + existing


def claude_global_instructions() -> str:
    """Return the managed block for ~/.claude/CLAUDE.md, which every Claude session loads.

    Only the activation boundary belongs there. The charter and the authorized-session
    policy apply inside OMC sessions: omc-launched leads receive them through
    --append-system-prompt (build_candidate writes them into coordinator.txt), and an
    in-session OMC entry follows the pointer to the charter file.
    """
    coordinator = (ROOT / "config/coordinator.md").read_text()
    heading = "# Authorized OMC sessions"
    if coordinator.count(heading) != 1:
        raise ValueError("config/coordinator.md must contain exactly one Authorized OMC sessions section")
    boundary = coordinator[:coordinator.index(heading)].rstrip()
    charter = ROOT / "workflow/OPERATING_CHARTER.md"
    return (f"{boundary}\n\nWhen OMC is authorized in this session, read `{charter}` and the "
            f"Authorized OMC sessions section of `{ROOT / 'config/coordinator.md'}` before acting; "
            "they govern the session. Sessions launched by `omc` already carry both in their system prompt.\n")


def verify() -> dict[str, Any]:
    """Check every saved file and archive against the versioned checksum index."""
    checksums = read_json(ROOT / "checksums.json")
    for name, expected in checksums.items():
        path = ROOT / release.relative_path(name)
        if release.file_state(path)["sha256"] != expected:
            raise ValueError(f"Bundle content changed: {name}")
    manifest = read_json(ROOT / "manifest.json")
    for archive in manifest["archives"].values():
        if release.file_state(ROOT / archive["file"])["sha256"] != archive["sha256"]:
            raise ValueError("Vendor archive differs from its captured version")
    return {"ok": True, "version": manifest["version"], "filesVerified": len(checksums),
            "contentDigest": release.sha256(release.encoded(checksums))}


def unpack_payload(archive: Path, destination: Path, expected: dict[str, Any], needed: set[str] | None = None) -> None:
    """Extract only the exact indexed regular files; reject links, traversal, extras, or missing entries."""
    seen: set[str] = set()
    with tarfile.open(archive, "r:gz") as handle:
        for member in handle:
            relative = release.relative_path(member.name)
            if not member.isfile() or member.name not in expected or member.name in seen:
                raise ValueError(f"Unexpected archive entry: {member.name}")
            if member.size > 32 * 1024 * 1024:
                raise ValueError("Archive member exceeds runtime file size ceiling")
            stream = handle.extractfile(member)
            if stream is None:
                raise ValueError("Missing archive payload")
            data = stream.read()
            record = expected[member.name]
            if release.sha256(data) != record["sha256"] or member.mode != record["mode"]:
                raise ValueError(f"Archive file integrity mismatch: {member.name}")
            seen.add(member.name)
            if needed is not None and member.name not in needed:
                continue
            path = destination / relative
            release.no_symlinks(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(record["mode"])
            seen.add(member.name)
    if seen != set(expected):
        raise ValueError("Archive is missing indexed runtime files")


def run(argv: list[str], cwd: Path | None = None) -> str:
    result = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=45,
                            env={**os.environ, "PATH": str(Path.home() / ".local/bin") + os.pathsep + os.environ.get("PATH", "")})
    if result.returncode:
        raise ValueError(f"{Path(argv[0]).name} check failed (exit {result.returncode})")
    return result.stdout.strip()


def stage_vendor_runtime(archive: Path, payload: Path, installed: Path, records: dict[str, Any],
                         queue_pins: dict[str, str]) -> set[str]:
    """Verify the captured archive, then stage only missing or changed installed bytes."""
    needed = {name for name, record in records.items()
              if release.file_state(installed / release.relative_path(name)) != {"exists": True, **record,
                                                         "sha256": queue_pins.get(name, record["sha256"])}}
    patch_queue = bool(needed.intersection(queue_pins))
    unpack_payload(archive, payload, records, needed.union(queue_pins) if patch_queue else needed)
    if patch_queue:
        # Both compiled entry points come from the verified original archive. The
        # reviewed post-patch digests are also the expected live integrity pins.
        run(["patch", "-f", "-s", "-p1", "-i", str(ROOT / "runtime/codex-queue-model.patch")], cwd=payload)
        for name, checksum in queue_pins.items():
            if release.sha256((payload / name).read_bytes()) != checksum:
                raise ValueError(f"Patched native Codex queue differs from the reviewed pin: {name}")
    return needed


MAC_BUNDLE_MAIN = "CodexCLI.app/Contents/MacOS/codex"
MAC_BUNDLE_EXECUTABLES = {"bin/codex", "bin/codex-code-mode-host", "bin/codex-exec-server", "codex-path/rg"}
MAC_BUNDLE_METADATA = {"CodexCLI.app/Contents/Info.plist", "CodexCLI.app/Contents/CodeResources",
                       "CodexCLI.app/Contents/_CodeSignature/CodeResources", "CodexCLI.app/Contents/embedded.provisionprofile",
                       "codex-package.json"}


def mac_worker(home: Path, pinned: dict[str, Any], *, capture: bool = False,
               source: Path | None = None) -> Path:
    """Resolve or capture reviewed Mac worker bytes, preserving the signed app layout."""
    expected = pinned["integrity"]["codex_worker_sha256"]
    companions = pinned["integrity"]["codex_worker_companions_sha256"]
    if not isinstance(expected, str) or not release.SHA256.fullmatch(expected):
        raise ValueError("Invalid Mac worker SHA256 pin")
    if set(companions) == {"codex-code-mode-host"}:
        main = "codex"
        executables = {main, "codex-code-mode-host"}
        source_root = source.parent if source else Path("/Applications/ChatGPT.app/Contents/Resources")
    elif set(companions) == MAC_BUNDLE_EXECUTABLES | MAC_BUNDLE_METADATA:
        main = MAC_BUNDLE_MAIN
        executables = MAC_BUNDLE_EXECUTABLES | {main}
        source_root = source.parents[3] if source else Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli")
    else:
        raise ValueError("Mac worker requires its complete reviewed companion set")
    if source and main == MAC_BUNDLE_MAIN and source != source_root / main:
        raise ValueError("Mac worker source must match the reviewed binary layout")
    cache = home / ".local/share/omc-runtime-kit/workers" / expected
    pending = []
    for name, checksum in {main: expected, **companions}.items():
        if not isinstance(checksum, str) or not release.SHA256.fullmatch(checksum):
            raise ValueError("Invalid Mac worker companion SHA256 pin")
        destination = cache / name
        release.no_symlinks(destination)
        candidate = destination if destination.exists() else (source if source and name == main else source_root / name)
        release.no_symlinks(candidate)
        data = candidate.read_bytes()
        if release.sha256(data) != checksum:
            raise ValueError(f"Mac worker bytes differ from the reviewed pin: {candidate}")
        if name in executables and not os.access(candidate, os.X_OK):
            raise ValueError(f"Mac worker is not executable: {candidate}")
        pending.append((destination, candidate, data, 0o555 if name in executables else 0o444))
    if capture:
        for destination, candidate, data, mode in pending:
            if candidate != destination:
                release.atomic_file(destination, data, mode)
        return cache / main
    return pending[0][1]


def context(python_override: str | None = None) -> dict[str, Any]:
    """Require managed pins; observe mutable clients without installing or downgrading them."""
    target = f"{sys.platform}-{platform.machine()}"
    if target not in ("darwin-arm64", "linux-x86_64"):
        raise ValueError(f"Unsupported runtime platform: {target}")
    layout = release.production_layout()
    pinned = read_json(ROOT / "config/pinned-runtime.json")
    direct_binary = Path("/Applications/ChatGPT.app/Contents/Resources/codex")
    binary = direct_binary
    if sys.platform == "linux":
        linux = pinned.pop("platforms")[target]
        pinned["versions"].update(linux["versions"])
        pinned["integrity"]["omc_entry_sha256"] = linux["omc_entry_sha256"]
        pinned["integrity"].pop("process_helper_sha256", None)
        pinned["integrity"].pop("codex_worker_sha256", None)
        pinned["integrity"].pop("codex_worker_companions_sha256", None)
        import linux_worker
        direct_binary = layout.npm.parent / "@openai/codex/bin/codex.js"
        binary = linux_worker.selected(layout.home, direct_binary)
        saved_legacy = layout.home / ".local/bin/omc-legacy"
        entry = str(saved_legacy) if saved_legacy.exists() else shutil.which("omc")
        if not entry or release.sha256(Path(entry).read_bytes()) != linux["omc_entry_sha256"]:
            raise ValueError("Linux OMC launcher differs from the reviewed root-compatible launcher")
    if sys.platform == "darwin":
        binary = mac_worker(layout.home, pinned)
    node = shutil.which("node")
    if not node:
        raise ValueError("Node.js is required")
    probes = {"claude": ["claude", "--version"], "codex_worker": [str(binary), "--version"],
              "codex_npm": [str(layout.npm.parent / "@openai/codex/bin/codex.js"), "--version"],
              "tmux": ["tmux", "-V"], "omc_cli": [node, str(layout.npm / 'bridge/cli.cjs'), "--version"]}
    for key, command in probes.items():
        observed = run(command)
        if key == "claude":
            if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)? \(Claude Code\)", observed):
                raise ValueError("Claude client version could not be identified")
            # Claude Code auto-updates: require a working client, never lock its version.
            pinned["versions"].pop(key, None)
        elif key == "codex_npm" or (key == "codex_worker" and sys.platform == "linux"):
            if not re.fullmatch(r"codex-cli \d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", observed):
                raise ValueError(f"Codex client version could not be identified: {key}")
            # Activation probes actual CLI capabilities and safeguards. Mutable
            # client updates must not require daily kit releases or downgrades.
            # The Mac worker remains hash/version pinned.
            pinned["versions"][key] = observed
        elif observed != pinned["versions"][key]:
            raise ValueError(f"Version mismatch: {key}; restore the pinned base client before installing this kit")
    # Reinstalls keep the interpreters the installed launcher and process helper
    # already run; the invoking shell's python3 (pyenv, a project venv) is only a
    # fallback. Switching interpreters is explicit: --python.
    invoking = [getattr(sys, '_base_executable', sys.executable), sys.executable, shutil.which("python3")]
    launcher_pin = pinned_interpreters(layout.home / ".local/bin/omc")
    ps_pin = pinned_interpreters(layout.home / ".local/omc-worker-bin/ps")
    python = select_python([python_override]) if python_override else select_python([*launcher_pin, *invoking, *ps_pin])
    ps_python = (select_python([*([python_override] if python_override else []), *ps_pin, *launcher_pin, *invoking], psutil=True)
                 if sys.platform == 'darwin' else None)
    # Multicall shims (e.g. Volta) dispatch by argv[0]; resolving node to the
    # underlying volta-shim changes the command and fails before inspection.
    return {"layout": layout, "pinned": pinned, "node": str(Path(node).absolute()),
            "legacyEntry": entry if sys.platform == "linux" else None,
            "python": python, "psPython": ps_python, "binary": str(binary), "directBinary": str(direct_binary),
            "directBinaries": MAC_INTERACTIVE_CODEX if sys.platform == "darwin" else (str(direct_binary),)}


def launcher_entry(python: str, home: Path) -> str:
    """Shell entry for ~/.local/bin/omc that runs the active candidate's frozen launcher.

    build_candidate.py freezes this source into <candidate>/kit, so edits to the checkout reach
    an installation only through a rebuild. Candidates built before snapshots existed (the
    active one during a first rollout or a rollback) use the checkout's launcher, as before.
    """
    python, manifest = shlex.quote(python), shlex.quote(str(home / ".local/share/omc-pair/candidate.json"))
    return ("#!/bin/sh\n"
            f"root=$({python} -c 'import json,sys; print(json.load(open(sys.argv[1]))[\"root\"])' {manifest} 2>/dev/null)\n"
            'if [ -n "$root" ] && [ -f "$root/kit/workflow/launcher.py" ]; then\n'
            f'  exec {python} "$root/kit/workflow/launcher.py" "$@"\n'
            "fi\n"
            f"exec {python} {shlex.quote(str(ROOT / 'workflow/launcher.py'))} \"$@\"\n")


def render(name: str, ctx: dict[str, Any], helper: Path) -> bytes:
    text = (ROOT / "runtime" / name).read_text()
    values = {"PYTHON": ctx["python"], "NODE": ctx["node"], "PS_PYTHON": ctx["psPython"] or ctx["python"],
              "CODEX_BINARY": ctx["binary"], "DIRECT_CODEX_BINARY": ctx["directBinary"], "WORKER_HELPER": str(helper)}
    if name.endswith(".sh"):
        text = text.replace("@@DIRECT_CODEX_CANDIDATES@@", shlex.join(ctx.get("directBinaries", (ctx["directBinary"],))))
        for key, value in values.items():
            text = text.replace(f"@@{key}@@", shlex.quote(value))
    else:
        text = text.replace("#!@@PYTHON@@", "#!" + values["PYTHON"])
        for key, value in values.items():
            text = text.replace(f'Path("@@{key}@@")', f"Path({value!r})")
    if re.search(r"@@[A-Z_]+@@", text):
        raise ValueError(f"Unrendered runtime parameter: {name}")
    return text.encode()


def prepare(project: Path, python_override: str | None = None) -> tuple[release.ReleaseManager, dict[str, Any]]:
    storage.canonical_source(Path.home(), ROOT, register=True)
    verified = verify()
    ctx = context(python_override)
    layout = ctx["layout"]
    if sys.platform == "darwin":
        ctx["binary"] = str(mac_worker(layout.home, ctx["pinned"], capture=True))
    manifest = read_json(ROOT / "manifest.json")
    base = layout.home / ".local/share/omc-runtime-kit"
    cache = base / "releases" / f"{manifest['version']}-{verified['contentDigest'][:16]}"
    helper = cache / "worker_profiles.py"
    release.no_symlinks(cache)
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    content = render("worker_profiles.py", ctx, helper)
    if helper.exists() and helper.read_bytes() != content:
        raise ValueError("Immutable runtime cache differs; refusing to overwrite it")
    if not helper.exists():
        release.atomic_file(helper, content, 0o600)
    observer_source = (ROOT / "runtime/observer_session.py").read_bytes()
    observer_module = cache / "observer_session.py"
    if observer_module.exists() and observer_module.read_bytes() != observer_source:
        raise ValueError("Immutable observer helper cache differs")
    if not observer_module.exists():
        release.atomic_file(observer_module, observer_source, 0o600)
    entry_policy = cache / "entry_policy.py"
    entry_content = (ROOT / "runtime/entry_policy.py").read_bytes()
    if entry_policy.exists() and entry_policy.read_bytes() != entry_content:
        raise ValueError("Immutable entry policy cache differs")
    if not entry_policy.exists():
        release.atomic_file(entry_policy, entry_content, 0o600)
    stage = base / "transactions" / uuid4().hex
    stage.mkdir(parents=True, mode=0o700)
    payload = stage / "payload"
    payload.mkdir(mode=0o700)
    files = read_json(ROOT / "vendor/files.json")
    artifacts: list[dict[str, Any]] = []
    for target in ("npm", "plugin"):
        queue_pins = {name: ctx["pinned"]["integrity"]["omc_runtime_sha256"][f"{target}/{name}"]
                      for name in ("bridge/cli.cjs", "dist/team/codex-queue.js")}
        installed = layout.npm if target == "npm" else layout.plugin
        needed = stage_vendor_runtime(ROOT / manifest["archives"][target]["file"], payload / target,
                                      installed, files[target], queue_pins)
        for relative, record in files[target].items():
            item = {"source": f"payload/{target}/{relative}", "target": target, "path": relative, "mode": record["mode"]}
            if relative in needed:
                artifacts.append(item)

    def add(name: str, target: str, data: bytes, mode: int) -> Path:
        path = payload / name
        release.atomic_file(path, data, mode)
        artifacts.append({"source": str(path.relative_to(stage)), "target": target, "mode": mode})
        return path

    wrapper = add("codex", "codex-wrapper", render("codex.sh", ctx, helper), 0o755)
    add("omc-check", "omc-check", render("omc-check.py", ctx, helper), 0o755)
    ps = add("ps", "process-helper", render("ps.sh", ctx, helper), 0o755) if sys.platform == "darwin" else None
    settings_patch = read_json(ROOT / "config/claude-settings.json")
    for groups in settings_patch["hooks"].values():
        for group in groups:
            for hook in group["hooks"]:
                hook["command"] = hook["command"].replace("@@ENTRY_POLICY_COMMAND@@", shlex.join([ctx["python"], str(entry_policy)]))
    settings = merge_settings(read_json(layout.home / ".claude/settings.json", {}), settings_patch)
    add("settings.json", "claude-settings", release.encoded(settings), 0o600)
    config_path = layout.home / ".config/claude-omc/config.jsonc"
    parser = "const fs=require('fs'),{parse}=require('jsonc-parser');const errors=[];const value=parse(fs.readFileSync(process.argv[1],'utf8'),errors);if(errors.length)process.exit(2);console.log(JSON.stringify(value));"
    routing = json.loads(run([ctx["node"], "-e", parser, str(config_path)], cwd=layout.npm)) if config_path.exists() else {}
    if not isinstance(routing, dict):
        raise ValueError("OMC routing configuration must be an object")
    add("routing.jsonc", "routing-config", release.encoded(deep_merge(routing, read_json(ROOT / "config/omc-routing.json"))), 0o600)
    instructions = layout.home / ".claude/CLAUDE.md"
    add("CLAUDE.md", "claude-instructions", merge_instructions(instructions.read_text() if instructions.exists() else "", claude_global_instructions()).encode(), 0o644)
    codex_instructions = layout.home / ".codex/AGENTS.md"
    add("AGENTS.md", "codex-instructions", merge_instructions(codex_instructions.read_text() if codex_instructions.exists() else "", (ROOT / "config/codex-boundary.md").read_text()).encode(), 0o644)
    launcher = None
    if (ROOT / "workflow/launcher.py").is_file():
        command = launcher_entry(ctx["python"], layout.home)
        if sys.platform == "linux":
            add("omc-legacy", "omc-legacy-launcher", Path(ctx["legacyEntry"]).read_bytes(), 0o755)
        launcher = add("omc", "omc-launcher", command.encode(), 0o755)
        # omc-pair is a legacy name: route through the installed omc entry, not a second launcher copy.
        alias = "#!/bin/sh\nexec " + shlex.quote(str(layout.home / ".local/bin/omc")) + ' "$@"\n'
        add("omc-pair", "omc-pair-alias", alias.encode(), 0o755)
    profiles = {}
    for name in release.PROFILE_NAMES:
        path = add(name + ".config.toml", "profile:" + name, (ROOT / "config" / (name + ".config.toml")).read_bytes(), 0o600)
        profiles[name] = release.sha256(path.read_bytes())
    expected = {"schema_version": 2, "platform": sys.platform, "versions": ctx["pinned"]["versions"],
                "config": ctx["pinned"]["config"], "omc_version": manifest["omcVersion"],
                "integrity": copy.deepcopy(ctx["pinned"]["integrity"]),
                "paths": {"omc_package": str(layout.npm), "omc_plugin": str(layout.plugin),
                          "codex_npm": str(layout.npm.parent / "@openai/codex/bin/codex.js"),
                          "worker_wrapper": str(layout.home / ".local/bin/codex"), "codex_worker": ctx["binary"]}}
    if launcher is not None:
        expected["integrity"]["omc_entry_sha256"] = release.sha256(launcher.read_bytes())
        if sys.platform == "linux":
            expected["integrity"]["legacy_omc_entry_sha256"] = release.sha256(Path(ctx["legacyEntry"]).read_bytes())
    expected["config"]["lead_model"] = installation_lead_model(project)
    expected["config"]["direct_codex_model"] = installation_direct_codex_model(layout.home)
    expected["integrity"]["entry_policy_sha256"] = release.sha256(entry_content)
    expected["integrity"]["observer_session_sha256"] = release.sha256(observer_source)
    expected["integrity"].update(worker_wrapper_sha256=release.sha256(wrapper.read_bytes()),
        worker_profile_helper_sha256=release.sha256(content), worker_profiles_sha256=profiles)
    if ps is not None:
        expected["integrity"]["process_helper_sha256"] = release.sha256(ps.read_bytes())
    add("runtime-lock.json", "runtime-lock", release.encoded(expected), 0o600)
    release.atomic_file(payload / "worker_profiles.py", content, 0o600)
    release.atomic_file(payload / "observer_session.py", observer_source, 0o600)
    recipe = {"schemaVersion": 1, "releaseId": "amo-omc-kit-" + manifest["version"].replace(".", "_"), "omcVersion": manifest["omcVersion"],
              "artifacts": artifacts, "assets": ["payload/worker_profiles.py", "payload/observer_session.py"]}
    release.atomic_file(stage / "release-manifest.json", release.encoded(recipe), 0o600)
    manager = release.ReleaseManager(stage)
    plan = manager.prepare(stage / "release-manifest.json", project)
    return manager, plan


def strip_version_manager_path(env: dict[str, str]) -> None:
    """Remove interpreter bin directories that `pyenv exec` prepends to PATH, in place.

    Installation checks must see the caller's shell PATH. A pyenv shim running this file puts
    $PYENV_ROOT/versions/<v>/bin first, exposing that version's tools (e.g. a pip-installed
    codex) ahead of the managed wrappers. Shells reach pyenv through shims, never these dirs.
    """
    root = env.get("PYENV_ROOT")
    if root:
        versions = str(Path(root) / "versions") + os.sep
        env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep) if not p.startswith(versions))


def main() -> int:
    strip_version_manager_path(os.environ)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("verify", "doctor", "plan", "install", "rollback", "retention", "restore-archive"))
    parser.add_argument("--project", type=Path, default=Path.home())
    parser.add_argument("--transaction", type=Path)
    parser.add_argument("--apply", action="store_true", help="Apply the reference-aware retention plan; default is inspection only")
    parser.add_argument("--python", help="Deliberately switch the pinned OMC interpreter; default keeps the installed launcher's")
    parser.add_argument("--archive-id", help="Indexed archive to restore to its original path without activation")
    args = parser.parse_args()
    try:
        verified = verify()
        if args.operation == "verify":
            result = verified
        elif args.operation == "retention":
            result = storage.maintain(Path.home(), ROOT, apply=args.apply)
        elif args.operation == "restore-archive":
            result = storage.restore(Path.home(), args.archive_id or "")
        elif args.operation == "doctor":
            ctx = context()
            result = {**verified, "runtime": json.loads(run([str(ctx["layout"].checker), "--project", str(args.project), "--json"])),
                      "knownIssues": read_json(ROOT / "manifest.json")["knownIssues"]}
        elif args.operation == "rollback":
            if not args.transaction:
                raise ValueError("rollback requires the transaction path printed by install")
            with storage.storage_lock(Path.home()):
                manager = release.ReleaseManager(args.transaction.resolve())
                plan = manager.plan()
                result = manager.rollback(plan["planDigest"])
            result["retention"] = storage.maintain(Path.home(), ROOT, apply=True)
        else:
            with storage.storage_lock(Path.home()):
                manager, plan = prepare(args.project.resolve(strict=True), args.python)
                result = {"transaction": str(manager.root), "planDigest": plan["planDigest"], "files": len(plan["files"])}
                if args.operation == "plan":
                    result["plan"] = plan
                else:
                    result["activation"] = manager.activate(plan["planDigest"])
            if args.operation == "install":
                result["retention"] = storage.maintain(Path.home(), ROOT, apply=True)
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps({"ok": False, "error": str(error)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
