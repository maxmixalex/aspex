"""Run the actual v4 producer logic; replace only fixed original ABI calls."""

from __future__ import annotations

import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.msc_format import decode_complete, scan_native
from migration.msc_v2_records import u32
from tests.test_catalog_control import ROOT, compile_command
from tests.test_msc_v4 import begin_v4, finish


def compile_trial_command(output: Path) -> list[str]:
    source = (ROOT / "migration/src/archive_stock19148.c").read_text()
    start = source.index("__attribute__((naked, noinline))")
    end = source.index("static int emit(", start)
    source = (
        source[:start] + "static int ax_uninstall_findfirst(void*, const char*);\n" + source[end:]
    )
    start = source.index("__attribute__((noinline, noreturn)) void ax_archive_owner_uncertain")
    end = source.index("\n}\n", start) + 3
    source = (
        source[:start]
        + (
            "__attribute__((noinline, noreturn)) void ax_archive_owner_uncertain(int32_t status) "
            "{ test_uncertain(status); }\n"
        )
        + source[end:]
    )
    (output.parent / "producer-under-test.c").write_text(source)
    command = compile_command(
        [
            "migration/tests/archive_tree_producer_test.c",
            "migration/src/archive_v2.c",
            "migration/src/archive_tree.c",
            "migration/src/archive_binding.c",
            "migration/src/archive_empty.c",
            "services/src/archive_v2.c",
            "services/src/archive_tree.c",
            "bootstrap/src/sha256.c",
        ],
        ("AX_ARCHIVE_TREE=1", "AX_ARCHIVE_CACHED_USB=1", "AX_ARCHIVE_HANDLE_BINDING=1"),
        output,
    )
    for folder in (
        output.parent,
        ROOT / "migration/src",
        ROOT / "services/src",
        ROOT / "runtime/src",
    ):
        command[1:1] = ["-I", str(folder)]
    command += ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections"]
    return command


class TreeProducerTests(unittest.TestCase):
    def test_real_producer_logic_and_independent_consumer(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-tree-producer-") as temporary:
            root = Path(temporary)
            binary = root / "producer"
            built = subprocess.run(
                compile_trial_command(binary), capture_output=True, text=True, check=False
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            header = root / "begin"
            header.write_bytes(begin_v4())
            for fault in range(9):
                frames = root / f"frames-{fault}"
                result = subprocess.run(
                    [str(binary), str(header), str(frames), str(fault)],
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=10,
                    env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                if fault:
                    continue
                raw = frames.read_bytes()
                records = []
                while raw:
                    self.assertGreaterEqual(len(raw), 560)
                    size = 560 + u32(raw, 20)
                    self.assertGreaterEqual(len(raw), size)
                    records.append(raw[:size])
                    raw = raw[size:]
                stream, complete = finish(records, files=5)
                report = scan_native(io.BytesIO(stream), decode_complete(complete))
                self.assertEqual(report["original_file_count"], 5)
                self.assertFalse(report["conversion_authorized"])
