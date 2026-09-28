#!/usr/bin/env bash
# install-night.sh [REPO_DIR] — install the `night` command from this redline/ directory.
#   Idempotent; re-run after pulling a new redline/. Code runs in place (symlink), so upgrading is
#   replacing this directory. Settings (~/.governor/night.conf), queue and history are kept.
#   Fix mode additionally needs the target repo armed: install-tripwire.sh (whose Cage now also
#   guards the Governor) + a committed falsifier.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
STATE="${NIGHT_STATE:-$HOME/.governor}"
REPO_ARG="${1:-}"

command -v python3 >/dev/null || { echo "python3 is required" >&2; exit 1; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "python3 >= 3.10 required" >&2; exit 1; }
chmod +x "$HERE/night" "$HERE/night_run.py" "$HERE/governor_hook.py"
mkdir -p "$STATE"

if [ -w /usr/local/bin ]; then BIN=/usr/local/bin; else BIN="$HOME/.local/bin"; mkdir -p "$BIN"; fi
ln -sf "$HERE/night" "$BIN/night"
echo "✓ night → $BIN/night (runs from $HERE)"
case ":$PATH:" in *":$BIN:"*) ;; *) echo "  ! add $BIN to PATH";; esac

if [ ! -f "$STATE/night.conf" ]; then
  cat > "$STATE/night.conf" <<CONF
# night settings — edit with: night config
REPO="$REPO_ARG"      # default repo for night add (a dev tree — never prod)
MODEL="sonnet"        # sonnet | opus | haiku | fable
NIGHT_USD=10          # hard cap per night (rolling-24h guard at 2x)
RUN_USD=1.5           # cap per session
WALL=1200             # seconds per session
PROD_GUARD="prod"     # refuse any repo path containing this
DATA_CLASSIFICATION="PRIVATE_CODE_NO_PHI"   # residual-lab declaration; PHI_PRESENT_PROHIBITED is refused
CONF
  echo "✓ settings → $STATE/night.conf (REPO=${REPO_ARG:-UNSET — night config})"
else
  if [ -n "$REPO_ARG" ]; then
    python3 - "$STATE/night.conf" "$REPO_ARG" <<'PY'
import re, sys
p, repo = sys.argv[1], sys.argv[2]
s = open(p).read()
s = re.sub(r'(?m)^REPO=.*$', f'REPO="{repo}"', s) if re.search(r'(?m)^REPO=', s) else s + f'REPO="{repo}"\n'
open(p, "w").write(s)
PY
    echo "✓ REPO set to $REPO_ARG"
  fi
  echo "✓ settings kept → $STATE/night.conf"
fi

command -v claude >/dev/null && echo "✓ claude $(claude --version | head -1)" || echo "  ! claude not on PATH"
command -v residual-lab >/dev/null && echo "✓ residual-lab $(residual-lab --version)" \
  || echo "  ! residual-lab missing — investigate mode unavailable (install the residual-investigator skill bundle)"
command -v tmux >/dev/null && echo "✓ tmux" || echo "  ! tmux missing — falling back to nohup"
command -v crontab >/dev/null || echo "  ! crontab missing — night schedule unavailable"

echo -n "self-test: "; python3 "$HERE/test_governor.py" | tail -1
echo
NIGHT_STATE="$STATE" "$HERE/night"
