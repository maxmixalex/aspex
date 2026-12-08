"""Exercise the real USB foreground controller with a borrowed Shell renderer."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(output: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-O1",
        "-g",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wl,--gc-sections",
        "-no-pie",
        *[
            "-I" + str(ROOT / path)
            for path in ("sdk/include", "services/include", "runtime/include", "storage/include")
        ],
        str(ROOT / "services/src/usb_transfer.c"),
        str(ROOT / "services/tests/usb_transfer_test.c"),
        "-o",
        str(output),
    ]


class UsbTransferPresentation(unittest.TestCase):
    def test_synchronous_lifetime_and_existing_stop_rules(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-usb-presentation-") as temporary:
            output = Path(temporary) / "controller"
            compiled = subprocess.run(
                compile_command(output), capture_output=True, text=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            checked = subprocess.run(
                [str(output)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)


if __name__ == "__main__":
    unittest.main()
