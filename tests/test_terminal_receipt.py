"""Reject forged/partial terminal frames; synthetic records grant no restore."""

from __future__ import annotations

import hashlib
import json
import struct
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from finalizer.admission import Admission, original_layout
from firmware.layout import image_layout
from migration.removal_protocol import ZERO, Binding, Phase, Record, encode
from migration.terminal_receipt import terminal_frame, verify_semantic_header
from tools.axrt import RuntimeMetadata
from tools.model_deploy import validate_removal_inputs


def frame_fixture() -> tuple[bytes, Admission]:
    hashes = (*(bytes([index + 1]) * 32 for index in range(12)), ZERO)
    ready = Record(6, Phase.FINAL_PURGE_READY, bytes(range(1, 17)), 4, 8, 0, 2, hashes)
    code: RuntimeMetadata = {
        "format": 1,
        "firmware_revision": 19148,
        "module_version": 1,
        "image_bytes": 4,
        "bss_bytes": 0,
        "entry_offset": 0,
        "reloc_count": 0,
        "file_bytes": 68,
        "crc32": 0,
        "sha256": hashes[Binding.FINALIZER_IMAGE].hex(),
    }
    admission = Admission(ready, {}, 100, 200, "a1" * 32, "b2" * 32, code, "c3" * 32, None)
    raw = bytearray(1024)
    struct.pack_into("<8s3Ii", raw, 0, b"AXFTERM2", 2, 1024, 9, 0)
    for index, value in enumerate(
        (
            bytes.fromhex(admission.sha256),
            hashes[Binding.FINALIZER_IMAGE],
            hashes[Binding.PLAN],
            hashes[Binding.EXPECTED_CAPSULE],
            hashes[Binding.TERMINAL_INVENTORY],
        )
    ):
        raw[24 + 32 * index : 56 + 32 * index] = value
    struct.pack_into("<9I", raw, 184, 2, 2, 2, 8, 1, 1, 1, 0, 0)
    raw[256:768] = encode(replace(ready, generation=11, phase=Phase.TERMINAL_SEALED, cursor=2))
    raw[768:800] = hashlib.sha256(b"synthetic exact control manifest").digest()
    return bytes(raw), admission


class TerminalReceiptTests(unittest.TestCase):
    def test_original_image_and_executable_revision_cannot_be_mixed(self) -> None:
        _, admission = frame_fixture()
        for revision, other in ((17818, 19148), (19148, 17818)):
            layout = image_layout(revision)
            hashes = list(admission.ready_record.hashes)
            hashes[Binding.ORIGINAL_IMAGE] = bytes.fromhex(layout.original_sha256)
            selected = replace(
                admission,
                code={**admission.code, "firmware_revision": revision},
                ready_record=replace(admission.ready_record, hashes=tuple(hashes)),
            )
            self.assertEqual(original_layout(selected), layout)
            with self.assertRaisesRegex(ValueError, "targets differ"):
                original_layout(
                    replace(selected, code={**selected.code, "firmware_revision": other})
                )
            with self.assertRaisesRegex(ValueError, "Unsupported original firmware revision"):
                original_layout(replace(selected, code={**selected.code, "firmware_revision": 0}))

    def test_semantic_header_requires_unchanged_external_report_and_source_bytes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-semantic-bind-") as temporary:
            root = Path(temporary)
            (root / "native").mkdir()
            paths = {
                "backup_receipt": root / "receipt.json",
                "backup_native_manifest": root / "native/manifest.jsonl",
                "post_capture": root / "capture.json",
                "post_independent_audit": root / "audit.json",
                "catalog_mutation": root / "catalog.json",
            }
            for name, path in paths.items():
                path.write_text(name + "\n")
            report = {
                "schema": "aspex.finalizer.archived-native-save-comparison.v1",
                "verified": True,
                "semantic": {
                    "verified": True,
                    "canonical_entry_absent": True,
                    "retained_names_exact": True,
                    "all_nonsettings_contents_and_attributes_exact": True,
                    "all_retained_attributes_exact": True,
                    "settings": {"verified": True},
                },
                "source_files": {
                    name: {
                        "path": str(path),
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    }
                    for name, path in paths.items()
                },
            }
            path = root / "semantic.json"
            path.write_text(json.dumps(report))
            fields = {
                "schema": "aspex.finalizer.semantic-header.v1",
                "full_report_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "backup_receipt_sha256": hashlib.sha256(
                    paths["backup_receipt"].read_bytes()
                ).hexdigest(),
                "f5_capture_manifest_sha256": hashlib.sha256(
                    paths["post_capture"].read_bytes()
                ).hexdigest(),
            }
            header = (json.dumps(fields, sort_keys=True, separators=(",", ":")) + "\n").encode()
            verify_semantic_header(path, header, root)
            with self.assertRaises(ValueError):
                verify_semantic_header(path, header.replace(b"\n", b""), root)
            with self.assertRaises(ValueError):
                verify_semantic_header(path, header, root / "different-backup")
            paths["post_capture"].write_text("changed after the reviewed comparison\n")
            with self.assertRaisesRegex(ValueError, "source changed"):
                verify_semantic_header(path, header, root)

    def test_complete_typed_zero_frame_is_decoded_without_granting_restore(self) -> None:
        raw, admission = frame_fixture()
        record, facts = terminal_frame(raw, admission)
        self.assertEqual(record.phase, Phase.TERMINAL_SEALED)
        self.assertEqual(record.cursor, 2)
        self.assertEqual(facts["freed_control_clusters"], 2)
        self.assertTrue(facts["native_outer_owners_retained"])

    def test_precontrol_park_never_counts_as_completed_control_removal(self) -> None:
        raw, admission = frame_fixture()
        pending = bytearray(raw)
        struct.pack_into("<I", pending, 16, 7)
        struct.pack_into("<3I", pending, 184, 0, 0, 0)
        _, facts = terminal_frame(bytes(pending), admission, precontrol=True)
        self.assertEqual(facts["removed_controls"], 0)
        self.assertEqual(facts["freed_control_clusters"], 0)
        with self.assertRaises(ValueError):
            terminal_frame(bytes(pending), admission)
        with self.assertRaises(ValueError):
            terminal_frame(raw, admission, precontrol=True)
        struct.pack_into("<I", pending, 192, 2)
        with self.assertRaises(ValueError):
            terminal_frame(bytes(pending), admission, precontrol=True)

    def test_status_identity_owners_and_reserved_bytes_cannot_be_promoted(self) -> None:
        raw, admission = frame_fixture()
        for offset in (
            0,
            8,
            12,
            16,
            20,
            24,
            56,
            88,
            120,
            152,
            184,
            188,
            200,
            204,
            208,
            212,
            216,
            220,
            255,
            256,
            767,
            800,
            1023,
        ):
            changed = bytearray(raw)
            changed[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                terminal_frame(bytes(changed), admission)
        for size in (0, 512, 1023, 1025):
            with self.subTest(size=size), self.assertRaises(ValueError):
                terminal_frame(raw[:size].ljust(size, b"\0"), admission)

    def test_crc_correct_foreign_or_unfinished_journal_is_rejected(self) -> None:
        raw, admission = frame_fixture()
        ready = admission.ready_record
        for sealed in (
            replace(
                ready, generation=11, phase=Phase.TERMINAL_SEALED, cursor=2, transaction=b"x" * 16
            ),
            replace(ready, generation=11, phase=Phase.TERMINAL_SEALED, cursor=2, status=-1),
            replace(ready, generation=11, phase=Phase.FINAL_PURGING, cursor=1),
            replace(ready, generation=11, phase=Phase.TERMINAL_SEALED, cursor=2, boot_sequence=9),
        ):
            changed = bytearray(raw)
            changed[256:768] = encode(sealed)
            with self.subTest(sealed=sealed), self.assertRaises(ValueError):
                terminal_frame(bytes(changed), admission)

    def test_model_gate_does_not_mix_or_reuse_terminal_permission(self) -> None:
        absent = Path("not-accessed")

        def gate(removes: bool, receipt: Path | None) -> dict[str, object] | None:
            return validate_removal_inputs(
                removes_bootstrap=removes,
                receipt=receipt,
                archive=None,
                before_capture=None,
                after_capture=None,
                seed=absent,
                base=absent,
                target=absent,
                finalizer_receipt=absent,
            )

        with self.assertRaisesRegex(ValueError, "only used for exact-stock"):
            gate(False, None)
        with self.assertRaisesRegex(ValueError, "one complete"):
            gate(True, absent)
        with patch(
            "tools.model_deploy.validate_terminal_receipt", side_effect=ValueError("unproved")
        ) as verify:
            with self.assertRaisesRegex(ValueError, "unproved"):
                gate(True, None)
            verify.assert_called_once_with(
                absent, stopped_nand=absent, base_image=absent, target_image=absent
            )


if __name__ == "__main__":
    unittest.main()
