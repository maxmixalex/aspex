"""Exact-stock target proof from an immutable finalizer and its terminal USB bytes.

The proof is portable across a journal resume. It cannot authorize a device:
Windows still requires the independent device, backup and exact-job admission.
The caller must retain and reopen the complete external archive as well.
"""

from __future__ import annotations

import hashlib
import json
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
