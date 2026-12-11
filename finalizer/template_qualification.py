"""Reviewed immutable program reuse with separately checked transaction data.

Qualification is based on one complete two-stage native model execution. It
does not claim that a later user's transaction ran in that model. Only the
bounded admission data may vary; every other SB byte is bound to that reviewed
program. Device permission, durable backups, live inventory and USB proof are
still required by their existing independent gates.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from finalizer import loader_template as loader
from finalizer import qualification as exact
from finalizer.admission import (
    MAX_PACKAGE,
    MAX_RESIDENT,
    RESIDENT_FORMAT,
    Admission,
    original_layout,
    pack,
    parse,
    resident_layout,
)
from firmware.compatibility import profile_path
from firmware.sb_gate import inspect
from migration.removal_protocol import Binding
from tools.json_data import decode_object, int_value, object_value, str_value

PROGRAM_SCHEMA = "aspex.finalizer.program-qualification.v1"
INSTANCE_SCHEMA = "aspex.finalizer.template-instance-qualification.v1"
REVIEW_SCHEMA = "aspex.finalizer.program-review.v1"
WITNESS_KEYS = {
    "first_candidate_sha256",
    "first_model_receipt_sha256",
    "first_admission_sha256",
    "terminal_candidate_sha256",
    "terminal_model_receipt_sha256",
    "terminal_admission_sha256",
    "terminal_evidence_sha256",
}


def first_package(admission: Admission) -> bytes:
    return pack(
        admission.ready_record,
        admission.segments,
        original_bytes=admission.original_bytes,
        installed_bytes=admission.installed_bytes,
        installed_sha256=admission.installed_sha256,
        source_nand_sha256=admission.source_nand_sha256,
        control_proof=None,
    )


def _facts(
    template_raw: bytes,
    component_raw: bytes,
    program_identity: str,
    witnesses: dict[str, object],
) -> dict[str, object]:
    template, component = map(decode_object, (template_raw, component_raw))
    revision = int_value(template.get("firmware_revision"))
    exact.digest(program_identity)
    if set(witnesses) != WITNESS_KEYS:
        raise ValueError("Both complete native model stages must be identified")
    for value in witnesses.values():
        exact.digest(value)
    if (
        template.get("schema") != loader.SCHEMA
        or template.get("component_receipt_sha256") != exact.sha(component_raw)
        or template.get("component") != component.get("axrt")
        or component.get("firmware_revision") != revision
        or component.get("status") != "built-native-finalizer-component"
        or component.get("entry_target") != "ax_finalizer_entry"
        or component.get("native_terminal_output") is not True
        or component.get("data_bytes") != 0
        or template.get("deployable_sb") is not False
        or template.get("physical_device_admission") is not False
        or template.get("package_capacity") != MAX_PACKAGE
        or template.get("resident_package_format") != RESIDENT_FORMAT
        or template.get("native_member_capacity") != component.get("native_member_capacity")
        or not 1 <= int_value(template.get("native_member_capacity")) <= 256
        or not object_value(template.get("sources"))
        or not object_value(component.get("sources"))
    ):
        raise ValueError("Incomplete immutable program/component qualification")
    source_closure = {
        "loader": template["sources"],
        "component": component["sources"],
    }
    return {
        "revision": revision,
        "scope": "immutable-program-with-validated-transaction-data",
        "template_receipt_sha256": exact.sha(template_raw),
        "template_binary_sha256": exact.digest(template.get("binary_sha256")),
        "template_elf_sha256": exact.digest(template.get("elf_sha256")),
        "template_binary_bytes": int_value(template.get("binary_bytes")),
        "image_program_sha256": program_identity,
        "component_receipt_sha256": exact.sha(component_raw),
        "component_elf_sha256": exact.digest(component.get("elf_sha256")),
        "component_sha256": exact.digest(object_value(component["axrt"])["sha256"]),
        "source_closure_sha256": exact.sha(exact.canonical(source_closure)),
        "qualification_source_sha256": exact.sha(Path(__file__).read_bytes()),
        "physical_profile_sha256": exact.sha(profile_path(revision).read_bytes()),
        "witnesses": witnesses,
        "model_execution_covers_new_user_data": False,
    }


def review_document(facts: dict[str, object]) -> dict[str, object]:
    """Expected review structure; callers must supply its independent selection."""
    return {
        "schema": REVIEW_SCHEMA,
        "operation": "qualify-finalizer-program",
        "physical_device_acceptance": False,
        "firmware_writes_permitted": False,
        "bindings": facts,
    }


def validate_program(
    program: dict[str, object], expected_review_sha256: str
) -> tuple[dict[str, Any], dict[str, object]]:
    if (
        set(program)
        != {"schema", "template_receipt_hex", "component_receipt_hex", "facts", "review_hex"}
        or program.get("schema") != PROGRAM_SCHEMA
    ):
        raise ValueError("A separately reviewed immutable program is required")
    template_raw, component_raw, review_raw = (
        bytes.fromhex(str_value(program[name]))
        for name in ("template_receipt_hex", "component_receipt_hex", "review_hex")
    )
    if any(
        not 0 < len(raw) <= exact.MAX_RECEIPT for raw in (template_raw, component_raw, review_raw)
    ):
        raise ValueError("Invalid immutable program receipt extent")
    supplied = object_value(program["facts"])
    facts = _facts(
        template_raw,
        component_raw,
        str_value(supplied.get("image_program_sha256")),
        object_value(supplied.get("witnesses")),
    )
    if supplied != facts:
        raise ValueError("Program facts differ from the preserved template/component")
    if exact.sha(review_raw) != exact.digest(expected_review_sha256):
        raise ValueError("Program review differs from its independent selection")
    if decode_object(review_raw) != review_document(facts):
        raise ValueError("Independent review does not select the verified program facts")
    return decode_object(template_raw), facts


def inspect_evidence(
    template: Path,
    component: Path,
    original: Path,
    first_image: Path,
    terminal_image: Path,
    model_receipt: Path,
    stopped_nand: Path,
    *,
    first_name: str,
    terminal_name: str,
) -> tuple[dict[str, object], bytes, bytes]:
    """Reuse the complete terminal validator once, then check both exact loaders."""
    from finalizer.immutable_image import assemble

    template_raw = exact.read(template / "template.json")
    record = decode_object(template_raw)
    _, terminal = exact.inspect_evidence(
        terminal_image,
        component,
        original,
        model_receipt,
        stopped_nand,
        terminal_image / terminal_name,
        image_name=terminal_name,
    )
    if Path(first_name).name != first_name or any(c in first_name for c in "\\:/"):
        raise ValueError("Expected a direct first-stage image member")
    first = {
        "model_candidate": exact.read(first_image / "candidate.json"),
        "admission": exact.read(first_image / "admission.bin"),
        "image": exact.read(first_image / first_name, 16 * exact.MAX_RECEIPT),
    }
    before, after = parse(first["admission"]), parse(terminal["admission"])
    if (
        before.control_proof is not None
        or after.control_proof is None
        or first_package(after) != first["admission"]
    ):
        raise ValueError("The model witnesses are not one complete unchanged transaction")
    exact.facts_from(
        first["model_candidate"], terminal["component_receipt"], terminal["model_receipt"], before
    )
    image_identity = None
    for directory, row in ((first_image, first), (terminal_image, terminal)):
        addon, elf, _ = loader.instantiate(template, component, row["admission"])
        model = decode_object(row["model_candidate"])
        if (
            addon != exact.read(directory / "addon.bin", 16 * exact.MAX_RECEIPT)
            or elf != exact.read(directory / "addon.elf", 16 * exact.MAX_RECEIPT)
            or model.get("sources") != record.get("sources")
            or model.get("symbols") != record.get("symbols")
            or model.get("commands") != record.get("commands")
            or model.get("component_receipt_sha256") != exact.sha(terminal["component_receipt"])
            or assemble(
                exact.read(original, 16 * exact.MAX_RECEIPT),
                addon,
                revision=before.code["firmware_revision"],
            )[0]
            != row["image"]
        ):
            raise ValueError("Native witness is not this exact parameterized program")
        current = loader.image_program_identity(row["image"], record)
        if image_identity is not None and current != image_identity:
            raise ValueError("The two native stages changed more than transaction data")
        image_identity = current
    if image_identity is None:
        raise ValueError("Missing native program witnesses")
    facts = _facts(
        template_raw,
        terminal["component_receipt"],
        image_identity,
        {
            "first_candidate_sha256": exact.sha(first["image"]),
            "first_model_receipt_sha256": exact.sha(first["model_candidate"]),
            "first_admission_sha256": before.sha256,
            "terminal_candidate_sha256": exact.sha(terminal["image"]),
            "terminal_model_receipt_sha256": exact.sha(terminal["model_candidate"]),
            "terminal_admission_sha256": after.sha256,
            "terminal_evidence_sha256": exact.sha(terminal["model_receipt"]),
        },
    )
    return facts, template_raw, terminal["component_receipt"]


def qualify(
    template: Path,
    component: Path,
    original: Path,
    first_image: Path,
    terminal_image: Path,
    model_receipt: Path,
    stopped_nand: Path,
    review: Path,
    review_sha256: str,
    output: Path,
    *,
    first_name: str,
    terminal_name: str,
) -> dict[str, object]:
    facts, template_raw, component_raw = inspect_evidence(
        template,
        component,
        original,
        first_image,
        terminal_image,
        model_receipt,
        stopped_nand,
        first_name=first_name,
        terminal_name=terminal_name,
    )
    program: dict[str, object] = {
        "schema": PROGRAM_SCHEMA,
        "template_receipt_hex": template_raw.hex(),
        "component_receipt_hex": component_raw.hex(),
        "facts": facts,
        "review_hex": exact.read(review, 65536).hex(),
    }
    validate_program(program, review_sha256)
    # Public program proof contains hashes of private witnesses, never their
    # admission bytes, file names, original firmware, NAND or user archives.
    with output.open("xb") as stream:
        stream.write(exact.canonical(program))
    if decode_object(exact.read(output)) != program:
        raise ValueError("Published program qualification changed")
    return program


def qualified_candidate(model: dict[str, object], program: dict[str, object]) -> dict[str, object]:
    proof: dict[str, object] = {
        "schema": INSTANCE_SCHEMA,
        "program": program,
        "model_candidate_hex": exact.canonical(model).hex(),
    }
    return {
        **exact.qualified_candidate(model, proof),
        "native_admission": "independently-reviewed-template-program",
        "model_execution_covers_this_transaction": False,
    }


def validate_candidate(
    candidate: dict[str, object], admission: Admission, review_sha256: str
) -> dict[str, object]:
    proof = object_value(candidate.get("qualification"))
    if (
        set(proof) != {"schema", "program", "model_candidate_hex"}
        or proof.get("schema") != INSTANCE_SCHEMA
    ):
        raise ValueError("Expected an exact instance of the reviewed program")
    program = object_value(proof["program"])
    template, facts = validate_program(program, review_sha256)
    model_raw = bytes.fromhex(str_value(proof["model_candidate_hex"]))
    if not 0 < len(model_raw) <= exact.MAX_RECEIPT:
        raise ValueError("Invalid reconstructed instance receipt extent")
    model = decode_object(model_raw)
    package = exact.package_bytes(admission)
    resident = resident_layout(admission, len(package))
    count = struct.unpack_from("<I", admission.segments[Binding.PLAN], 16)[0]
    instance = {
        "template_receipt_sha256": facts["template_receipt_sha256"],
        "template_binary_sha256": facts["template_binary_sha256"],
        "template_elf_sha256": facts["template_elf_sha256"],
        "immutable_program_unchanged": True,
        "compiler_executed": False,
        "image_program_sha256": facts["image_program_sha256"],
    }
    if (
        model.get("schema") != "aspex.finalizer.native-model-image.v2"
        or model.get("model_only") is not True
        or model.get("status") != "built-and-verified"
        or model.get("stage")
        != ("terminal-controls" if admission.control_proof else "resource-purge-and-seal")
        or model.get("firmware_revision") != admission.code["firmware_revision"]
        or model.get("component") != admission.code
        or template.get("component") != admission.code
        or model.get("original_sha256") != original_layout(admission).original_sha256
        or model.get("admission_sha256") != admission.sha256
        or model.get("admission_bytes") != len(package)
        or model.get("resident_package_format") != RESIDENT_FORMAT
        or model.get("stored_admission_bytes") != resident.stored_bytes
        or model.get("component_receipt_sha256") != facts["component_receipt_sha256"]
        or model.get("sources") != template.get("sources")
        or model.get("symbols") != template.get("symbols")
        or model.get("commands") != template.get("commands")
        or model.get("addon_bytes") != template.get("binary_bytes")
        or model.get("native_member_capacity") != template.get("native_member_capacity")
        or model.get("member_count") != count
        or not 1 <= count <= int_value(template.get("native_member_capacity"))
        or model.get("resident_bytes") != resident.resident_bytes
        or resident.resident_bytes > MAX_RESIDENT
        or model.get("template_instantiation") != instance
        or candidate != qualified_candidate(model, program)
    ):
        raise ValueError("Transaction is not an exact bounded instance of the reviewed program")
    return facts


def verify_image(
    raw: bytes, candidate: dict[str, object], admission: Admission, review_sha256: str
) -> None:
    facts = validate_candidate(candidate, admission, review_sha256)
    program = object_value(object_value(candidate["qualification"])["program"])
    template, _ = validate_program(program, review_sha256)
    hvmi = inspect(raw, {})["hvmi"]
    layout = original_layout(admission)
    start = layout.addon_address - layout.hvmi_base
    size = int_value(template["binary_bytes"])
    loader.verify_instantiated_addon(
        hvmi[start : start + size], exact.package_bytes(admission), template
    )
    if (
        exact.sha(raw) != candidate.get("candidate_sha256")
        or loader.image_program_identity(raw, template) != facts["image_program_sha256"]
    ):
        raise ValueError("Actual SB differs outside the reviewed transaction data")


def validate_previous(
    base: bytes, candidate: dict[str, object], admission: Admission, review_sha256: str
) -> None:
    facts = validate_candidate(candidate, admission, review_sha256)
    if admission.control_proof is None:
        if exact.sha(base) != admission.installed_sha256:
            raise ValueError("Finalizer does not continue its exact installed image")
        return
    program = object_value(object_value(candidate["qualification"])["program"])
    template, _ = validate_program(program, review_sha256)
    hvmi = inspect(base, {})["hvmi"]
    layout = original_layout(admission)
    start = layout.addon_address - layout.hvmi_base
    addon = hvmi[start : start + int_value(template["binary_bytes"])]
    # Derive the prior package from THIS transaction. A model witness's image
    # or backup hash must never substitute for the user's installed first stage.
    loader.verify_instantiated_addon(addon, first_package(admission), template)
    if loader.image_program_identity(base, template) != facts["image_program_sha256"]:
        raise ValueError("Prior image is not this transaction's exact first-stage program")


def build_image(
    original: Path,
    component: Path,
    template: Path,
    admission: Path,
    program: Path,
    review_sha256: str,
    output: Path,
) -> dict[str, object]:
    selected = decode_object(exact.read(program))
    reviewed, _ = validate_program(selected, review_sha256)
    if decode_object(exact.read(template / "template.json")) != reviewed:
        raise ValueError("Selected template differs from the independently reviewed program")
    model = loader.build_image(original, component, template, admission, output)
    package = exact.read(output / "admission.bin")
    candidate = qualified_candidate(model, selected)
    image = Path(str_value(model["candidate_path"]))
    verify_image(
        exact.read(image, 16 * exact.MAX_RECEIPT), candidate, parse(package), review_sha256
    )
    (output / "model-candidate.json").write_bytes(exact.canonical(model))
    image.rename(output / "finalizer.sb")
    (output / "candidate.json").write_bytes(exact.canonical(candidate))
    (output / "program-qualification.json").write_bytes(exact.canonical(selected))
    return candidate
