from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from hardware.reader import source_package as source
from tools.json_data import object_value


class ReaderSourcePackageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.contracts = self.root / "contracts"
        (self.contracts / "payload").mkdir(parents=True)
        self.record: dict[str, object] = {
            "schema": "aspex.sram-reader-build.v1",
            "protocol_version": 2,
            "transport_profile": "windows-feature-v2",
            "feature_command_bytes": 2145,
            "feature_response_bytes": 2145,
            "build_id": "a" * 32,
            "binary_bytes": 4,
            "source_sha256": {
                name: hashlib.sha256((source.ROOT / name).read_bytes()).hexdigest()
                for name in source.INPUTS
            },
        }
        for suffix, field in (
            ("bin", "binary_sha256"),
            ("sb", "image_sha256"),
            ("elf", "elf_sha256"),
        ):
            data = b"test" if suffix == "bin" else suffix.encode()
            (self.contracts / ("payload/aspex-nand-reader." + suffix)).write_bytes(data)
            self.record[field] = hashlib.sha256(data).hexdigest()
        vectors = {key: self.record[key] for key in ("build_id", "binary_sha256", "elf_sha256")}
        self.write("arm-vectors.json", vectors)
        self.write("rom-vectors.json", {"test": "offline package fixture"})
        self.checks: dict[str, object] = {
            "status": "PASS",
            "protocol_version": 2,
            "profile": "windows-feature-v2",
            "nand_program_erase_commands": 0,
            "physical_device_acceptance": False,
            "source_sha256": self.record["source_sha256"],
            "vectors_sha256": source.digest((self.contracts / "arm-vectors.json").read_bytes()),
            "rom_vectors_sha256": source.digest((self.contracts / "rom-vectors.json").read_bytes()),
        }
        self.refresh()
        self.output = self.root / "aspex-reader-3.1.51-source.zip"

    def write(self, name: str, value: object) -> None:
        (self.contracts / name).write_text(json.dumps(value) + "\n")

    def refresh(self) -> None:
        self.write("payload/build.json", self.record)
        self.write("checks.json", self.checks)

    def package(self) -> dict[str, object]:
        return source.package(self.contracts, self.output, "3.1.51", "1" * 40)

    def test_full_public_source_closure_and_hashes(self) -> None:
        result = self.package()
        prefix = "aspex-reader-3.1.51-source/"
        with zipfile.ZipFile(self.output) as archive:
            manifest = json.loads(archive.read(prefix + "source-manifest.json"))
            self.assertEqual(len(archive.namelist()), len(manifest["sha256"]) + 1)
            for name, expected in manifest["sha256"].items():
                self.assertEqual(source.digest(archive.read(prefix + name)), expected)
            for name in (
                "src/hardware/reader/build.py",
                "src/hardware/reader/startup.S",
                "src/hardware/reader/v2/check.py",
                "src/hardware/reader/check_arm.py",
                "src/hardware/reader/csharp-reader-v2/build-live-ci.ps1",
                "src/hardware/reader/csharp-metadata-v2/MetadataV2.cs",
                "src/hardware/reader/LICENSE-TinyUSB.txt",
                "src/firmware/sb_gate.py",
                "src/tools/json_data.py",
                "src/toolchain/packages.json",
                "src/LICENSE",
            ):
                self.assertIn(prefix + name, archive.namelist())
            self.assertFalse(
                any(n.endswith((".bin", ".sb", ".elf", ".exe")) for n in archive.namelist())
            )
            self.assertFalse(manifest["physical_device_acceptance"])
            self.assertFalse(manifest["contains_device_backup"])
        self.assertEqual(result["archive_sha256"], source.digest(self.output.read_bytes()))
        self.assertEqual(result["protocol_version"], 2)

    def test_unpacked_build_imports_do_not_use_checkout(self) -> None:
        self.package()
        with zipfile.ZipFile(self.output) as archive:
            archive.extractall(self.root / "unpacked")
        unpacked = self.root / "unpacked/aspex-reader-3.1.51-source/src"
        dependencies = [path for path in sys.path if "site-packages" in path]
        script = (
            "import importlib, pathlib, sys; "
            "root=pathlib.Path(sys.argv[1]).resolve(); "
            "sys.path[:0]=[str(root), *sys.argv[2:]]; "
            "names=('hardware.reader.build','hardware.reader.image',"
            "'hardware.reader.check_arm','hardware.reader.v2.check',"
            "'firmware.sb_gate','tools.json_data','toolchain.install'); "
            "modules=[importlib.import_module(name) for name in names]; "
            "assert all(pathlib.Path(m.__file__).resolve().is_relative_to(root) for m in modules); "
            "print('isolated Reader build source closure PASS')"
        )
        result = subprocess.run(
            [sys.executable, "-I", "-c", script, str(unpacked), *dependencies],
            cwd=self.root,
            check=True,
            text=True,
            capture_output=True,
        )
        self.assertIn("isolated Reader build source closure PASS", result.stdout)

    def test_reject_payload_source_mismatch_before_archive(self) -> None:
        sources = dict(object_value(self.record["source_sha256"]))
        sources["hardware/reader/main.c"] = "0" * 64
        self.record["source_sha256"] = sources
        self.refresh()
        with self.assertRaisesRegex(ValueError, "source differs"):
            self.package()
        self.assertFalse(self.output.exists())

    def test_reject_private_source_path(self) -> None:
        self.checks["source_sha256"] = {"../Rev17818.bin": "0" * 64}
        self.refresh()
        with self.assertRaisesRegex(ValueError, "Unexpected Reader source"):
            self.package()
        self.assertFalse(self.output.exists())

    def test_reject_payload_and_vector_mutation(self) -> None:
        for name in ("payload/aspex-nand-reader.bin", "arm-vectors.json", "rom-vectors.json"):
            with self.subTest(name=name):
                original = (self.contracts / name).read_bytes()
                (self.contracts / name).write_bytes(original + b" ")
                with self.assertRaises(ValueError):
                    self.package()
                self.assertFalse(self.output.exists())
                (self.contracts / name).write_bytes(original)

    def test_v1_and_boot_info_are_not_backup_sources(self) -> None:
        for key, value in (
            ("protocol_version", 1),
            ("boot_config_info_only", True),
            ("info_bytes", 76),
        ):
            with self.subTest(key=key):
                original = dict(self.record)
                self.record[key] = value
                self.refresh()
                with self.assertRaisesRegex(ValueError, "backup profile"):
                    self.package()
                self.record = original
        self.refresh()

    def test_source_symlink_rejected(self) -> None:
        with patch.object(Path, "is_symlink", return_value=True):
            with self.assertRaisesRegex(ValueError, "symlink"):
                self.package()

    def test_version_commit_and_new_output_identity(self) -> None:
        for version, commit in (("../escape", "1" * 40), ("3.1.51", "branch")):
            with self.assertRaises(ValueError):
                source.package(self.contracts, self.output, version, commit)
        self.package()
        with self.assertRaisesRegex(ValueError, "Use a new"):
            self.package()


if __name__ == "__main__":
    unittest.main()
