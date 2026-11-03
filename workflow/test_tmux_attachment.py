"""Exercise attachment file flags against a private tmux server; no agents run."""
import os
from pathlib import Path
import pty
import shutil
import signal
import subprocess
import sys
import time
import unittest
import uuid


@unittest.skipUnless(shutil.which("tmux"), "tmux is required")
class TmuxAttachmentTests(unittest.TestCase):
    def test_shell_flag_reset_does_not_freeze_attached_server(self):
        socket = "omc-attachment-test-" + uuid.uuid4().hex
        command = ["tmux", "-L", socket]
        env = {k: v for k, v in os.environ.items() if k not in {"TMUX", "TMUX_PANE"}}
        env.update(TERM="xterm-256color", PYTHONPATH=str(Path(__file__).resolve().parent))
        master, shell = pty.openpty()
        child = None
        server_pid = None

        def query(*args):
            return subprocess.run([*command, *args], stdin=subprocess.DEVNULL,
                                  capture_output=True, text=True, timeout=3, env=env, check=True).stdout

        try:
            query("-f", "/dev/null", "new-session", "-d", "-s", "fixture", "/bin/sleep 60")
            server_pid = int(query("display-message", "-p", "#{pid}").strip())
            # Only redirect the fixture's attachment to its private socket.
            code = (
                "import os,subprocess,launcher\n"
                "run=subprocess.run\n"
                f"launcher.subprocess.run=lambda args,**kw: run([args[0],'-L',{socket!r},*args[1:]],**kw)\n"
                "raise SystemExit(launcher.attach_session('fixture',dict(os.environ)))\n"
            )
            child = subprocess.Popen([sys.executable, "-c", code], stdin=shell, stdout=shell, stderr=shell, env=env)
            deadline = time.monotonic() + 5
            while not query("list-clients", "-F", "#{client_pid}").strip():
                if child.poll() is not None or time.monotonic() >= deadline:
                    self.fail("fixture attachment did not become ready")
                time.sleep(0.05)
            self.assertTrue(os.get_blocking(shell), "tmux changed the shell's shared file flags")
            os.set_blocking(shell, False)
            os.set_blocking(shell, True)
            os.write(master, b"x")
            time.sleep(0.05)
            self.assertEqual(query("list-panes", "-F", "#{pane_dead}").strip(), "0")
            query("detach-client", "-s", "fixture")
            self.assertEqual(child.wait(timeout=3), 0)
        finally:
            try:
                query("kill-server")
            except (subprocess.SubprocessError, OSError):
                if server_pid is not None:
                    try:
                        os.kill(server_pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            if child is not None and child.poll() is None:
                child.kill()
                child.wait(timeout=3)
            os.close(shell)
            os.close(master)


if __name__ == "__main__":
    unittest.main()
