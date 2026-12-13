"""Boundaries for independent diagnostic AXFs using explicit public API fixtures."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(binary: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O2",
        "-fno-builtin",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-DDIAG_CONTRACT_TEST",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        *(
            ["-I" + os.environ["ASPEX_DIAGNOSTIC_INCLUDE"]]
            if "ASPEX_DIAGNOSTIC_INCLUDE" in os.environ
            else []
        ),
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
        "-I" + str(ROOT / "apps/diagnostics"),
        *[
            str(ROOT / "apps/diagnostics" / name)
            for name in ("common.c", "system_info.c", "benchmark.c", "tests/contract.c")
        ],
        str(ROOT / "sdk/src/ax_ui.c"),
        "-o",
        str(binary),
    ]


class DiagnosticAppsTest(unittest.TestCase):
    def test_capacity_timer_cancel_allocation_and_public_ui(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-diagnostics-") as temporary:
            binary = Path(temporary) / "contract"
            subprocess.run(
                compile_command(binary),
                check=True,
                capture_output=True,
                text=True,
            )
            result = subprocess.run(
                [str(binary)],
                check=True,
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            record = json.loads(result.stdout)
            self.assertEqual(record["status"], "passed")
            self.assertGreater(record["checks"], 10000)


if __name__ == "__main__":
    unittest.main()
