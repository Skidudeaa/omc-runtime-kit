#!/usr/bin/env python3
"""Verify, plan, restore, and roll back a pinned OMC installation on macOS."""
from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
from typing import Any
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "runtime"))
import release_manager as release

BEGIN = "<!-- amo-omc-kit:begin -->"
END = "<!-- amo-omc-kit:end -->"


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
    result = deep_merge(base, {k: v for k, v in patch.items() if k != "hooks"})
    hooks = copy.deepcopy(base.get("hooks", {}))
    markers = ("# omc-native-session", "# omc-runtime-lock-gate")
    for event, additions in patch.get("hooks", {}).items():
        retained = []
        for group in hooks.get(event, []):
            items = [h for h in group.get("hooks", []) if not h.get("command", "").startswith(markers)]
            if items:
                retained.append({**group, "hooks": items})
        hooks[event] = retained + copy.deepcopy(additions)
    result["hooks"] = hooks
    return result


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


def unpack_payload(archive: Path, destination: Path, expected: dict[str, Any]) -> None:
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


def context() -> dict[str, Any]:
    """Require the already-installed, pinned base stack; never install clients or change authentication."""
    if sys.platform != "darwin" or platform.machine() != "arm64":
        raise ValueError("This v1 recovery kit supports Apple Silicon macOS only")
    layout = release.production_layout()
    pinned = read_json(ROOT / "config/pinned-runtime.json")
    binary = Path("/Applications/ChatGPT.app/Contents/Resources/codex")
    node = shutil.which("node")
    if not node:
        raise ValueError("Node.js is required")
    probes = {"claude": ["claude", "--version"], "codex_worker": [str(binary), "--version"],
              "codex_npm": [str(layout.npm.parent / "@openai/codex/bin/codex.js"), "--version"],
              "tmux": ["tmux", "-V"], "omc_cli": ["omc", "--version"]}
    for key, command in probes.items():
        observed = run(command)
        if key == "claude":
            if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)? \(Claude Code\)", observed):
                raise ValueError("Claude client version could not be identified")
            # Capture the current client in the exact restore transaction without
            # requiring users to downgrade an automatically updated Claude client.
            pinned["versions"][key] = observed
        elif observed != pinned["versions"][key]:
            raise ValueError(f"Version mismatch: {key}; restore the pinned base client before installing this kit")
    candidates = [sys.executable, shutil.which("python3")]
    shim = layout.home / ".local/omc-worker-bin/ps"
    if shim.is_file():
        for line in shim.read_text().splitlines():
            words = shlex.split(line) if line.strip().startswith("exec ") else []
            if len(words) > 1 and Path(words[1]).is_absolute() and "python" in Path(words[1]).name:
                candidates.append(words[1])
    ps_python = None
    for candidate in dict.fromkeys(candidates):
        if not candidate:
            continue
        probe = subprocess.run([candidate, "-c", "import psutil; print(psutil.__version__)"], capture_output=True, text=True, timeout=10)
        if probe.returncode == 0:
            ps_python = candidate
            break
    if ps_python is None:
        raise ValueError("A Python interpreter with psutil is required for sandboxed process identity")
    return {"layout": layout, "pinned": pinned, "node": str(Path(node).resolve()),
            "python": str(Path(sys.executable).resolve()), "psPython": ps_python, "binary": str(binary)}


def render(name: str, ctx: dict[str, Any], helper: Path) -> bytes:
    text = (ROOT / "runtime" / name).read_text()
    values = {"PYTHON": ctx["python"], "NODE": ctx["node"], "PS_PYTHON": ctx["psPython"],
              "CODEX_BINARY": ctx["binary"], "WORKER_HELPER": str(helper)}
    if name.endswith(".sh"):
        for key, value in values.items():
            text = text.replace(f"@@{key}@@", shlex.quote(value))
    else:
        text = text.replace("#!@@PYTHON@@", "#!" + values["PYTHON"])
        for key, value in values.items():
            text = text.replace(f'Path("@@{key}@@")', f"Path({value!r})")
    if re.search(r"@@[A-Z_]+@@", text):
        raise ValueError(f"Unrendered runtime parameter: {name}")
    return text.encode()


def prepare(project: Path) -> tuple[release.ReleaseManager, dict[str, Any]]:
    verified = verify()
    ctx = context()
    layout = ctx["layout"]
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
    stage = base / "transactions" / uuid4().hex
    stage.mkdir(parents=True, mode=0o700)
    payload = stage / "payload"
    payload.mkdir(mode=0o700)
    files = read_json(ROOT / "vendor/files.json")
    artifacts: list[dict[str, Any]] = []
    for target in ("npm", "plugin"):
        unpack_payload(ROOT / manifest["archives"][target]["file"], payload / target, files[target])
        for relative, record in files[target].items():
            item = {"source": f"payload/{target}/{relative}", "target": target, "path": relative, "mode": record["mode"]}
            if release.file_state(layout.target(item)) != {"exists": True, **record}:
                artifacts.append(item)

    def add(name: str, target: str, data: bytes, mode: int) -> Path:
        path = payload / name
        release.atomic_file(path, data, mode)
        artifacts.append({"source": str(path.relative_to(stage)), "target": target, "mode": mode})
        return path

    wrapper = add("codex", "codex-wrapper", render("codex.sh", ctx, helper), 0o755)
    add("omc-check", "omc-check", render("omc-check.py", ctx, helper), 0o755)
    ps = add("ps", "process-helper", render("ps.sh", ctx, helper), 0o755)
    settings = merge_settings(read_json(layout.home / ".claude/settings.json", {}), read_json(ROOT / "config/claude-settings.json"))
    add("settings.json", "claude-settings", release.encoded(settings), 0o600)
    config_path = layout.home / ".config/claude-omc/config.jsonc"
    parser = "const fs=require('fs'),{parse}=require('jsonc-parser');const errors=[];const value=parse(fs.readFileSync(process.argv[1],'utf8'),errors);if(errors.length)process.exit(2);console.log(JSON.stringify(value));"
    routing = json.loads(run([ctx["node"], "-e", parser, str(config_path)], cwd=layout.npm)) if config_path.exists() else {}
    if not isinstance(routing, dict):
        raise ValueError("OMC routing configuration must be an object")
    add("routing.jsonc", "routing-config", release.encoded(deep_merge(routing, read_json(ROOT / "config/omc-routing.json"))), 0o600)
    instructions = layout.home / ".claude/CLAUDE.md"
    add("CLAUDE.md", "claude-instructions", merge_instructions(instructions.read_text() if instructions.exists() else "", (ROOT / "config/coordinator.md").read_text()).encode(), 0o644)
    profiles = {}
    for name in release.PROFILE_NAMES:
        path = add(name + ".config.toml", "profile:" + name, (ROOT / "config" / (name + ".config.toml")).read_bytes(), 0o600)
        profiles[name] = release.sha256(path.read_bytes())
    expected = {"schema_version": 2, "platform": "darwin", "versions": ctx["pinned"]["versions"],
                "config": ctx["pinned"]["config"], "omc_version": manifest["omcVersion"],
                "integrity": copy.deepcopy(ctx["pinned"]["integrity"]),
                "paths": {"omc_package": str(layout.npm), "omc_plugin": str(layout.plugin),
                          "codex_npm": str(layout.npm.parent / "@openai/codex/bin/codex.js"),
                          "worker_wrapper": str(layout.home / ".local/bin/codex"), "codex_worker": ctx["binary"]}}
    expected["integrity"].update(worker_wrapper_sha256=release.sha256(wrapper.read_bytes()),
        worker_profile_helper_sha256=release.sha256(content), worker_profiles_sha256=profiles,
        process_helper_sha256=release.sha256(ps.read_bytes()))
    add("runtime-lock.json", "runtime-lock", release.encoded(expected), 0o600)
    release.atomic_file(payload / "worker_profiles.py", content, 0o600)
    recipe = {"schemaVersion": 1, "releaseId": "amo-omc-kit-" + manifest["version"].replace(".", "_"), "omcVersion": manifest["omcVersion"],
              "artifacts": artifacts, "assets": ["payload/worker_profiles.py"]}
    release.atomic_file(stage / "release-manifest.json", release.encoded(recipe), 0o600)
    manager = release.ReleaseManager(stage)
    plan = manager.prepare(stage / "release-manifest.json", project)
    return manager, plan


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("verify", "doctor", "plan", "install", "rollback"))
    parser.add_argument("--project", type=Path, default=Path.home())
    parser.add_argument("--transaction", type=Path)
    args = parser.parse_args()
    try:
        verified = verify()
        if args.operation == "verify":
            result = verified
        elif args.operation == "doctor":
            ctx = context()
            result = {**verified, "runtime": json.loads(run([str(ctx["layout"].checker), "--project", str(args.project), "--json"])),
                      "knownIssues": read_json(ROOT / "manifest.json")["knownIssues"]}
        elif args.operation == "rollback":
            if not args.transaction:
                raise ValueError("rollback requires the transaction path printed by install")
            manager = release.ReleaseManager(args.transaction.resolve())
            plan = manager.plan()
            result = manager.rollback(plan["planDigest"])
        else:
            manager, plan = prepare(args.project.resolve(strict=True))
            result = {"transaction": str(manager.root), "planDigest": plan["planDigest"], "files": len(plan["files"])}
            if args.operation == "plan":
                result["plan"] = plan
            else:
                result["activation"] = manager.activate(plan["planDigest"])
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps({"ok": False, "error": str(error)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
