"""Independent raw-container recovery must exactly cover the verified logical tree."""

from __future__ import annotations

import hashlib
import json
import struct
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path

from finalizer.backup_inventory import ArchivedMember, CapturedInventory, VerifiedBackup
from finalizer.container_backup import prepare, verify_existing
from finalizer.inventory_plan import EOF_CLUSTER, Member, encode
from migration.container_inventory import Inventory, write_export
from migration.msc_format import canonical_json
from migration.msc_v2_records import OUTER, decode_identity
from tests.test_container_inventory import fat, medium
from tests.test_msc_v2 import identity


def set_manifest(backup: VerifiedBackup, rows: list[dict[str, object]]) -> None:
    raw = b"".join(canonical_json(row) + b"\n" for row in rows)
    (backup.root / "fat-manifest.jsonl").write_bytes(raw)
    backup.receipt["fat"] = {
        "entries": len(rows),
        "files": sum(row["kind"] == "file" for row in rows),
        "directories": sum(row["kind"] == "directory" for row in rows),
        "file_bytes": sum(int(str(row.get("bytes", 0))) for row in rows),
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
    }


def fixture(base: Path) -> tuple[VerifiedBackup, CapturedInventory, list[dict[str, object]]]:
    # Native-census and archive types are boundary fixtures, not device evidence.
    raw = bytes(medium())
    inventory = Inventory(raw)
    root = base / "backup"
    (root / "fat").mkdir(parents=True)
    rows: list[dict[str, object]] = []
    for index, entry in enumerate(inventory.entries):
        row: dict[str, object] = {
            "index": index,
            "kind": "directory" if entry.directory else "file",
            "path": entry.path,
            "path_utf16_hex": entry.path.encode("utf-16le").hex(),
        }
        if not entry.directory:
            leaf = f"{index:08x}.dat"
            (root / "fat" / leaf).write_bytes(entry.data)
            row.update(
                payload=leaf, bytes=len(entry.data), sha256=hashlib.sha256(entry.data).hexdigest()
            )
        rows.append(row)
    wire = bytearray(identity(0, 0, b"ASPEXUSB.DAT", len(raw)))
    struct.pack_into("<H", wire, 96 + 16 + 26, 10)
    original = decode_identity(bytes(wire))
    backup = VerifiedBackup(
        root,
        "a" * 64,
        {"native": {"active_sectors": 4132}},
        17818,
        (ArchivedMember({"kind": "active-container-excluded"}, original, 0),),
        {},
        {},
    )
    set_manifest(backup, rows)
    clusters = list(range(10, 10 + (len(raw) + 16383) // 16384))
    member = Member(
        "ASPEXUSB.DAT".encode("utf-16le"),
        len(raw),
        tuple(slot for slot in original.slots if slot.role != OUTER),
        tuple(
            (c, clusters[i + 1] if i + 1 < len(clusters) else EOF_CLUSTER)
            for i, c in enumerate(clusters)
        ),
        hashlib.sha256(raw).digest(),
    )
    active = base / "active-container.dat"
    active.write_bytes(raw)
    encoded = encode((member,))
    summary: dict[str, object] = {
        "schema": "aspex.original-logical-census.v1",
        "revision": 17818,
        "backup_receipt_sha256": backup.receipt_sha256,
        "all_native_directory_censuses_matched": True,
        "active_container_independently_reopened": True,
        "device_writes_performed": False,
        "removal_authorized": False,
        "inventory_bytes": len(encoded),
        "inventory_sha256": hashlib.sha256(encoded).hexdigest(),
        "active_container_bytes": len(raw),
        "active_container_sha256": hashlib.sha256(raw).hexdigest(),
    }
    return backup, CapturedInventory((member,), (), active, encoded, summary), rows


def changed_raw(census: CapturedInventory, raw: bytes) -> CapturedInventory:
    census.active_container.write_bytes(raw)
    member = replace(census.roots[0], sha256=hashlib.sha256(raw).digest())
    encoded = encode((member,))
    summary = {
        **census.summary,
        "active_container_sha256": member.sha256.hex(),
        "inventory_bytes": len(encoded),
        "inventory_sha256": hashlib.sha256(encoded).hexdigest(),
    }
    return replace(census, roots=(member,), inventory=encoded, summary=summary)


class ContainerBackup(unittest.TestCase):
    def test_complete_raw_and_unicode_file_reopened_and_bound_without_permission(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            backup, census, _ = fixture(base)
            result = prepare(backup, census, base / "recovery.zip")
            self.assertEqual(result["schema"], "aspex.container-export-verification.v1")
            self.assertTrue(result["complete_logical_tree_matches_container"])
            self.assertTrue(result["raw_container_and_every_file_reopened"])
            self.assertEqual(result["backup_receipt_sha256"], backup.receipt_sha256)
            self.assertFalse(result["active_self_exclusion_used_as_raw_backup"])
            self.assertFalse(result["removal_authorized"])
            with zipfile.ZipFile(base / "recovery.zip") as archive:
                self.assertEqual(
                    archive.read("container.bin"), census.active_container.read_bytes()
                )
                tree = json.loads(archive.read("inventory.json"))
                self.assertIn("DIRECTRY/résumé.txt", [row["path"] for row in tree["entries"]])
            with self.assertRaises(FileExistsError):
                prepare(backup, census, base / "recovery.zip")

    def test_existing_archive_reopens_without_rewriting_or_recompressing(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            backup, census, _ = fixture(base)
            archive = base / "recovery.zip"
            created = prepare(backup, census, archive)
            before = archive.read_bytes(), archive.stat().st_mtime_ns
            self.assertEqual(verify_existing(backup, census, archive), created)
            self.assertEqual((archive.read_bytes(), archive.stat().st_mtime_ns), before)
            (backup.root / "fat" / "00000000.dat").write_bytes(b"other")
            with self.assertRaises(ValueError):
                verify_existing(backup, census, archive)

    def test_valid_foreign_archive_and_modified_export_payload_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            backup, census, _ = fixture(base)
            archive = base / "recovery.zip"
            prepare(backup, census, archive)
            raw = bytearray(census.active_container.read_bytes())
            raw[-1] ^= 1
            foreign = base / "foreign.zip"
            write_export(foreign, Inventory(bytes(raw)))
            with self.assertRaisesRegex(ValueError, "independently read"):
                verify_existing(backup, census, foreign)
            damaged = base / "damaged.zip"
            with zipfile.ZipFile(archive) as source, zipfile.ZipFile(damaged, "w") as target:
                for name in source.namelist():
                    data = source.read(name)
                    target.writestr(name, b"wrong" if name.startswith("files/") else data)
            with self.assertRaisesRegex(ValueError, "file bytes"):
                verify_existing(backup, census, damaged)

    def test_missing_extra_case_alias_and_kind_changes_rejected(self) -> None:
        for change in ("missing", "extra", "case", "duplicate", "kind"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                base = Path(temp)
                backup, census, rows = fixture(base)
                if change == "missing":
                    rows.pop()
                elif change == "extra":
                    rows.append(
                        {
                            "index": len(rows),
                            "kind": "directory",
                            "path": "EXTRA",
                            "path_utf16_hex": "EXTRA".encode("utf-16le").hex(),
                        }
                    )
                elif change == "case":
                    rows[0]["path"] = "test.txt"
                    rows[0]["path_utf16_hex"] = "test.txt".encode("utf-16le").hex()
                elif change == "duplicate":
                    rows.append({**rows[0], "index": len(rows)})
                else:
                    rows[1]["kind"] = "file"
                set_manifest(backup, rows)
                with self.assertRaises(ValueError):
                    prepare(backup, census, base / "recovery.zip")
                self.assertFalse((base / "recovery.zip").exists())

    def test_payload_and_manifest_content_hash_are_both_checked(self) -> None:
        for change in ("payload", "digest", "size", "manifest-after-verification"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                base = Path(temp)
                backup, census, rows = fixture(base)
                if change == "payload":
                    (backup.root / "fat" / "00000000.dat").write_bytes(b"other")
                elif change == "digest":
                    rows[0]["sha256"] = "b" * 64
                    set_manifest(backup, rows)
                elif change == "size":
                    rows[0]["bytes"] = 4
                    set_manifest(backup, rows)
                else:
                    (backup.root / "fat-manifest.jsonl").write_bytes(
                        (backup.root / "fat-manifest.jsonl")
                        .read_bytes()
                        .replace(b'"TEST.TXT"', b'"test.txt"')
                    )
                with self.assertRaises(ValueError):
                    prepare(backup, census, base / "recovery.zip")
                self.assertFalse((base / "recovery.zip").exists())

    def test_census_and_exact_original_backing_identity_are_required(self) -> None:
        for change in ("backup", "inventory", "independent", "geometry", "excluded", "raw"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                base = Path(temp)
                backup, census, _ = fixture(base)
                if change == "backup":
                    census.summary["backup_receipt_sha256"] = "b" * 64
                elif change == "inventory":
                    census = replace(census, inventory=census.inventory[:-1])
                elif change == "independent":
                    census.summary["active_container_independently_reopened"] = False
                elif change == "geometry":
                    backup.receipt["native"] = {"active_sectors": 4131}
                elif change == "excluded":
                    backup = replace(backup, members=())
                else:
                    with census.active_container.open("r+b") as stream:
                        stream.seek(4096 + 36 * 512)
                        stream.write(b"other")
                with self.assertRaises(ValueError):
                    prepare(backup, census, base / "recovery.zip")
                self.assertFalse((base / "recovery.zip").exists())

    def test_allocated_orphan_and_ambiguous_sfn_are_rejected(self) -> None:
        for change in ("orphan", "alias"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                base = Path(temp)
                backup, census, _ = fixture(base)
                raw = bytearray(census.active_container.read_bytes())
                if change == "orphan":
                    fat(raw, 5, 0xFFFF)
                else:
                    root = 4096 + 35 * 512
                    raw[root + 32 : root + 64] = raw[root : root + 32]
                census = changed_raw(census, bytes(raw))
                with self.assertRaisesRegex(ValueError, "unreferenced|ambiguous alias"):
                    prepare(backup, census, base / "recovery.zip")
                self.assertFalse((base / "recovery.zip").exists())

    def test_empty_directory_is_preserved_and_must_exist_in_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            backup, census, rows = fixture(base)
            raw = bytearray(census.active_container.read_bytes())
            # Reuse the real directory's dots, remove its file, and release that file's cluster.
            raw[4096 + 37 * 512 + 64 : 4096 + 38 * 512] = bytes(448)
            fat(raw, 4, 0)
            census = changed_raw(census, bytes(raw))
            rows.pop()
            set_manifest(backup, rows)
            result = prepare(backup, census, base / "recovery.zip")
            self.assertEqual(result["directories"], 1)
            self.assertEqual(result["files"], 1)

    def test_output_cannot_modify_verified_backup(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            backup, census, _ = fixture(Path(temp))
            with self.assertRaisesRegex(ValueError, "outside"):
                prepare(backup, census, backup.root / "recovery.zip")


if __name__ == "__main__":
    unittest.main()
