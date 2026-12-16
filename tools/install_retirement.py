"""Install an independent six-hour sweep through the active OMC launcher."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys


def install(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.read_bytes() == data:
        return
    # Refuse to overwrite an operator's independently managed schedule.
    with path.open("xb") as stream:
        stream.write(data)


def run(*args):
    subprocess.run(args, check=True)


def main():
    cli = Path.home() / ".local/bin/omc"
    if not os.access(cli, os.X_OK):
        raise SystemExit(f"Missing installed launcher at {cli}")
    if sys.platform == "darwin":
        label = "com.thomasamosson.omc-build-retire"
        domain = f"gui/{os.getuid()}"
        plist = Path.home() / "Library/LaunchAgents" / (label + ".plist")
        install(plist, plistlib.dumps({
            "Label": label, "ProgramArguments": [str(cli), "build", "retire"],
            "StartInterval": 6 * 3600, "RunAtLoad": True, "ProcessType": "Background",
            "EnvironmentVariables": {"PATH": f"{cli.parent}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
        }))
        if subprocess.run(["launchctl", "print", f"{domain}/{label}"], capture_output=True).returncode:
            run("launchctl", "bootstrap", domain, str(plist))
    elif sys.platform == "linux" and os.geteuid() == 0 and cli == Path("/root/.local/bin/omc"):
        units = Path("/etc/systemd/system")
        install(units / "omc-build-retire.service", b"""[Unit]
Description=Retire idle OMC worktrees after evidence capture
RequiresMountsFor=/root/scratch

[Service]
Type=oneshot
Environment=PATH=/root/.local/bin:/root/.npm-global/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=/root/.local/bin/omc build retire
StandardOutput=null
Nice=10
""")
        install(units / "omc-build-retire.timer", b"""[Unit]
Description=Check for finished OMC worktrees every six hours

[Timer]
OnCalendar=*-*-* 00,06,12,18:30:00
Persistent=true

[Install]
WantedBy=timers.target
""")
        run("systemctl", "daemon-reload")
        run("systemctl", "enable", "--now", "omc-build-retire.timer")
    else:
        raise SystemExit("Run on the Mac desktop or as root on the OMC droplet")


if __name__ == "__main__":
    main()
