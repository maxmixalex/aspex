from __future__ import annotations

import io
import json
import runpy
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from unittest.mock import Mock, patch

from aspex_manager.inspection import SOURCE_FILES as INSPECTION_SOURCE_FILES
from aspex_manager.inspection import source_identity as inspection_source_identity
from aspex_manager.original_data_backup import SOURCE_FILES as DATA_BACKUP_SOURCE_FILES
from aspex_manager.original_data_backup import source_identity as data_backup_source_identity
from tools import bundle_manager
from tools.windows_bundle import build_environment, retained_binaries, spec_source
from tools.windows_deploy_admission import SOURCE_FILES as UPDATER_SOURCE_FILES
from tools.windows_deploy_admission import source_identity as updater_source_identity


class WindowsBundlePolicy(unittest.TestCase):
    def test_source_identity_files_and_both_profiles_are_verified_from_archive(self) -> None:
        required = bundle_manager.maintained_source_files()
        self.assertTrue(set(INSPECTION_SOURCE_FILES) <= set(required))
        self.assertTrue(set(UPDATER_SOURCE_FILES) <= set(required))
        self.assertTrue(set(DATA_BACKUP_SOURCE_FILES) <= set(required))
        for missing in (
            None,
            "aspex_manager/inspection.py",
            "runtime/tools/icons.py",
            "firmware/profiles/rev17818.json",
            "firmware/profiles/rev19148.json",
        ):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                for name in required:
                    if name != missing:
                        archive.writestr(
                            "AspexManager/_internal/" + name,
                            (bundle_manager.ROOT / name).read_bytes(),
                        )
            with zipfile.ZipFile(buffer) as archive:
                if missing is None:
                    bundle_manager.verify_maintained_sources(archive)
                else:
                    with self.assertRaisesRegex(ValueError, "Missing or changed"):
                        bundle_manager.verify_maintained_sources(archive)

    def test_collected_raw_data_includes_all_permit_sources_without_duplicates(self) -> None:
        root = bundle_manager.ROOT
        data = [(str(root / "runtime/tools/axf.py"), "runtime/tools")]
        bundle_manager.include_maintained_sources(data)
        self.assertEqual(len(data), len(set(data)))
        self.assertIn((str(root / "runtime/tools/icons.py"), "runtime/tools"), data)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for source, destination in data:
                archive.write(
                    source, "AspexManager/_internal/" + destination + "/" + Path(source).name
                )
        with zipfile.ZipFile(buffer) as archive:
            bundle_manager.verify_maintained_sources(archive)

    def test_frozen_smoke_entry_checks_actual_sources_profiles_and_crypto_without_usb(self) -> None:
        output = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch.object(sys, "argv", ["AspexManager", "--aspex-bundle-recovery-check"]),
            redirect_stdout(output),
        ):
            entry = Path(temporary) / "entry.py"
            entry.write_text(bundle_manager.ENTRY_SOURCE, encoding="utf-8")
            runpy.run_path(str(entry), run_name="__main__")
        result = json.loads(output.getvalue())
        self.assertEqual(result["inspection_source_sha256"], inspection_source_identity())
        self.assertEqual(result["updater_source_sha256"], updater_source_identity())
        self.assertEqual(result["data_backup_source_sha256"], data_backup_source_identity())
        self.assertEqual(set(result["physical_profiles"]), {"17818", "19148"})
        self.assertFalse(result["usb_executed"])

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
