"""Data-drive selection, bounded reads and borrowed transport ownership."""

from __future__ import annotations

import json
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from typing import cast

from tests.test_windows_updater import ENDPOINT, FakeStorage, table
from tools.usb_journal import EventJournal
from tools.usb_updater import Host, ScsiEvent
from tools.windows_data_volume import DataVolume
from tools.windows_updater import SECTOR, WindowsReadOnly, read_command

# Actual Rev17818 C005 geometry. Selection tests also move the data drive.
ROWS = [
    (0, 0, 0x0A, 106561536),
    (80, 1, 0x50, 7471104),
    (96, 1, 0x60, 7471104),
    (112, 1, 0x70, 7471104),
    (3, 2, 0x0C, 1048576),
    (2, 2, 0x0B, 1048576),
]


class LogicalDevice:
    def __init__(self) -> None:
        self.rows = list(ROWS)
        self.sector = SECTOR
        self.calls: list[tuple[bytes, int]] = []
        self.short = False
        self.fail = False
        self.count_changed = False
        self.selection_changed = False
        self.tables = 0

    def read(self, cdb: bytes, length: int) -> bytes:
        read_command(cdb, length)
        self.calls.append((cdb, length))
        if self.fail:
            raise OSError("original I/O failed")
        if cdb[1] == 5:
            result = table(self.rows)
            if length == 2:
                result = result[:2]
            else:
                self.tables += 1
                if self.count_changed:
                    result = b"\0\x05" + result[2:]
                if self.selection_changed and self.tables > 1:
                    changed = list(self.rows)
                    changed[0] = (7, 0, 0x0A, ROWS[0][3])
                    result = table(changed)
        elif cdb[1] == 0x12:
            result = struct.pack(">I", self.sector)
        else:
            assert cdb[1] == 0x13
            start, count = struct.unpack(">QI", cdb[3:15])
            result = b"".join(
                struct.pack("<Q", i) * (SECTOR // 8) for i in range(start, start + count)
            )
        return result[:-1] if self.short else result


class DataStorage(FakeStorage):
    def __init__(self) -> None:
        super().__init__()
        self.device = LogicalDevice()

    def read(self, handle: int, cdb: bytes, length: int) -> bytes:
        assert handle == 17 and not self.closed
        self.reads.append((cdb, length))
        return self.device.read(cdb, length)


class ModelHost:
    def __init__(self) -> None:
        self.device = LogicalDevice()
        self.tag = 0
        self.last_response = b""
        self.fault = ""

    def scsi(self, cdb: bytes, length: int) -> ScsiEvent:
        self.tag += 1
        self.last_response = self.device.read(cdb, length)
        event: ScsiEvent = {
            "kind": "BOT/SCSI",
            "cdb_hex": cdb.hex(),
            "cbw_hex": "",
            "requested_bytes": length,
            "direction": "IN",
            "before": {},
            "response_bytes": length,
            "csw": {"signature": "0x53425355", "tag": self.tag, "residue": 0, "status": 0},
        }
        if self.fault == "absent":
            del event["csw"]
        elif self.fault == "signature":
            event["csw"]["signature"] = "0"
        elif self.fault == "tag":
            event["csw"]["tag"] = self.tag + 1
        elif self.fault == "residue":
            event["csw"]["residue"] = 1
        elif self.fault == "status":
            event["csw"]["status"] = 1
        elif self.fault == "length":
            event["response_bytes"] = length - 1
        return event


class DataVolumeTests(unittest.TestCase):
    def test_actual_geometry_and_nonzero_shuffled_data_number(self) -> None:
        device = LogicalDevice()
        device.rows = [*ROWS[1:], (7, 0, 0x0A, ROWS[0][3])]
        volume = DataVolume(device.read)
        self.assertEqual((volume.sector_bytes, volume.capacity_bytes), (2048, 106561536))
        self.assertEqual(volume.metadata.drive.number, 7)
        self.assertEqual(volume.read_sectors(52031, 1), struct.pack("<Q", 52031) * 256)
        reads = [c for c, _ in device.calls if c[1] == 0x13]
        self.assertEqual(reads, [b"\xc0\x13\x07" + struct.pack(">QI", 52031, 1) + b"\0"])
        volume.finish()
        before = len(device.calls)
        with self.assertRaises(OSError):
            volume.read_sectors(0, 1)
        self.assertEqual(len(device.calls), before)

    def test_data_identity_is_not_selected_by_list_position_or_guess(self) -> None:
        alternatives = [
            ROWS[1:],
            [*ROWS, (4, 0, 0x0A, 2048)],
            [(0, 0, 0x0B, ROWS[0][3]), *ROWS[1:]],
            [(0, 2, 0x0A, ROWS[0][3]), *ROWS[1:]],
            [*ROWS, (4, 0, 0x11, 2048)],
            [(80, 0, 0x0A, ROWS[0][3]), *ROWS[1:]],
        ]
        for rows in alternatives:
            device = LogicalDevice()
            device.rows = rows
            with self.subTest(rows=rows), self.assertRaises((OSError, ValueError)):
                DataVolume(device.read)
            self.assertFalse(any(c[1] == 0x13 for c, _ in device.calls))

    def test_actual_sector_capacity_and_table_races_are_rejected(self) -> None:
        for field in ("sector", "capacity", "zero", "excess", "count", "selection"):
            device = LogicalDevice()
            if field == "sector":
                device.sector = 512
            elif field in ("capacity", "zero", "excess"):
                size = {"capacity": 2049, "zero": 0, "excess": (1 << 30) + 2048}[field]
                device.rows[0] = (0, 0, 0x0A, size)
            elif field == "count":
                device.count_changed = True
            else:
                device.selection_changed = True
            with self.subTest(field=field), self.assertRaises((OSError, ValueError)):
                DataVolume(device.read)
            self.assertFalse(any(c[1] == 0x13 for c, _ in device.calls))

    def test_read_extent_and_count_fail_before_io_and_poison_session(self) -> None:
        for start, count in (
            (-1, 1),
            (0, 0),
            (0, 5),
            (52032, 1),
            (52030, 3),
            (2**64, 1),
            (True, 1),
            (0, True),
        ):
            device = LogicalDevice()
            volume = DataVolume(device.read)
            before = len(device.calls)
            with self.subTest(start=start, count=count), self.assertRaises(ValueError):
                volume.read_sectors(start, count)
            with self.assertRaises(OSError):
                volume.read_sectors(0, 1)
            self.assertEqual(len(device.calls), before)

    def test_io_failure_or_short_read_never_retries_or_finishes(self) -> None:
        for short in (False, True):
            device = LogicalDevice()
            volume = DataVolume(device.read)
            device.short, device.fail = short, not short
            with self.assertRaises(OSError):
                volume.read_sectors(1, 4)
            count = len(device.calls)
            with self.assertRaises(OSError):
                volume.finish()
            self.assertEqual(len(device.calls), count)

    def test_finish_checks_whole_table_and_actual_data_sector(self) -> None:
        for change in ("system", "data", "sector"):
            device = LogicalDevice()
            volume = DataVolume(device.read)
            volume.read_sectors(0, 1)
            if change == "system":
                device.rows[1] = (80, 1, 0x50, 7473152)
            elif change == "data":
                device.rows[0] = (0, 0, 0x0A, ROWS[0][3] - 2048)
            else:
                device.sector = 512
            with self.subTest(change=change), self.assertRaises(OSError):
                volume.finish()
            count = len(device.calls)
            with self.assertRaises(OSError):
                volume.read_sectors(0, 1)
            self.assertEqual(len(device.calls), count)

    def test_other_thread_cannot_issue_io(self) -> None:
        device = LogicalDevice()
        volume = DataVolume(device.read)
        failures: list[BaseException] = []

        def other() -> None:
            try:
                volume.read_sectors(0, 1)
            except OSError as error:
                failures.append(error)

        before = len(device.calls)
        worker = threading.Thread(target=other)
        worker.start()
        worker.join()
        self.assertEqual(len(failures), 1)
        self.assertEqual(len(device.calls), before)

    def test_windows_borrows_same_handle_and_records_each_read(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            native = DataStorage()
            journal = EventJournal(Path(temporary))
            session = WindowsReadOnly(ENDPOINT, journal, native)
            volume = DataVolume.from_windows(session)
            volume.read_sectors(0, 4)
            volume.finish()
            self.assertFalse(native.closed)
            session.close()
            journal.seal()
            rows = [json.loads(line)["value"] for line in journal.path.read_text().splitlines()]
            issued = [r for r in rows if r.get("phase") == "issued"]
            complete = [r for r in rows if r.get("phase") == "complete"]
            self.assertEqual(len(issued), len(native.reads))
            self.assertEqual(len(issued), len(complete))
            self.assertTrue(
                all(c[:2] in (b"\xc0\x05", b"\xc0\x12", b"\xc0\x13") for c, _ in native.reads)
            )

    def test_windows_identity_change_stops_before_another_native_read(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            native = DataStorage()
            session = WindowsReadOnly(ENDPOINT, EventJournal(Path(temporary)), native)
            volume = DataVolume.from_windows(session)
            before = len(native.reads)
            native.same_handle = b"replacement"
            with self.assertRaises(OSError):
                volume.read_sectors(0, 1)
            self.assertEqual(len(native.reads), before)
            session.close()

    def test_model_requires_full_success_status_and_exact_length(self) -> None:
        host = ModelHost()
        volume = DataVolume.from_model(cast(Host, host))
        self.assertEqual(len(volume.read_sectors(0, 4)), 8192)
        volume.finish()
        for fault in ("absent", "signature", "tag", "residue", "status", "length"):
            host = ModelHost()
            volume = DataVolume.from_model(cast(Host, host))
            host.fault = fault
            with self.subTest(fault=fault), self.assertRaises(OSError):
                volume.read_sectors(0, 1)
            before = host.tag
            with self.assertRaises(OSError):
                volume.finish()
            self.assertEqual(host.tag, before)


if __name__ == "__main__":
    unittest.main()
