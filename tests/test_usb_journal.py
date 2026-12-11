"""Long transfer evidence stays append-only, bounded and independently auditable."""

from __future__ import annotations

import gzip
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from emulator.tests.test_usb_staging import MemoryRSP
from tools.json_data import load_object, object_value
from tools.usb_journal import EventJournal, events, load_session
from tools.usb_updater import Host


class JournalTests(unittest.TestCase):
    def test_detailed_transfers_append_without_retaining_or_rewriting_old_events(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            host = Host(MemoryRSP(), directory, incremental=True)
            journal = directory / "usb-events.jsonl"
            host.transactions.append({"kind": "control", "after": {}, "response_hex": "42"})
            host.save()
            prefix = journal.read_bytes()
            inode = journal.stat().st_ino
            for index in range(200):
                host.transactions.append({"kind": "BOT/SCSI", "after": {}, "index": index})
                host.staging.append({"data_hex": "ab" * 8192, "restored_before_cpu_resume": True})
                host.mmio_writes.append({"offset": "0x800", "value": "0x80000001"})
                host.save()
                self.assertEqual(
                    (len(host.transactions), len(host.staging), len(host.mmio_writes)), (0, 0, 0)
                )
            self.assertEqual(journal.stat().st_ino, inode)
            with journal.open("rb") as source:
                self.assertEqual(source.read(len(prefix)), prefix)
            self.assertLess(journal.stat().st_size, 4 * 1024 * 1024)
            host.finish_log()
            summary = load_object(directory / "usb-session.json")
            self.assertLess((directory / "usb-session.json").stat().st_size, 4096)
            self.assertFalse(journal.exists())
            rows = list(events(directory, summary, "transactions"))
            self.assertEqual(len(rows), 201)
            self.assertEqual([row["index"] for row in rows[1:]], list(range(200)))
            self.assertEqual(len(list(events(directory, summary, "staging"))), 200)

    def test_nested_control_cannot_freeze_unfinished_scsi_event(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            host = Host(MemoryRSP(), directory, incremental=True)
            outer: dict[str, object] = {"kind": "BOT/SCSI"}
            host.transactions.extend([outer, {"kind": "control", "after": {}}])
            host.save()
            self.assertEqual(len(host.transactions), 2)
            outer.update(after={}, csw={"status": 0})
            host.save()
            host.finish_log()
            rows = list(
                events(directory, load_object(directory / "usb-session.json"), "transactions")
            )
            self.assertEqual(rows, [outer, {"kind": "control", "after": {}}])

    def test_failure_finalization_retains_partial_transaction_and_dma_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            host = Host(MemoryRSP(), directory, incremental=True)
            host.transactions.append({"kind": "BOT/SCSI", "before": {"pc": "0x1234"}})
            host.staging.append({"restored_before_cpu_resume": False})
            host.log["first_failure"] = "restore failed; CPU was not resumed"
            host.finish_log()
            summary = load_object(directory / "usb-session.json")
            self.assertEqual(len(list(events(directory, summary, "transactions"))), 1)
            staging = list(events(directory, summary, "staging"))
            self.assertEqual(len(staging), 1)
            self.assertFalse(staging[0]["restored_before_cpu_resume"])
            self.assertEqual(summary["first_failure"], host.log["first_failure"])

    def test_interrupted_and_failed_writes_never_become_acceptance_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            journal = EventJournal(Path(temporary))
            journal.append("transactions", [{"kind": "control", "after": {}}])
            retained = journal.path.read_bytes()
            with self.assertRaisesRegex(ValueError, "incomplete"):
                list(events(Path(temporary), {"event_log": journal.receipt()}, "transactions"))
            with patch("tools.usb_journal.os.fsync", side_effect=OSError("disk failed")):
                with self.assertRaises(OSError):
                    journal.append("transactions", [{"kind": "BOT/SCSI"}])
            self.assertTrue(journal.path.read_bytes().startswith(retained))
            with self.assertRaisesRegex(RuntimeError, "cannot be sealed"):
                journal.seal()
            with self.assertRaisesRegex(RuntimeError, "no longer writable"):
                journal.append("transactions", [])
            with self.assertRaises(FileExistsError):
                EventJournal(Path(temporary))

    def test_sealed_corruption_and_changed_counts_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            journal = EventJournal(directory)
            journal.append("transactions", [{"kind": "control", "after": {}}])
            receipt = journal.seal()
            changed = dict(receipt, records=2)
            with self.assertRaisesRegex(ValueError, "counts mismatch"):
                list(events(directory, {"event_log": changed}, "transactions"))
            path = directory / str(receipt["path"])
            with path.open("ab") as output:
                output.write(b"corrupt")
            with self.assertRaisesRegex(ValueError, "compressed hash"):
                list(events(directory, {"event_log": receipt}, "transactions"))
            self.assertTrue(journal.path.exists())

    def test_historical_json_remains_readable_with_streamed_hash_verification(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            raw = json.dumps({"transactions": [{"kind": "control"}], "staging": []}).encode()
            compressed = gzip.compress(raw)
            path = directory / "usb-session.json.gz"
            path.write_bytes(compressed)
            receipt = {
                "path": path.name,
                "raw_sha256": hashlib.sha256(raw).hexdigest(),
                "gzip_sha256": hashlib.sha256(compressed).hexdigest(),
            }
            with patch.object(Path, "read_bytes", side_effect=AssertionError("whole-file read")):
                session = load_session(directory, receipt)
                self.assertEqual(
                    list(events(directory, session, "transactions")), [{"kind": "control"}]
                )
            self.assertEqual(object_value(session)["staging"], [])


if __name__ == "__main__":
    unittest.main()
