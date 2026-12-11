"""Exercise the real bounded resident verifier; fixture bytes grant no deployment."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT


class FinalizerAdmission(unittest.TestCase):
    def test_native_immutable_evidence_and_bss_boundary(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-finalizer-admission-") as directory:
            output = Path(directory) / "admission"
            sources = (
                "finalizer/tests/finalizer_admission_test.c",
                "finalizer/tests/finalizer_admission_fixture.c",
                "finalizer/transaction/finalizer_admission.c",
                "migration/src/removal_codec.c",
                "bootstrap/src/sha256.c",
            )
            result = subprocess.run(
                [
                    "cc",
                    "-std=c11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-g",
                    "-fsanitize=address,undefined",
                    "-fno-omit-frame-pointer",
                    "-no-pie",
                    "-Ifinalizer/include",
                    "-Ifinalizer/tests",
                    "-Imigration/include",
                    "-Ibootstrap/include",
                    "-Iruntime/src",
                    "-Iruntime/include",
                    "-Isdk/include",
                    "-Iservices/include",
                    *sources,
                    "-o",
                    str(output),
                ],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run(
                [str(output)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("binds actual immutable evidence", result.stdout)


if __name__ == "__main__":
    unittest.main()
