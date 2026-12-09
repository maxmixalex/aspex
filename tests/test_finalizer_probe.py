"""Original-directory callback contracts; no firmware or model execution."""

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
        "-O1",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-I",
        str(ROOT / "finalizer/include"),
        str(ROOT / "finalizer/src/probe.c"),
        str(ROOT / "finalizer/tests/probe_test.c"),
        "-o",
        str(output),
    ]


class FinalizerInventory(unittest.TestCase):
    def test_directory_end_error_bound_and_close_ownership(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-fence-probe-") as temporary:
            output = Path(temporary) / "probe"
            command = compile_command(output)
            compiled = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            checked = subprocess.run(
                [str(output)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            self.assertIn("exact close ownership passed", checked.stdout)


if __name__ == "__main__":
    unittest.main()
