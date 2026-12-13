"""Read-only maintenance stream parsing and exact cleanup scope gates."""

import struct
import unittest
import zlib
from typing import cast

from migration.model_helper import (
    Capture,
    ReadOnlyRSP,
    startup_diagnostic,
    verify_startup_helper,
)
from migration.plan import make_plan
from migration.receipt import verify_transformed_inventory
from migration.snapshot import FileRecord
from tests.test_migration import profile, settings
from tools.model_protocol import QMP


def frame(
    kind: int,
    index: int,
    data: bytes = b"",
    name: bytes = b"",
    *,
    total: int | None = None,
    offset: int = 0,
    status: int = 0,
    attributes: int = 0,
) -> bytes:
    header = struct.pack(
        "<10I",
        0x31434D41,
        kind,
        index,
        len(data) if total is None else total,
        offset,
        len(data),
        attributes,
        len(name),
        status,
        0,
    )
    return header + name.ljust(520, b"\0") + data


class Frames:
    def __init__(self, frames: list[bytes]) -> None:
        self.frames = []
        for sequence, data in enumerate(frames):
            data = data[:36] + struct.pack("<I", sequence) + data[40:]
            self.frames.append(data)
        self.index = 0

    def reg(self, number: int) -> int:
        return 0x1000 if number == 15 else 0x2000

    def read(self, address: int, count: int) -> bytes:
        at = address - 0x2000
        return self.frames[self.index][at : at + count]

    def command(self, command: str) -> str:
        if command == "s":
            self.index += 1
        return "OK"

    def run(self, seconds: float) -> None:
        del seconds


class CaptureProtocolTests(unittest.TestCase):
    def capture(self, frames: list[bytes], mode: str = "uninstall") -> Capture:
        result = Capture(cast(ReadOnlyRSP, Frames(frames)), cast(QMP, None), profile(), mode, [])
        result.callback = 0x1000
        return result

    def test_empty_utf16_and_split_file_frames_match_challenge(self) -> None:
        name = "用户.bin".encode("utf-16le")
        data = [
            frame(6, 0, bytes(400)),
            frame(1, 0, name=b"z\0", total=0),
            frame(1, 1, b"abc", name, total=5),
            frame(1, 1, b"de", name, total=5, offset=3),
            frame(2, 2),
        ]
        files, crc = self.capture(data).files()
        self.assertEqual(files, (FileRecord("z", b"", 0), FileRecord("用户.bin", b"abcde", 0)))
        expected = 0
        for record in data[1:-1]:
            name_bytes = struct.unpack_from("<I", record, 28)[0]
            expected = zlib.crc32(
                record[4:32] + record[40 : 40 + name_bytes] + record[560:], expected
            )
        self.assertEqual(crc, expected)

    def test_missing_extent_wrong_mode_and_alias_without_evidence_fail(self) -> None:
        sequences = (
            [frame(1, 0, b"a", b"x\0", total=2), frame(2, 1)],
            [frame(6, 0, bytes(400), attributes=1), frame(2, 0)],
            [frame(4, 0, b"X\0.\0B\0I\0N\0", b"x\0"), frame(1, 0, b"a", b"x\0"), frame(2, 1)],
        )
        for sequence in sequences:
            with self.subTest(sequence=sequence), self.assertRaises(ValueError):
                self.capture(sequence).files()

    def test_archive_mode_and_primary_restore_context_never_grant_conversion(self) -> None:
        context = struct.pack("<10I", 0x314D4341, 96, 1, 1, 1, 7, 2, 1, 3512, 0x30000)
        context += bytes(range(16)) + bytes(range(32)) + struct.pack("<2I", 3, 0)
        records = [
            frame(6, 0, bytes(400), attributes=2),
            frame(7, 0, context, attributes=1),
            frame(1, 0, b"keep", b"U\0"),
            frame(2, 1),
        ]
        for mode in ("archive", "uninstall", "legacy"):
            capture = self.capture(records, mode)
            files, _ = capture.files()
            self.assertEqual(files, (FileRecord("U", b"keep", 0),))
            self.assertTrue(capture.archive_only)
            diagnostic = capture.startup_diagnostic
            self.assertIsNotNone(diagnostic)
            assert diagnostic is not None
            self.assertFalse(diagnostic["hardware_cold_reset_proven"])
            self.assertFalse(diagnostic["live_state_preservation_verified"])
            self.assertEqual(diagnostic["raw_context_hex"], context.hex())
        build: dict[str, object] = {
            "mode": "archive",
            "artifact_sha256": bytes(range(32)).hex(),
            "package": {"app_id": 0x41584447, "file_bytes": 3512, "app_version": 0x30000},
        }
        verify_startup_helper(build, startup_diagnostic(context))
        for field, value in (("mode", "uninstall"), ("artifact_sha256", "00" * 32)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_startup_helper({**build, field: value}, startup_diagnostic(context))
        for offset in (0, 4, 8, 12, 16, 28, 88, 92):
            bad = bytearray(context)
            bad[offset] ^= 2
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                startup_diagnostic(bytes(bad))
        for offset, word in (
            (24, 0),
            (32, 127),
            (32, 0x80000000),
            (36, 0x2FFFF),
            (36, 0x80000000),
        ):
            bad = bytearray(context)
            struct.pack_into("<I", bad, offset, word)
            with self.subTest(offset=offset, word=word), self.assertRaises(ValueError):
                startup_diagnostic(bytes(bad))
        for start, end in ((40, 56), (56, 88)):
            bad = bytearray(context)
            bad[start:end] = bytes(end - start)
            with self.subTest(start=start), self.assertRaises(ValueError):
                startup_diagnostic(bytes(bad))
        last_sequence = bytearray(context)
        struct.pack_into("<I", last_sequence, 24, 0xFFFFFFFF)
        self.assertEqual(startup_diagnostic(bytes(last_sequence))["sequence"], 0xFFFFFFFF)
        with self.assertRaises(ValueError):
            self.capture([frame(6, 0, bytes(400)), *records[1:]], "archive").files()
        with self.assertRaises(ValueError):
            self.capture([records[0], records[1], records[1], *records[2:]], "archive").files()
        with self.assertRaises(ValueError):
            self.capture([frame(6, 0, bytes(400)), *records[1:]], "uninstall").files()

    def test_cleanup_retains_every_unselected_byte_and_cannot_remove_typed_files(self) -> None:
        files = (
            FileRecord("calc.settings", settings()),
            FileRecord("AXRT0.bin", b"archive"),
            FileRecord("user.bin", b"preserve"),
        )
        plan = make_plan(files, profile())
        self.assertEqual(
            verify_transformed_inventory(plan, (files[0], files[2]), (files[1].name_utf16,)), []
        )
        for selected in ((files[0].name_utf16,), (files[1].name_utf16, files[1].name_utf16)):
            with self.assertRaises(ValueError):
                verify_transformed_inventory(plan, files, selected)
        with self.assertRaises(ValueError):
            verify_transformed_inventory(plan, (files[0],), (files[1].name_utf16,))
        with self.assertRaises(ValueError):
            verify_transformed_inventory(
                make_plan(files, profile(), "legacy"), files, (files[1].name_utf16,)
            )


if __name__ == "__main__":
    unittest.main()
