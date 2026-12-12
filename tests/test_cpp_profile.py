"""Opt-in selection and real ELF audits for the synchronous C++ boundary."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from sdk.cpp_profile import NAME, audit, requested


class CppProfileBoundary(unittest.TestCase):
    def test_optional_sample_keeps_an_independent_private_data_identity(self) -> None:
        root = Path(__file__).resolve().parents[1]
        normal = json.loads((root / "apps/manifest.json").read_text())
        sample = json.loads((root / "sdk/examples/cpp-hello/manifest.json").read_text())
        self.assertNotIn(sample["apps"][0]["app_id"], {app["app_id"] for app in normal["apps"]})

    def test_c_stays_independent_and_cpp_requires_explicit_profile(self) -> None:
        self.assertFalse(requested(None, [Path("main.c")], True))
        self.assertTrue(requested(NAME, [Path("main.cpp")], True))
        for value, path, standard in (
            (None, "main.cpp", True),
            (NAME, "main.c", True),
            ("cpp17", "main.cpp", True),
            (NAME, "main.cpp", False),
        ):
            with self.subTest(value=value, path=path, standard=standard):
                with self.assertRaises(ValueError):
                    requested(value, [Path(path)], standard)

    def test_tls_is_rejected_before_link_and_exception_runtime_after_link(self) -> None:
        compiler = shutil.which("g++")
        if compiler is None:
            self.skipTest("Host C++ compiler is required for real ELF boundary fixtures")
        with tempfile.TemporaryDirectory(prefix="aspex-cpp-audit-") as temporary:
            root = Path(temporary)
            source, obj = root / "tls.cpp", root / "tls.o"
            source.write_text("thread_local int local_value; int* use() { return &local_value; }\n")
            subprocess.run([compiler, "-std=c++17", "-c", str(source), "-o", str(obj)], check=True)
            with self.assertRaisesRegex(ValueError, "forbids TLS"):
                audit(obj, linked=False)
            source = root / "exception.cpp"
            source.write_text('extern "C" void __cxa_throw() {}\nint main() { __cxa_throw(); }\n')
            image = root / "exception"
            subprocess.run([compiler, str(source), "-o", str(image)], check=True)
            with self.assertRaisesRegex(ValueError, "__cxa_throw"):
                audit(image, linked=True)


if __name__ == "__main__":
    unittest.main()
