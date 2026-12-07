"""Execute the native archive sink through real FatFs, then parse its disk protocol."""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.msc_format import decode_begin, decode_complete, scan_native
from storage.fetch_fatfs import fetch
from tests.test_catalog_control import ROOT, compile_command


def archive_compile_command(binary: Path) -> list[str]:
    command = compile_command(
        [
            "services/src/archive.c",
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


if __name__ == "__main__":
    unittest.main()
