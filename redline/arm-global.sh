#!/usr/bin/env bash
# arm-global.sh — charter + cage for EVERY repo, without touching any repo.
#   ~/.claude/CLAUDE.md      universal charter (Claude Code reads it in every project)
#   ~/.codex/AGENTS.md       same charter for Codex CLI
#   ~/.claude/settings.json  global PreToolUse cage (dormant unless a repo has tripwire/adversarial files;
#                            --no-verify and hook tampering are blocked everywhere)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p ~/.claude/hooks ~/.codex
CHARTER="$(cat "$HERE/charter.md")"   # single source; night_run.py reads the same file
for f in ~/.claude/CLAUDE.md ~/.codex/AGENTS.md; do
  grep -q "OPERATIONAL CHARTER: THE THREE PILLARS" "$f" 2>/dev/null || printf '%s\n\n' "$CHARTER" >> "$f"
done

# extract cage.py verbatim from install-tripwire.sh so there is one source of truth
sed -n "/^cat > .claude\/hooks\/cage.py <<'CAGE_EOF'$/,/^CAGE_EOF$/p" "$HERE/install-tripwire.sh" | sed '1d;$d' > ~/.claude/hooks/cage.py
chmod +x ~/.claude/hooks/cage.py
python3 - <<'PY_EOF'
import json, pathlib
p = pathlib.Path.home() / ".claude/settings.json"
s = json.loads(p.read_text()) if p.exists() else {}
hooks = s.setdefault("hooks", {}).setdefault("PreToolUse", [])
entry = {"matcher": "Bash|Edit|Write|MultiEdit|NotebookEdit",
         "hooks": [{"type": "command", "command": "python3 ~/.claude/hooks/cage.py"}]}
entry in hooks or hooks.append(entry)
p.write_text(json.dumps(s, indent=2) + "\n")
PY_EOF
echo "global charter + cage armed. per-repo: install-tripwire.sh (adds the git gate + project cage; harmless to have both)"
