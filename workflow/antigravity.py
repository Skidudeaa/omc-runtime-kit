"""Antigravity CLI boundary for OMC direct builds; no API or model fallback."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

MODEL = "gemini-4-argon"
GOOGLE_ENV = (
    "GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GEMINI_BASE_URL",
    "GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_GENAI_USE_VERTEXAI",
    "GOOGLE_GENAI_USE_ENTERPRISE", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION",
)


def is_argon(model: str) -> bool:
    return isinstance(model, str) and bool(re.fullmatch(r"gemini-4-argon(?:-(?:low|medium|high))?", model))


def binary() -> str:
    value = shutil.which("agy")
    if not value:
        value = str(Path.home() / ".local/bin/agy")
    path = Path(value)
    if not path.is_file():
        raise ValueError("Antigravity CLI is unavailable; install the official agy client first")
    return str(path.resolve())


def environment(env: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in env.items() if key not in GOOGLE_ENV}


def check_settings(home: Path) -> None:
    # Never rewrite user settings to pass admission. A missing file uses the
    # documented account provider and disabled-credit defaults.
    settings = home / ".gemini/antigravity-cli/settings.json"
    config = json.loads(settings.read_text()) if settings.exists() else {}
    if not isinstance(config, dict):
        raise ValueError("Antigravity settings must be a JSON object")
    if config.get("modelProvider"):
        raise ValueError("OMC Argon requires Google account authentication; remove the custom modelProvider outside OMC")
    if config.get("useG1Credits", False) is not False:
        raise ValueError("OMC Argon requires AI Credit Overages disabled (useG1Credits=false); change it outside OMC")


def preflight(real: str, model: str, env: dict[str, str], workspace: Path) -> None:
    if not is_argon(model):
        raise ValueError("Antigravity builds require an explicit Gemini 4 Argon model")
    check_settings(Path.home())
    # The installed 1.3.4 client accepts global flags before the subcommand,
    # but models itself has no JSON flag. Its text catalog is read-only and
    # fails immediately when signed out, unlike -p /model's OAuth prompt.
    result = subprocess.run([real, "models"], cwd=workspace, env=environment(env),
                            capture_output=True, text=True, timeout=25)
    if result.returncode:
        raise ValueError("Antigravity account/model check failed. Run agy in a normal terminal, sign in, and confirm agy models lists Argon. No worker launched.")
    slugs = set(re.findall(r"(?m)^\s*(gemini-[a-zA-Z0-9_.-]+)(?=\s|$)", result.stdout))
    if model not in slugs:
        raise ValueError(f"{model} is absent from this Antigravity account's model catalog. Choose the exact slug from agy models; no fallback was selected.")


def argv(real: str, job: Path, model: str, effort: str, timeout: int, read_only: bool) -> list[str]:
    if not is_argon(model) or effort not in {"low", "medium", "high", "xhigh"}:
        raise ValueError("Invalid Argon model or effort")
    if read_only:
        raise ValueError("Antigravity read-only workers are not implemented; use an isolated build worktree")
    # Prompts arrive through stdin; one EOF closes the session. Keep native
    # permission rules and enable terminal containment. No bypass flag.
    return [real, "--input-format", "stream-json", "--output-format", "stream-json",
            "--model", model, "--effort", effort, "--mode", "accept-edits", "--sandbox",
            "--disable-slash-commands", "--json-schema", str(job / "schema.json"),
            "--print-timeout", f"{timeout}s"]


def usage(value: dict) -> dict:
    def count(key):
        n = value.get(key, 0)
        return n if type(n) is int and n >= 0 else 0
    inputs, outputs, thinking = count("input_tokens"), count("output_tokens"), count("thinking_tokens")
    cached = count("cache_read_tokens")
    # Google includes thinking in output totals; don't add it twice. Allowances
    # charge processed minus cache re-reads, matching the Codex/Claude runner.
    processed = max(inputs + outputs, count("total_tokens"))
    return {"input_tokens": inputs, "output_tokens": outputs, "cached_input_tokens": cached,
            "processed_tokens": processed, "tokens": max(0, processed - cached), "thinking_tokens": thinking}
