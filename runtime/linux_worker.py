"""Prepare an OMC-only Linux Codex CLI if the installed account catalog lacks Astra."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.request import urlopen

import release_manager as release
import worker_profiles as profiles


VERSION = "0.171.0"
REGISTRY = "https://registry.npmjs.org"
LAUNCHER = Path("node_modules/@openai/codex/bin/codex.js")
PLATFORM_PACKAGE = "node_modules/@openai/codex-linux-x64"


def private_prefix(home: Path) -> Path:
    return home.resolve() / ".local/share/omc-runtime-kit/workers" / ("npm-linux-x64-" + VERSION)


def selected(home: Path, global_cli: Path) -> Path:
    prefix = private_prefix(home)
    release.no_symlinks(prefix)
    if prefix.exists():
        cli = prefix / LAUNCHER
        release.no_symlinks(cli)
        if not cli.is_file() or not os.access(cli, os.X_OK):
            raise ValueError(f"Incomplete private Codex installation at {prefix}")
        return cli
    return global_cli


def registry_dist(version: str) -> dict:
    with urlopen(f"{REGISTRY}/@openai%2fcodex/{version}", timeout=30) as response:
        data = json.load(response)
    if data.get("name") != "@openai/codex" or data.get("version") != version:
        raise ValueError(f"Unexpected npm registry metadata for @openai/codex@{version}")
    dist = data["dist"]
    integrity = dist["integrity"]
    if (dist["tarball"] != f"{REGISTRY}/@openai/codex/-/codex-{version}.tgz" or
            not integrity.startswith("sha512-") or len(base64.b64decode(integrity[7:], validate=True)) != 64):
        raise ValueError(f"Missing official tarball or SHA-512 integrity for @openai/codex@{version}")
    return dist


def install_private(prefix: Path) -> None:
    prefix.mkdir(mode=0o700)
    (prefix / "package.json").write_text(json.dumps({
        "name": "omc-linux-worker", "version": "1.0.0", "private": True, "dependencies": {"@openai/codex": VERSION}}))
    flags = ["--prefix", str(prefix), "--ignore-scripts", "--include=optional", "--no-audit", "--no-fund",
             "--registry", REGISTRY, "--@openai:registry=" + REGISTRY,
             "--userconfig", str(prefix / ".blank-user-npmrc"), "--globalconfig", str(prefix / ".blank-global-npmrc")]
    env = {k: v for k, v in os.environ.items() if not k.lower().startswith("npm_config_")}
    subprocess.run(["npm", "install", "--package-lock-only", "--lockfile-version=3", *flags], check=True,
                   cwd=prefix, env=env, timeout=180)
    entries = json.loads((prefix / "package-lock.json").read_text())["packages"]
    # npm ci checks these integrity values against the downloaded bytes. Verify
    # both the launcher and the optional native payload against npm's publication.
    for relpath, version in [(str(LAUNCHER.parents[1]), VERSION), (PLATFORM_PACKAGE, VERSION + "-linux-x64")]:
        entry = entries.get(relpath, {})
        dist = registry_dist(version)
        if (entry.get("version"), entry.get("resolved"), entry.get("integrity")) != (version, dist["tarball"], dist["integrity"]):
            raise ValueError(f"Linux worker lock does not match the published @openai/codex@{version}")
    subprocess.run(["npm", "ci", *flags], check=True, cwd=prefix, env=env, timeout=600)
    native = json.loads((prefix / PLATFORM_PACKAGE / "package.json").read_text())
    if native.get("name") != "@openai/codex" or native.get("version") != VERSION + "-linux-x64":
        raise ValueError("npm did not install the expected Linux x64 native Codex package")
    version = subprocess.check_output([str(prefix / LAUNCHER), "--version"], text=True, timeout=30).strip()
    if version != "codex-cli " + VERSION:
        raise ValueError(f"Unexpected private Linux Codex worker version {version!r}")


def prepare(home: Path, global_cli: Path, project: Path) -> Path:
    """Publish only a catalog-verified worker; keep a capable already-selected CLI."""
    env = profiles.subscription_environment(dict(os.environ))
    profiles.validate_subscription_provider(Path(env.get("CODEX_HOME", home / ".codex")), project)
    cli = selected(home, global_cli)
    profiles.require_chatgpt_login(str(cli), env)
    try:
        profiles.require_model_available(str(cli), env, profiles.MODEL)
        return cli
    except profiles.ModelUnavailable:
        if cli != global_cli:
            raise
    dest = private_prefix(home)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".codex-stage-", dir=dest.parent) as temporary:
        stage = Path(temporary) / "prefix"
        install_private(stage)
        cli = str(stage / LAUNCHER)
        profiles.require_chatgpt_login(cli, env)
        try:
            profiles.require_model_available(cli, env, profiles.MODEL)
        except profiles.ModelUnavailable as error:
            raise ValueError(f"Official Codex {VERSION} still lacks {profiles.MODEL} for this ChatGPT login. "
                             "Check the signed-in subscription account and re-run the rollout.") from error
        stage.rename(dest)
    return dest / LAUNCHER
