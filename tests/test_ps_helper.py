"""macOS ps space-pads day-of-month; identity must match on days 1 through 9."""
import contextlib
import io
import json
from pathlib import Path
import runpy
import sys
import time
from types import SimpleNamespace
import unittest
from unittest import mock


class ProcessIdentityFormatTests(unittest.TestCase):
    def test_all_identity_surfaces_match_ps_day_padding(self):
        for day, expected in ((2, "Fri Oct  2 14:00:00 2026"), (12, "Mon Oct 12 14:00:00 2026")):
            stamp = time.mktime((2026, 10, day, 14, 0, 0, 0, 0, -1))
            proc = SimpleNamespace(pid=123, create_time=lambda: stamp, cmdline=lambda: ["fixture"], children=lambda **kw: [])
            fake = SimpleNamespace(Process=lambda pid: proc, NoSuchProcess=ProcessLookupError)
            for args in (["-o", "lstart=", "-p", "123"], ["--omc-ancestors", "123", "123"], ["--omc-descendants", "123"]):
                with self.subTest(day=day, args=args), mock.patch.dict(sys.modules, {"psutil": fake}), \
                     mock.patch.object(sys, "argv", ["ps", *args]), contextlib.redirect_stdout(io.StringIO()) as output:
                    with self.assertRaises(SystemExit) as ended:
                        runpy.run_path(str(Path(__file__).resolve().parents[1] / "runtime/ps.sh"))
                    self.assertEqual(ended.exception.code, 0)
                    text = output.getvalue().strip()
                    actual = json.loads(text)[0]["started"] if args[0].startswith("--") else text
                    self.assertEqual(actual, expected)
