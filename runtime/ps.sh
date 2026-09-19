#!@@PS_PYTHON@@
"""Sandbox-compatible native identity and owned process-tree inspection."""
import json
import os
import sys
import time
import psutil

args = sys.argv[1:]
try:
    if len(args) == 3 and args[0] == "--omc-ancestors":
        proc = psutil.Process(int(args[1]))
        stop = int(args[2])
        rows = []
        for _ in range(64):
            rows.append({"pid": proc.pid, "started": time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(proc.create_time())), "argv": proc.cmdline()})
            if proc.pid == stop:
                print(json.dumps(rows))
                sys.exit(0)
            parent_pid = proc.ppid()
            if parent_pid <= 0: break
            proc = psutil.Process(parent_pid)
        sys.exit("process is outside native containment")
    if len(args) == 2 and args[0] == "--omc-descendants":
        root = psutil.Process(int(args[1]))
        rows = []
        for proc in [root, *root.children(recursive=True)]:
            try:
                rows.append({"pid": proc.pid, "started": time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(proc.create_time())), "argv": proc.cmdline()})
            except psutil.NoSuchProcess:
                continue
        print(json.dumps(rows))
        sys.exit(0)
    if len(args) == 4 and args[0] == "-o" and args[2] == "-p":
        field, pid = args[1], args[3]
    elif len(args) == 4 and args[0] == "-p" and args[2] == "-o":
        field, pid = args[3], args[1]
    else:
        field = None
    if field in ("lstart=", "ppid=", "args="):
        proc = psutil.Process(int(pid))
        if field == "lstart=": print(time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(proc.create_time())))
        elif field == "ppid=": print(proc.ppid())
        else: print(" ".join(proc.cmdline()))
        sys.exit(0)
except psutil.NoSuchProcess:
    sys.exit(1)
os.execv("/bin/ps", ["ps", *args])
