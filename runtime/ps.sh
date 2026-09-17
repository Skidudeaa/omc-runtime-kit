#!/bin/sh
# ps shim for oh-my-claudecode Codex workers only (PATH-prepended by the
# ~/.local/bin/codex wrapper when OMC_TEAM_WORKER is set). /bin/ps is setuid
# and Codex's seatbelt refuses to exec setuid binaries, which breaks omc's
# process-identity lock (`ps -o lstart= -p PID`). Emulate exactly that form via
# psutil, which the sandbox allows; delegate everything else to the real ps.
if [ "$1" = "-o" ] && [ "$2" = "lstart=" ] && [ "$3" = "-p" ] && [ -n "$4" ]; then
    exec @@PS_PYTHON@@ - "$4" <<'PY'
import sys, time, psutil
t = psutil.Process(int(sys.argv[1])).create_time()
print(time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(t)))
PY
fi
if [ "$1" = "-p" ] && [ "$3" = "-o" ] && [ "$4" = "lstart=" ] && [ -n "$2" ]; then
    exec @@PS_PYTHON@@ - "$2" <<'PY'
import sys, time, psutil
t = psutil.Process(int(sys.argv[1])).create_time()
print(time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(t)))
PY
fi
exec /bin/ps "$@"
