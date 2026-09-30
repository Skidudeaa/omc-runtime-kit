"""Refuse recognizable billable OpenAI tool calls before execution.

This is tool admission, not a network sandbox. Keep application source edits
and offline inspection available; OMC inference belongs to subscription CLIs.
"""
from __future__ import annotations

from pathlib import Path
import json
import re
import shlex
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
if (Path(__file__).resolve().parent / "kit/runtime").is_dir():
    sys.path.insert(0, str(Path(__file__).resolve().parent / "kit/runtime"))
from entry_policy import invocations


REASON = ("OpenAI API calls are forbidden in OMC. Use managed ChatGPT workers for "
          "inference; prepare application code and offline tests without executing "
          "billable probes. Do not retrieve API credentials or retry through another tool.")
API_CALL = re.compile(
    r"api\.openai\.com|(?:chat\.completions|responses|embeddings|images|audio\.(?:speech|transcriptions))\s*\.\s*(?:create|stream)\s*\(")
READ_ONLY = {"rg", "grep", "cat", "head", "tail", "less", "wc", "echo", "printf"}
INTERPRETERS = {"python", "python3", "python3.12", "python3.13", "python3.14", "node", "bash", "sh", "zsh"}
INLINE_INTERPRETER = re.compile(r"(?:^|[;&|]\s*)\s*\S*(?:python(?:3(?:\.\d+)?)?|node)\s+-(?:c|e|p)\b")


def refusal(data: dict) -> str | None:
    tool = str(data.get("tool_name", "")).split(".")[-1]
    if tool not in {"Bash", "exec_command", "shell", "shell_command"}:
        return None
    payload = data.get("tool_input") or {}
    if not isinstance(payload, dict):
        return "OMC could not inspect this command for OpenAI API use; provide a structured command input."
    command = payload.get("command", payload.get("cmd", ""))
    if not isinstance(command, str):
        return None
    try:
        calls = invocations(command)
        words = shlex.split(command)
    except ValueError:
        return REASON if API_CALL.search(command) else None
    if calls and all(Path(call[0]).name in READ_ONLY for call in calls) and not INLINE_INTERPRETER.search(command):
        return None
    for call in calls:
        if Path(call[0]).name in {"codex", "codex.js"} and call[1:] not in (["--version"], ["--help"], ["-h"], ["login", "status"]):
            return "Launch Codex through supervised OMC teams; direct child launches bypass worker authentication and profile enforcement."
    if API_CALL.search(command):
        return REASON
    cwd = Path(payload.get("workdir") or payload.get("cwd") or data.get("cwd") or Path.cwd())
    # Inspect only scripts actually selected by an interpreter. Merely reading
    # SDK source or writing a mocked test must not become an API-call denial.
    scripts = []
    shell_cwd = cwd
    for call in calls:
        if call[0] == "cd" and len(call) == 2:
            target = Path(call[1]).expanduser()
            shell_cwd = target if target.is_absolute() else shell_cwd / target
        elif Path(call[0]).suffix in {".py", ".js", ".mjs", ".sh"}:
            scripts.append((call[0], shell_cwd))
    for index, word in enumerate(words[:-1]):
        if Path(word).name in INTERPRETERS:
            script = words[index + 1]
            if not script.startswith("-"):
                scripts.append((script, cwd))
    for script, base in scripts:
        path = Path(script).expanduser()
        path = path if path.is_absolute() else base / path
        if path.is_file() and path.stat().st_size <= 1_000_000:
            if API_CALL.search(path.read_text(errors="replace")):
                return REASON
    return None


def main() -> int:
    try:
        reason = refusal(json.load(sys.stdin))
    except Exception:
        reason = "OMC could not inspect this command for OpenAI API use; execution is refused."
    result = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                    "permissionDecisionReason": reason}} if reason else {}
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
