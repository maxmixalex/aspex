"""Separately reviewed finalizer predeployment qualification, never device permission.

The model builder remains model-only. Qualification reopens its existing native
terminal evidence and immutable build inputs; an independently supplied review
must select those exact facts. No review, device permit or acceptance is created.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from finalizer.admission import (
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

ROOT = Path(__file__).resolve().parents[1]
REVIEW_SCHEMA = "aspex.finalizer.predeployment-review.v1"
PROOF_SCHEMA = "aspex.finalizer.predeployment-qualification.v1"
MAX_RECEIPT = 1024 * 1024


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


def read(path: Path, maximum: int = MAX_RECEIPT) -> bytes:
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= maximum:
        raise ValueError("Expected bounded regular qualification evidence: " + str(path))
    with path.open("rb") as stream:
        raw = stream.read(maximum + 1)
    if not 0 < len(raw) <= maximum:
        raise ValueError("Qualification evidence changed extent")
    return raw


def digest(value: object) -> str:
    result = str_value(value)
    if re.fullmatch("[0-9a-f]{64}", result) is None or result == "0" * 64:
        raise ValueError("An independently selected nonzero SHA-256 is required")
    return result


def verify_image_bytes(
    raw: bytes,
    candidate: dict[str, object],
    package: bytes,
    *,
    physical: bool,
    predeployment_review_sha256: str | None = None,
) -> Admission:
    """Shared Manager/journal check of the actual immutable SB and its package."""
    if not 0 < len(raw) <= 16 * MAX_RECEIPT:
        raise ValueError("Invalid immutable finalizer SB extent")
    admission = parse(package)
    expected_schema = (
        "aspex.finalizer.native-image.v1" if physical else "aspex.finalizer.native-model-image.v2"
    )
    if (
        candidate.get("schema") != expected_schema
        or candidate.get("status") != "built-and-verified"
        or candidate.get("model_only") is not (not physical)
        or candidate.get("candidate_sha256") != sha(raw)
        or candidate.get("admission_sha256") != admission.sha256
        or candidate.get("admission_bytes") != len(package)
        or candidate.get("resident_package_format") != RESIDENT_FORMAT
    ):
        raise ValueError("Image review does not bind this exact finalizer admission")
    resident = resident_layout(admission, len(package))
    if (
        candidate.get("stored_admission_bytes") != resident.stored_bytes
        or candidate.get("resident_bytes") != resident.resident_bytes
    ):
        raise ValueError("Image review does not bind this exact finalizer resident extent")
    if physical:
        if predeployment_review_sha256 is None:
            raise ValueError("An independently selected predeployment review is required")
        validate_candidate(candidate, admission, predeployment_review_sha256)
    # Reuse the SB integrity decoder, then compare the actual embedded bytes;
    # a candidate.json success field is never sufficient evidence by itself.
    try:
        hvmi = inspect(raw, {})["hvmi"]
    except (AssertionError, IndexError, KeyError) as error:
        raise ValueError("The selected SB failed its immutable image integrity check") from error
    count = int_value(candidate.get("addon_bytes"))
    layout = original_layout(admission)
    start = layout.addon_address - layout.hvmi_base
    if not 0 < count <= len(hvmi) - start:
        raise ValueError("Finalizer immutable addon extent differs")
    addon = hvmi[start : start + count]
    symbols = object_value(candidate.get("symbols"))
    offset = int_value(symbols.get("ax_finalizer_package")) - layout.addon_address
    if (
        sha(addon) != str_value(candidate.get("addon_sha256"))
        or not 0 <= offset <= len(addon) - len(package)
        or addon[offset : offset + len(package)] != package
    ):
        raise ValueError("The selected image does not embed this admission package")
    if physical and object_value(candidate["qualification"]).get("schema") == (
        "aspex.finalizer.template-instance-qualification.v1"
    ):
        from finalizer.template_qualification import verify_image

        if predeployment_review_sha256 is None:
            raise ValueError("The immutable program review was not independently selected")
        verify_image(raw, candidate, admission, predeployment_review_sha256)
    return admission


def facts_from(
    model_raw: bytes, component_raw: bytes, evidence_raw: bytes, admission: Admission
) -> dict[str, object]:
    model, component, evidence = map(decode_object, (model_raw, component_raw, evidence_raw))
    terminal = admission.control_proof is not None
    stage = "terminal-controls" if terminal else "resource-purge-and-seal"
    revision = admission.code["firmware_revision"]
    rows = object_value(evidence.get("evidence"))
    model_image = (
        evidence.get("base_image_sha256")
        if terminal
        else object_value(rows.get("precontrol_image")).get("sha256")
    )
    model_admission = evidence.get(
        "admission_sha256" if terminal else "precontrol_admission_sha256"
    )
    resident = resident_layout(admission, len(package_bytes(admission)))
    if (
        model.get("schema") != "aspex.finalizer.native-model-image.v2"
        or model.get("model_only") is not True
        or model.get("status") != "built-and-verified"
        or model.get("stage") != stage
        or model.get("firmware_revision", 19148) != revision
        or model.get("original_sha256") != original_layout(admission).original_sha256
        or model.get("admission_sha256") != admission.sha256
        or model.get("admission_bytes") != len(package_bytes(admission))
        or model.get("resident_package_format") != RESIDENT_FORMAT
        or model.get("stored_admission_bytes") != resident.stored_bytes
        or model.get("resident_bytes") != resident.resident_bytes
        or model.get("component") != admission.code
        or model.get("component_receipt_sha256") != sha(component_raw)
        or component.get("axrt") != admission.code
        or component.get("data_bytes") != 0
        or component.get("firmware_revision", 19148) != revision
        # Both receipt families pass the full terminal validator before qualification.
        or evidence.get("schema")
        not in ("aspex.bootstrap-removal-model.v2", "aspex.bootstrap-removal-model.v3")
        or evidence.get("physical_device_test") is not False
        or model_image != model.get("candidate_sha256")
        or model_admission != admission.sha256
        or evidence.get("backup_receipt_sha256")
        != admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
        or evidence.get("target_image_sha256") != original_layout(admission).original_sha256
        or object_value(rows.get("component_elf")).get("sha256") != component.get("elf_sha256")
    ):
        raise ValueError(
            "Qualification does not bind this exact model image, code and terminal evidence"
        )
    source_closure = {
        "loader": object_value(model.get("sources")),
        "component": object_value(component.get("sources")),
    }
    if not all(source_closure.values()):
        raise ValueError("Qualification requires both complete build source closures")
    return {
        "revision": revision,
        "stage": stage,
        "candidate_sha256": digest(model.get("candidate_sha256")),
        "model_candidate_sha256": sha(model_raw),
        "admission_sha256": admission.sha256,
        "original_sha256": original_layout(admission).original_sha256,
        "component_receipt_sha256": sha(component_raw),
        "component_elf_sha256": digest(component.get("elf_sha256")),
        "loader_elf_sha256": digest(model.get("elf_sha256")),
        "code_sha256": admission.code["sha256"],
        "source_closure_sha256": sha(canonical(source_closure)),
        "physical_profile_sha256": sha(profile_path(revision).read_bytes()),
        "model_receipt_sha256": sha(evidence_raw),
        "backup_receipt_sha256": evidence["backup_receipt_sha256"],
    }


def package_bytes(admission: Admission) -> bytes:
    return pack(
        admission.ready_record,
        admission.segments,
        original_bytes=admission.original_bytes,
        installed_bytes=admission.installed_bytes,
        installed_sha256=admission.installed_sha256,
        source_nand_sha256=admission.source_nand_sha256,
        control_proof=admission.control_proof,
    )


def verify_review(raw: bytes, expected_sha256: str, facts: dict[str, object]) -> None:
    if sha(raw) != digest(expected_sha256):
        raise ValueError("Predeployment review differs from its independent selection")
    review = decode_object(raw)
    if (
        set(review)
        != {
            "schema",
            "operation",
            "physical_device_acceptance",
            "firmware_writes_permitted",
            "bindings",
        }
        or review["schema"] != REVIEW_SCHEMA
        or review["operation"] != "qualify-finalizer"
        or review["physical_device_acceptance"] is not False
        or review["firmware_writes_permitted"] is not False
        or review["bindings"] != facts
    ):
        raise ValueError("Independent review does not select the verified finalizer facts")


def qualified_candidate(model: dict[str, object], proof: dict[str, object]) -> dict[str, object]:
    return {
        **model,
        "schema": "aspex.finalizer.native-image.v1",
        "model_only": False,
        "candidate_path": "finalizer.sb",
        "native_admission": "independently-reviewed-predeployment",
        "physical_device_admission": False,
        "physical_device_acceptance": False,
        "firmware_writes_permitted": False,
        "qualification": proof,
    }


def validate_candidate(
    candidate: dict[str, object], admission: Admission, expected_review_sha256: str
) -> dict[str, object]:
    """The expected digest must come from the independently selected kit/admission."""
    proof = object_value(candidate.get("qualification"))
    if proof.get("schema") == "aspex.finalizer.template-instance-qualification.v1":
        from finalizer.template_qualification import validate_candidate as validate_instance

        return validate_instance(candidate, admission, expected_review_sha256)
    if (
        set(proof)
        != {
            "schema",
            "model_candidate_hex",
            "component_receipt_hex",
            "model_receipt_hex",
            "review_hex",
        }
        or proof["schema"] != PROOF_SCHEMA
    ):
        raise ValueError("Preserved finalizer qualification proof is required")
    raws = [
        bytes.fromhex(str_value(proof[name]))
        for name in (
            "model_candidate_hex",
            "component_receipt_hex",
            "model_receipt_hex",
            "review_hex",
        )
    ]
    if any(not 0 < len(raw) <= MAX_RECEIPT for raw in raws):
        raise ValueError("Invalid preserved qualification extent")
    facts = facts_from(raws[0], raws[1], raws[2], admission)
    verify_review(raws[3], expected_review_sha256, facts)
    if candidate != qualified_candidate(decode_object(raws[0]), proof):
        raise ValueError("Qualified receipt differs from its preserved model candidate")
    return facts


def _sources(directory: Path, receipt: dict[str, object], required: set[str]) -> None:
    sources = object_value(receipt.get("sources"))
    if not required <= sources.keys():
        raise ValueError("Incomplete finalizer source closure")
    for name, expected in sources.items():
        path = Path(name)
        if (
            path.is_absolute()
            or any(part in ("", ".", "..") for part in path.parts)
            or "\\" in name
            or ":" in name
        ):
            raise ValueError("Invalid source snapshot member")
        frozen = read(directory / "source-snapshot" / path, 4 * MAX_RECEIPT)
        if sha(frozen) != digest(expected) or read(ROOT / path, 4 * MAX_RECEIPT) != frozen:
            raise ValueError("Maintained finalizer source differs: " + name)


def verify_loader(directory: Path, candidate: dict[str, object], admission: Admission) -> bytes:
    from elftools.elf.elffile import ELFFile
    from elftools.elf.sections import SymbolTableSection

    addon = read(directory / "addon.bin", 16 * MAX_RECEIPT)
    elf = directory / "addon.elf"
    if sha(read(elf, 16 * MAX_RECEIPT)) != candidate.get("elf_sha256") or sha(
        addon
    ) != candidate.get("addon_sha256"):
        raise ValueError("Immutable loader ELF/addon changed")
    layout = original_layout(admission)
    with elf.open("rb") as stream:
        linked = ELFFile(stream)
        table = linked.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("Immutable loader lacks its symbol table")
        symbols = {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}
        if (
            linked.header["e_entry"] != layout.addon_address
            or symbols.get("ax_fence_entry") != layout.addon_address
            or symbols.get("ax_finalizer_package")
            != object_value(candidate.get("symbols")).get("ax_finalizer_package")
        ):
            raise ValueError("Immutable loader entry or package symbol differs")
        for section in linked.iter_sections():
            if section["sh_flags"] & 2 and section["sh_size"]:
                start, size = section["sh_addr"], section["sh_size"]
                if (
                    section["sh_flags"] & 1
                    or section["sh_type"] == "SHT_NOBITS"
                    or not layout.addon_address
                    <= start
                    < start + size
                    <= layout.addon_address + len(addon)
                    or addon[start - layout.addon_address : start - layout.addon_address + size]
                    != section.data()
                ):
                    raise ValueError("Mutable or changed immutable loader ELF section")
    return addon


def inspect_evidence(
    model_image: Path,
    component: Path,
    original: Path,
    model_receipt: Path,
    stopped_nand: Path,
    terminal_image: Path,
    *,
    image_name: str,
) -> tuple[dict[str, object], dict[str, bytes]]:
    """Reopen existing evidence; return reviewable facts, without any authorization."""
    from aspex_manager.recovery import exact_image
    from finalizer import build_finalizer as loader
    from finalizer import build_transaction_core as core
    from finalizer.immutable_image import assemble
    from migration.terminal_receipt import symbols_and_image, validate_model_receipt

    if Path(image_name).name != image_name or any(c in image_name for c in "\\:/"):
        raise ValueError("Expected a direct model image member")
    paths = {
        "model_candidate": model_image / "candidate.json",
        "component_receipt": component / "build.json",
        "model_receipt": model_receipt,
        "admission": model_image / "admission.bin",
        "image": model_image / image_name,
    }
    raw = {
        name: read(path, 32 * MAX_RECEIPT if name == "image" else MAX_RECEIPT)
        for name, path in paths.items()
    }
    model, built = decode_object(raw["model_candidate"]), decode_object(raw["component_receipt"])
    admission = exact_image(model_image, sha(raw["image"]), image_name=image_name)
    revision = admission.code["firmware_revision"]
    loader.validate_component_scope(built, revision, revision == 17818)
    if revision == 17818:
        commands = model.get("commands")
        if (
            model.get("native_admission") != "finalizer-model-only"
            or model.get("physical_device_admission") is not False
            or not isinstance(commands, list)
            or not commands
            or not isinstance(commands[0], list)
            or not all(flag in commands[0] for flag in core.FINALIZER_MODEL_FLAGS)
        ):
            raise ValueError("Immutable loader lacks the separate finalizer model compile scope")
    required_flags = (
        "stock_boot_quiet_prerequisite_linked",
        "stock_worker_continuity_linked",
        "stock_producer_fence_linked",
        "stock_power_live_linked",
        "stock_purge_adapter_linked",
        "native_terminal_output",
    )
    if (
        built.get("status") != "built-native-finalizer-component"
        or built.get("entry_target") != "ax_finalizer_entry"
        or built.get("deployable_sb") is not False
        or any(built.get(name) is not True for name in required_flags)
    ):
        raise ValueError("The complete resident finalizer and terminal USB adapter are required")
    loader_sources = {
        name.replace("stock19148_profile.h", f"stock{revision}_profile.h").replace(
            "profiles/rev19148.json", f"profiles/rev{revision}.json"
        )
        for name in loader.SOURCES
    }
    component_sources = set(
        core.SOURCES
        + core.NATIVE_FINALIZER_SOURCES
        + core.NATIVE_OUTPUT_SOURCES
        + core.STOCK_BOOT_QUIET_SOURCES
        + core.STOCK_WORKER_CONTINUITY_SOURCES
        + core.STOCK_PRODUCER_FENCE_SOURCES
    )
    _sources(model_image, model, loader_sources)
    _sources(component, built, component_sources)
    if read(component / "purge-core.axrt") != admission.segments[Binding.FINALIZER_IMAGE] or sha(
        read(component / "purge-core.elf", 16 * MAX_RECEIPT)
    ) != built.get("elf_sha256"):
        raise ValueError("Component ELF/AXRT differs from the admitted executable")
    symbols_and_image(component / "purge-core.elf", admission)
    addon = verify_loader(model_image, model, admission)
    if assemble(read(original, 16 * MAX_RECEIPT), addon, revision=revision)[0] != raw["image"]:
        raise ValueError("Selected SB does not reconstruct from the exact original and addon")
    validated = validate_model_receipt(
        model_receipt, stopped_nand=stopped_nand, base_image=terminal_image, target_image=original
    )
    if validated != decode_object(raw["model_receipt"]):
        raise ValueError("Model receipt changed during verification")
    _sources(model_image, model, loader_sources)
    _sources(component, built, component_sources)
    facts = facts_from(
        raw["model_candidate"], raw["component_receipt"], raw["model_receipt"], admission
    )
    if any(
        read(path, 32 * MAX_RECEIPT if name == "image" else MAX_RECEIPT) != raw[name]
        for name, path in paths.items()
    ):
        raise ValueError("Finalizer input changed during qualification")
    return facts, raw


def qualify(
    model_image: Path,
    component: Path,
    original: Path,
    model_receipt: Path,
    stopped_nand: Path,
    terminal_image: Path,
    review: Path,
    review_sha256: str,
    output: Path,
    *,
    image_name: str,
) -> dict[str, object]:
    """Publish a separate qualification only after offline evidence and review agree."""
    review_raw = read(review, 65536)
    if sha(review_raw) != digest(review_sha256):
        raise ValueError("Predeployment review differs from its independent selection")
    facts, raw = inspect_evidence(
        model_image,
        component,
        original,
        model_receipt,
        stopped_nand,
        terminal_image,
        image_name=image_name,
    )
    verify_review(review_raw, review_sha256, facts)
    proof: dict[str, object] = {
        "schema": PROOF_SCHEMA,
        **{
            name + "_hex": raw[name].hex()
            for name in ("model_candidate", "component_receipt", "model_receipt")
        },
        "review_hex": review_raw.hex(),
    }
    candidate = qualified_candidate(decode_object(raw["model_candidate"]), proof)
    validate_candidate(candidate, parse(raw["admission"]), review_sha256)
    output.mkdir(parents=True, exist_ok=False)
    files = {
        "finalizer.sb": raw["image"],
        "admission.bin": raw["admission"],
        "candidate.json": canonical(candidate),
        "model-candidate.json": raw["model_candidate"],
        "model-receipt.json": raw["model_receipt"],
        "component-build.json": raw["component_receipt"],
        "predeployment-review.json": review_raw,
    }
    for name, data in files.items():
        with (output / name).open("xb") as stream:
            if stream.write(data) != len(data):
                raise OSError("Short qualification output write")
            stream.flush()
            os.fsync(stream.fileno())
        if read(output / name, 32 * MAX_RECEIPT) != data:
            raise ValueError("Reopened qualification output differs")
    return candidate
