"""Exact FS ownership and directory-state boundaries; no native calls in host fixtures."""

from __future__ import annotations

import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.msc_v2_records import short_alias

ROOT = Path(__file__).resolve().parents[1]


def compile_command(output: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-O1",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-Imigration/include",
        "-Ibootstrap/include",
        "-Iservices/include",
        "migration/src/archive_directory.c",
        "migration/tests/archive_directory_test.c",
        "-o",
        str(output),
    ]


class ArchiveDirectoryTests(unittest.TestCase):
    def test_directory_alias_requires_explicit_bound_directory(self) -> None:
        raw = bytearray(32)
        raw[:11] = b"RECYCLER   "
        raw[11] = 16
        struct.pack_into("<H", raw, 26, 111)
        self.assertEqual(short_alias(bytes(raw), directory=True), "RECYCLER".encode("utf-16-le"))
        with self.assertRaises(ValueError):
            short_alias(bytes(raw))
        for offset, value in ((11, 0), (11, 24), (11, 0x90), (26, 0), (26, 1), (28, 1)):
            changed = bytearray(raw)
            changed[offset] = value
            with self.subTest(offset=offset, value=value), self.assertRaises(ValueError):
                short_alias(bytes(changed), directory=True)

    def test_original_directory_capture_boundaries(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-directory-") as folder:
            output = Path(folder) / "check"
            subprocess.run(compile_command(output), cwd=ROOT, check=True, capture_output=True)
            completed = subprocess.run(
                [str(output)],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertIn("PASS", completed.stdout)


if __name__ == "__main__":
    unittest.main()
