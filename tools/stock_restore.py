"""Exact-stock target proof from an immutable finalizer and its terminal USB bytes.

The proof is portable across a journal resume. It cannot authorize a device:
Windows still requires the independent device, backup and exact-job admission.
The caller must retain and reopen the complete external archive as well.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Literal

from finalizer.admission import MAX_PACKAGE, original_layout, parse
from finalizer.immutable_image import assemble
from firmware.compatibility import profile_path
from firmware.delta_image import SECTOR_BYTES
from firmware.sb_gate import inspect
from migration.removal_protocol import Binding
from tools.json_data import decode_object, int_value, object_value, str_value

MAX_EVIDENCE = 2 * 1024 * 1024
MAX_SPAN = 32 * 1024 * 1024
PROOF_SCHEMA = "aspex.stock-restore.target.v1"
EVIDENCE_SCHEMA = "aspex.stock-restore.terminal.v1"
Context = Literal["model", "windows"]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


def _facts(
    base: bytes,
    target: bytes,
    raw: bytes,
    context: Context,
    predeployment_review_sha256: str | None = None,
) -> dict[str, object]:
    # Local import avoids the output store's structural JournalDirectory type
    # causing a cycle through the shared updater journal.
    from finalizer.output_host import verify_bytes

    if context not in ("model", "windows") or not 0 < len(raw) <= MAX_EVIDENCE:
        raise ValueError("Invalid restoration evidence extent or context")
    evidence = decode_object(raw)
    if (
        set(evidence)
        != {"schema", "candidate", "admission_hex", "usb_output", "maximum_image_bytes"}
        or evidence["schema"] != EVIDENCE_SCHEMA
    ):
        raise ValueError("Complete terminal restoration evidence is required")
    package = bytes.fromhex(str_value(evidence["admission_hex"]))
    if len(package) > MAX_PACKAGE:
        raise ValueError("Oversized terminal admission")
    admission = parse(package)
    layout = original_layout(admission)
    if admission.control_proof is None:
        raise ValueError("The first sealed stage cannot authorize removal of Bootstrap")
    if sha(target) != layout.original_sha256 or len(target) != admission.original_bytes:
        raise ValueError("Restoration requires the exact complete original firmware")
    candidate = object_value(evidence["candidate"])
    physical = context == "windows"
    if (
        candidate.get("schema")
        != (
            "aspex.finalizer.native-image.v1"
            if physical
            else "aspex.finalizer.native-model-image.v2"
        )
        or candidate.get("model_only") is not (not physical)
        or candidate.get("status") != "built-and-verified"
        or candidate.get("stage") != "terminal-controls"
        or candidate.get("candidate_sha256") != sha(base)
        or candidate.get("admission_sha256") != admission.sha256
        or candidate.get("admission_bytes") != len(package)
        or candidate.get("firmware_revision", 19148) != layout.revision
    ):
        raise ValueError("Restoration base is not the exact terminal image in this context")
    if physical:
        from finalizer.qualification import validate_candidate

        if predeployment_review_sha256 is None:
            raise ValueError("Independent predeployment review is required for stock restoration")
        validate_candidate(candidate, admission, predeployment_review_sha256)
    hvmi = inspect(base, {})["hvmi"]
    count = int_value(candidate.get("addon_bytes"))
    start = layout.addon_address - layout.hvmi_base
    if not 0 < count <= len(hvmi) - start:
        raise ValueError("Invalid terminal addon range")
    addon = hvmi[start : start + count]
    offset = (
        int_value(object_value(candidate.get("symbols")).get("ax_finalizer_package"))
        - layout.addon_address
    )
    if (
        sha(addon) != candidate.get("addon_sha256")
        or not 0 <= offset <= len(addon) - len(package)
        or addon[offset : offset + len(package)] != package
        or assemble(target, addon, revision=layout.revision)[0] != base
    ):
        raise ValueError("Terminal SB does not reconstruct from the exact original and admission")
    if physical and object_value(candidate["qualification"]).get("schema") == (
        "aspex.finalizer.template-instance-qualification.v1"
    ):
        from finalizer.template_qualification import verify_image

        if predeployment_review_sha256 is None:
            raise ValueError("The immutable program review was not independently selected")
        verify_image(base, candidate, admission, predeployment_review_sha256)
    usb = {
        name: bytes.fromhex(str_value(value))
        for name, value in object_value(evidence["usb_output"]).items()
    }
    output = verify_bytes(usb.__getitem__, set(usb), admission)
    facts = object_value(output["native_terminal"])
    if facts["removed_controls"] != 2:
        raise ValueError("Both native controls must be removed before stock restoration")
    maximum = int_value(evidence["maximum_image_bytes"])
    if not max(admission.installed_bytes, len(base), len(target)) <= maximum <= MAX_SPAN:
        raise ValueError("Restoration must cover every historically installed image extent")
    span = ((maximum + SECTOR_BYTES - 1) // SECTOR_BYTES) * SECTOR_BYTES
    return {
        "schema": PROOF_SCHEMA,
        "context": context,
        "revision": layout.revision,
        "profile_sha256": sha(profile_path(layout.revision).read_bytes()),
        "base_sha256": sha(base),
        "target_sha256": sha(target),
        "terminal_evidence_sha256": sha(raw),
        "terminal_admission_sha256": admission.sha256,
        "terminal_usb_receipt_sha256": sha(usb["receipt.json"]),
        "user_archive_receipt_sha256": admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex(),
        "transaction": admission.ready_record.transaction.hex(),
        "span_bytes": span,
        "user_data_drive_writes": False,
        "requires_independent_physical_admission": physical,
        **({"predeployment_review_sha256": predeployment_review_sha256} if physical else {}),
    }


def create(
    base: bytes,
    target: bytes,
    candidate: bytes,
    admission: bytes,
    usb_output: dict[str, bytes],
    *,
    maximum_image_bytes: int,
    context: Context,
    predeployment_review_sha256: str | None = None,
) -> tuple[bytes, bytes]:
    """Called only after independently reopening the exact image and full archive."""
    raw = canonical(
        {
            "schema": EVIDENCE_SCHEMA,
            "candidate": decode_object(candidate),
            "admission_hex": admission.hex(),
            "usb_output": {name: data.hex() for name, data in usb_output.items()},
            "maximum_image_bytes": maximum_image_bytes,
        }
    )
    return canonical(_facts(base, target, raw, context, predeployment_review_sha256)), raw


def validate(
    base: bytes,
    target: bytes,
    proof: bytes,
    evidence: bytes,
    *,
    context: Context,
    predeployment_review_sha256: str | None = None,
) -> dict[str, object]:
    expected = _facts(base, target, evidence, context, predeployment_review_sha256)
    if proof != canonical(expected):
        raise ValueError("Stock-restoration proof differs from its actual terminal evidence")
    return expected


def validate_model_source(
    *,
    base: Path,
    target: Path,
    proof: Path,
    evidence: Path,
    run: Path,
    backup: Path,
    seed: Path,
    model: Path,
) -> dict[str, object]:
    """Bind portable terminal evidence to the closed model and reopened archive."""
    from finalizer.output_host import verify_output
    from migration.msc_archive import verify_backup
    from migration.terminal_receipt import verify_native_wire
    from tools.model_checkpoint import NAND_BYTES, digest

    def bounded(path: Path, maximum: int) -> bytes:
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= maximum:
            raise ValueError("Expected bounded regular restoration evidence: " + str(path))
        with path.open("rb") as stream:
            raw = stream.read(maximum + 1)
        if not 0 < len(raw) <= maximum:
            raise ValueError("Restoration evidence changed extent")
        return raw

    base_bytes, target_bytes = bounded(base, MAX_SPAN), bounded(target, MAX_SPAN)
    raw_proof, raw_evidence = bounded(proof, MAX_EVIDENCE), bounded(evidence, MAX_EVIDENCE)
    facts = validate(base_bytes, target_bytes, raw_proof, raw_evidence, context="model")
    record = decode_object(raw_evidence)
    admission = parse(bytes.fromhex(str_value(record["admission_hex"])))
    candidate = object_value(record["candidate"])
    report_path = run / "report.json"
    report_raw = bounded(report_path, MAX_EVIDENCE)
    report = decode_object(report_raw)
    closed = object_value(report["closed"])
    recorded_nand = run / "nand-working.bin"
    for path in (seed, recorded_nand, model):
        if path.is_symlink() or not path.is_file():
            raise ValueError("Expected regular stopped model inputs")
    if (
        report.get("status") != "native-stage-closed"
        or report.get("error") is not None
        or report.get("candidate_sha256") != facts["base_sha256"]
        or report.get("admission_sha256") != admission.sha256
        or report.get("qemu_sha256") != digest(model)
        or closed.get("process_exit") != 0
        or closed.get("normal_save") is not False
        or closed.get("bytes") != NAND_BYTES
        or seed.stat().st_size != NAND_BYTES
        or recorded_nand.stat().st_size != NAND_BYTES
    ):
        raise ValueError("Exact stage-nine model identity and closure without SAVE required")
    seed_sha = digest(seed)
    if seed_sha != closed.get("nand_sha256") or digest(recorded_nand) != seed_sha:
        raise ValueError("Selected stopped NAND differs from the closed terminal medium")
    component = Path(str_value(candidate["component_directory"]))
    verify_native_wire(report, admission, component / "purge-core.elf", run / "rsp-wire.jsonl.gz")
    usb = run / "usb-output"
    verified_usb = verify_output(usb, admission)
    if object_value(report["usb_output"]).get("usb_receipt") != verified_usb:
        raise ValueError("Recorded stage-nine USB receipt differs from reopened output")
    for name, encoded in object_value(record["usb_output"]).items():
        if bounded(usb / name, 65536) != bytes.fromhex(str_value(encoded)):
            raise ValueError("Actual stage-nine USB output differs from restoration evidence")
    backup_sha = admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
    verify_backup(backup, backup_sha)
    if bounded(backup / "receipt.json", 1024 * 1024) != admission.segments[Binding.BACKUP_RECEIPT]:
        raise ValueError("External archive receipt differs from the admitted backup")
    if bounded(report_path, MAX_EVIDENCE) != report_raw:
        raise ValueError("Terminal report changed during restoration validation")
    return {
        **facts,
        "base_image_sha256": facts["base_sha256"],
        "target_image_sha256": facts["target_sha256"],
        "stopped_nand_sha256": seed_sha,
        "stopped_nand_bytes": NAND_BYTES,
        "terminal_span_sectors": int_value(facts["span_bytes"]) // SECTOR_BYTES,
        "terminal_run": str(run.resolve()),
        "terminal_report_sha256": sha(report_raw),
        "backup_directory": str(backup.resolve()),
        "actual_terminal_wire_and_usb_verified": True,
        "model_stopped": True,
        "normal_save_after_migration": False,
        "physical_device_test": False,
    }
