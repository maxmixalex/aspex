"""Program/data separation contracts; synthetic reviews never authorize a device."""

from __future__ import annotations

import copy
import hashlib
import struct
import unittest
from dataclasses import replace
from typing import Any
from unittest.mock import patch

from finalizer import qualification as exact
from finalizer import template_qualification as program
from finalizer.admission import RESIDENT_FORMAT, pack, parse, resident_layout
from firmware.layout import image_layout
from migration.removal_protocol import Phase, encode
from tests.test_finalizer_template import fill, fixture, transaction


def continued(package: bytes) -> bytes:
    admission = parse(package)
    ready = admission.ready_record
    sealed = encode(
        replace(
            ready, phase=Phase.TERMINAL_SEALED, generation=ready.generation + 2, cursor=ready.total
        )
    )
    proof = bytearray(1024)
    struct.pack_into("<8s2I", proof, 0, b"AXFCTL01", 1, 1024)
    proof[16:32] = ready.transaction
    proof[32:64] = hashlib.sha256(sealed).digest()
    proof[64:576] = sealed
    for index in range(2):
        start = 576 + 224 * index
        proof[start : start + 18] = f"AXUR{index}.DAT".encode("utf-16le")
        struct.pack_into("<3I", proof, start + 20, 512, 1, 1)
        proof[start + 136 : start + 168] = proof[32:64]
    return pack(
        ready,
        admission.segments,
        original_bytes=admission.original_bytes,
        installed_bytes=admission.installed_bytes,
        installed_sha256=admission.installed_sha256,
        source_nand_sha256=admission.source_nand_sha256,
        control_proof=bytes(proof),
    )


def inputs(revision: int) -> tuple[dict[str, Any], dict[str, object], str]:
    package = transaction(revision, 1)
    addon, template = fixture(revision, package)
    component = {
        "firmware_revision": revision,
        "axrt": parse(package).code,
        "status": "built-native-finalizer-component",
        "entry_target": "ax_finalizer_entry",
        "native_terminal_output": True,
        "data_bytes": 0,
        "native_member_capacity": 16,
        "elf_sha256": "c" * 64,
        "sources": {"synthetic-component.c": "d" * 64},
    }
    component_raw = exact.canonical(component)
    template.update(
        component_receipt_sha256=exact.sha(component_raw),
        elf_sha256="e" * 64,
        binary_bytes=len(addon),
        sources={"synthetic-loader.c": "f" * 64},
        commands=[["synthetic-test-fixture"]],
    )
    template_raw = exact.canonical(template)
    facts = program._facts(
        template_raw, component_raw, "1" * 64, dict.fromkeys(program.WITNESS_KEYS, "2" * 64)
    )
    review = exact.canonical(program.review_document(facts))
    selected: dict[str, object] = {
        "schema": program.PROGRAM_SCHEMA,
        "template_receipt_hex": template_raw.hex(),
        "component_receipt_hex": component_raw.hex(),
        "facts": facts,
        "review_hex": review.hex(),
    }
    return template, selected, exact.sha(review)


def instance(
    package: bytes, template: dict[str, Any], selected: dict[str, object]
) -> dict[str, object]:
    admission = parse(package)
    facts = selected["facts"]
    assert isinstance(facts, dict)
    model: dict[str, object] = {
        "schema": "aspex.finalizer.native-model-image.v2",
        "status": "built-and-verified",
        "model_only": True,
        "stage": "terminal-controls" if admission.control_proof else "resource-purge-and-seal",
        "firmware_revision": admission.code["firmware_revision"],
        "component": admission.code,
        "original_sha256": image_layout(admission.code["firmware_revision"]).original_sha256,
        "admission_sha256": admission.sha256,
        "admission_bytes": len(package),
        "resident_package_format": RESIDENT_FORMAT,
        "stored_admission_bytes": resident_layout(admission, len(package)).stored_bytes,
        "component_receipt_sha256": facts["component_receipt_sha256"],
        "sources": template["sources"],
        "symbols": template["symbols"],
        "commands": template["commands"],
        "addon_bytes": template["binary_bytes"],
        "native_member_capacity": 16,
        "member_count": 12,
        "resident_bytes": resident_layout(admission, len(package)).resident_bytes,
        "candidate_sha256": "3" * 64,
        "template_instantiation": {
            "template_receipt_sha256": facts["template_receipt_sha256"],
            "template_binary_sha256": facts["template_binary_sha256"],
            "template_elf_sha256": facts["template_elf_sha256"],
            "immutable_program_unchanged": True,
            "compiler_executed": False,
            "image_program_sha256": facts["image_program_sha256"],
        },
    }
    return program.qualified_candidate(model, selected)


class ProgramQualificationTests(unittest.TestCase):
    def test_new_transaction_reuses_program_without_claiming_model_execution(self) -> None:
        for revision in (17818, 19148):
            template, selected, review = inputs(revision)
            for marker in (1, 2):
                with self.subTest(revision=revision, transaction=marker):
                    package = transaction(revision, marker)
                    candidate = instance(package, template, selected)
                    facts = exact.validate_candidate(candidate, parse(package), review)
                    self.assertEqual(facts, selected["facts"])
                    self.assertFalse(candidate["model_execution_covers_this_transaction"])
                    self.assertFalse(candidate["physical_device_admission"])
                    self.assertFalse(candidate["physical_device_acceptance"])
                    self.assertFalse(candidate["firmware_writes_permitted"])

    def test_review_and_program_identity_cannot_be_selected_by_instance(self) -> None:
        template, selected, review = inputs(17818)
        package = transaction(17818, 2)
        candidate = instance(package, template, selected)
        with self.assertRaisesRegex(ValueError, "independent selection"):
            program.validate_candidate(candidate, parse(package), "4" * 64)
        for field in ("image_program_sha256", "physical_profile_sha256", "component_sha256"):
            changed = copy.deepcopy(selected)
            facts = changed["facts"]
            assert isinstance(facts, dict)
            facts[field] = "5" * 64
            with self.subTest(field=field), self.assertRaises(ValueError):
                program.validate_candidate(
                    instance(package, template, changed), parse(package), review
                )
        self.assertNotIn("admission_hex", selected)
        self.assertNotIn("model_receipt_hex", selected)

    def test_stage_revision_capacity_and_extra_authority_are_rejected(self) -> None:
        template, selected, review = inputs(17818)
        package = transaction(17818, 2)
        for field, value in (
            ("stage", "terminal-controls"),
            ("firmware_revision", 19148),
            ("native_member_capacity", 256),
            ("firmware_writes_permitted", True),
            ("model_execution_covers_this_transaction", True),
        ):
            changed = instance(package, template, selected)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                program.validate_candidate(changed, parse(package), review)

    def test_continuation_requires_this_users_actual_prior_package(self) -> None:
        template, selected, review = inputs(17818)
        first = transaction(17818, 2)
        terminal = continued(first)
        admission = parse(terminal)
        candidate = instance(terminal, template, selected)
        program.validate_candidate(candidate, admission, review)
        layout = image_layout(17818)
        blank, _ = fixture(17818, first)
        current = bytes(layout.addon_address - layout.hvmi_base) + blank
        with (
            patch.object(program, "inspect", return_value={"hvmi": current}),
            patch("finalizer.loader_template.image_program_identity", return_value="1" * 64),
        ):
            program.validate_previous(b"synthetic SB", candidate, admission, review)
        foreign = bytes(layout.addon_address - layout.hvmi_base) + fill(
            blank, transaction(17818, 1)
        )
        with (
            patch.object(program, "inspect", return_value={"hvmi": foreign}),
            patch("finalizer.loader_template.image_program_identity", return_value="1" * 64),
            self.assertRaisesRegex(ValueError, "transaction data"),
        ):
            program.validate_previous(b"synthetic SB", candidate, admission, review)

    def test_prior_original_bytes_still_bind_the_first_stage(self) -> None:
        template, selected, review = inputs(19148)
        package = transaction(19148, 2)
        candidate = instance(package, template, selected)
        with self.assertRaisesRegex(ValueError, "installed image"):
            program.validate_previous(b"foreign original", candidate, parse(package), review)


if __name__ == "__main__":
    unittest.main()
