"""Actual protocol and Win32-buffer contracts; no Windows driver/device is run."""

from __future__ import annotations

import ctypes
import io
import json
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from typing import cast
from unittest.mock import patch

from aspex_manager.windows import HANDLE, U32, NativeFunction
from hardware.reader.image import encode
from tools.usb_journal import EventJournal
from tools.windows_updater import (
    MAX_TRANSFER,
    SCSI_ADDRESS,
    SECTOR,
    SPT,
    STORAGE_NUMBER,
    SYSTEM_TAGS,
    Endpoint,
    Metadata,
    PassThrough,
    StorageApi,
    WindowsReadOnly,
    logical_table,
    main,
    packet,
    port_key,
    read_command,
    readback_plan,
    response,
    sha,
    strings,
)

ENDPOINT = Endpoint(r"\\?\usbstor#disk&fixture", "a" * 64, "b" * 64)
ADDRESS = struct.pack("<IBBBB", 8, 2, 3, 4, 0)
# Shuffled/nonsequential drive numbers prove tags are resolved from the table.
ROWS = [(8, 1, 0x70, 7 << 20), (3, 0, 0, 103 << 20), (2, 1, 0x50, 7 << 20), (6, 1, 0x60, 7 << 20)]


def table(rows: list[tuple[int, int, int, int]] | None = None) -> bytes:
    rows = ROWS if rows is None else rows
    return struct.pack(">H", len(rows)) + b"".join(struct.pack(">BBBQ", *row) for row in rows)


def multistring(*values: str) -> bytes:
    return ("\0".join(values) + "\0\0").encode("utf-16-le")


class FakeStorage:
    def __init__(self) -> None:
        self.image = encode(bytes(range(256)) * 35)
        self.table = table()
        self.devices: tuple[Endpoint, ...] = (ENDPOINT,)
        self.same_handle = b"actual storage query fixture"
        self.reads: list[tuple[bytes, int]] = []
        self.closed = False
        self.opened = False
        self.short = False
        self.bad_sector = False
        self.bad_count = False
        self.count_changed = False
        self.corrupt = False
        self.late_change = False
        self.fail = False
        self.close_fail = False
        self.open_change = False

    def endpoints(self) -> tuple[Endpoint, ...]:
        return self.devices

    def open(self, endpoint: Endpoint) -> int:
        assert endpoint == ENDPOINT
        self.opened = True
        if self.open_change:
            self.devices = (replace(ENDPOINT, port_sha256="c" * 64),)
        return 17

    def close(self, handle: int) -> None:
        assert handle == 17
        if self.close_fail:
            raise OSError("unknown close")
        self.closed = True

    def identity(self, handle: int) -> bytes:
        assert handle == 17 and not self.closed
        return self.same_handle

    def read(self, handle: int, cdb: bytes, length: int) -> bytes:
        assert handle == 17 and not self.closed
        read_command(cdb, length)
        self.reads.append((cdb, length))
        if self.fail:
            raise OSError("native failure")
        if cdb[1] == 5:
            if length == 2:
                data = bytes((0, 9)) if self.bad_count else self.table[:2]
            else:
                data = self.table
                if self.count_changed:
                    data = bytes((0, 3)) + data[2:]
                if self.late_change and len(self.reads) > 10:
                    changed = list(ROWS)
                    changed[0] = (8, 1, 0x70, 8 << 20)
                    data = table(changed)
        elif cdb[1] == 0x12:
            data = struct.pack(">I", 512 if self.bad_sector else SECTOR)
        else:
            assert cdb[1] == 0x13 and cdb[2] in (2, 6, 8)
            start, count = struct.unpack(">QI", cdb[3:15])
            data = self.image[start * SECTOR : (start + count) * SECTOR].ljust(
                count * SECTOR, b"\xff"
            )
            if self.corrupt:
                data = bytes((data[0] ^ 1,)) + data[1:]
        return data[:-1] if self.short else data


class ProtocolTests(unittest.TestCase):
    def test_only_exact_data_in_cdbs_survive(self) -> None:
        for count in range(9):
            read_command(bytes((0xC0, 5, count)) + bytes(13), 2 + 11 * count)
        for drive in (0, 2, 255):
            read_command(bytes((0xC0, 0x12, drive)) + bytes(13), 4)
            for count in range(1, 5):
                read_command(
                    bytes((0xC0, 0x13, drive)) + struct.pack(">QI", 12, count) + b"\0",
                    count * SECTOR,
                )
        examples = [
            (bytes((0xC1, 0x23, 2)) + struct.pack(">QI", 0, 1) + b"\0", SECTOR),
            (bytes.fromhex("c1200008000500000000000000000000"), 0),
            (bytes.fromhex("c106").ljust(16, b"\0"), 0),
            (bytes((0xC0, 5, 9)) + bytes(13), 101),
            (bytes((0xC0, 0x12, 2, 1)) + bytes(12), 4),
            (bytes((0xC0, 0x13, 2)) + struct.pack(">QI", 0, 0) + b"\0", 0),
            (bytes((0xC0, 0x13, 2)) + struct.pack(">QI", 0, 5) + b"\0", 5 * SECTOR),
            (bytes((0xC0, 0x13, 2)) + struct.pack(">QI", 2**64 - 1, 2) + b"\0", 2 * SECTOR),
            (b"\xc0\x05" + bytes(13), 2),
        ]
        for cdb, size in examples:
            with self.subTest(cdb=cdb.hex()), self.assertRaises(ValueError):
                read_command(cdb, size)

    def test_real_table_tags_and_malformed_metadata(self) -> None:
        metadata = Metadata(table(), ((8, SECTOR), (2, SECTOR), (6, SECTOR)))
        self.assertEqual([d.number for d in metadata.systems()], [2, 6, 8])
        rows = [list(ROWS) for _ in range(6)]
        rows[0][0] = (2, 1, 0x70, 7 << 20)
        rows[1][0] = (8, 1, 0x50, 7 << 20)
        rows[2][0] = (8, 0, 0x70, 7 << 20)
        rows[3][0] = (8, 1, 0x70, 7)
        rows[4][1] = (3, 0, 0, 0)
        rows[5][1] = (3, 0, 0, 2 << 30)
        for raw in [b"", b"\0\0", table()[:-1], table() + b"\0", *(table(r) for r in rows)]:
            with self.subTest(raw=raw.hex()), self.assertRaises(ValueError):
                logical_table(raw)
        for sectors in (
            ((2, SECTOR), (6, SECTOR)),
            ((2, SECTOR), (6, SECTOR), (8, 512)),
            ((2, SECTOR), (2, SECTOR), (6, SECTOR)),
        ):
            with self.assertRaises(ValueError):
                Metadata(table(), sectors).systems()

    def test_reader_port_hash_semantics_are_preserved(self) -> None:
        path = "PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(7)#USB(2)"
        expected = sha(("pci-usb-location-v2\n" + path).encode())
        self.assertEqual(port_key(multistring(path.lower())), expected)
        self.assertEqual(port_key(multistring("ACPI(_SB_)#ACPI(PCI0)", path)), expected)
        for raw in (
            b"",
            multistring(path)[:-2],
            multistring(path, path),
            multistring(path, path[:-2] + "3)"),
            multistring(path.replace("USB(7)", "USB(256)")),
            multistring("USBROOT(0)#USB(1)"),
            multistring(""),
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                port_key(raw)
        self.assertEqual(strings(multistring("b", "a")), ("A", "B"))
        for value in ("\u0131", "\u017f", "\u00df"):
            with self.assertRaises(ValueError):
                strings(multistring(value))


class BufferTests(unittest.TestCase):
    def test_native_layout_and_exact_reply(self) -> None:
        cdb = bytes((0xC0, 0x13, 2)) + struct.pack(">QI", 7, 4) + b"\0"
        buffer = packet(cdb, MAX_TRANSFER, ADDRESS, 7)
        header = PassThrough.from_buffer(buffer)
        self.assertEqual((header.path, header.target, header.lun), (3, 4, 0))
        self.assertEqual((header.direction, header.cdb_length, header.timeout), (1, 16, 10))
        self.assertEqual(
            (header.data_offset % 8, header.sense_offset), (0, ctypes.sizeof(PassThrough))
        )
        request = buffer.raw
        data = bytes(range(256)) * 32
        buffer[header.data_offset : header.data_offset + MAX_TRANSFER] = [bytes((v,)) for v in data]
        self.assertEqual(response(buffer, request, len(buffer)), data)

    def test_native_reply_rejects_lengths_offsets_status_sense(self) -> None:
        cdb = bytes((0xC0, 0x12, 2)) + bytes(13)
        for fault in (
            "short",
            "returned",
            "offset",
            "sense_offset",
            "status",
            "sense",
            "cdb",
            "direction",
            "sense_length",
            "target",
        ):
            buffer = packet(cdb, 4, ADDRESS, 0)
            request = buffer.raw
            header = PassThrough.from_buffer(buffer)
            returned = len(buffer)
            if fault == "short":
                header.transfer -= 1
            elif fault == "returned":
                returned -= 1
            elif fault == "offset":
                header.data_offset = 0
            elif fault == "sense_offset":
                header.sense_offset = len(buffer) + 1
            elif fault == "status":
                header.status = 2
            elif fault == "sense":
                buffer[header.sense_offset] = b"\x70"
            elif fault == "cdb":
                header.cdb[1] ^= 1
            elif fault == "direction":
                header.direction = 0
            elif fault == "sense_length":
                header.sense_length = 255
            elif fault == "target":
                header.target = 9
            with self.subTest(fault=fault), self.assertRaises(OSError):
                response(buffer, request, returned)
        for address, alignment in ((ADDRESS[:-1], 0), (ADDRESS[:-1] + b"\1", 0), (ADDRESS, 15)):
            with self.assertRaises(ValueError):
                packet(cdb, 4, address, alignment)


class NativeBoundaryTests(unittest.TestCase):
    def test_synchronous_buffered_ioctl_has_no_output_data_path(self) -> None:
        api = StorageApi.__new__(StorageApi)
        calls: list[int] = []

        def control(*args: object) -> int:
            self.assertEqual((args[0], args[1], args[7]), (17, SPT, None))
            self.assertIs(args[2], args[4])
            self.assertEqual(args[3], args[5])
            buffer = cast(ctypes.Array[ctypes.c_char], args[4])
            header = PassThrough.from_buffer(buffer)
            self.assertEqual(header.direction, 1)
            self.assertEqual(bytes(header.cdb), b"\xc0\x12\x02" + bytes(13))
            self.assertEqual(header.transfer, 4)
            buffer[header.data_offset : header.data_offset + 4] = [b"\0", b"\0", b"\x08", b"\0"]
            ctypes.cast(cast(HANDLE, args[6]), ctypes.POINTER(U32))[0] = len(buffer)
            calls.append(1)
            return 1

        api.control = cast(NativeFunction, control)
        with patch.object(StorageApi, "query", return_value=ADDRESS):
            self.assertEqual(api.read(17, b"\xc0\x12\x02" + bytes(13), 4), b"\0\0\x08\0")
            with self.assertRaises(ValueError):
                api.read(17, b"\xc1\x23\x02" + struct.pack(">QI", 0, 1) + b"\0", SECTOR)
        self.assertEqual(calls, [1])

    def test_same_handle_storage_properties_are_strict(self) -> None:
        api = StorageApi.__new__(StorageApi)
        device = bytearray(36)
        struct.pack_into("<II", device, 0, 36, 36)
        struct.pack_into("<I", device, 28, 7)
        adapter = bytearray(32)
        struct.pack_into("<IIIIII", adapter, 0, 32, 32, MAX_TRANSFER, 4, 7, 0)
        adapter[24] = 7
        number = struct.pack("<III", 7, 42, 0xFFFFFFFF)

        def query(handle: int, code: int, source: bytes, size: int) -> bytes:
            self.assertEqual(handle, 17)
            self.assertEqual(source, b"")
            if code == STORAGE_NUMBER:
                self.assertEqual(size, 12)
                return number
            self.assertEqual((code, size), (SCSI_ADDRESS, 8))
            return ADDRESS

        def descriptor(handle: int, kind: int) -> bytes:
            self.assertEqual(handle, 17)
            return bytes(device if kind == 0 else adapter)

        with (
            patch.object(StorageApi, "descriptor", side_effect=descriptor),
            patch.object(StorageApi, "query", side_effect=query),
        ):
            original = api.identity(17)
            self.assertGreater(len(original), 80)
            for field, value in (
                ("bus", 3),
                ("type", 5),
                ("adapter", 3),
                ("transfer", 1024),
                ("alignment", 15),
                ("partition", 1),
            ):
                saved_device, saved_adapter, saved_number = bytes(device), bytes(adapter), number
                if field == "bus":
                    struct.pack_into("<I", device, 28, value)
                elif field == "type":
                    device[8] = value
                elif field == "adapter":
                    adapter[24] = value
                elif field == "transfer":
                    struct.pack_into("<I", adapter, 8, value)
                elif field == "alignment":
                    struct.pack_into("<I", adapter, 16, value)
                else:
                    number = struct.pack("<III", 7, 42, value)
                with self.subTest(field=field), self.assertRaises(OSError):
                    api.identity(17)
                device[:], adapter[:], number = saved_device, saved_adapter, saved_number
            self.assertEqual(api.identity(17), original)


class SessionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.journal = EventJournal(Path(self.temporary.name))
        self.fake = FakeStorage()

    def connect(self) -> WindowsReadOnly:
        connection = WindowsReadOnly(ENDPOINT, self.journal, self.fake)
        self.addCleanup(connection.close)
        return connection

    def test_all_three_actual_replicas_use_only_read_cdbs_and_seal_evidence(self) -> None:
        connection = self.connect()
        result = connection.verify_replicas(self.fake.image)
        self.assertTrue(result["complete"])
        self.assertFalse(result["physical_admission"])
        self.assertFalse(result["full_nand_backup"])
        cdbs = [c for c, _ in self.fake.reads]
        self.assertTrue(all(c[0] == 0xC0 for c in cdbs))
        actual_reads = [c for c in cdbs if c[1] == 0x13]
        self.assertEqual([c[2] for c in actual_reads], [2, 2, 6, 6, 8, 8])
        self.assertEqual(
            [struct.unpack(">QI", c[3:15]) for c in actual_reads[:2]], [(0, 4), (4, 1)]
        )
        connection.close()
        receipt = self.journal.seal()
        self.assertTrue(receipt["sealed"])
        rows = [json.loads(line)["value"] for line in self.journal.path.read_text().splitlines()]
        self.assertEqual(
            len([row for row in rows if row.get("phase") == "issued"]), len(self.fake.reads)
        )
        self.assertEqual(
            len([row for row in rows if row.get("phase") == "complete"]), len(self.fake.reads)
        )
        self.assertEqual(rows[-1]["kind"], "windows-updater-close")

    def test_bad_image_is_rejected_before_any_cdb(self) -> None:
        connection = self.connect()
        with self.assertRaises(ValueError):
            connection.verify_replicas(b"bad")
        self.assertEqual(self.fake.reads, [])

    def test_any_read_failure_poisoned_without_retry_or_extra_commands(self) -> None:
        for fault in (
            "short",
            "bad_sector",
            "bad_count",
            "count_changed",
            "corrupt",
            "late_change",
            "fail",
        ):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as directory:
                api = FakeStorage()
                setattr(api, fault, True)
                connection = WindowsReadOnly(ENDPOINT, EventJournal(Path(directory)), api)
                with self.assertRaises((ValueError, OSError)):
                    connection.verify_replicas(api.image)
                count = len(api.reads)
                with self.assertRaises(OSError):
                    connection.metadata()
                self.assertEqual(len(api.reads), count)
                connection.close()
                self.assertTrue(api.closed)

    def test_identity_and_ambiguity_are_checked_before_cdbs(self) -> None:
        for changed in (
            (),
            (ENDPOINT, ENDPOINT),
            (replace(ENDPOINT, instance_sha256="c" * 64),),
            (replace(ENDPOINT, port_sha256="c" * 64),),
        ):
            self.fake.devices = changed
            with self.assertRaises(OSError):
                WindowsReadOnly(ENDPOINT, self.journal, self.fake)
            self.assertFalse(self.fake.opened)
        self.fake.devices = (ENDPOINT,)
        connection = self.connect()
        self.fake.same_handle = b"rebound"
        with self.assertRaises(OSError):
            connection.metadata()
        self.assertEqual(self.fake.reads, [])

    def test_open_race_and_unknown_close_preserve_failure(self) -> None:
        self.fake.open_change = True
        with self.assertRaises(OSError):
            self.connect()
        self.assertTrue(self.fake.closed)
        self.fake = FakeStorage()
        connection = WindowsReadOnly(ENDPOINT, self.journal, self.fake)
        self.fake.close_fail = True
        with self.assertRaises(OSError):
            connection.close()
        self.assertEqual(connection._handle, 17)
        with self.assertRaises(OSError):
            connection.metadata()
        self.fake.close_fail = False
        with self.assertRaisesRegex(OSError, "close already failed"):
            connection.close()
        self.assertFalse(self.fake.closed)

    def test_journal_failure_prevents_next_native_call(self) -> None:
        connection = self.connect()
        with patch.object(self.journal, "append", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                connection.metadata()
        self.assertEqual(self.fake.reads, [])
        with self.assertRaises(OSError):
            connection.metadata()
        self.assertEqual(self.fake.reads, [])

    def test_read_only_dry_run_uses_real_sb_gate_and_no_windows_loader(self) -> None:
        root = Path(self.temporary.name)
        reference, saved = root / "reference.sb", root / "metadata.json"
        reference.write_bytes(self.fake.image)
        saved.write_text(
            json.dumps(
                {
                    "logical_table_hex": table().hex(),
                    "sectors": [[2, SECTOR], [6, SECTOR], [8, SECTOR]],
                }
            )
        )
        stdout = io.StringIO()
        with (
            patch(
                "sys.argv",
                ["windows_updater", "--metadata", str(saved), "--reference-sb", str(reference)],
            ),
            patch.object(StorageApi, "__init__", side_effect=AssertionError("native open")),
            redirect_stdout(stdout),
        ):
            main()
        result = json.loads(stdout.getvalue())
        self.assertTrue(result["dry_run"])
        self.assertFalse(result["device_opened"])
        self.assertEqual([row["tag"] for row in result["systems"]], list(SYSTEM_TAGS))
        small = table([(d, k, t, 2048 if k == 1 else n) for d, k, t, n in ROWS])
        with self.assertRaises(ValueError):
            readback_plan(Metadata(small, ((2, SECTOR), (6, SECTOR), (8, SECTOR))), self.fake.image)


if __name__ == "__main__":
    unittest.main()
