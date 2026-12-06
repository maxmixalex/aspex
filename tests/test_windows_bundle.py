from __future__ import annotations

import runpy
import sys
import tempfile
import unittest
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tools.windows_bundle import build_environment, retained_binaries, spec_source


class WindowsBundlePolicy(unittest.TestCase):
    def test_unrelated_application_paths_do_not_participate_in_collection(self) -> None:
        environment = {
            "SystemRoot": r"C:\Windows",
            "Path": r"C:\hostedtoolcache\windows\Java_Temurin-Hotspot_jdk\8\bin;D:\other-sdk",
            "PYTHONPATH": r"D:\another-python",
            "PYTHONHOME": r"D:\another-python",
            "TEMP": r"C:\Users\runner\AppData\Local\Temp",
        }
        original = environment.copy()
        result = build_environment(
            environment,
            PureWindowsPath(r"D:\aspex\.venv\Scripts\python.exe"),
            PureWindowsPath(r"C:\hostedtoolcache\windows\Python\3.12.10\x64"),
        )
        self.assertEqual(
            result["PATH"].split(";"),
            [
                r"D:\aspex\.venv\Scripts",
                r"C:\hostedtoolcache\windows\Python\3.12.10\x64",
                r"C:\hostedtoolcache\windows\Python\3.12.10\x64\DLLs",
                r"C:\Windows\System32",
                r"C:\Windows",
            ],
        )
        self.assertEqual(result["TEMP"], environment["TEMP"])
        self.assertNotIn("PYTHONPATH", result)
        self.assertNotIn("PYTHONHOME", result)
        self.assertNotIn("Path", result)
        self.assertEqual(environment, original)

    def test_unknown_windows_root_is_rejected(self) -> None:
        for environment in ({}, {"SYSTEMROOT": "Windows"}):
            with self.subTest(environment=environment), self.assertRaises(ValueError):
                build_environment(
                    environment,
                    PureWindowsPath("C:/Python/python.exe"),
                    PureWindowsPath("C:/Python"),
                )

    def test_only_os_ucrt_and_api_set_families_are_removed(self) -> None:
        omitted = [
            (name, str(PureWindowsPath("C:/Java/bin") / name), "BINARY")
            for name in (
                "api-ms-win-core-console-l1-1-0.dll",
                "API-MS-WIN-CRT-TIME-L1-1-0.DLL",
                "ucrtbase.dll",
                r"nested\api-ms-win-core-synch-l1-2-0.dll",
            )
        ]
        retained = [
            (name, "C:/Python/" + name, "BINARY")
            for name in (
                "VCRUNTIME140.dll",
                "VCRUNTIME140_1.dll",
                "python312.dll",
                "python3.dll",
                "libcrypto-3.dll",
                "libffi-8.dll",
                "ucrtbase.dll.data",
                "api-ms-win-unreviewed.dll",
            )
        ]
        rows = omitted + retained
        self.assertEqual(retained_binaries(rows), retained)
        self.assertEqual(len(rows), len(omitted) + len(retained))

    def test_generated_spec_filters_before_collect_and_preserves_build_flags(self) -> None:
        rows = [
            ("api-ms-win-core-console-l1-1-0.dll", "C:/Java/bin/shim.dll", "BINARY"),
            ("VCRUNTIME140.dll", "C:/Python/VCRUNTIME140.dll", "BINARY"),
        ]
        analysis = SimpleNamespace(binaries=rows, pure=[], scripts=[], datas=[("raw.py", ".")])
        factories = {name: Mock() for name in ("Analysis", "PYZ", "EXE", "COLLECT")}
        factories["Analysis"].return_value = analysis
        source = spec_source(
            Path(__file__).resolve().parents[1], Path("entry.py"), Path("hooks"), analysis.datas, []
        )
        with tempfile.TemporaryDirectory() as temporary, patch.object(sys, "path", sys.path.copy()):
            spec = Path(temporary) / "AspexManager.spec"
            spec.write_text(source, encoding="utf-8")
            runpy.run_path(str(spec), init_globals=factories)
        factories["COLLECT"].assert_called_once_with(
            factories["EXE"].return_value,
            [rows[1]],
            analysis.datas,
            strip=False,
            upx=False,
            name="AspexManager",
        )
        self.assertTrue(factories["EXE"].call_args.kwargs["exclude_binaries"])
        self.assertTrue(factories["EXE"].call_args.kwargs["console"])
        self.assertFalse(factories["EXE"].call_args.kwargs["upx"])


if __name__ == "__main__":
    unittest.main()
