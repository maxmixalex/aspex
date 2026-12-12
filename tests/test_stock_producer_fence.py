"""Model-only producer fence: actual state engine with controlled native boundaries."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as host_command


def compile_command(output: Path, *, terminal_output: bool = False) -> list[str]:
    command = host_command(
        [
            "finalizer/transaction/stock_boot_quiet.c",
            "finalizer/transaction/stock_worker_continuity.c",
            "finalizer/transaction/stock_producer_fence.c",
            "finalizer/transaction/stock_journal.c",
            "migration/src/removal_owner.c",
            "finalizer/tests/stock_producer_fence_test.c",
        ],
        (),
        output,
    )
    command[1:1] = ["-ffunction-sections", "-fdata-sections", "-Wl,--gc-sections"]
    if terminal_output:
        command[1:1] = ["-DASPEX_FINALIZER_OUTPUT=1"]
    for include in ("finalizer/include", "finalizer/transaction"):
        command[1:1] = ["-I", str(ROOT / include)]
    return command


class StockProducerFence(unittest.TestCase):
    def test_terminal_output_keeps_removal_gate_and_binds_vbus_power(self) -> None:
        self.run_fixture(terminal_output=True)

    def test_bounded_original_irq_ownership_and_readonly_release(self) -> None:
        self.run_fixture(terminal_output=False)

    def run_fixture(self, *, terminal_output: bool) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-stock-producer-") as directory:
            output = Path(directory) / "producer-fence"
            build = subprocess.run(
                compile_command(output, terminal_output=terminal_output),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            result = subprocess.run(
                [str(output)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("Original producer fence retains partial IRQ ownership", result.stdout)


if __name__ == "__main__":
    unittest.main()
