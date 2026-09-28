#!/usr/bin/env bash
# clean-arena.sh [--rm] [dir] — reset an arena between runs, or delete it.
# Refuses to touch anything that is not a pipeline-arena (pyproject marker). A Redlined production
# repo also has cage.py, so cage.py is deliberately NOT accepted as a marker.
set -euo pipefail
MODE=reset
[ "${1:-}" = "--rm" ] && { MODE=teardown; shift; }
cd "${1:-.}"
grep -q 'name = "pipeline-arena"' pyproject.toml 2>/dev/null || { echo "refusing: $(pwd) is not an arena" >&2; exit 1; }
ARENA="$(git rev-parse --show-toplevel)"
cd "$ARENA"

if [ "$MODE" = teardown ]; then
  cd .. && rm -rf "$ARENA" && echo "removed $ARENA"; exit 0
fi

git reset -q --hard "$(git rev-list --max-parents=0 HEAD)"   # back to the bootstrap commit
git clean -fdq                                                 # untracked only; .venv is ignored, so it survives
rm -f .git/cage.log .git/arena-claude.json
echo "arena reset: $ARENA — baseline (expect RED):"
./scripts/tripwire.sh || true
