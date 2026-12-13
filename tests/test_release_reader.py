"""Risk-focused Reader release binding tests; all executable bytes are synthetic."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path

from hardware.reader import source_package
from tools import release_reader
from tools.json_data import object_value

ROOT = Path(__file__).resolve().parents[1]
VERSION = "3.1.51"
COMMIT = "1" * 40


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encode(value: object) -> bytes:
    return (json.dumps(value, indent=2) + "\n").encode()


class ReaderReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.contracts = self.directory / "contracts"
        (self.contracts / "payload").mkdir(parents=True)
        self.source = self.directory / f"aspex-reader-{VERSION}-source.zip"
        self.binary = self.directory / f"aspex-reader-{VERSION}-windows.zip"
        self.record: dict[str, object] = {
            "schema": "aspex.sram-reader-build.v1",
            "protocol_version": 2,
            "transport_profile": "windows-feature-v2",
            "feature_command_bytes": 2145,
            "feature_response_bytes": 2145,
            "info_bytes": 64,
            "boot_config_info_only": False,
            "physical_device_acceptance": False,
            "rom_policy_acceptance": False,
            "load_address": 65536,
            "entry": 65536,
            "sram_end": 131072,
            "bss_start": 73728,
            "bss_end": 82112,
            "stack_bottom": 122880,
            "stack_bytes": 8192,
            "binary_bytes": 8,
            "build_id": "a" * 32,
            "nand_commands": ["RESET(ff)", "READ_ID(90)", "READ(00,30)"],
            "source_sha256": {
                name: sha((ROOT / name).read_bytes()) for name in source_package.INPUTS
            },
        }
        for suffix, field, data in (
            ("bin", "binary_sha256", b"ARM-test"),
            ("sb", "image_sha256", b"synthetic SRAM image"),
            ("elf", "elf_sha256", b"synthetic ARM ELF"),
        ):
            (self.contracts / ("payload/aspex-nand-reader." + suffix)).write_bytes(data)
            self.record[field] = sha(data)
        vectors = {
            "schema": "aspex.reader-v2.arm-contract-vectors.v1",
            "physical_device": False,
            **{key: self.record[key] for key in ("build_id", "binary_sha256", "elf_sha256")},
        }
        (self.contracts / "arm-vectors.json").write_bytes(encode(vectors))
        (self.contracts / "rom-vectors.json").write_bytes(encode({"test": "synthetic ROM vectors"}))
        checks = {
            "schema": "aspex.reader-v2.contract.v1",
            "status": "PASS",
            "profile": "windows-feature-v2",
            "protocol_version": 2,
            "feature_bytes": 2145,
            "nand_program_erase_commands": 0,
            "nand_commands": [0, 48, 144, 255],
            "physical_device_acceptance": False,
            "rom_policy_acceptance": False,
            "windows_wire_acceptance": False,
            "unknown_nand_refused": True,
            "legacy_protocol_refused": True,
            "stop_survives_usb_reset": True,
            "binary_bytes": 8,
            "stack_bytes": 8192,
            "source_sha256": {
                name: sha((ROOT / name).read_bytes()) for name in release_reader.CHECK_SOURCES
            },
            "vectors_sha256": sha((self.contracts / "arm-vectors.json").read_bytes()),
            "rom_vectors_sha256": sha((self.contracts / "rom-vectors.json").read_bytes()),
        }
        (self.contracts / "checks.json").write_bytes(encode(checks))
        (self.contracts / "payload/build.json").write_bytes(encode(self.record))
        source_package.package(self.contracts, self.source, VERSION, COMMIT)
        with zipfile.ZipFile(self.source) as archive:
            prefix = f"aspex-reader-{VERSION}-source/"
            self.src = {n.removeprefix(prefix): archive.read(n) for n in archive.namelist()}
        self.kit = release_reader._static_kit(ROOT)
        self.kit["ReaderImagePin.cs"] = release_reader._pin(self.record).encode()
        self.kit[release_reader.ENTRY] = b"MZ synthetic offline EXE; never executed"
        for suffix in ("bin", "sb", "elf"):
            self.kit["aspex-nand-reader." + suffix] = (
                self.contracts / ("payload/aspex-nand-reader." + suffix)
            ).read_bytes()
        release = {
            "reader_build_id": self.record["build_id"],
            "binary_sha256": self.record["binary_sha256"],
            "sb_sha256": self.record["image_sha256"],
            "sb_bytes": len(self.kit["aspex-nand-reader.sb"]),
            "info_payload_bytes": 64,
            "native_device_calls": 0,
            "attempt_scope": "read-only-two-pass-and-stop",
            "backup_entry_available": True,
            "maximum_nand_page_reads": 131072,
            "total_attempt_deadline_ms": 14400000,
            **{
                k: self.record[k]
                for k in (
                    "load_address",
                    "entry",
                    "bss_start",
                    "bss_end",
                    "stack_bottom",
                    "stack_bytes",
                )
            },
        }
        for platform, pointer in (("x86", 4), ("x64", 8), ("anycpu", 8)):
            managed = {
                "schema": "aspex.csharp-reader-v2-contracts.v1",
                "status": "passed",
                "cases": 9,
                "assertions": 20,
                "native_device_calls": 0,
                "physical_device_acceptance": False,
                "feature_bytes": 2145,
                "protocol_version": 2,
                "pointer_bytes": pointer,
            }
            result = {
                "contracts": managed,
                "release": release,
                "executable_sha256": sha(self.kit[release_reader.ENTRY]),
            }
            self.kit["candidate-" + platform + ".json"] = encode(result)
        self.kit["isolated-rebuild.json"] = encode({"contracts": managed, "release": release})
        self.receipt: dict[str, object] = {
            "schema": "aspex.reader-v2.windows-candidate.v1",
            "version": VERSION,
            "source_commit": COMMIT,
            "protocol_version": 2,
            "transport_profile": "windows-feature-v2",
            "source_archive_name": self.source.name,
            "live_entry": release_reader.ENTRY,
            "attempt_scope": "read-only-two-pass-and-stop",
            "backup_entry_available": True,
            "maximum_nand_page_reads": 131072,
            "embedded_sram_image": True,
            "physical_device_acceptance": False,
            "windows_rom_wire_acceptance": False,
            "no_device_commands_in_ci": True,
            "review_required_before_first_device_attempt": True,
        }
        self.sync_source()

    def write_zip(self, path: Path, suffix: str, members: dict[str, bytes]) -> None:
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in members.items():
                archive.writestr(f"aspex-reader-{VERSION}-{suffix}/" + name, data)

    def save_kit(self) -> None:
        self.receipt["sha256"] = {
            key: sha(data) for key, data in self.kit.items() if key != "kit.json"
        }
        self.kit["kit.json"] = encode(self.receipt)
        self.write_zip(self.binary, "windows", self.kit)

    def sync_source(self) -> None:
        manifest = object_value(json.loads(self.src["source-manifest.json"]))
        manifest["sha256"] = {
            key: sha(data) for key, data in self.src.items() if key != "source-manifest.json"
        }
        self.src["source-manifest.json"] = encode(manifest)
        self.write_zip(self.source, "source", self.src)
        self.kit[self.source.name] = self.source.read_bytes()
        self.receipt["source_archive_sha256"] = sha(self.source.read_bytes())
        self.receipt["source_manifest_sha256"] = sha(self.src["source-manifest.json"])
        for name in release_reader.EVIDENCE:
            self.kit[name] = self.src["evidence/" + name]
        self.save_kit()

    def inspect(self) -> dict[str, object]:
        return release_reader.inspect_reader(self.binary, self.source, VERSION, COMMIT, ROOT)

    def test_pair_binds_source_payload_windows_checks_without_physical_claim(self) -> None:
        result = self.inspect()
        self.assertEqual(result["source_commit"], COMMIT)
        self.assertEqual(result["executable_sha256"], sha(self.kit[release_reader.ENTRY]))
        self.assertFalse(result["physical_device_acceptance"])

    def test_extra_private_member_rejected_even_with_valid_hash_list(self) -> None:
        for name in ("Rev17818.bin", "nand/receipt.json", "source-snapshots/private.txt"):
            with self.subTest(name=name):
                self.kit[name] = b"private sentinel"
                self.save_kit()
                with self.assertRaises(ValueError):
                    self.inspect()
                del self.kit[name]
        self.save_kit()
        self.src["src/private-original.txt"] = b"not public source"
        self.sync_source()
        with self.assertRaisesRegex(ValueError, "private Reader source"):
            self.inspect()

    def test_mutated_payload_and_executable_rejected_after_rehash(self) -> None:
        for name in (
            "aspex-nand-reader.bin",
            "aspex-nand-reader.sb",
            "aspex-nand-reader.elf",
            release_reader.ENTRY,
        ):
            with self.subTest(name=name):
                original = self.kit[name]
                self.kit[name] += b"x"
                self.save_kit()
                with self.assertRaises(ValueError):
                    self.inspect()
                self.kit[name] = original

    def test_each_windows_and_isolated_result_is_checked(self) -> None:
        for name in release_reader.WINDOWS_CHECKS:
            with self.subTest(name=name):
                original = self.kit[name]
                result = object_value(json.loads(original))
                object_value(result["release"])["reader_build_id"] = "b" * 32
                self.kit[name] = encode(result)
                self.save_kit()
                with self.assertRaisesRegex(ValueError, "embedded Reader"):
                    self.inspect()
                self.kit[name] = original
        original = self.kit["candidate-x64.json"]
        result = object_value(json.loads(original))
        object_value(result["contracts"])["pointer_bytes"] = 4
        self.kit["candidate-x64.json"] = encode(result)
        self.save_kit()
        with self.assertRaisesRegex(ValueError, "pointer_bytes"):
            self.inspect()

    def test_source_revision_and_checkout_bytes_cannot_be_relabelled(self) -> None:
        with self.assertRaisesRegex(ValueError, "source_commit"):
            release_reader.inspect_reader(self.binary, self.source, VERSION, "2" * 40, ROOT)
        name = "src/hardware/reader/main.c"
        self.src[name] += b"\n/* different checked source */\n"
        manifest = object_value(json.loads(self.src["source-manifest.json"]))
        object_value(manifest["source_sha256"])[name.removeprefix("src/")] = sha(self.src[name])
        self.src["source-manifest.json"] = encode(manifest)
        self.sync_source()
        with self.assertRaisesRegex(ValueError, "source hash"):
            self.inspect()

    def test_physical_claim_or_writable_arm_contract_refused(self) -> None:
        self.receipt["physical_device_acceptance"] = True
        self.save_kit()
        with self.assertRaisesRegex(ValueError, "physical_device_acceptance"):
            self.inspect()
        self.receipt["physical_device_acceptance"] = False
        name = "evidence/reader-arm-contract.json"
        checks = object_value(json.loads(self.src[name]))
        checks["nand_program_erase_commands"] = 1
        self.src[name] = encode(checks)
        manifest = object_value(json.loads(self.src["source-manifest.json"]))
        manifest["arm_contract_sha256"] = sha(self.src[name])
        self.src["source-manifest.json"] = encode(manifest)
        self.sync_source()
        with self.assertRaisesRegex(ValueError, "nand_program_erase_commands"):
            self.inspect()

    def test_member_omission_duplicate_and_traversal_refused(self) -> None:
        original = self.kit.pop("isolated-rebuild.json")
        self.save_kit()
        with self.assertRaises(ValueError):
            self.inspect()
        self.kit["isolated-rebuild.json"] = original
        self.save_kit()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            with zipfile.ZipFile(self.binary, "a") as archive:
                archive.writestr(f"aspex-reader-{VERSION}-windows/kit.json", b"{}")
        with self.assertRaisesRegex(ValueError, "member"):
            self.inspect()
        self.save_kit()
        self.kit["../escape"] = b"unsafe"
        self.save_kit()
        with self.assertRaisesRegex(ValueError, "member"):
            self.inspect()

    def test_corresponding_source_zip_and_generated_pin_are_exact(self) -> None:
        self.kit[self.source.name] += b"trailing change"
        self.save_kit()
        with self.assertRaisesRegex(ValueError, "corresponding-source"):
            self.inspect()
        self.kit[self.source.name] = self.source.read_bytes()
        self.kit["ReaderImagePin.cs"] += b"\nclass Unreviewed {}"
        self.save_kit()
        with self.assertRaisesRegex(ValueError, "image pin"):
            self.inspect()


if __name__ == "__main__":
    unittest.main()
