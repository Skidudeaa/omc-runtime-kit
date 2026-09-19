#!/bin/sh
# Keep REAL as one assignment: omc-check substitutes an inert argv recorder here.
REAL=@@CODEX_BINARY@@
if [ -n "$OMC_TEAM_WORKER" ]; then
    exec @@PYTHON@@ @@WORKER_HELPER@@ launch --real "$REAL" -- "$@"
fi
# Interactive Codex keeps its original arguments, profiles, and configuration.
exec @@DIRECT_CODEX_BINARY@@ "$@"
