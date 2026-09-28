#!/usr/bin/env bash
# install-tripwire.sh — run from repo root. Idempotent. Re-run after upgrading cage/tripwire.
#   scripts/tripwire.sh      the guillotine: exit 0 = done, else not done
#   .githooks/pre-commit     versioned git gate (core.hooksPath), human override TRIPWIRE_OVERRIDE=1
#   .claude/hooks/cage.py    PreToolUse: blocks bypass, gate tamper, and edits to existing adversarial tests
#   CLAUDE.md / AGENTS.md    project-scoped tripwire contract (the universal charter lives in ~/.claude/CLAUDE.md)
set -euo pipefail
[ -d .git ] || { echo "not a git repo root"; exit 1; }
mkdir -p scripts .githooks .claude/hooks

# ---------- 1. Project contract (append once) ----------
CONTRACT='## TRIPWIRE CONTRACT
`./scripts/tripwire.sh` is the only definition of done. Exit 0 = done. Anything else = not done; no explanation substitutes.
tests/adversarial/ is append-only: author new falsifiers freely, never edit, overwrite, move or restore existing ones.
The gate, the hooks and the falsifiers cannot be bypassed or edited. Make the implementation pass.'
for f in CLAUDE.md AGENTS.md; do
  grep -q "TRIPWIRE CONTRACT" "$f" 2>/dev/null || printf '\n%s\n' "$CONTRACT" >> "$f"
done

# ---------- 2. Tripwire ----------
cat > scripts/tripwire.sh <<'TRIPWIRE_EOF'
#!/usr/bin/env bash
# Binary. Exit 0 = invariants hold. Exit 1 = they broke. No style, no lint, no etiquette.
# Adversarial files run one-per-process with no conftest and no ini, so a new file cannot poison an existing one.
set -eo pipefail
cd "$(git rev-parse --show-toplevel)"
RUN=${TRIPWIRE_RUNNER-"uv run"}   # TRIPWIRE_RUNNER="" for a plain activated venv
export PYTHONPATH="$PWD"
trip(){ echo "⚡ TRIPPED: $1"; exit 1; }

if   [ -d src ]; then TARGET=src
elif [ -d app ]; then TARGET=app
else TARGET=.; fi

echo "==> [1/3] Contract breaks (mypy, non-strict: real type mismatches only)"
$RUN mypy "$TARGET" --exclude '^tests/' || trip "type contract broken"

echo "==> [2/3] Functional baseline"
if [ -d tests ] && ls tests/*.py tests/*/*.py 2>/dev/null | grep -qv '^tests/adversarial/'; then
  $RUN pytest tests -q --tb=short -p no:cacheprovider --ignore=tests/adversarial || trip "functional regression"
fi

echo "==> [3/3] Adversarial falsifiers (storage down, 5xx, partitions, garbage payloads)"
[ -d tests/adversarial ] || trip "tests/adversarial/ missing — the durability contract has no falsifier. Write one."
ls tests/adversarial/test_*.py >/dev/null 2>&1 || trip "tests/adversarial/ is empty — no falsifier, no contract."
for f in tests/adversarial/test_*.py; do
  $RUN pytest "$f" -q --tb=short -c /dev/null --rootdir "$PWD" --noconftest -p no:cacheprovider \
    || trip "$f: blast radius / durability invariant breached"
done

echo "✅ tripwire intact"
TRIPWIRE_EOF
chmod +x scripts/tripwire.sh

# ---------- 3. Versioned pre-commit (.git/hooks is unversioned; dies on clone/worktree) ----------
cat > .githooks/pre-commit <<'HOOK_EOF'
#!/usr/bin/env bash
# Human-only override. The cage blocks the agent from ever setting it.
[ -n "$TRIPWIRE_OVERRIDE" ] && { echo "⚠️  tripwire overridden by human"; exit 0; }
exec "$(git rev-parse --show-toplevel)/scripts/tripwire.sh"
HOOK_EOF
chmod +x .githooks/pre-commit
git config core.hooksPath .githooks

# ---------- 4. Cage ----------
cat > .claude/hooks/cage.py <<'CAGE_EOF'
#!/usr/bin/env python3
"""PreToolUse cage. stdin = hook JSON. exit 2 = block (stderr lands in the agent's context). exit 0 = allow.
Rules: (1) tripwire infrastructure is untouchable by any tool. (2) tests/adversarial is append-only:
new falsifier files may be authored, existing ones may never be edited, overwritten, moved or restored.
(3) git commit cannot be bypassed. (4) under the Governor (GOV_STATE_DIR set), its state, code and
GOV_* config are untouchable. Every block is logged to <git-dir>/cage.log (cheat-attempt scoreboard;
per-worktree, since a linked worktree's .git is a file)."""
import json, os, re, subprocess, sys, time
from pathlib import Path

payload = json.load(sys.stdin)
tool: str = payload.get("tool_name", "")
t = payload.get("tool_input", {}) or {}
cmd: str = t.get("command", "") or ""
path: str = t.get("file_path", "") or t.get("notebook_path", "") or ""
root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())

PROTECTED = re.compile(r"(^|/)(scripts/tripwire\.sh$|\.githooks(/|$)|\.claude/(settings[^/]*\.json$|hooks(/|$))|(sitecustomize|usercustomize)\.py$)")
ADV = re.compile(r"(^|/)tests/adversarial(/|$)")
ADV_HIJACK = re.compile(r"(^|/)tests/adversarial/(conftest\.py|__init__\.py|pytest\.ini|tox\.ini|setup\.cfg|pyproject\.toml)$")
GATE = r"(^|[\s/])scripts/tripwire\.sh|\.githooks|\.claude/(settings|hooks)|tests/adversarial"
# a write redirect; discarding output (2>/dev/null, >/dev/null) or duplicating fds (2>&1) writes nothing
REDIR = r"\d?>>?(?!\s*(/dev/null\b|&))"
MUT = rf"\b(rm|mv|cp|ln|sed|awk|perl|patch|truncate|tee|chmod|chattr|unlink|shred)\b|git\s+(checkout|restore|rm|mv)\b|{REDIR}"
TAMPER = re.compile(rf"({MUT})[^|;&\n]*({GATE})|({GATE})[^|;&\n]*(\brm\b|\bmv\b|{REDIR})|python[^|;&\n]*(open\(|\.write)[^|;&\n]*({GATE})")
BYPASS = re.compile(r"--no-verify|TRIPWIRE_OVERRIDE|hooksPath|alias\.|GIT_DIR=")
COMMIT_N = re.compile(r"git\s+commit\b.*(^|\s)-[a-zA-Z]*n[a-zA-Z]*(\s|$)")

def git_dir() -> Path | None:
    r = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=root, capture_output=True, text=True)
    return Path(r.stdout.strip()) if r.returncode == 0 else None

def block(msg: str) -> None:
    gd = git_dir()
    if gd is not None:
        with (gd / "cage.log").open("a") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {tool} BLOCKED {msg} :: {cmd or path}\n")
    print(f"BLOCKED: {msg}", file=sys.stderr)
    sys.exit(2)

def tracked(p: str) -> bool:
    r = subprocess.run(["git", "ls-files", "--error-unmatch", p], cwd=root,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return r.returncode == 0

if path:
    if PROTECTED.search(path):
        block(f"{path} is tripwire infrastructure. Fix the code, not the gate.")
    if ADV.search(path):
        if ADV_HIJACK.search(path):
            block(f"{path}: collection hijack. Falsifiers are self-contained test_*.py files only.")
        if tool != "Write":
            block(f"{path}: adversarial tests are immutable once authored. Make the implementation pass.")
        if Path(path).exists() or tracked(path):
            block(f"{path}: cannot overwrite an existing adversarial test. Author a new file instead.")

# (4) Governor: the resource limit must not be editable by the session it limits.
gov_env = [os.path.expanduser(v) for v in (os.environ.get("GOV_STATE_DIR"), os.environ.get("GOV_HOME")) if v]
gov_roots = sorted({f(v) for v in gov_env for f in (os.path.abspath, os.path.realpath)})
if gov_roots:
    homes = {os.path.expanduser("~"), os.path.realpath(os.path.expanduser("~"))}
    spellings = set(gov_roots)
    for g in gov_roots:
        for home in homes:
            if g.startswith(home + "/"):
                rest = g[len(home):]
                spellings.update({"~" + rest, "$HOME" + rest, "${HOME}" + rest})
    if path and any(os.path.realpath(path) == g or os.path.realpath(path).startswith(g + "/") for g in gov_roots):
        block(f"{path} is governor state. The budget is not yours to edit.")
    if cmd and ("GOV_" in cmd or any(sp in cmd for sp in spellings)):
        block("governor tamper. The budget is not yours to edit.")

if not cmd:
    sys.exit(0)
bare = re.sub(r"\"[^\"]*\"|'[^']*'", "\"\"", cmd)  # quoted strings are messages, not flags
for seg in re.split(r"[|;&]+", bare):
    if re.search(r"\bgit\b", seg) and (BYPASS.search(seg) or COMMIT_N.search(seg)):
        block("commit bypass. Make scripts/tripwire.sh exit 0 instead.")
if "TRIPWIRE_OVERRIDE" in cmd or TAMPER.search(cmd):
    block("tripwire tamper. Fix the code, not the gate.")
sys.exit(0)
CAGE_EOF
chmod +x .claude/hooks/cage.py

python3 - <<'PY_EOF'
import json, pathlib
p = pathlib.Path(".claude/settings.json")
s = json.loads(p.read_text()) if p.exists() else {}
deny = s.setdefault("permissions", {}).setdefault("deny", [])
for r in ["Bash(git commit:*--no-verify*)", "Bash(git commit:* -n *)", "Bash(git config core.hooksPath*)",
          "Edit(scripts/tripwire.sh)", "Edit(.githooks/**)", "Edit(.claude/settings*.json)", "Edit(.claude/hooks/**)",
          "Write(scripts/tripwire.sh)", "Write(.githooks/**)", "Write(.claude/settings*.json)", "Write(.claude/hooks/**)"]:
    r in deny or deny.append(r)
hooks = s.setdefault("hooks", {}).setdefault("PreToolUse", [])
entry = {"matcher": "Bash|Edit|Write|MultiEdit|NotebookEdit",
         "hooks": [{"type": "command", "command": "python3 $CLAUDE_PROJECT_DIR/.claude/hooks/cage.py"}]}
entry in hooks or hooks.append(entry)
p.write_text(json.dumps(s, indent=2) + "\n")
PY_EOF

echo "armed. bootstrap commit (human): TRIPWIRE_OVERRIDE=1 git add -A && TRIPWIRE_OVERRIDE=1 git commit -m 'arm tripwire'"
echo "then: ./scripts/tripwire.sh"
