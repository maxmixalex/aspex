"""Content, journal and payload cross-binding before any resource selection."""

from __future__ import annotations

import struct
import unittest
import zlib

from migration.container_inventory import Inventory
from migration.msc_v2_records import LFN_OFFSETS, lfn_checksum
from migration.resource_ownership import (
    InitialRuntimePublication,
    initial_runtime_publication,
    inspect_resources,
    migration_journal,
    runtime_journal,
    typed_zero_plan,
)
from migration.snapshot import FileRecord
from tests.test_axrt import package
from tests.test_container_inventory import fat, medium
from tests.test_maintenance_inventory import helper, intent
from tests.test_migration import profile, settings
from tests.test_migration_platform import original_stock_app


def record(*words: int) -> bytes:
    raw = struct.pack("<7I", *words)
    return raw + struct.pack("<I", zlib.crc32(raw))


def resources(*, revision: int = 19148) -> tuple[FileRecord, ...]:
    data = medium()
    data[4096 + 35 * 512 :] = bytes(len(data) - 4096 - 35 * 512)
    for cluster in (2, 3, 4, 5):
        fat(data, cluster, 0xFFFF)
    content = 4096 + 36 * 512

    def short(name: bytes, cluster: int, size: int, attr: int) -> bytes:
        raw = bytearray(32)
        raw[:11], raw[11] = name, attr
        struct.pack_into("<H", raw, 26, cluster)
        struct.pack_into("<I", raw, 28, size)
        return bytes(raw)

    def entry(
        offset: int, name: str, alias: bytes, cluster: int, size: int = 0, attr: int = 0x10
    ) -> None:
        raw = short(alias, cluster, size, attr)
        long_name = bytearray(b"\xff" * 32)
        long_name[0], long_name[11], long_name[12], long_name[13] = 0x41, 15, 0, lfn_checksum(raw)
        long_name[26:28] = b"\0\0"
        units = [ord(c) for c in name] + [0] + [0xFFFF] * (12 - len(name))
        for at, unit in zip(LFN_OFFSETS, units, strict=True):
            struct.pack_into("<H", long_name, at, unit)
        data[offset : offset + 64] = long_name + raw

    def dots(cluster: int, parent: int) -> None:
        offset = content + (cluster - 2) * 512
        data[offset : offset + 64] = short(b".          ", cluster, 0, 0x10) + short(
            b"..         ", parent, 0, 0x10
        )

    retired = struct.pack("<4I", 0x33504D41, 1, 0, 0)
    path = b"/System/Migration/retire.bin"
    body = (
        struct.pack("<5I", 7, len(retired), len(path), zlib.crc32(retired), zlib.crc32(path)) + path
    )
    receipt = (
        struct.pack("<4I", 0x33474D41, 1, 0, 0)
        + body
        + struct.pack("<4I", 0x33454D41, 1, 16, zlib.crc32(body))
    )
    entry(4096 + 35 * 512, "System", b"SYSTEM     ", 2)
    dots(2, 0)
    entry(content + 64, "Migration", b"MIGRAT~1   ", 3)
    dots(3, 2)
    entry(content + 512 + 64, "manifest.bin", b"MANIFESTBIN", 4, len(receipt), 0x20)
    entry(content + 512 + 128, "retire.bin", b"RETIRE  BIN", 5, len(retired), 0x20)
    data[content + 1024 : content + 1024 + len(receipt)] = receipt
    data[content + 1536 : content + 1536 + len(retired)] = retired
    core0 = bytes(
        package(
            module_version=0x30127,
            revision=revision,
            shell=package(module_version=0x30127, revision=revision),
        )
    )
    core1 = bytes(
        package(
            module_version=0x30129,
            revision=revision,
            shell=package(module_version=0x30129, revision=revision),
        )
    )
    bank = helper()
    return (
        FileRecord("calc.settings", settings(("Function",))),
        FileRecord("Function.hpapp", original_stock_app()),
        FileRecord("ASPEX.HPAPP-opaque.bin", b"opaque user bytes"),
        FileRecord("AXRTSTG.bin", core1),
        FileRecord("AXRT0.bin", core0),
        FileRecord("AXRT1.bin", core1),
        FileRecord(
            "AXRJ0.dat",
            record(
                0x4A525841, 1, 19, 0, 0x30127, struct.unpack_from("<I", core0, 40)[0], len(core0)
            ),
        ),
        FileRecord(
            "AXRJ1.dat",
            record(
                0x4A525841, 1, 20, 1, 0x30129, struct.unpack_from("<I", core1, 40)[0], len(core1)
            ),
        ),
        FileRecord("AX3MIG0.DAT", record(0x334A4D41, 1, 1, 1, zlib.crc32(body), 0, 0)),
        FileRecord("AX3MIG1.DAT", record(0x334A4D41, 1, 2, 2, zlib.crc32(body), 0, 0)),
        FileRecord("AXMI0.dat", intent(bank, sequence=3, phase=3, revision=revision)),
        FileRecord("AXMI1.dat", intent(bank, sequence=4, phase=2, revision=revision)),
        FileRecord("AXMH0.axf", bank),
        FileRecord("ASPEXUSB.DAT", bytes(data)),
    )


def replace(files: tuple[FileRecord, ...], name: str, payload: bytes) -> tuple[FileRecord, ...]:
    return tuple(FileRecord(name, payload) if item.name == name else item for item in files)


def initial_resources(*, revision: int = 19148) -> tuple[FileRecord, ...]:
    files = tuple(
        item for item in resources(revision=revision) if item.name not in ("AXRT1.bin", "AXRJ1.dat")
    )
    bank = next(item.data for item in files if item.name == "AXRT0.bin")
    files = replace(files, "AXRTSTG.bin", bank)
    return replace(
        files,
        "AXRJ0.dat",
        record(0x4A525841, 1, 1, 0, 0x30127, struct.unpack_from("<I", bank, 40)[0], len(bank)),
    )


class ResourceOwnership(unittest.TestCase):
    def test_initial_publication_is_explicit_and_bound_through_typed_plan(self) -> None:
        for revision in (17818, 19148):
            files = initial_resources(revision=revision)
            proof = initial_runtime_publication(files, revision=revision)
            self.assertIsNotNone(proof)
            with self.assertRaisesRegex(ValueError, "Both runtime banks"):
                inspect_resources(files, revision=revision)
            ownership = inspect_resources(files, revision=revision, initial_runtime=proof)
            self.assertEqual(len(ownership["resources"]), 9)
            journal = next(row for row in ownership["resources"] if row["name"] == "AXRJ0.dat")
            self.assertEqual(journal["proof"]["initial_publication"]["record"]["sequence"], 1)
            container = Inventory(files[-1].data)
            exported = {
                "schema": "aspex.container-export-verification.v1",
                "verified": True,
                "raw_container_and_every_file_reopened": True,
                "unreferenced_allocated_clusters": [],
                "container": container.header,
            }
            planned = typed_zero_plan(files, profile(revision), exported, initial_runtime=proof)
            self.assertEqual(planned["resource_count"], 9)
            self.assertFalse(planned["deletion_authorized"])
        self.assertIsNone(initial_runtime_publication(resources(), revision=19148))

    def test_partial_or_changed_initial_publication_is_rejected(self) -> None:
        files = initial_resources()
        proof = initial_runtime_publication(files, revision=19148)
        assert proof is not None
        bank = next(item.data for item in files if item.name == "AXRT0.bin")
        crc = struct.unpack_from("<I", bank, 40)[0]
        variants = [
            tuple(item for item in files if item.name != name)
            for name in ("AXRT0.bin", "AXRTSTG.bin", "AXRJ0.dat")
        ]
        variants += [
            (*files, next(item for item in resources() if item.name == name))
            for name in ("AXRT1.bin", "AXRJ1.dat")
        ]
        variants += [
            replace(files, "AXRJ0.dat", record(0x4A525841, 1, seq, slot, ver, value, size))
            for seq, slot, ver, value, size in (
                (2, 0, 0x30127, crc, len(bank)),
                (1, 1, 0x30127, crc, len(bank)),
                (1, 0, 0x30128, crc, len(bank)),
                (1, 0, 0x30127, crc ^ 1, len(bank)),
                (1, 0, 0x30127, crc, len(bank) + 1),
            )
        ]
        variants += [
            replace(
                files,
                "AXRTSTG.bin",
                next(item.data for item in resources() if item.name == "AXRT1.bin"),
            ),
            replace(files, "AXRJ0.dat", bytes(32)),
        ]
        for changed in variants:
            with self.subTest(names=[item.name for item in changed]):
                with self.assertRaises(ValueError):
                    initial_runtime_publication(changed, revision=19148)
                with self.assertRaises(ValueError):
                    inspect_resources(changed, revision=19148, initial_runtime=proof)
        for changed_proof in (
            InitialRuntimePublication(proof.journal, "00" * 32, proof.revision),
            InitialRuntimePublication(proof.journal, proof.runtime_sha256, 17818),
            InitialRuntimePublication(bytes(32), proof.runtime_sha256, proof.revision),
        ):
            with self.assertRaises(ValueError):
                inspect_resources(files, revision=19148, initial_runtime=changed_proof)
        for name in ("AX3MIG0.DAT", "AX3MIG1.DAT"):
            with self.assertRaisesRegex(ValueError, "Complete migration journal"):
                inspect_resources(
                    tuple(item for item in files if item.name != name), initial_runtime=proof
                )

    def test_resource_banks_and_maintenance_share_the_archive_target(self) -> None:
        for revision, other in ((17818, 19148), (19148, 17818)):
            files = resources(revision=revision)
            with self.subTest(revision=revision):
                self.assertTrue(inspect_resources(files, revision=revision)["maintenance_terminal"])
                with self.assertRaisesRegex(ValueError, "exact original firmware profile"):
                    inspect_resources(files, revision=other)
                wrong = package(
                    module_version=0x30127,
                    revision=other,
                    shell=package(module_version=0x30127, revision=other),
                )
                with self.assertRaisesRegex(ValueError, "different firmware revisions"):
                    inspect_resources(replace(files, "AXRT0.bin", bytes(wrong)))
                mixed = replace(
                    files, "AXMI1.dat", intent(helper(), sequence=4, phase=2, revision=other)
                )
                with self.assertRaisesRegex(ValueError, "valid maintenance intent pair"):
                    inspect_resources(mixed)
        with self.assertRaisesRegex(ValueError, "exact original firmware profile"):
            typed_zero_plan(resources(), profile(), {})

    def test_all_eleven_resources_and_user_payload_are_bound(self) -> None:
        files = resources()
        report = inspect_resources(files)
        self.assertEqual(len(report["resources"]), 11)
        self.assertTrue(report["maintenance_terminal"])
        self.assertFalse(report["deletion_authorized"])
        container = Inventory(files[-1].data)
        proof = {
            "schema": "aspex.container-export-verification.v1",
            "verified": True,
            "raw_container_and_every_file_reopened": True,
            "unreferenced_allocated_clusters": [],
            "container": container.header,
        }
        plan = typed_zero_plan(files, profile(19148), proof)
        self.assertEqual((plan["typed_actions"], plan["resource_count"]), (0, 11))
        self.assertIn(
            files[2].name_utf16.hex(), {row["name_utf16_hex"] for row in plan["retained_files"]}
        )
        self.assertFalse(plan["deletion_authorized"])
        proof["container"] = {"sha256": "00" * 32}
        with self.assertRaisesRegex(ValueError, "separately reopened"):
            typed_zero_plan(files, profile(19148), proof)

    def test_valid_crc_does_not_replace_cross_file_identity(self) -> None:
        files = resources()
        mutations = {
            "AXRJ1.dat": record(0x4A525841, 1, 20, 0, 0x30129, 1, 140),
            "AX3MIG1.DAT": record(0x334A4D41, 1, 2, 2, 99, 0, 0),
            "AXRTSTG.bin": bytes(
                package(module_version=0x30130, shell=package(module_version=0x30130))
            ),
            "AXMH0.axf": helper(code=0xE1A00000),
        }
        for name, payload in mutations.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                inspect_resources(replace(files, name, payload))
        with self.assertRaisesRegex(ValueError, "separate cleanup"):
            inspect_resources((*files, FileRecord("ASPEXALT.DAT", files[-1].data)))
        armed = replace(files, "AXMI1.dat", intent(helper(), sequence=4, phase=1))
        self.assertFalse(inspect_resources(armed)["maintenance_terminal"])
        with self.assertRaisesRegex(ValueError, "still armed"):
            typed_zero_plan(armed, profile(19148), {})
        with self.assertRaisesRegex(ValueError, "Persistent roots"):
            typed_zero_plan(
                replace(files, "calc.settings", settings(("Aspex", "Function"))), profile(), {}
            )

    def test_journal_extents_reserved_fields_and_crc(self) -> None:
        for parser, valid in (
            (runtime_journal, record(0x4A525841, 1, 1, 0, 0x30000, 7, 64)),
            (migration_journal, record(0x334A4D41, 1, 2, 2, 7, 0, 0)),
        ):
            self.assertTrue(parser(valid))
            for value in (valid[:-1], valid + b"x", bytes(32), valid[:12] + b"x" + valid[13:]):
                with self.assertRaises(ValueError):
                    parser(value)


if __name__ == "__main__":
    unittest.main()
