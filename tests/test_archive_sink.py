"""Execute the native archive sink through real FatFs, then parse its disk protocol."""

from __future__ import annotations

import hashlib
import io
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.msc_format import decode_begin, decode_complete, scan_native
from storage.fetch_fatfs import fetch
from tests.test_catalog_control import ROOT, compile_command
from tests.test_msc_v2 import fixture as v2_fixture


def archive_compile_command(binary: Path) -> list[str]:
    command = compile_command(
        [
            "services/src/archive.c",
            "services/src/archive_v2.c",
            "migration/src/archive_v2.c",
            "services/src/resources.c",
            "services/src/exchange.c",
            "bootstrap/src/sha256.c",
            "storage/src/exchange.c",
            "storage/src/inspect.c",
            "external/fatfs/ff.c",
            "external/fatfs/ffunicode.c",
            "services/tests/archive_test.c",
        ],
        (),
        binary,
    )
    for directory in ("runtime/src", "storage/include", "storage", "external/fatfs"):
        command[1:1] = ["-I", str(ROOT / directory)]
    command.append("-Wl,--wrap=ax_exchange_rename")
    command.append("-Wl,--wrap=ax_exchange_file_write")
    return command


class NativeArchiveSink(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        # This suite can run first, or alone, in a clean checkout. Verify its
        # own dependency cache before compiling the production FatFs writer.
        fetch(ROOT / "external/fatfs")

    def test_native_writer_failures_and_independent_host_parser(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-archive-sink-") as temporary:
            root = Path(temporary)
            executable = root / "sink"
            compiled = subprocess.run(
                archive_compile_command(executable), check=False, capture_output=True, text=True
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            stream, complete = root / "native.axs", root / "complete.axc"
            checked = subprocess.run(
                [str(executable), str(stream), str(complete)],
                check=False,
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            begin = decode_begin(stream.read_bytes()[:256])
            # Captured before coalescing writes: the independently parsed wire
            # and final completion record must stay byte-for-byte compatible.
            self.assertEqual(
                hashlib.sha256(stream.read_bytes()).hexdigest(),
                "2992df350916b46aef8618d8ed2a71f91792c7df5424379d93b4988858e88981",
            )
            self.assertEqual(
                hashlib.sha256(complete.read_bytes()).hexdigest(),
                "eece2b59ddc829486c8cb08e36ed163826297b751ae15b323fab7a7a0fcdbd03",
            )
            self.assertEqual(begin.sectors, 8192)
            end = decode_complete(complete.read_bytes())
            with stream.open("rb") as source:
                report = scan_native(source, end)
            self.assertEqual(report["original_file_count"], 3)

    def test_v2_native_writer_validates_raw_identity_order_and_sealed_content(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-archive-v2-sink-") as temporary:
            root = Path(temporary)
            executable = root / "sink"
            compiled = subprocess.run(
                archive_compile_command(executable), check=False, capture_output=True, text=True
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            source, stream, complete = root / "frames", root / "native.axs", root / "complete.axc"

            def run(frames: list[bytes], *, reject: bool = False, ui: bool = False) -> None:
                source.write_bytes(
                    b"".join(
                        item[:36] + struct.pack("<I", sequence) + item[40:]
                        for sequence, item in enumerate(frames[2:], 2)
                    )
                )
                checked = subprocess.run(
                    [
                        str(executable),
                        "--v2-reject" if reject else "--v2-ui" if ui else "--v2",
                        str(source),
                        str(stream),
                        str(complete),
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                )
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

            backing_bytes = 4096 + 8192 * 512
            run(v2_fixture(payload=bytes(range(256)) * 21, empty=True, backing_bytes=backing_bytes))
            result = scan_native(
                io.BytesIO(stream.read_bytes()), decode_complete(complete.read_bytes())
            )
            self.assertEqual(result["schema"], "aspex.msc-native-summary.v2")
            self.assertEqual(result["original_file_count"], 4)
            self.assertEqual(result["active_sectors"], 8192)
            self.assertFalse(result["conversion_authorized"])
            run(
                v2_fixture(
                    payload=b"UI version preserves disk format",
                    empty=True,
                    backing_bytes=backing_bytes,
                ),
                ui=True,
            )
            self.assertEqual(
                decode_begin(stream.read_bytes()[:256]).context["helper_version"], 0x30002
            )
            ui_result = scan_native(
                io.BytesIO(stream.read_bytes()), decode_complete(complete.read_bytes())
            )
            self.assertEqual(ui_result["original_file_count"], 4)
            self.assertFalse(ui_result["conversion_authorized"])
            original = v2_fixture(backing_bytes=backing_bytes)
            variants = [original[:6] + original[7:]]
            for frame_index, offset, value in (
                (2, 560 + 36, 2),
                (3, 560 + 28, 3),
                (4, 560 + 44, 0xF030500D),
                (5, 560, 0),
                (6, 560 + 44, 1),
                (13, 560 + 60, 7),
                (14, 560 + 24, 1),
                (5, 0, 0x31434D41),
                (5, 40, 1),
            ):
                modified = bytearray(original[frame_index])
                struct.pack_into("<I", modified, offset, value)
                variants.append(
                    [*original[:frame_index], bytes(modified), *original[frame_index + 1 :]]
                )
            for index, frames in enumerate(variants):
                with self.subTest(variant=index):
                    run(frames, reject=True)


if __name__ == "__main__":
    unittest.main()
