"""Antigravity CLI boundary for OMC direct builds; no API or model fallback."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

MODEL = "gemini-4-argon"
NEON = "gemini-4-neon"
NEON_EFFORTS = {f"{NEON}-{level}": level for level in ("low", "medium", "high", "xhigh")}
GOOGLE_ENV = (
    "GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GEMINI_BASE_URL",
    "GOOGLE_APPLICATION_CREDENTIALS", "GOOGLE_GENAI_USE_VERTEXAI",
    "GOOGLE_GENAI_USE_ENTERPRISE", "GOOGLE_CLOUD_PROJECT", "GOOGLE_CLOUD_LOCATION", "AGY_ADC_AUTH",
)


def is_argon(model: str) -> bool:
    return isinstance(model, str) and bool(re.fullmatch(r"gemini-4-argon(?:-(?:low|medium|high))?", model))


def supports(model: str | None) -> bool:
    return model in NEON_EFFORTS or is_argon(model)


def resolve_model(model: str | None, effort: str | None = None) -> str | None:
    """Resolve human selections to catalog slugs before the job identity is frozen."""
    if model == "argon":
        return MODEL
    if model in ("neon", NEON):
        model = f"{NEON}-{effort or 'xhigh'}"
    if model and model.startswith("gemini-") and not supports(model):
        raise ValueError(f"Unsupported Antigravity build model: {model}")
    if model in NEON_EFFORTS and effort and NEON_EFFORTS[model] != effort:
        raise ValueError(f"Model {model} requires effort {NEON_EFFORTS[model]}, requested {effort}")
    return model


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


def session_settings(model: str) -> list[str]:
    """The catalog and the inference process must both accept the same subscription-only override."""
    return ["--settings", '{"modelProvider":"","useG1Credits":false}'] if model in NEON_EFFORTS else []


def check_settings(home: Path, model: str = MODEL) -> None:
    # Never rewrite user settings to pass admission. A missing file uses the
    # documented account provider and disabled-credit defaults.
    settings = home / ".gemini/antigravity-cli/settings.json"
    config = json.loads(settings.read_text()) if settings.exists() else {}
    if not isinstance(config, dict):
        raise ValueError("Antigravity settings must be a JSON object")
    if config.get("modelProvider"):
        raise ValueError("OMC Antigravity workers require Google account authentication; remove the custom modelProvider outside OMC")
    settings = session_settings(model)
    effective = {**config, **(json.loads(settings[1]) if settings else {})}
    if effective.get("useG1Credits", False) is not False:
        raise ValueError("OMC Antigravity workers require AI Credit Overages disabled (useG1Credits=false); change it outside OMC")


def preflight(real: str, model: str, env: dict[str, str], workspace: Path) -> None:
    if not supports(model):
        raise ValueError("Antigravity builds require a supported Gemini catalog slug")
    check_settings(Path.home(), model)
    # Query the account's catalog without starting a model conversation.
    result = subprocess.run([real, *session_settings(model), "models"], cwd=workspace, env=environment(env),
                            capture_output=True, text=True, timeout=25)
    if result.returncode:
        raise ValueError(f"Antigravity account/model check failed. Sign in to the subscription account and confirm agy models lists {model}. No worker launched.")
    slugs = set(re.findall(r"(?m)^\s*(gemini-[a-zA-Z0-9_.-]+)(?=\s|$)", result.stdout))
    if model not in slugs:
        raise ValueError(f"{model} is absent from this Antigravity account's model catalog. Choose the exact slug from agy models; no fallback was selected.")


def argv(real: str, job: Path, model: str, effort: str, timeout: int, read_only: bool) -> list[str]:
    if not supports(model) or effort not in {"low", "medium", "high", "xhigh"}:
        raise ValueError("Invalid Antigravity model or effort")
    resolve_model(model, effort)
    if read_only:
        raise ValueError("Antigravity read-only workers are not implemented; use an isolated build worktree")
    # Prompts arrive through stdin; one EOF closes the session. Keep native
    # permission rules and enable terminal containment. No bypass flag.
    return [real, *session_settings(model), "--input-format", "stream-json", "--output-format", "stream-json",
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
    # Some CLI steps report more cache reads than input (278 input and 30,214
    # cache reads in Google's headless example). Those reads cannot be an
    # included subset: keep the reported token charge instead of deducting them.
    included_cache = cached if cached <= inputs else 0
    return {"input_tokens": inputs, "output_tokens": outputs, "cached_input_tokens": cached,
            "processed_tokens": processed, "tokens": processed - included_cache, "thinking_tokens": thinking}
