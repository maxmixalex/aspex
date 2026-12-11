"""Private Shell module ownership, relocation and corrupt-input contracts."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as catalog_compile_command


def compile_command(binary: Path, revision: int = 19148) -> list[str]:
    argv = catalog_compile_command(
        ["runtime/src/module.c", "runtime/tests/test_module.c"], (), binary
    )
    argv[1:1] = ["-I", str(ROOT / "runtime/src")]
    argv[1:1] = [f"-DASPEX_STOCK_REVISION={revision}"]
    return argv


class ShellModule(unittest.TestCase):
    def test_bounded_loader_ownership_and_relocations(self) -> None:
        for revision in (19148, 17818):
            with self.subTest(revision=revision):
                with tempfile.TemporaryDirectory(prefix="aspex-shell-module-") as temporary:
                    binary = Path(temporary) / "module-contract"
                    argv = compile_command(binary, revision)
                    compiled = subprocess.run(argv, capture_output=True, text=True, check=False)
                    self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
                    ran = subprocess.run(
                        [str(binary)],
                        capture_output=True,
                        text=True,
                        check=False,
                        env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                    )
                    self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)


if __name__ == "__main__":
    unittest.main()
