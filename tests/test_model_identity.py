"""Source-bound model receipts retain all checks when enabling the v4 profile."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tools import model_identity


class ModelIdentity(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.binary = self.root / "qemu-system-arm"
        # A synthetic ELF envelope tests provenance parsing, never model execution.
        self.binary.write_bytes(b"\x7fELF\x02\x01" + bytes(12) + b"\x3e\0fixture")
        vendor = json.loads(model_identity.VENDOR.read_text())
        self.record: dict[str, object] = {
            "schema": "aspex.emulator.build.v1",
            "binary_sha256": model_identity.digest(self.binary),
            "source_lock_sha256": model_identity.digest(model_identity.VENDOR),
            "source_pins": vendor["source_pins"],
            "model_revision": vendor["model_revision"],
            "model_files_verified": len(vendor["critical_model_files"]),
            "configure": ["/previous/location/configure", *vendor["configure_flags"]],
            "build": ["ninja", "-C", "/previous/location/build", "-j1", "qemu-system-arm"],
            "fresh_objects": True,
            "completed": True,
        }
        self.receipt = self.root / "build-receipt.json"

    def write_receipt(self, changes: dict[str, object] | None = None) -> None:
        self.receipt.write_text(json.dumps(self.record | (changes or {})))

    def test_v4_requires_the_complete_matching_receipt(self) -> None:
        self.write_receipt()
        result = model_identity.check_model(self.binary, self.receipt, require_usb_inputs=True)
        self.assertEqual(result["model_revision"], "explicit-chip-nand-profiles-v4")
        self.assertEqual(result["classification"], "source-bound-rebuild")
        self.assertIs(result["retained_binary_hash"], False)
        self.assertIs(result["dynamic_acceptance_performed"], False)
        with self.assertRaisesRegex(ValueError, "unknown EmuGII ELF"):
            model_identity.check_model(self.binary, require_usb_inputs=True)

    def test_each_receipt_mismatch_is_rejected(self) -> None:
        cases: list[tuple[str, object, str]] = [
            ("binary_sha256", "0" * 64, "does not match"),
            ("source_lock_sha256", "0" * 64, "current_source_lock"),
            ("source_pins", {}, "current_source_pins"),
            ("model_revision", "external-physical-inputs-usb-setup-v3", "current_model_revision"),
            ("model_files_verified", 53, "all_current_model_files_verified"),
            ("configure", ["/previous/configure", "--disable-tcg"], "current_configure_flags"),
            ("fresh_objects", False, "fresh_objects"),
            ("completed", False, "completed_build"),
            ("build", ["ninja", "-C", "/previous/build", "-j1", "other"], "expected_build_target"),
        ]
        for key, value, error in cases:
            with self.subTest(field=key):
                self.write_receipt({key: value})
                with self.assertRaisesRegex(ValueError, error):
                    model_identity.check_model(self.binary, self.receipt, require_usb_inputs=True)

    def test_changed_binary_is_not_accepted_by_its_previous_receipt(self) -> None:
        self.write_receipt()
        self.binary.write_bytes(self.binary.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "does not match"):
            model_identity.check_model(self.binary, self.receipt)

    def test_v4_patch_is_part_of_the_checked_rebuild_order(self) -> None:
        vendor = json.loads(model_identity.VENDOR.read_text())
        self.assertEqual(vendor["model_revision"], "explicit-chip-nand-profiles-v4")
        rows = vendor["aspex_patch_order"]
        self.assertEqual(rows[-1]["path"], "patches/19-explicit-chip-nand-profiles.patch")
        for row in rows:
            path = model_identity.VENDOR.parent / row["path"]
            with self.subTest(patch=row["path"]):
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), row["sha256"])
