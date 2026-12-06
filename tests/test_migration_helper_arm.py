"""Run the maintained standalone helper's ARM boundary tests when GCC is present."""

import shutil
import tempfile
import unittest
from pathlib import Path

from migration.build_helper import ROOT
from migration.tests.check_helper import check


class MigrationHelperARMTests(unittest.TestCase):
    def test_production_helper_boundaries(self) -> None:
        compiler = shutil.which("arm-none-eabi-gcc")
        local = ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
        if compiler is None and local.is_file():
            compiler = str(local)
        if compiler is None:
            self.skipTest("ARM GCC is required for the standalone helper boundary checks")
        with tempfile.TemporaryDirectory() as directory:
            check(Path(directory), compiler)


if __name__ == "__main__":
    unittest.main()
