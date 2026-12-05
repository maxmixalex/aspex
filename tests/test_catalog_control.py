"""Check destructive management ordering with injected adapter failures."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class CatalogManagement(unittest.TestCase):
    def test_committed_projection_and_read_only_preflight(self):
        with tempfile.TemporaryDirectory(prefix="aspex-management-") as temporary:
            binary = Path(temporary) / "catalog-control"
            command = [
                os.environ.get("CC", "cc"),
                "-std=c11",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-O1",
                "-g",
                "-fsanitize=address,undefined",
                "-fno-omit-frame-pointer",
                "-no-pie",
            ]
            for directory in (
                "integration",
                "services/include",
                "runtime/include",
                "catalog/include",
                "bootstrap/include",
            ):
                command += ["-I", str(ROOT / directory)]
            command += [
                str(ROOT / "integration/module.c"),
                str(ROOT / "integration/tests/catalog_control.c"),
                "-o",
                str(binary),
            ]
            compiled = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            # The harness counts every live allocation. LeakSanitizer's process
            # tracing is unavailable in some containers; keep ASan/UBSan active.
            environment = dict(os.environ, ASAN_OPTIONS="detect_leaks=0")
            checked = subprocess.run([str(binary)], capture_output=True, text=True, env=environment)
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)


if __name__ == "__main__":
    unittest.main()
