"""Native gate receipts reject edited, added or removed inputs during a run."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.project import source_guard, source_identity


class NativeSourceIdentity(unittest.TestCase):
    def test_edits_additions_deletions_and_failed_gate_are_distinct(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-source-identity-") as temporary:
            root = Path(temporary)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            source = root / "source.c"
            source.write_text("int value = 1;\n")
            (root / "Makefile").write_text("all:\n\tcc source.c\n")
            (root / ".gitignore").write_text("build/\n")
            subprocess.run(["git", "-C", str(root), "add", "."], check=True)
            initial = source_identity(root)
            with self.assertRaisesRegex(RuntimeError, "invalidated"):
                with source_guard(root / "build/changed", root):
                    source.write_text("int value = 2;\n")  # Same length; still a different input.
                    (root / "extra.hpp").write_text("struct Extra {};\n")
                    (root / "Makefile").unlink()
            receipt = json.loads((root / "build/changed/source-identity.json").read_text())
            self.assertEqual(receipt["result"], "invalidated")
            self.assertEqual(receipt["changed"], ["Makefile", "extra.hpp", "source.c"])
            self.assertEqual(receipt["before"], initial)
            with self.assertRaisesRegex(ValueError, "compiler failed"):
                with source_guard(root / "build/failed", root):
                    raise ValueError("compiler failed")
            receipt = json.loads((root / "build/failed/source-identity.json").read_text())
            self.assertEqual(receipt["result"], "unchanged")
            self.assertEqual(receipt["changed"], [])
            with source_guard(root / "build/stable", root):
                (root / "notes.md").write_text("Unrelated prose does not change native inputs.\n")
            receipt = json.loads((root / "build/stable/source-identity.json").read_text())
            self.assertEqual(receipt["result"], "unchanged")

    def test_windows_reader_build_inputs_are_guarded(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-windows-source-identity-") as temporary:
            root = Path(temporary)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            names = (
                "Protocol.cs",
                "ReaderV2.csproj",
                "build-ci.ps1",
                "build.cmd",
                "app.manifest",
                "Reader.exe.config",
            )
            for name in names:
                (root / name).write_text("input\n")
            initial = source_identity(root)
            self.assertEqual(set(initial), set(names))
            with self.assertRaisesRegex(RuntimeError, "invalidated"):
                with source_guard(root / "output", root):
                    (root / "Protocol.cs").write_text("changed\n")
            receipt = json.loads((root / "output/source-identity.json").read_text())
            self.assertEqual(receipt["changed"], ["Protocol.cs"])


if __name__ == "__main__":
    unittest.main()
