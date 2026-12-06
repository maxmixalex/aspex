"""The public archive helper and its host tool retain exact, read-only identities."""

from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from runtime.tools.axf import HEADER, checksum, parse
from tests.test_distribution import executable
from tests.test_platform_bundle import archive_at, native_members
from tools.bundle_platform import (
    ARCHIVE_FEATURES,
    ARCHIVE_HELPER_SOURCES,
    ARCHIVE_HOST_FILES,
    ROOT,
    maintenance_entries,
    sha256,
    validate_archive_helper,
    verify_archive,
)


def helper_fixture() -> tuple[bytes, dict[str, object]]:
    data = bytearray(executable(version=0x30000))
    header = list(HEADER.unpack_from(data))
    header[4] = header[6] = 0x10004
    header[7], header[9] = 0x41584447, 1058
    data[:128] = HEADER.pack(*header)
    struct.pack_into("<I", data, 84, checksum(data))
    result = bytes(data)
    return result, {
        "schema": "aspex.native-migration-helper.v1",
        "mode": "archive",
        "features": list(ARCHIVE_FEATURES),
        "artifact": "aspex-original-archive.axf",
        "artifact_sha256": sha256(result),
        "elf_sha256": sha256(b"unexecuted ELF fixture"),
        "physical_device_acceptance": False,
        "original_os_execution_in_this_build": False,
        "source_sha256": {
            name: sha256((ROOT / name).read_bytes()) for name in ARCHIVE_HELPER_SOURCES
        },
        "package": {
            **parse(result).metadata,
            "sha256": sha256(result),
            "elf_sha256": sha256(b"unexecuted ELF fixture"),
            "elf_bytes": len(b"unexecuted ELF fixture"),
        },
    }


def built_fixture(root: Path) -> dict[str, object]:
    data, helper = helper_fixture()
    directory = root / "archive-helper"
    directory.mkdir()
    (directory / "aspex-original-archive.axf").write_bytes(data)
    (directory / "aspex-original-archive.elf").write_bytes(b"unexecuted ELF fixture")
    (directory / "build.json").write_text(json.dumps(helper))
    return {
        "archive_helper": {
            "mode": "archive",
            "report": "archive-helper/build.json",
            "artifact_sha256": sha256(data),
            "original_os_execution_in_this_build": False,
        },
        "deliverable_sha256": {
            "archive-helper/aspex-original-archive.axf": sha256(data),
            "archive-helper/aspex-original-archive.elf": helper["elf_sha256"],
        },
    }


class ArchiveDistribution(unittest.TestCase):
    def test_extracted_host_tool_imports_without_repository_or_site_packages(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            contract, entries = maintenance_entries(root, built_fixture(root))
            self.assertIs(contract["conversion_authorized"], False)
            for name, data in entries.items():
                path = root / "extracted" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            environment = dict(os.environ)
            environment.pop("PYTHONPATH", None)
            environment["PYTHONNOUSERSITE"] = "1"
            for arguments in (["--help"], ["copy", "--help"], ["verify", "--help"]):
                with self.subTest(arguments=arguments):
                    result = subprocess.run(
                        [sys.executable, "-S", "-m", "migration.msc_archive", *arguments],
                        cwd=root / "extracted/maintenance/host",
                        env=environment,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(
                {name.removeprefix("maintenance/host/") for name in entries if "/host/" in name},
                set(ARCHIVE_HOST_FILES),
            )

    def test_component_refuses_mutable_mode_identity_and_incomplete_source_closure(self) -> None:
        data, report = helper_fixture()
        validate_archive_helper(data, report)
        for key, value in (
            ("mode", "uninstall"),
            ("features", ["canonical-platform-removal-v1"]),
            ("physical_device_acceptance", True),
            ("original_os_execution_in_this_build", True),
            ("source_sha256", {}),
            ("package", {}),
        ):
            with self.subTest(field=key), self.assertRaises(ValueError):
                validate_archive_helper(data, {**report, key: value})
        other = executable(version=0x30000)
        with self.assertRaisesRegex(ValueError, "read-only"):
            validate_archive_helper(other, {**report, "artifact_sha256": sha256(other)})

    def test_collection_refuses_changed_artifacts_and_stale_source(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            reproduced = built_fixture(root)
            artifact = root / "archive-helper/aspex-original-archive.axf"
            data = artifact.read_bytes()
            artifact.write_bytes(data + b"changed")
            with self.assertRaisesRegex(ValueError, "checksum"):
                maintenance_entries(root, reproduced)
            artifact.write_bytes(data)
            report_path = root / "archive-helper/build.json"
            report = json.loads(report_path.read_text())
            report["source_sha256"]["migration/src/stock19148.c"] = "0" * 64
            report_path.write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "checksum"):
                maintenance_entries(root, reproduced)

    def test_rehashed_zip_cannot_hide_missing_host_source_or_change_authorization(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            contract, entries = maintenance_entries(root, built_fixture(root))
            members = {**native_members(), **entries}
            record = json.loads(members["build.json"])
            record["archive_tools"] = contract
            members["build.json"] = json.dumps(record).encode()
            path = root / "platform.zip"
            archive_at(path, members, version="3.0.0")
            verify_archive(path)
            missing = dict(members)
            del missing["maintenance/host/migration/snapshot.py"]
            archive_at(path, missing, version="3.0.0")
            with self.assertRaisesRegex(ValueError, "allowlist"):
                verify_archive(path)
            record["archive_tools"] = {**contract, "conversion_authorized": True}
            members["build.json"] = json.dumps(record).encode()
            archive_at(path, members, version="3.0.0")
            with self.assertRaisesRegex(ValueError, "read-only"):
                verify_archive(path)


if __name__ == "__main__":
    unittest.main()
