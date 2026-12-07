"""Real FatFs C output must match the separately implemented Python tree byte for byte."""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.msc_tree import Context, ControlSlot, build_tree, scan_manifest
from storage.fetch_fatfs import fetch
from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as host_compile_command


def compile_command(binary: Path) -> list[str]:
    command = host_compile_command(
        [
            "storage/src/msc_tree.c",
            "storage/src/exchange.c",
            "storage/src/inspect.c",
            "bootstrap/src/sha256.c",
            "external/fatfs/ff.c",
            "external/fatfs/ffunicode.c",
            "storage/tests/msc_tree_test.c",
        ],
        (),
        binary,
    )
    for directory in ("runtime/src", "storage/include", "storage", "external/fatfs"):
        command[1:1] = ["-I", str(ROOT / directory)]
    for function in ("f_readdir", "f_closedir", "f_close", "f_read"):
        command.append("-Wl,--wrap=" + function)
    return command


def fixture(root: Path, full: int) -> tuple[Context, tuple[ControlSlot, ...]]:
    context = Context(13, bytes(range(1, 17)), 8192, bytes(range(1, 33)))
    if not full:
        return context, ()
    if full == 5:
        return context, ()
    if full >= 2:
        depth, component = (16, 80) if full == 3 else (128, 1)
        path = root
        for _ in range(depth):
            path = path / ("d" * component)
            path.mkdir()
        return context, ()
    (root / "Documents/empty").mkdir(parents=True)
    (root / "Documents/\u00ff").write_bytes(b"hello\0ordinary")
    (root / "Documents/\u0100").write_bytes(bytes(range(256)) * 2 + b"x")
    (root / "Documents/\U00010000").write_bytes(b"surrogate")
    (root / "Documents" / ("x" * 255)).write_bytes(b"long")
    (root / "A").write_bytes(b"a")
    (root / "b").write_bytes(b"")
    slots = (ControlSlot(1, 0, 512), ControlSlot(2, 1, 1024))
    for slot in slots:
        path = root / slot.path(context)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(bytes(slot.size))
    (root / context.control_directory / "tree.axt").write_bytes(b"covered")
    return context, slots


class NativeSemanticTree(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        fetch(ROOT / "external/fatfs")

    def test_readonly_native_recomputation_and_faults_match_independent_host(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-native-tree-") as temporary:
            base = Path(temporary)
            executable = base / "tree"
            compiled = subprocess.run(
                compile_command(executable), check=False, capture_output=True, text=True
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            for full in range(6):
                root = base / f"fixture-{full}"
                root.mkdir()
                context, slots = fixture(root, full)
                expected = base / (root.name + "-expected.axt")
                summary = build_tree(root, expected, context, slots)
                actual = base / (root.name + "-actual.axt")
                stats = base / (root.name + "-stats.json")
                result = subprocess.run(
                    [str(executable), str(full), str(expected), str(actual), str(stats)],
                    check=False,
                    capture_output=True,
                    text=True,
                    env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                measured = json.loads(stats.read_text())
                if full >= 4:
                    self.assertEqual(measured["status"], -13)
                    self.assertFalse(measured["complete"])
                    self.assertEqual(actual.read_bytes(), b"")
                    continue
                self.assertEqual(actual.read_bytes(), expected.read_bytes())
                self.assertEqual(
                    scan_manifest(
                        io.BytesIO(actual.read_bytes()),
                        expected_context=context,
                        expected_slots=slots,
                    ),
                    summary,
                )
                self.assertEqual(measured["source_writes"], 0)
                self.assertEqual(
                    measured["additional_peak_bytes"], measured["workspace_bytes"] + 512
                )
                self.assertLessEqual(measured["workspace_bytes"], 32768)
                self.assertEqual(
                    measured["file_read_bytes"],
                    2 * (summary.file_bytes - sum(s.size for s in slots)),
                )

    def test_semantic_tree_from_no_repair_readonly_open(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-inspection-tree-") as temporary:
            base = Path(temporary)
            executable = base / "tree"
            subprocess.run(compile_command(executable), cwd=ROOT, check=True, capture_output=True)
            source = base / "source"
            source.mkdir()
            context, slots = fixture(source, 1)
            expected, actual, stats = (
                base / "expected.axt",
                base / "actual.axt",
                base / "stats.json",
            )
            build_tree(source, expected, context, slots)
            result = subprocess.run(
                [str(executable), "1", str(expected), str(actual), str(stats), "readonly"],
                check=False,
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(actual.read_bytes(), expected.read_bytes())
            measured = json.loads(stats.read_text())
            self.assertTrue(measured["complete"])
            self.assertEqual(measured["source_writes"], 0)


if __name__ == "__main__":
    unittest.main()
