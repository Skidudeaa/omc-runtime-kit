import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from koth_journal import Journal, JournalCorruption, RECOVERY, owner_lock


class KothJournalTests(unittest.TestCase):
    def test_replay_is_sequential_and_constructor_does_not_create_a_journal(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "run" / "events.jsonl"
            journal = Journal(path)
            self.assertFalse(path.exists())
            first = journal.append("started", slots=7)
            prefix = path.read_bytes()
            second = journal.append("promoted", commit="abc", epoch=1)
            self.assertTrue(path.read_bytes().startswith(prefix))
            self.assertEqual([first, second], Journal(path).events())
            self.assertEqual([event["seq"] for event in journal.events()], [1, 2])

    def test_torn_tail_recovery_preserves_bytes_and_records_the_exact_discard(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            journal = Journal(path)
            journal.append("started", slots=1)
            prefix = path.read_bytes()
            torn = b'{"seq":2,"at":'
            with path.open("ab") as file:
                file.write(torn)
            with self.assertRaisesRegex(JournalCorruption, "unrepaired torn"):
                journal.events()
            with self.assertRaises(JournalCorruption):
                journal.append("promoted", epoch=1)
            recovery = journal.repair_tail()
            self.assertEqual(recovery["kind"], RECOVERY)
            self.assertEqual(recovery["data"], {"discarded": [{"offset": len(prefix), "length": len(torn),
                              "sha256": hashlib.sha256(torn).hexdigest()}]})
            self.assertTrue(path.read_bytes().startswith(prefix + torn + b"\n"))
            self.assertEqual(journal.events()[-1], recovery)
            unchanged = path.read_bytes()
            self.assertIsNone(journal.repair_tail())
            self.assertEqual(path.read_bytes(), unchanged)
            self.assertEqual(journal.append("stopped", reason="budget")["seq"], 3)

    def test_interrupted_recovery_can_be_repaired_without_removing_either_torn_line(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            journal = Journal(path)
            journal.append("started")
            with path.open("ab") as file:
                file.write(b'{"seq":2,\n{"seq":2,"kind":"journal.recovery","data":')
            original = path.read_bytes()
            recovery = journal.repair_tail()
            self.assertEqual(len(recovery["data"]["discarded"]), 2)
            self.assertTrue(path.read_bytes().startswith(original))
            self.assertEqual([e["seq"] for e in journal.events()], [1, 2])

    def test_middle_corruption_sequence_gaps_and_changed_recovery_bytes_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            journal = Journal(path)
            first = journal.append("started")
            prefix = path.read_bytes()
            normal = {"seq": 2, "at": first["at"], "kind": "stopped", "data": {}}
            path.write_bytes(prefix + b"not-json\n" + json.dumps(normal).encode() + b"\n")
            original = path.read_bytes()
            for operation in (journal.events, journal.repair_tail):
                with self.assertRaises(JournalCorruption):
                    operation()
            self.assertEqual(path.read_bytes(), original)
            normal["seq"] = 3
            path.write_bytes(prefix + json.dumps(normal).encode() + b"\n")
            with self.assertRaisesRegex(JournalCorruption, "sequence gap"):
                journal.repair_tail()
            path.write_bytes(prefix + b"torn")
            journal.repair_tail()
            path.write_bytes(path.read_bytes().replace(b"torn\n", b"worn\n", 1))
            with self.assertRaisesRegex(JournalCorruption, "unaccounted malformed"):
                journal.events()

    def test_complete_record_without_newline_is_retained_when_appending(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            journal = Journal(path)
            first = journal.append("started")
            path.write_bytes(path.read_bytes().rstrip(b"\n"))
            prefix = path.read_bytes()
            self.assertEqual(journal.events(), [first])
            second = journal.append("stopped")
            self.assertTrue(path.read_bytes().startswith(prefix + b"\n"))
            self.assertEqual(journal.events(), [first, second])

    def test_another_process_cannot_own_a_live_engine(self):
        program = """from koth_journal import owner_lock
import sys
try:
    with owner_lock(sys.argv[1]):
        pass
except BlockingIOError:
    raise SystemExit(7)
"""
        with tempfile.TemporaryDirectory() as directory:
            command = [sys.executable, "-c", program, directory]
            with owner_lock(directory):
                blocked = subprocess.run(command, cwd=Path(__file__).parent, capture_output=True, text=True)
                self.assertEqual(blocked.returncode, 7, blocked.stderr)
            admitted = subprocess.run(command, cwd=Path(__file__).parent, capture_output=True, text=True)
            self.assertEqual(admitted.returncode, 0, admitted.stderr)


if __name__ == "__main__":
    unittest.main()
