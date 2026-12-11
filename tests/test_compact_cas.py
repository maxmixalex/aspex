"""Reject mismatched compact companion evidence before emulation or rebuilding."""

from __future__ import annotations

import hashlib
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
phase_evidence = cast(
    Callable[[Path, dict[str, object]], list[dict[str, object]]],
    runpy.run_path(str(COMPACT / "bundle.py"))["phase_evidence"],
)


class CompactBuildBoundaryTests(unittest.TestCase):
    def test_bundle_accepts_current_phase_suite_and_rejects_stale_evidence(self) -> None:
        """The 48-case fixture replaced the old 30-case suite without relaxing its gate."""
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            (output / "contract").mkdir()
            elf = b"synthetic identity for the packaging boundary test"
            (output / "contract/phase-contract.elf").write_bytes(elf)
            identity = hashlib.sha256(elf).hexdigest()
            receipt: dict[str, object] = {"contract_elf_sha256": identity}
            report: dict[str, object] = {
                "status": "PASS",
                "return": 0,
                "error": None,
                "pc": 0x4000000,
                "elf_sha256": identity,
                "arm926_instructions": True,
                "actual_axrt_loader": True,
                "original_os_execution": False,
                "physical_hardware_execution": False,
                "cache_publication": "synthetic test fixture",
                "stack_reserved_bytes": 16384,
                "stack_observed_bytes": 1000,
                "stack_balanced_at_return": True,
                "app_allocator_peak_bytes": 0,
                "app_allocator_calls": 0,
                "engine_heap_budget_bytes": 32768,
                "engine_allocator_peak_bytes": 0,
                "app_allocator_live_at_return": 0,
                "file_handles_live_at_return": 0,
                "file_handles_peak": 0,
                "publications": 0,
                "cases": [{}] * 48,
                "io_cases": [{}] * 48,
                "io_failure_checks": 9,
                "phase_execution": [{}] * 60,
                "basic_blocks": 0,
            }

            def write_reports(changes: dict[str, object]) -> None:
                for offset in (0, 4096):
                    (output / f"phase-contract-{offset}.json").write_text(
                        json.dumps({**report, "arena_offset": offset, **changes})
                    )

            write_reports({})
            self.assertEqual(
                [row["arena_offset"] for row in phase_evidence(output, receipt)], [0, 4096]
            )
            for field, value in (
                ("cases", [{}] * 30),
                ("io_cases", [{}] * 30),
                ("phase_execution", [{}] * 42),
                ("cases", [{}] * 47),
                ("elf_sha256", "0" * 64),
                ("status", "FAIL"),
                ("app_allocator_live_at_return", 1),
                ("file_handles_live_at_return", 1),
            ):
                with self.subTest(field=field, value=value):
                    write_reports({field: value})
                    with self.assertRaisesRegex(ValueError, "ARM phase evidence"):
                        phase_evidence(output, receipt)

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
