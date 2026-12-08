"""Reject mismatched compact companion evidence before emulation or rebuilding."""

from __future__ import annotations

import json
import runpy
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[1]
COMPACT = ROOT / "companions/eigen-cas/compact"
execute = cast(
    Callable[[Path, int], dict[str, object]],
    runpy.run_path(str(COMPACT / "check_phase.py"))["execute"],
)


class CompactBuildBoundaryTests(unittest.TestCase):
    def test_mismatched_contract_is_rejected_before_elf_load(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            (output / "contract").mkdir()
            (output / "contract/phase-contract.elf").write_bytes(b"not a matching ELF")
            (output / "build.json").write_text(json.dumps({"contract_elf_sha256": "0" * 64}))
            with self.assertRaisesRegex(ValueError, "differs from the matched build receipt"):
                execute(output, 0)

    def test_invalid_arena_is_rejected_before_loading_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            for offset in (-16, 1, 4097, 4112):
                with self.subTest(offset=offset), self.assertRaisesRegex(ValueError, "offset"):
                    execute(Path(directory), offset)

    def test_build_never_overwrites_existing_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            marker = output / "eigen-cas.axf"
            marker.write_bytes(b"previous paired build")
            result = subprocess.run(
                [sys.executable, str(COMPACT / "build.py"), "--output", str(output)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("FileExistsError", result.stderr)
            self.assertEqual(marker.read_bytes(), b"previous paired build")
            self.assertEqual(list(output.iterdir()), [marker])


if __name__ == "__main__":
    unittest.main()
