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

from migration.msc_format import decode_begin
from runtime.tools.axf import HEADER, checksum, parse
from tests.test_distribution import executable
from tests.test_msc_v2 import begin_v2, finish
from tests.test_msc_v2 import fixture as v2_fixture
from tests.test_msc_v3 import begin_v3
from tests.test_msc_v3 import finish as v3_finish
from tests.test_msc_v3 import fixture as v3_fixture
from tests.test_msc_v4 import begin_v4
from tests.test_msc_v4 import finish as v4_finish
from tests.test_msc_v4 import fixture as v4_fixture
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


def helper_fixture(version: int = 0x30004) -> tuple[bytes, dict[str, object]]:
    data = bytearray(executable(version=version))
    header = list(HEADER.unpack_from(data))
    header[4], header[6] = 0x10004, 0x10007
    header[7], header[9] = 0x41584447, 1058
    data[:128] = HEADER.pack(*header)
    struct.pack_into("<I", data, 84, checksum(data))
    result = bytes(data)
    return result, {
        "schema": "aspex.native-migration-helper.v1",
        "mode": "archive-v4",
        "features": list(ARCHIVE_FEATURES),
        "artifact": "aspex-original-archive-v4.axf",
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
    (directory / "aspex-original-archive-v4.axf").write_bytes(data)
    (directory / "aspex-original-archive-v4.elf").write_bytes(b"unexecuted ELF fixture")
    (directory / "build.json").write_text(json.dumps(helper))
    return {
        "archive_helper": {
            "mode": "archive-v4",
            "protocol_format": 4,
            "report": "archive-helper/build.json",
            "artifact_sha256": sha256(data),
            "original_os_execution_in_this_build": False,
        },
        "deliverable_sha256": {
            "archive-helper/aspex-original-archive-v4.axf": sha256(data),
            "archive-helper/aspex-original-archive-v4.elf": helper["elf_sha256"],
        },
    }


class ArchiveDistribution(unittest.TestCase):
    def test_extracted_tool_copies_and_verifies_v2_on_a_separate_filesystem(self) -> None:
        self.check_extracted_copy(2)

    def test_extracted_tool_binds_and_verifies_v3_on_a_separate_filesystem(self) -> None:
        self.check_extracted_copy(3)

    def test_extracted_tool_replays_complete_v4_tree_on_a_separate_filesystem(self) -> None:
        self.check_extracted_copy(4)

    def check_extracted_copy(self, version: int) -> None:
        external_root = Path("/dev/shm")
        if not external_root.is_dir() or not os.access(external_root, os.W_OK):
            self.skipTest("A separate writable filesystem is needed for this transport contract")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            if root.stat().st_dev == external_root.stat().st_dev:
                self.skipTest("Source and external backup must be separate filesystems")
            _, entries = maintenance_entries(root, built_fixture(root))
            kit = root / "extracted"
            for name, data in entries.items():
                path = kit / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            mount = root / "mounted"
            begin = begin_v2() if version == 2 else begin_v3() if version == 3 else begin_v4()
            capture = Path("System/Maintenance") / decode_begin(begin).directory
            directory = mount / capture
            directory.mkdir(parents=True)
            stream, complete = (
                finish(v2_fixture(), 3)
                if version == 2
                else v3_finish(v3_fixture())
                if version == 3
                else v4_finish(v4_fixture())
            )
            (directory / "native.axs").write_bytes(stream)
            (directory / "complete.axc").write_bytes(complete)
            (mount / "阅读.txt").write_bytes(b"shared logical file")
            before = {
                path.relative_to(mount): path.read_bytes()
                for path in mount.rglob("*")
                if path.is_file()
            }
            env = dict(os.environ, PYTHONPATH="", PYTHONNOUSERSITE="1")

            def run(*arguments: str) -> subprocess.CompletedProcess[str]:
                return subprocess.run(
                    [sys.executable, "-S", "-m", "migration.msc_archive", *arguments],
                    cwd=kit / "maintenance/host",
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )

            with tempfile.TemporaryDirectory(dir=external_root) as external:
                output = Path(external) / "backup"
                copied = run(
                    "copy",
                    "--mount",
                    str(mount),
                    "--capture",
                    str(capture),
                    "--output",
                    str(output),
                )
                self.assertEqual(copied.returncode, 0, copied.stdout + copied.stderr)
                result = json.loads(copied.stdout)
                self.assertFalse(result["receipt"]["conversion_authorized"])
                self.assertEqual(
                    result["receipt"]["native"]["schema"], f"aspex.msc-native-summary.v{version}"
                )
                self.assertEqual(
                    result["receipt"]["native"]["opened_handle_to_raw_slot_proven"], version >= 3
                )
                rows = [
                    json.loads(row)
                    for row in (output / "native/manifest.jsonl").read_text().splitlines()
                ]
                if version < 4:
                    self.assertNotEqual(
                        rows[0]["raw_identity_sha256"], rows[1]["raw_identity_sha256"]
                    )
                    self.assertEqual(rows[0]["sha256"], rows[1]["sha256"])
                else:
                    files = [row for row in rows if row["kind"] == "file"]
                    self.assertEqual(len(files), 1)
                    self.assertEqual(files[0]["handle_binding_version"], 2)
                    self.assertEqual((output / "native/00000002.dat").read_bytes(), b"content")
                    self.assertEqual(
                        result["receipt"]["native"]["archived_original_directories"], 2
                    )
                if version == 3:
                    self.assertEqual(result["receipt"]["native"]["handle_bindings"], 3)
                    self.assertFalse(result["receipt"]["native"]["deletion_authorized"])
                    self.assertEqual((output / "native/00000003.dat").read_bytes(), b"")
                    for row in rows:
                        if row["kind"] == "file":
                            self.assertTrue(row["opened_handle_to_raw_slot_proven"])
                            self.assertEqual(len(bytes.fromhex(row["handle_binding_hex"])), 224)
                verified = run("verify", str(output), "--receipt-sha256", result["receipt_sha256"])
                self.assertEqual(verified.returncode, 0, verified.stdout + verified.stderr)
                if version == 3:
                    invalid = v3_fixture()
                    binding = next(
                        index
                        for index, frame in enumerate(invalid)
                        if struct.unpack_from("<I", frame, 4)[0] == 13
                    )
                    changed = bytearray(invalid[binding])
                    changed[560 + 28] ^= 1
                    invalid[binding] = bytes(changed)
                    bad_stream, bad_complete = v3_finish(invalid)
                    bad_mount = root / "mounted-invalid-binding"
                    for mounted_name, data in before.items():
                        path = bad_mount / mounted_name
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(data)
                    (bad_mount / capture / "native.axs").write_bytes(bad_stream)
                    (bad_mount / capture / "complete.axc").write_bytes(bad_complete)
                    rejected_output = Path(external) / "rejected-binding"
                    rejected = run(
                        "copy",
                        "--mount",
                        str(bad_mount),
                        "--capture",
                        str(capture),
                        "--output",
                        str(rejected_output),
                    )
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertIn(
                        "Original descriptor table or filesystem owner differs", rejected.stderr
                    )
                    self.assertFalse((rejected_output / "receipt.json").exists())
                (
                    output / ("native/00000002.dat" if version == 4 else "native/00000001.dat")
                ).write_bytes(b"changed")
                corrupted = run("verify", str(output), "--receipt-sha256", result["receipt_sha256"])
                self.assertNotEqual(corrupted.returncode, 0)
            after = {
                path.relative_to(mount): path.read_bytes()
                for path in mount.rglob("*")
                if path.is_file()
            }
            self.assertEqual(after, before)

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
            for module, arguments in (
                ("migration.msc_tree", ["--help"]),
                ("migration.journal_inspect", ["--slot0-absent", "--slot1-absent"]),
            ):
                result = subprocess.run(
                    [sys.executable, "-S", "-m", module, *arguments],
                    cwd=root / "extracted/maintenance/host",
                    env=environment,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                if module == "migration.journal_inspect":
                    self.assertFalse(json.loads(result.stdout)["apply_authorized"])

    def test_component_refuses_mutable_mode_identity_and_incomplete_source_closure(self) -> None:
        data, report = helper_fixture()
        validate_archive_helper(data, report)
        for key, value in (
            ("mode", "uninstall"),
            ("mode", "archive"),
            ("mode", "archive-v3"),
            ("features", ["canonical-platform-removal-v1"]),
            ("physical_device_acceptance", True),
            ("original_os_execution_in_this_build", True),
            ("source_sha256", {}),
            ("package", {}),
        ):
            with self.subTest(field=key), self.assertRaises(ValueError):
                validate_archive_helper(data, {**report, key: value})
        for version in (0x30000, 0x30003, 0x30005):
            other_data, other_report = helper_fixture(version)
            with self.subTest(version=version), self.assertRaises(ValueError):
                validate_archive_helper(other_data, other_report)
        other = executable(version=0x30000)
        with self.assertRaisesRegex(ValueError, "read-only"):
            validate_archive_helper(other, {**report, "artifact_sha256": sha256(other)})

    def test_collection_refuses_changed_artifacts_and_stale_source(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            reproduced = built_fixture(root)
            artifact = root / "archive-helper/aspex-original-archive-v4.axf"
            data = artifact.read_bytes()
            artifact.write_bytes(data + b"changed")
            with self.assertRaisesRegex(ValueError, "checksum"):
                maintenance_entries(root, reproduced)
            artifact.write_bytes(data)
            report_path = root / "archive-helper/build.json"
            report = json.loads(report_path.read_text())
            report["source_sha256"]["migration/src/archive_stock19148.c"] = "0" * 64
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
            for name in ("snapshot.py", "msc_handle_binding.py", "msc_v4.py"):
                missing = dict(members)
                del missing["maintenance/host/migration/" + name]
                archive_at(path, missing, version="3.0.0")
                with self.subTest(missing=name), self.assertRaisesRegex(ValueError, "allowlist"):
                    verify_archive(path)
            record["archive_tools"] = {**contract, "conversion_authorized": True}
            members["build.json"] = json.dumps(record).encode()
            archive_at(path, members, version="3.0.0")
            with self.assertRaisesRegex(ValueError, "read-only"):
                verify_archive(path)


if __name__ == "__main__":
    unittest.main()
