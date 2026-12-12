"""Actual preflight tails must be retained and checked, never assumed erased."""

from __future__ import annotations

import gzip
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.audit_model_delta import baseline, review, sha


class DeltaAuditTests(unittest.TestCase):
    def test_distinct_replica_tails_and_all_read_responses_are_verified(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            base = b"A" * 2048 + b"B" * 13
            target = base + b"target" * 31
            desired = target.ljust(4096, b"\xff")
            originals = {drive: base.ljust(4096, bytes([drive])) for drive in (80, 96, 112)}
            records = []
            transactions = []

            def event(drive: int, start: int, count: int, data: bytes, write: bool) -> None:
                cdb = bytes([0xC1 if write else 0xC0, 0x23 if write else 0x13, drive])
                cdb += struct.pack(">QI", start, count) + b"\0"
                transactions.append(
                    {
                        "kind": "BOT/SCSI",
                        "cdb_hex": cdb.hex(),
                        "direction": "OUT" if write else "IN",
                        "requested_bytes": count * 2048,
                        "response_bytes": len(data),
                        "response_sha256": sha(data),
                        "csw": {"status": 0, "residue": 0},
                    }
                )

            for drive, original in originals.items():
                path = directory / f"base-preimage-{drive}.bin"
                path.write_bytes(original)
                records.append(
                    {
                        "drive": drive,
                        "tag": hex(drive),
                        "base_actual_span_sha256": sha(original),
                        "base_actual_tail_sha256": sha(original[len(base) :]),
                        "base_preimage_path": path.name,
                        "writes": 1,
                        "reads": 2,
                        "changed_sectors": 1,
                        "matches_input": True,
                        "original_bytes_sha256": sha(target),
                    }
                )
                event(drive, 0, 2, original, False)
            for drive in (112, 96, 80):
                event(drive, 1, 1, b"", True)
                event(drive, 0, 2, desired, False)
            table = struct.pack(">H", 4)
            table += b"".join(struct.pack(">BBBQ", drive, 1, drive, 4096) for drive in originals)
            table += struct.pack(">BBBQ", 0, 0, 0, 8192)
            session = {
                "logical_table_hex": table.hex(),
                "transactions": transactions,
                "staging": [{"restored_before_cpu_resume": True}],
                "firmware_transfers": records,
                "preflight_complete_before_writes": True,
                "first_failure": None,
            }
            expected = {"span_sectors": 2, "fixture": "no firmware identity is claimed"}
            raw = json.dumps(session).encode()
            compressed = gzip.compress(raw)
            (directory / "usb-session.json.gz").write_bytes(compressed)
            (directory / "rsp-wire.jsonl.gz").write_bytes(gzip.compress(b"synthetic fixture"))
            report = {
                "usb_log": {
                    "path": "usb-session.json.gz",
                    "gzip_sha256": sha(compressed),
                    "raw_sha256": sha(raw),
                },
                "exit_code": 0,
                "seed_unchanged": True,
                "candidate_sha256": sha(target),
                "seed_sha256": "fixture",
                "qemu_sha256": "fixture",
                "updater_sha256": "fixture",
                "deployment": {"mode": "compatible-system-sector-delta", "offline_plan": expected},
            }
            (directory / "run.json").write_text(json.dumps(report))
            with patch("tools.audit_model_delta.plan", return_value=expected):
                result = review(directory, base, target)
                self.assertEqual(result["status"], "PASS")
                self.assertEqual(result["write_order"], [112, 96, 80])
                self.assertEqual(result["written_sectors_by_drive"], {"80": 1, "96": 1, "112": 1})
                (directory / "base-preimage-96.bin").write_bytes(originals[80])
                with self.assertRaisesRegex(ValueError, "preimage differs"):
                    review(directory, base, target)

    def test_historical_recovery_requires_exact_size_prefix_and_both_hashes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            base = b"original"
            original = base.ljust(2048, b"\x15")
            item = {
                "drive": 80,
                "base_actual_span_sha256": sha(original),
                "base_actual_tail_sha256": sha(original[len(base) :]),
            }
            with self.assertRaisesRegex(ValueError, "non-0xff"):
                baseline(directory, item, base, 1, None)
            path = directory / "drive-80.bin"
            path.write_bytes(original)
            self.assertEqual(baseline(directory, item, base, 1, directory), original)
            with self.assertRaisesRegex(ValueError, "preimage differs"):
                baseline(directory, item, b"different", 1, directory)
            path.write_bytes(original[:-1])
            with self.assertRaisesRegex(ValueError, "wrong size"):
                baseline(directory, item, base, 1, directory)


if __name__ == "__main__":
    unittest.main()
