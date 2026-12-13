"""Synthetic review bindings; these tests do not qualify a physical device."""

from __future__ import annotations

import copy
import os
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from finalizer.qualification import canonical, sha
from firmware import qualify_runtime as q
from firmware.compatibility import load_profile, profile_path
from firmware.layout import image_layout
from tests.test_axrt import package
from tools.axrt import parse
from tools.json_data import decode_object, object_value


class RuntimeQualification(unittest.TestCase):
    def setUp(self) -> None:
        self.target = b"synthetic qualification target; not an SB image"
        self.layout = replace(image_layout(17818), hvmi_base=0x1000, addon_address=0x1000)
        child = package(revision=17818, module_version=0x30134)
        self.package = bytes(package(revision=17818, module_version=0x30134, shell=child))
        self.profile_hash = q.file_digest(profile_path(17818))
        self.runtime: dict[str, object] = {
            **parse(self.package),
            "native_admission": "ordinary-model-only",
            "physical_device_admission": False,
            "firmware_profile_sha256": self.profile_hash,
            "sources": {"synthetic-runtime.c": "a" * 64},
        }
        self.runtime_raw = canonical(self.runtime)
        self.bootstrap: dict[str, object] = {
            "schema": "aspex.bootstrap.build.v1",
            "stock_revision": 17818,
            "native_admission": "ordinary-model-only",
            "physical_device_admission": False,
            "compatibility_profile_sha256": self.profile_hash,
            "sources": {"synthetic-bootstrap.c": "b" * 64},
            "symbols": {
                "ax_boot_recovery_start": 0x1000,
                "ax_boot_recovery_end": 0x1000 + len(self.package),
            },
            "recovery_runtime": {"sha256": sha(self.package), "bytes": len(self.package)},
        }
        self.bootstrap_raw = canonical(self.bootstrap)
        self.model: dict[str, object] = {
            "schema": "aspex.runtime.stock-image.v1",
            "status": "built-and-verified",
            "stock_revision": 17818,
            "native_admission": "ordinary-model-only",
            "physical_device_admission": False,
            "original_sha256": load_profile(17818)["original_sb_sha256"],
            "candidate_sha256": sha(self.target),
            "build_receipt_sha256": sha(self.bootstrap_raw),
            "recovery_runtime_build_sha256": sha(self.runtime_raw),
            "compatibility_profile_sha256": self.profile_hash,
        }
        self.model_raw = canonical(self.model)
        self.evidence: dict[str, object] = dict.fromkeys(q.EVIDENCE, "c" * 64)
        self.facts = q._facts(self.model_raw, self.bootstrap_raw, self.runtime_raw, self.evidence)
        self.review_raw = canonical(
            {
                "schema": q.REVIEW_SCHEMA,
                "operation": "qualify-runtime",
                "physical_device_acceptance": False,
                "firmware_writes_permitted": False,
                "bindings": self.facts,
            }
        )
        self.proof: dict[str, object] = {
            "model_candidate_hex": self.model_raw.hex(),
            "runtime_build_hex": self.runtime_raw.hex(),
            "review_hex": self.review_raw.hex(),
            "evidence": self.evidence,
        }
        self.candidate = q._candidate(self.model, self.proof)
        for mocked in (
            patch("firmware.layout.image_layout", return_value=self.layout),
            patch("firmware.sb_gate.inspect", return_value={"hvmi": self.package}),
        ):
            mocked.start()
            self.addCleanup(mocked.stop)

    def validate(self, candidate: dict[str, object]) -> dict[str, object]:
        return q.validate_candidate(
            self.target, candidate, self.bootstrap_raw, sha(self.review_raw)
        )

    def test_review_preserves_model_scope_and_checks_real_package(self) -> None:
        self.assertEqual(self.validate(self.candidate), self.facts)
        self.assertEqual(q.preserved_model(self.candidate), self.model_raw)
        self.assertEqual(self.candidate["native_admission"], "ordinary-model-only")
        self.assertIs(self.candidate["physical_device_admission"], False)

    def test_changed_image_receipts_scope_and_evidence_are_rejected(self) -> None:
        for key, value in (
            ("candidate_sha256", "d" * 64),
            ("stock_revision", 19148),
            ("native_admission", "physical"),
            ("physical_device_admission", True),
        ):
            changed = {**self.candidate, key: value}
            with self.subTest(key=key), self.assertRaises((ValueError, TypeError)):
                self.validate(changed)
        for key in q.EVIDENCE:
            changed = copy.deepcopy(self.candidate)
            object_value(object_value(changed["qualification"])["evidence"])[key] = "d" * 64
            with self.subTest(evidence=key), self.assertRaises(ValueError):
                self.validate(changed)
        with self.assertRaises(ValueError):
            q.validate_candidate(
                b"changed", self.candidate, self.bootstrap_raw, sha(self.review_raw)
            )

    def test_independent_digest_and_no_write_review_cannot_be_self_selected(self) -> None:
        with self.assertRaises(ValueError):
            q.validate_candidate(self.target, self.candidate, self.bootstrap_raw, "d" * 64)
        review = decode_object(self.review_raw)
        review["firmware_writes_permitted"] = True
        raw = canonical(review)
        candidate = q._candidate(self.model, {**self.proof, "review_hex": raw.hex()})
        with self.assertRaises(ValueError):
            q.validate_candidate(self.target, candidate, self.bootstrap_raw, sha(raw))

    def test_embedded_runtime_tampering_is_rejected_after_review(self) -> None:
        with (
            patch("firmware.sb_gate.inspect", return_value={"hvmi": bytes(len(self.package))}),
            self.assertRaisesRegex(ValueError, "actual embedded"),
        ):
            self.validate(self.candidate)
        runtime = {**self.runtime, "module_version": 0x30135}
        proof = {**self.proof, "runtime_build_hex": canonical(runtime).hex()}
        with self.assertRaises(ValueError):
            self.validate(q._candidate(self.model, proof))

    def test_qualification_never_writes_after_incomplete_native_evidence(self) -> None:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as directory:
            root = Path(directory)
            out = root / "not-created"
            with (
                patch.object(
                    q, "inspect_evidence", side_effect=ValueError("native evidence incomplete")
                ),
                self.assertRaisesRegex(ValueError, "native evidence incomplete"),
            ):
                q.qualify(root, root, root, root, root, root, root, root, root, root, "d" * 64, out)
            self.assertFalse(out.exists())


class ActualPrivateRuntime(unittest.TestCase):
    def test_actual_image_and_embedded_module_with_synthetic_review_only(self) -> None:
        selected = os.environ.get("ASPEX_TEST_RUNTIME_REVIEW_ROOT")
        if not selected:
            self.skipTest("Private exact native build is not distributed with source tests")
        from firmware.compatibility import check
        from tools.model_deploy_journal import TargetProof, validate_target_proof

        root = Path(selected)
        image_dir, bootstrap_dir = (
            root / "rev17818-final-image34",
            root / "rev17818-final-bootstrap34",
        )
        target = (image_dir / "aspex-runtime-rev17818.sb").read_bytes()
        model_raw = (image_dir / "candidate.json").read_bytes()
        bootstrap_raw = (bootstrap_dir / "build.json").read_bytes()
        runtime_raw = (bootstrap_dir / "recovery-runtime-build.json").read_bytes()
        evidence: dict[str, object] = dict.fromkeys(q.EVIDENCE, "c" * 64)
        facts = q._facts(model_raw, bootstrap_raw, runtime_raw, evidence)
        review = canonical(
            {
                "schema": q.REVIEW_SCHEMA,
                "operation": "qualify-runtime",
                "physical_device_acceptance": False,
                "firmware_writes_permitted": False,
                "bindings": facts,
            }
        )
        proof: dict[str, object] = {
            "model_candidate_hex": model_raw.hex(),
            "runtime_build_hex": runtime_raw.hex(),
            "review_hex": review.hex(),
            "evidence": evidence,
        }
        candidate = q._candidate(decode_object(model_raw), proof)
        identity = check(target)
        with self.assertRaisesRegex(ValueError, "separate reviewed qualification"):
            validate_target_proof(
                target, identity, TargetProof(model_raw, bootstrap_raw), context="windows"
            )
        qualified = TargetProof(canonical(candidate), bootstrap_raw)
        with self.assertRaisesRegex(ValueError, "independent Windows review"):
            validate_target_proof(target, identity, qualified, context="windows")
        self.assertIsNone(
            validate_target_proof(
                target,
                identity,
                qualified,
                context="windows",
                predeployment_review_sha256=sha(review),
            )
        )


if __name__ == "__main__":
    unittest.main()
