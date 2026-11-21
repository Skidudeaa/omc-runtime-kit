#!/bin/sh
set -eu
cd "$(dirname "$0")"
PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
export PATH
exec python3 tools/rollout.py "$@"
