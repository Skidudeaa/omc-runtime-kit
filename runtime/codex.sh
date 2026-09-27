#!/bin/sh
# Keep REAL as one assignment: omc-check substitutes an inert argv recorder here.
REAL=@@CODEX_BINARY@@
if [ -n "$OMC_TEAM_WORKER" ]; then
    exec @@PYTHON@@ @@WORKER_HELPER@@ launch --real "$REAL" -- "$@"
fi
# Resolve the mutable interactive client at launch. App updates may move it;
# neither its location nor its version selects the pinned OMC worker above.
for direct_codex in @@DIRECT_CODEX_CANDIDATES@@; do
    if [ -x "$direct_codex" ]; then
        exec "$direct_codex" "$@"
    fi
done
printf '%s\n' 'codex: interactive CLI not found in the installed app or package; OMC workers remain available.' >&2
exit 127
