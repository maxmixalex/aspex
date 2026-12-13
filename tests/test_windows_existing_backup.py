"""Existing backup provenance and actual retained-owner failure boundaries."""

from __future__ import annotations

import hashlib
import json
import struct
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_windows_transaction_directory import Boundary
from tools.windows_backup import RAW_BYTES
from tools.windows_existing_backup import (
    PROVENANCE_SCHEMA,
    RAW_FORMAT,
    RESTORE_SCHEMA,
    ExistingBackupOwner,
    restore_proof,
    verify_existing_content,
)
from tools.windows_transaction_directory import REPARSE, Identity


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encoded(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def fixture(
    verified: bool = False,
) -> tuple[dict[str, object], dict[str, object], dict[str, str], dict[str, object]]:
    raw_digest = hashlib.sha256()
    for _ in range(RAW_BYTES // (1024 * 1024)):
        raw_digest.update(bytes(1024 * 1024))
    raw_digest.update(bytes(RAW_BYTES % (1024 * 1024)))
    profile = sha(b"profile")
    bindings = {
        "backup_raw_sha256": raw_digest.hexdigest(),
        "physical_profile_sha256": profile,
        "device_instance_sha256": sha(b"device"),
        "physical_port_sha256": sha(b"port"),
        "acquisition_evidence_sha256": sha(b"user confirmation"),
    }
    original = {"sha256": sha(b"stock SB"), "bytes": 8}
    provenance: dict[str, object] = {
        "schema": PROVENANCE_SCHEMA,
        "file": "Rev17818.bin",
        "raw_bytes": RAW_BYTES,
        "raw_sha256": raw_digest.hexdigest(),
        "raw_format": RAW_FORMAT,
        "revision": 17818,
        "nand_id": "adf1001dadf1001d",
        "chipid": 0x37B00002,
        "device_instance_sha256": bindings["device_instance_sha256"],
        "physical_port_sha256": bindings["physical_port_sha256"],
        "physical_profile_sha256": profile,
        "user_confirmation_sha256": bindings["acquisition_evidence_sha256"],
        "acquisition_log_available": False,
        "two_independent_reads_proven": False,
        "valid_original_sb": original,
    }
    proof: dict[str, object] = {
        "schema": RESTORE_SCHEMA,
        "status": "pending",
        "revision": 17818,
        "device_instance_sha256": bindings["device_instance_sha256"],
        "physical_port_sha256": bindings["physical_port_sha256"],
        "physical_profile_sha256": profile,
        "valid_original_sb": original,
        "physical_restore_material": "original.sb",
        "normalized_nand_is_physical_restore": False,
        "physical_original_updater_contract_sha256": None,
        "system_replicas": [],
        "model_restore": None,
        "sector_bytes": 2048,
        "logical_table_hex": None,
        "maximum_modified_span_bytes": None,
        "restore_span_bytes": None,
    }
    if verified:
        proof.update(
            {
                "status": "verified",
                "physical_original_updater_contract_sha256": sha(b"contract"),
                "logical_table_hex": (
                    b"\x00\x03"
                    + b"".join(
                        struct.pack(">BBBQ", i, 1, tag, 4096)
                        for i, tag in enumerate((0x70, 0x60, 0x50))
                    )
                ).hex(),
                "maximum_modified_span_bytes": 4096,
                "restore_span_bytes": 4096,
                "system_replicas": [
                    {
                        "tag": tag,
                        "drive": index,
                        "start_sector": 0,
                        "sector_count": 2,
                        "full_readback_sha256": sha(b"stock SB" + b"\xff" * 4088),
                    }
                    for index, tag in enumerate((0x70, 0x60, 0x50))
                ],
                "model_restore": {
                    "revision": 17818,
                    "run_receipt_sha256": sha(b"run"),
                    "closed_nand_sha256": sha(b"model NAND"),
                    "normal_off_completed": True,
                    "closed": True,
                    "exit_code": 0,
                    "complete_system_readback": True,
                    "restored_sb_sha256": original["sha256"],
                },
            }
        )
    provenance["restore_proof_sha256"] = sha(encoded(proof))
    bindings["stock_recovery_evidence_sha256"] = sha(encoded(proof))
    bindings["backup_receipt_sha256"] = sha(encoded(provenance))
    admission: dict[str, object] = {
        "revision": 17818,
        "nand_id": provenance["nand_id"],
        "chipid": provenance["chipid"],
        "operation": "install-or-update" if verified else "inspect-system-replicas",
    }
    return provenance, proof, bindings, admission


class Files(Boundary):
    def __init__(self, content: dict[str, bytes]) -> None:
        super().__init__()
        root = self.open_root("C:\\")
        directory = self.create_directory(root, "C:\\", "backup")
        for name, data in content.items():
            member = self.open_file(directory, name, "create")
            self.write(member, data)
            self.close(member)
        self.close(directory)
        self.close(root)
        self.stream_bytes = 0

    def identity(self, handle: int) -> Identity:
        before = super().identity(handle)
        if self.node(handle).name == "Rev17818.bin":
            return Identity(before.volume, before.index, before.attributes, before.links, RAW_BYTES)
        return before

    def read_chunk(self, handle: int, length: int) -> bytes:
        if self.node(handle).name != "Rev17818.bin":
            raise AssertionError("Unexpected streamed file")
        self.stream_bytes += length
        return bytes(length)


class ExistingBackupTests(unittest.TestCase):
    def verify(
        self, verified: bool = False, *, connection_binding: str | None = None
    ) -> dict[str, object]:
        provenance, proof, bindings, admission = fixture(verified)
        if connection_binding is not None:
            admission["connection_binding"] = connection_binding
            bindings["device_instance_sha256"] = sha(b"current device")
            bindings["physical_port_sha256"] = sha(b"current port")
        total = 0

        def read(size: int) -> bytes:
            nonlocal total
            total += size
            return bytes(size)

        with (
            patch("tools.windows_existing_backup.profile_path", return_value=Path("profile")),
            patch.object(Path, "read_bytes", return_value=b"profile"),
            patch(
                "tools.windows_existing_backup.check",
                return_value={
                    "exact_original_image": True,
                    "sb_integrity_checks_valid": True,
                },
            ),
        ):
            result = verify_existing_content(
                encoded(provenance),
                bindings["backup_receipt_sha256"],
                admission,
                bindings,
                encoded(proof),
                b"stock SB",
                read,
            )
        self.assertEqual(total, RAW_BYTES)
        return result

    def test_pending_inspection_preserves_gaps_and_streams_complete_raw(self) -> None:
        result = self.verify()
        self.assertEqual(result["restore_status"], "pending")
        self.assertFalse(result["two_independent_reads_proven"])
        self.assertFalse(result["normalized_nand_is_physical_restore"])

    def test_verified_same_revision_recovery_allows_independently_bound_branch(self) -> None:
        self.assertEqual(self.verify(True)["restore_status"], "verified")

    def test_pending_or_different_revision_cannot_authorize_write(self) -> None:
        provenance, proof, bindings, admission = fixture()
        admission["operation"] = "install-or-update"
        with (
            patch("tools.windows_existing_backup.profile_path", return_value=Path("profile")),
            patch.object(Path, "read_bytes", return_value=b"profile"),
            patch(
                "tools.windows_existing_backup.check",
                return_value={
                    "exact_original_image": True,
                    "sb_integrity_checks_valid": True,
                },
            ),
            self.assertRaisesRegex(ValueError, "still pending"),
        ):
            verify_existing_content(
                encoded(provenance),
                bindings["backup_receipt_sha256"],
                admission,
                bindings,
                encoded(proof),
                b"stock SB",
                bytes,
            )
        provenance, proof, _, _ = fixture(True)
        model = proof["model_restore"]
        assert isinstance(model, dict)
        model["revision"] = 19148
        with self.assertRaisesRegex(ValueError, "different-revision"):
            restore_proof(encoded(proof), sha(encoded(proof)), provenance)

    def test_normalized_material_missing_hash_and_inexact_ranges_reject(self) -> None:
        for mutate in ("normalized", "zero", "range", "duplicate", "bool"):
            provenance, proof, _, _ = fixture(True)
            ranges = proof["system_replicas"]
            assert isinstance(ranges, list)
            if mutate == "normalized":
                proof["physical_restore_material"] = "normalized.bin"
            if mutate == "zero":
                proof["physical_original_updater_contract_sha256"] = "0" * 64
            if mutate == "range":
                ranges[0]["sector_count"] = 1
            if mutate == "duplicate":
                ranges[1]["drive"] = ranges[0]["drive"]
            if mutate == "bool":
                ranges[0]["start_sector"] = False
            with self.subTest(mutate=mutate), self.assertRaises(ValueError):
                restore_proof(encoded(proof), sha(encoded(proof)), provenance)

    def test_pending_cannot_hide_verified_claims(self) -> None:
        provenance, proof, _, _ = fixture()
        proof["model_restore"] = {"closed": True}
        with self.assertRaisesRegex(ValueError, "must not claim"):
            restore_proof(encoded(proof), sha(encoded(proof)), provenance)

    def test_full_content_mismatch_and_short_read_reject(self) -> None:
        provenance, proof, bindings, admission = fixture()
        for reader in (lambda size: b"x" * size, lambda size: bytes(size - 1)):
            with (
                patch("tools.windows_existing_backup.profile_path", return_value=Path("profile")),
                patch.object(Path, "read_bytes", return_value=b"profile"),
                patch(
                    "tools.windows_existing_backup.check",
                    return_value={
                        "exact_original_image": True,
                        "sb_integrity_checks_valid": True,
                    },
                ),
                self.assertRaises(ValueError),
            ):
                verify_existing_content(
                    encoded(provenance),
                    bindings["backup_receipt_sha256"],
                    admission,
                    bindings,
                    encoded(proof),
                    b"stock SB",
                    reader,
                )

    def test_raw_original_or_device_swap_rejects_before_stream(self) -> None:
        for key, value in (
            ("physical_port_sha256", sha(b"other")),
            ("raw_bytes", RAW_BYTES - 1),
            ("two_independent_reads_proven", True),
        ):
            provenance, proof, bindings, admission = fixture()
            provenance[key] = value
            payload = encoded(provenance)
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_existing_content(
                    payload,
                    sha(payload),
                    admission,
                    bindings,
                    encoded(proof),
                    b"stock SB",
                    lambda size: self.fail("stream must not start"),
                )

    def test_owner_holds_all_four_files_and_detects_identity_change(self) -> None:
        provenance, proof, bindings, admission = fixture()
        api = Files(
            {
                "provenance.json": encoded(provenance),
                "restore-proof.json": encoded(proof),
                "original.sb": b"stock SB",
                "Rev17818.bin": b"",
            }
        )
        with ExistingBackupOwner(Path(r"C:\backup"), api=api) as owner:
            self.assertEqual(
                set(owner.files),
                {"provenance.json", "restore-proof.json", "original.sb", "Rev17818.bin"},
            )
            with (
                patch("tools.windows_existing_backup.profile_path", return_value=Path("profile")),
                patch.object(Path, "read_bytes", return_value=b"profile"),
                patch(
                    "tools.windows_existing_backup.check",
                    return_value={
                        "exact_original_image": True,
                        "sb_integrity_checks_valid": True,
                    },
                ),
            ):
                owner.verify_admitted(admission, bindings)
            self.assertEqual(api.stream_bytes, RAW_BYTES)
            with self.assertRaises(OSError):
                owner.verify_admitted(admission, bindings)
            handle = owner.files["original.sb"]
            api.node(handle).links = 2
            with self.assertRaises(OSError):
                owner.check()
        self.assertFalse(api.handles)

    def test_owner_rejects_extra_reparse_and_hardlink(self) -> None:
        provenance, proof, _, _ = fixture()
        content = {
            "provenance.json": encoded(provenance),
            "restore-proof.json": encoded(proof),
            "original.sb": b"stock SB",
            "Rev17818.bin": b"",
        }
        for mutation in ("extra", "reparse", "hardlink"):
            api = Files(content | ({"unexpected": b"x"} if mutation == "extra" else {}))
            original = next(node for node in api.nodes.values() if node.name == "original.sb")
            if mutation == "reparse":
                original.extra_attributes = REPARSE
            if mutation == "hardlink":
                original.links = 2
            with self.subTest(mutation=mutation), self.assertRaises((ValueError, OSError)):
                ExistingBackupOwner(Path(r"C:\backup"), api=api)
            self.assertFalse(api.handles)

    def test_unknown_close_retains_files_and_forbids_retry(self) -> None:
        provenance, proof, _, _ = fixture()
        api = Files(
            {
                "provenance.json": encoded(provenance),
                "restore-proof.json": encoded(proof),
                "original.sb": b"stock SB",
                "Rev17818.bin": b"",
            }
        )
        owner = ExistingBackupOwner(Path(r"C:\backup"), api=api)
        before = list(owner.handles)

        def fail(event: str) -> None:
            if event == "close":
                raise OSError("unknown native close")

        api.fail = fail
        with self.assertRaises(OSError):
            owner.close()
        self.assertEqual(owner.handles, before)
        api.fail = lambda event: None
        with self.assertRaises(OSError):
            owner.close()

    def test_physical_job_requires_full_proved_span_and_exact_table(self) -> None:
        from tools.windows_existing_backup import bind_restore_to_job

        _, proof, _, _ = fixture(True)
        table_hex = proof["logical_table_hex"]
        assert isinstance(table_hex, str)
        table = bytes.fromhex(table_hex)
        saved = {
            "schema": "aspex.windows.existing-backup-content.v1",
            "restore_status": "verified",
            "logical_table_hex": table_hex,
            "maximum_modified_span_bytes": 4096,
            "restore_span_bytes": 4096,
        }
        bind_restore_to_job(saved, table, 4096)
        with self.assertRaisesRegex(ValueError, "exceeds"):
            bind_restore_to_job(saved, table, 6144)
        with self.assertRaisesRegex(ValueError, "logical table"):
            bind_restore_to_job(saved, table[:-1] + bytes([table[-1] ^ 1]), 4096)
        saved["restore_status"] = "pending"
        with self.assertRaisesRegex(ValueError, "Pending"):
            bind_restore_to_job(saved, table, 4096)

    def test_usb_512_byte_geometry_and_unproved_tail_reject(self) -> None:
        for field, value in (("sector_bytes", 512), ("restore_span_bytes", 2048)):
            provenance, proof, _, _ = fixture(True)
            proof[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                restore_proof(encoded(proof), sha(encoded(proof)), provenance)
        provenance, proof, bindings, admission = fixture(True)
        replicas = proof["system_replicas"]
        assert isinstance(replicas, list)
        replicas[0]["full_readback_sha256"] = sha(b"stock SB")
        encoded_proof = encoded(proof)
        provenance["restore_proof_sha256"] = sha(encoded_proof)
        bindings["stock_recovery_evidence_sha256"] = sha(encoded_proof)
        payload = encoded(provenance)
        with (
            patch("tools.windows_existing_backup.profile_path", return_value=Path("profile")),
            patch.object(Path, "read_bytes", return_value=b"profile"),
            patch(
                "tools.windows_existing_backup.check",
                return_value={
                    "exact_original_image": True,
                    "sb_integrity_checks_valid": True,
                },
            ),
            self.assertRaisesRegex(ValueError, "plus FF tail"),
        ):
            verify_existing_content(
                payload,
                sha(payload),
                admission,
                bindings,
                encoded_proof,
                b"stock SB",
                lambda size: self.fail("raw stream must not start"),
            )

    def test_current_loader_connection_preserves_origin_on_port_and_instance_change(self) -> None:
        result = self.verify(True, connection_binding="current-loader-connection")
        self.assertEqual(result["restore_status"], "verified")
        self.assertEqual(
            result["acquisition_origin"],
            {
                "device_instance_sha256": sha(b"device"),
                "physical_port_sha256": sha(b"port"),
                "physical_profile_sha256": sha(b"profile"),
            },
        )
        self.assertEqual(
            result["current_connection"],
            {
                "binding": "current-loader-connection",
                "device_instance_sha256": sha(b"current device"),
                "physical_port_sha256": sha(b"current port"),
                "physical_profile_sha256": sha(b"profile"),
            },
        )
        self.assertFalse(result["two_independent_reads_proven"])
        self.assertFalse(result["physical_acquisition_independently_proven"])

    def test_legacy_and_unknown_mode_cannot_rebind_backup_origin(self) -> None:
        for mode in (None, "fixed", "portable", True):
            provenance, proof, bindings, admission = fixture()
            bindings["device_instance_sha256"] = sha(b"current device")
            bindings["physical_port_sha256"] = sha(b"current port")
            if mode is not None:
                admission["connection_binding"] = mode
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                verify_existing_content(
                    encoded(provenance),
                    bindings["backup_receipt_sha256"],
                    admission,
                    bindings,
                    encoded(proof),
                    b"stock SB",
                    lambda size: self.fail("rejected identity must not start raw reading"),
                )

    def test_portable_still_binds_every_retained_identity_before_stream(self) -> None:
        for mutation in ("raw", "original", "confirmation", "proof", "profile", "zero-current"):
            provenance, proof, bindings, admission = fixture(True)
            admission["connection_binding"] = "current-loader-connection"
            bindings["device_instance_sha256"] = sha(b"current device")
            bindings["physical_port_sha256"] = sha(b"current port")
            original = b"stock SB"
            if mutation == "original":
                original = b"other SB"
            elif mutation == "zero-current":
                bindings["physical_port_sha256"] = "0" * 64
            else:
                key = {
                    "raw": "backup_raw_sha256",
                    "confirmation": "acquisition_evidence_sha256",
                    "proof": "stock_recovery_evidence_sha256",
                    "profile": "physical_profile_sha256",
                }[mutation]
                bindings[key] = sha(b"other")
            with (
                self.subTest(mutation=mutation),
                patch("tools.windows_existing_backup.profile_path", return_value=Path("profile")),
                patch.object(Path, "read_bytes", return_value=b"profile"),
                self.assertRaises(ValueError),
            ):
                verify_existing_content(
                    encoded(provenance),
                    bindings["backup_receipt_sha256"],
                    admission,
                    bindings,
                    encoded(proof),
                    original,
                    lambda size: self.fail("changed evidence must reject before raw reading"),
                )

    def test_portable_restore_proof_cannot_rewrite_original_device_or_port(self) -> None:
        for key in ("device_instance_sha256", "physical_port_sha256"):
            provenance, proof, bindings, admission = fixture(True)
            admission["connection_binding"] = "current-loader-connection"
            bindings[key] = sha(b"new current identity")
            proof[key] = bindings[key]
            provenance["restore_proof_sha256"] = sha(encoded(proof))
            bindings["stock_recovery_evidence_sha256"] = sha(encoded(proof))
            bindings["backup_receipt_sha256"] = sha(encoded(provenance))
            with (
                self.subTest(key=key),
                patch("tools.windows_existing_backup.profile_path", return_value=Path("profile")),
                patch.object(Path, "read_bytes", return_value=b"profile"),
                patch(
                    "tools.windows_existing_backup.check",
                    return_value={
                        "exact_original_image": True,
                        "sb_integrity_checks_valid": True,
                    },
                ),
                self.assertRaisesRegex(ValueError, "device binding differs"),
            ):
                verify_existing_content(
                    encoded(provenance),
                    bindings["backup_receipt_sha256"],
                    admission,
                    bindings,
                    encoded(proof),
                    b"stock SB",
                    lambda size: self.fail("historical proof mismatch must reject"),
                )

    def test_portable_pending_or_missing_normal_off_cannot_authorize_write(self) -> None:
        for mutation in ("pending-install", "pending-restore", "normal-off-false"):
            verified = mutation == "normal-off-false"
            provenance, proof, bindings, admission = fixture(verified)
            admission["connection_binding"] = "current-loader-connection"
            admission["operation"] = (
                "restore-stock" if mutation == "pending-restore" else "install-or-update"
            )
            if verified:
                model = proof["model_restore"]
                assert isinstance(model, dict)
                model["normal_off_completed"] = False
                provenance["restore_proof_sha256"] = sha(encoded(proof))
                bindings["stock_recovery_evidence_sha256"] = sha(encoded(proof))
                bindings["backup_receipt_sha256"] = sha(encoded(provenance))
            with (
                self.subTest(mutation=mutation),
                patch("tools.windows_existing_backup.profile_path", return_value=Path("profile")),
                patch.object(Path, "read_bytes", return_value=b"profile"),
                patch(
                    "tools.windows_existing_backup.check",
                    return_value={
                        "exact_original_image": True,
                        "sb_integrity_checks_valid": True,
                    },
                ),
                self.assertRaises(ValueError),
            ):
                verify_existing_content(
                    encoded(provenance),
                    bindings["backup_receipt_sha256"],
                    admission,
                    bindings,
                    encoded(proof),
                    b"stock SB",
                    lambda size: self.fail("unproved restoration must reject"),
                )

    def test_portable_rechecks_complete_saved_raw_without_claiming_new_acquisition(self) -> None:
        provenance, proof, bindings, admission = fixture()
        admission["connection_binding"] = "current-loader-connection"
        bindings["physical_port_sha256"] = sha(b"current port")
        for reader in (lambda size: b"x" * size, lambda size: bytes(size - 1)):
            with (
                patch("tools.windows_existing_backup.profile_path", return_value=Path("profile")),
                patch.object(Path, "read_bytes", return_value=b"profile"),
                patch(
                    "tools.windows_existing_backup.check",
                    return_value={
                        "exact_original_image": True,
                        "sb_integrity_checks_valid": True,
                    },
                ),
                self.assertRaises(ValueError),
            ):
                verify_existing_content(
                    encoded(provenance),
                    bindings["backup_receipt_sha256"],
                    admission,
                    bindings,
                    encoded(proof),
                    b"stock SB",
                    reader,
                )
