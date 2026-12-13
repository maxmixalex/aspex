"""Run the maintained standalone helper's ARM boundary tests when GCC is present."""

import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path

from migration.build_helper import ROOT, build_helper
from migration.tests.check_helper import check
from tools.json_data import object_value, str_value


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
            # Compilation alone does not prove that the distributable AXF and
            # receipt can be produced from a clean checkout. Exercise every
            # supported build mode, including its private header dependencies.
            for mode in ("archive", "archive-v2", "archive-v2-ui", "uninstall", "legacy"):
                with self.subTest(mode=mode):
                    output = Path(directory) / mode
                    report = build_helper(output, mode, compiler)
                    artifact = output / str_value(report["artifact"])
                    self.assertEqual(
                        hashlib.sha256(artifact.read_bytes()).hexdigest(),
                        report["artifact_sha256"],
                    )
                    sources = object_value(report["source_sha256"])
                    for name in (
                        "services/include/aspex.h",
                        "runtime/include/ax_diagnostic.h",
                        "migration/include/ax_msc_archive.h",
                        "bootstrap/include/aspex_boot.h",
                    ):
                        self.assertEqual(
                            sources[name], hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                        )
                    self.assertTrue((output / "build.json").is_file())


if __name__ == "__main__":
    unittest.main()
