"""Synthetic qualification contracts; these fixtures never authorize hardware.

Actual admission packing and all review/runtime bindings run here. The large
existing model replay is substituted only in publication delegation tests.
"""

from __future__ import annotations

import copy
import os
import struct
import tempfile
import unittest
import zlib
from dataclasses import replace
from pathlib import Path
from typing import cast
from unittest.mock import patch

from aspex_manager import recovery
from finalizer import qualification as q
from finalizer.admission import RESIDENT_FORMAT, SEGMENTS, pack, parse, resident_layout
from firmware.layout import image_layout
from migration.removal_protocol import Binding, Phase
from tests.test_removal_protocol import fixtures
from tools.json_data import decode_object, object_value


class FinalizerQualificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        code = bytearray(
            struct.pack(
                "<16I", 0x54525841, 1, 64, 17818, 0x30100, 4, 64, 0, 0, 68, 0, 0, 0, 0, 0, 0
            )
            + b"\xfe\xff\xff\xea"
        )
        struct.pack_into("<I", code, 40, zlib.crc32(code))
        segments = {binding: bytes([binding + 1]) * 16 for binding in SEGMENTS}
        segments[Binding.FINALIZER_IMAGE] = bytes(code)
        record = next(row for row in fixtures() if row.phase == Phase.FINAL_PURGE_READY)
        hashes = list(record.hashes)
        for binding, value in segments.items():
            hashes[binding] = bytes.fromhex(q.sha(value))
        record = replace(record, generation=7, cursor=0, typed=0, hashes=tuple(hashes))
        self.package = pack(
            record,
            segments,
            original_bytes=2048,
            installed_bytes=4096,
            installed_sha256="a" * 64,
            source_nand_sha256="b" * 64,
        )
        self.admission = parse(self.package)
        self.layout = replace(
            image_layout(17818),
            original_sha256=hashes[Binding.ORIGINAL_IMAGE].hex(),
            addon_address=0x1000,
            hvmi_base=0x1000,
        )
        self.layout_patch = patch.object(q, "original_layout", return_value=self.layout)
        self.layout_patch.start()
        self.addCleanup(self.layout_patch.stop)
        self.component = {
            "firmware_revision": 17818,
            "data_bytes": 0,
            "axrt": self.admission.code,
            "elf_sha256": "e" * 64,
            "sources": {"component.c": "c" * 64},
        }
        self.model = {
            "schema": "aspex.finalizer.native-model-image.v2",
            "model_only": True,
            "status": "built-and-verified",
            "stage": "resource-purge-and-seal",
            "firmware_revision": 17818,
            "candidate_sha256": q.sha(b"synthetic SB"),
            "original_sha256": self.layout.original_sha256,
            "admission_sha256": self.admission.sha256,
            "admission_bytes": len(self.package),
            "resident_package_format": RESIDENT_FORMAT,
            "stored_admission_bytes": resident_layout(
                self.admission, len(self.package)
            ).stored_bytes,
            "resident_bytes": resident_layout(self.admission, len(self.package)).resident_bytes,
            "component": self.admission.code,
            "component_receipt_sha256": q.sha(q.canonical(self.component)),
            "elf_sha256": "f" * 64,
            "sources": {"loader.c": "d" * 64},
            "addon_bytes": len(self.package),
            "addon_sha256": q.sha(self.package),
            "symbols": {"ax_finalizer_package": 0x1000},
        }
        self.evidence = {
            "schema": "aspex.bootstrap-removal-model.v2",
            "physical_device_test": False,
            "precontrol_admission_sha256": self.admission.sha256,
            "backup_receipt_sha256": hashes[Binding.BACKUP_RECEIPT].hex(),
            "target_image_sha256": self.layout.original_sha256,
            "evidence": {
                "component_elf": {"sha256": "e" * 64},
                "precontrol_image": {"sha256": self.model["candidate_sha256"]},
            },
        }
        self.raw = {
            "model_candidate": q.canonical(self.model),
            "component_receipt": q.canonical(self.component),
            "model_receipt": q.canonical(self.evidence),
            "admission": self.package,
            "image": b"synthetic SB",
        }
        self.facts = q.facts_from(
            self.raw["model_candidate"],
            self.raw["component_receipt"],
            self.raw["model_receipt"],
            self.admission,
        )
        self.review = {
            "schema": q.REVIEW_SCHEMA,
            "operation": "qualify-finalizer",
            "physical_device_acceptance": False,
            "firmware_writes_permitted": False,
            "bindings": self.facts,
        }
        self.review_raw = q.canonical(self.review)
        self.review_hash = q.sha(self.review_raw)
        self.proof: dict[str, object] = {
            "schema": q.PROOF_SCHEMA,
            **{
                name + "_hex": self.raw[name].hex()
                for name in ("model_candidate", "component_receipt", "model_receipt")
            },
            "review_hex": self.review_raw.hex(),
        }
        self.candidate = q.qualified_candidate(self.model, self.proof)

    def test_review_selects_exact_original_model_and_no_acceptance(self) -> None:
        self.assertEqual(
            q.validate_candidate(self.candidate, self.admission, self.review_hash), self.facts
        )
        self.assertFalse(self.candidate["physical_device_acceptance"])
        self.assertFalse(self.candidate["physical_device_admission"])
        self.assertFalse(self.candidate["firmware_writes_permitted"])
        self.assertTrue(self.model["model_only"])
        self.assertEqual(
            bytes.fromhex(str(self.proof["model_candidate_hex"])), self.raw["model_candidate"]
        )

    def test_initial_cleanup_receipt_keeps_exact_review_and_backup_bindings(self) -> None:
        evidence = {**self.evidence, "schema": "aspex.bootstrap-removal-model.v3"}
        raw = q.canonical(evidence)
        facts = q.facts_from(
            self.raw["model_candidate"], self.raw["component_receipt"], raw, self.admission
        )
        self.assertEqual(facts, {**self.facts, "model_receipt_sha256": q.sha(raw)})
        proof = {**self.proof, "model_receipt_hex": raw.hex()}
        candidate = q.qualified_candidate(self.model, proof)
        with self.assertRaisesRegex(ValueError, "verified finalizer facts"):
            q.validate_candidate(candidate, self.admission, self.review_hash)
        reviewed = q.canonical({**self.review, "bindings": facts})
        proof["review_hex"] = reviewed.hex()
        candidate = q.qualified_candidate(self.model, proof)
        self.assertEqual(q.validate_candidate(candidate, self.admission, q.sha(reviewed)), facts)
        for field, value in (
            ("schema", "aspex.bootstrap-removal-model.v4"),
            ("precontrol_admission_sha256", "1" * 64),
            ("backup_receipt_sha256", "1" * 64),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "exact model image"):
                q.facts_from(
                    self.raw["model_candidate"],
                    self.raw["component_receipt"],
                    q.canonical({**evidence, field: value}),
                    self.admission,
                )

    def test_schema_flip_and_self_selected_review_fail(self) -> None:
        flipped = {**self.model, "schema": "aspex.finalizer.native-image.v1", "model_only": False}
        with self.assertRaises((ValueError, TypeError)):
            q.validate_candidate(flipped, self.admission, self.review_hash)
        with self.assertRaisesRegex(ValueError, "independent selection"):
            q.validate_candidate(self.candidate, self.admission, "0" * 63 + "1")
        for key in ("firmware_writes_permitted", "physical_device_acceptance"):
            changed = {**self.review, key: True}
            raw = q.canonical(changed)
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(ValueError, "verified finalizer facts"),
            ):
                q.verify_review(raw, q.sha(raw), self.facts)

    def test_foreign_stage_code_profile_backup_and_changed_embedded_receipt_fail(self) -> None:
        for key in (
            "candidate_sha256",
            "admission_sha256",
            "component_receipt_sha256",
            "elf_sha256",
            "sources",
            "firmware_revision",
            "resident_package_format",
            "stored_admission_bytes",
            "resident_bytes",
        ):
            changed = copy.deepcopy(self.candidate)
            changed[key] = "1" * 64
            with self.subTest(key=key), self.assertRaises((ValueError, TypeError)):
                q.validate_candidate(changed, self.admission, self.review_hash)
        for key in ("precontrol_admission_sha256", "backup_receipt_sha256", "target_image_sha256"):
            evidence = {**self.evidence, key: "1" * 64}
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "exact model image"):
                q.facts_from(
                    self.raw["model_candidate"],
                    self.raw["component_receipt"],
                    q.canonical(evidence),
                    self.admission,
                )
        proof = {
            **self.proof,
            "model_candidate_hex": q.canonical({**self.model, "stage": "terminal-controls"}).hex(),
        }
        with self.assertRaisesRegex(ValueError, "exact model image"):
            q.validate_candidate(
                q.qualified_candidate(self.model, proof), self.admission, self.review_hash
            )
        changed = {**self.review, "bindings": {**self.facts, "physical_profile_sha256": "1" * 64}}
        raw = q.canonical(changed)
        with self.assertRaisesRegex(ValueError, "verified finalizer facts"):
            q.verify_review(raw, q.sha(raw), self.facts)

    def test_physical_exact_image_requires_external_review_and_actual_package(self) -> None:
        (self.root / "finalizer.sb").write_bytes(b"synthetic SB")
        (self.root / "admission.bin").write_bytes(self.package)
        (self.root / "candidate.json").write_bytes(q.canonical(self.candidate))
        with (
            patch.object(q, "original_layout", return_value=self.layout),
            patch.object(q, "inspect", return_value={"hvmi": self.package}),
        ):
            with self.assertRaisesRegex(ValueError, "independently selected"):
                recovery.exact_image(
                    self.root, q.sha(b"synthetic SB"), image_name="finalizer.sb", physical=True
                )
            admission = recovery.exact_image(
                self.root,
                q.sha(b"synthetic SB"),
                image_name="finalizer.sb",
                physical=True,
                predeployment_review_sha256=self.review_hash,
            )
            self.assertEqual(admission, self.admission)
            with (
                patch.object(q, "inspect", return_value={"hvmi": bytes(len(self.package))}),
                self.assertRaisesRegex(ValueError, "embed this admission"),
            ):
                recovery.exact_image(
                    self.root,
                    q.sha(b"synthetic SB"),
                    image_name="finalizer.sb",
                    physical=True,
                    predeployment_review_sha256=self.review_hash,
                )

    def test_private_original_sb_plan_and_finalizer_family_together(self) -> None:
        """Actual stock SB/profile/assembly; synthetic admission/review, no device."""
        selected = os.environ.get("ASPEX_TEST_REV17818_ORIGINAL")
        if not selected:
            self.skipTest("Private exact Rev17818 SB is not distributed with source tests")
        from finalizer.immutable_image import assemble
        from firmware.delta_image import plan
        from tools import model_deploy_journal as journal

        original = Path(selected).read_bytes()
        layout = image_layout(17818)
        self.assertEqual(q.sha(original), layout.original_sha256)
        self.layout_patch.stop()
        hashes = list(self.admission.ready_record.hashes)
        hashes[Binding.ORIGINAL_IMAGE] = bytes.fromhex(layout.original_sha256)
        package = pack(
            replace(self.admission.ready_record, hashes=tuple(hashes)),
            self.admission.segments,
            original_bytes=len(original),
            installed_bytes=len(original),
            installed_sha256=q.sha(original),
            source_nand_sha256="b" * 64,
        )
        admission = parse(package)
        addon = bytes.fromhex("feffffeafeffffea") + package
        target, packed = assemble(original, addon, revision=17818)
        model = {
            **self.model,
            **packed,
            "admission_sha256": admission.sha256,
            "admission_bytes": len(package),
            "symbols": {"ax_finalizer_package": layout.addon_address + 8},
        }
        evidence = {
            **self.evidence,
            "precontrol_admission_sha256": admission.sha256,
            "target_image_sha256": layout.original_sha256,
            "evidence": {
                "component_elf": {"sha256": "e" * 64},
                "precontrol_image": {"sha256": q.sha(target)},
            },
        }
        model_raw, evidence_raw = q.canonical(model), q.canonical(evidence)
        facts = q.facts_from(model_raw, self.raw["component_receipt"], evidence_raw, admission)
        review = q.canonical({**self.review, "bindings": facts})
        proof = {
            **self.proof,
            "model_candidate_hex": model_raw.hex(),
            "model_receipt_hex": evidence_raw.hex(),
            "review_hex": review.hex(),
        }
        candidate = q.qualified_candidate(model, proof)
        target_proof = journal.TargetProof(q.canonical(candidate), package)
        actual = plan(original, target)
        self.assertEqual(actual["target"]["revision"], 17818)
        self.assertFalse(actual["target"]["exact_original_image"])
        self.assertIsNone(
            journal.validate_target_proof(
                target,
                actual["target"],
                target_proof,
                base=original,
                context="windows",
                predeployment_review_sha256=q.sha(review),
            )
        )
        span = (max(len(original), len(target)) + 2047) // 2048 * 2048
        table = struct.pack(">H", 3) + b"".join(
            struct.pack(">BBBQ", index, 1, tag, span) for index, tag in enumerate(journal.TAGS)
        )
        bindings = dict.fromkeys(
            (
                "device_instance_sha256",
                "physical_port_sha256",
                "storage_identity_sha256",
                "backup_receipt_sha256",
                "backup_raw_sha256",
                "physical_profile_sha256",
                "transport_source_sha256",
            ),
            "1" * 64,
        )
        bindings.update(
            predeployment_review_sha256=q.sha(review),
            finalizer_admission_sha256=admission.sha256,
            user_archive_receipt_sha256=admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex(),
        )
        before = dict.fromkeys(journal.TAGS, original.ljust(span, b"\xff"))
        job = journal.bind_job(
            original,
            target,
            table,
            before,
            bindings,
            {"raw_sha256": "1" * 64},
            target_proof,
            context="windows",
        )
        self.assertEqual(
            object_value(decode_object(job.data)["finalizer_installation"]),
            {
                key: bindings[key]
                for key in ("finalizer_admission_sha256", "user_archive_receipt_sha256")
            },
        )
        for context, anchor, base in (
            ("model", q.sha(review), original),
            ("windows", None, original),
            ("windows", q.sha(review), target),
        ):
            with (
                self.subTest(context=context, anchor=anchor, wrong_base=base is target),
                self.assertRaises(ValueError),
            ):
                journal.validate_target_proof(
                    target,
                    actual["target"],
                    target_proof,
                    base=base,
                    context=cast(journal.Context, context),
                    predeployment_review_sha256=anchor,
                )
        with self.assertRaises(ValueError):
            journal.validate_target_proof(
                target,
                actual["target"],
                journal.TargetProof(q.canonical(candidate), package[:-1]),
                base=original,
                context="windows",
                predeployment_review_sha256=q.sha(review),
            )
        changed = bytearray(target)
        changed[-40] ^= 1
        with self.assertRaises((ValueError, AssertionError)):
            plan(original, bytes(changed))

    def test_source_closure_requires_actual_current_and_frozen_bytes(self) -> None:
        snapshot = self.root / "source-snapshot"
        snapshot.mkdir()
        (snapshot / "unit.c").write_bytes(b"same source")
        current = self.root / "current"
        current.mkdir()
        (current / "unit.c").write_bytes(b"same source")
        receipt: dict[str, object] = {"sources": {"unit.c": q.sha(b"same source")}}
        with patch.object(q, "ROOT", current):
            q._sources(self.root, receipt, {"unit.c"})
            with self.assertRaisesRegex(ValueError, "Incomplete finalizer source closure"):
                q._sources(self.root, receipt, {"other.c"})
            (current / "unit.c").write_bytes(b"changed current source")
            with self.assertRaisesRegex(ValueError, "Maintained finalizer source differs"):
                q._sources(self.root, receipt, {"unit.c"})
            (current / "unit.c").write_bytes(b"same source")
            (snapshot / "unit.c").write_bytes(b"changed snapshot")
            with self.assertRaisesRegex(ValueError, "Maintained finalizer source differs"):
                q._sources(self.root, receipt, {"unit.c"})
            with self.assertRaisesRegex(ValueError, "Invalid source snapshot"):
                q._sources(self.root, {"sources": {"../unit.c": "a" * 64}}, set())

    def test_offline_inspection_calls_full_existing_model_replay_before_review(self) -> None:
        from finalizer.build_transaction_core import FINALIZER_MODEL_FLAGS

        component = self.root / "component"
        component.mkdir()
        (component / "purge-core.axrt").write_bytes(
            self.admission.segments[Binding.FINALIZER_IMAGE]
        )
        (component / "purge-core.elf").write_bytes(b"component ELF")
        built = {
            **self.component,
            "elf_sha256": q.sha(b"component ELF"),
            "status": "built-native-finalizer-component",
            "entry_target": "ax_finalizer_entry",
            "deployable_sb": False,
            "native_admission": "finalizer-model-only",
            "physical_device_admission": False,
            "commands": [["compiler", *FINALIZER_MODEL_FLAGS, "-c", "component.c"]],
            **dict.fromkeys(
                (
                    "stock_boot_quiet_prerequisite_linked",
                    "stock_worker_continuity_linked",
                    "stock_producer_fence_linked",
                    "stock_power_live_linked",
                    "stock_purge_adapter_linked",
                    "native_terminal_output",
                ),
                True,
            ),
        }
        (component / "build.json").write_bytes(q.canonical(built))
        model = {
            **self.model,
            "component_receipt_sha256": q.sha(q.canonical(built)),
            "native_admission": "finalizer-model-only",
            "physical_device_admission": False,
            "commands": [["compiler", *FINALIZER_MODEL_FLAGS]],
        }
        (self.root / "candidate.json").write_bytes(q.canonical(model))
        (self.root / "admission.bin").write_bytes(self.package)
        (self.root / "model.sb").write_bytes(b"synthetic SB")
        original = self.root / "original.sb"
        original.write_bytes(b"original")
        model_receipt = self.root / "model-receipt.json"
        model_receipt.write_bytes(self.raw["model_receipt"])
        stopped, terminal = self.root / "stopped", self.root / "terminal"
        with (
            patch.object(recovery, "exact_image", return_value=self.admission),
            patch.object(q, "_sources"),
            patch.object(q, "verify_loader", return_value=b"addon"),
            patch("migration.terminal_receipt.symbols_and_image"),
            patch("finalizer.immutable_image.assemble", return_value=(b"synthetic SB", {})),
            patch(
                "migration.terminal_receipt.validate_model_receipt",
                side_effect=ValueError("actual native trace failed"),
            ) as replay,
        ):
            for schema in ("aspex.bootstrap-removal-model.v2", "aspex.bootstrap-removal-model.v3"):
                model_receipt.write_bytes(q.canonical({**self.evidence, "schema": schema}))
                replay.reset_mock()
                with (
                    self.subTest(schema=schema),
                    self.assertRaisesRegex(ValueError, "actual native trace failed"),
                ):
                    q.inspect_evidence(
                        self.root,
                        component,
                        original,
                        model_receipt,
                        stopped,
                        terminal,
                        image_name="model.sb",
                    )
                replay.assert_called_once_with(
                    model_receipt, stopped_nand=stopped, base_image=terminal, target_image=original
                )

    def test_publication_requires_existing_model_verification_and_keeps_receipts(self) -> None:
        review = self.root / "review.json"
        review.write_bytes(self.review_raw)
        arguments = (
            self.root / "model",
            self.root / "component",
            self.root / "original",
            self.root / "model-receipt",
            self.root / "stopped",
            self.root / "terminal",
        )
        output = self.root / "qualified"
        with patch.object(
            q, "inspect_evidence", side_effect=ValueError("native model proof missing")
        ) as inspect:
            with self.assertRaisesRegex(ValueError, "native model proof missing"):
                q.qualify(*arguments, review, self.review_hash, output, image_name="model.sb")
            self.assertFalse(output.exists())
            inspect.assert_called_once()
        with patch.object(q, "inspect_evidence", return_value=(self.facts, self.raw)):
            result = q.qualify(*arguments, review, self.review_hash, output, image_name="model.sb")
        self.assertEqual(result, self.candidate)
        self.assertEqual(
            (output / "model-candidate.json").read_bytes(), self.raw["model_candidate"]
        )
        self.assertEqual((output / "model-receipt.json").read_bytes(), self.raw["model_receipt"])
        self.assertEqual((output / "predeployment-review.json").read_bytes(), self.review_raw)
        self.assertEqual(
            object_value(result["qualification"])["model_candidate_hex"],
            self.proof["model_candidate_hex"],
        )
        with patch.object(q, "inspect_evidence") as inspect:
            with self.assertRaisesRegex(ValueError, "independent selection"):
                q.qualify(*arguments, review, "a" * 64, self.root / "wrong", image_name="model.sb")
            inspect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
