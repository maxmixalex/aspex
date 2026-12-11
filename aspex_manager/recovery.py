"""Desktop access to existing finalizer evidence and immutable continuation.

These operations open local files only. They do not admit a physical device,
start an updater or send a command to an already-running finalizer.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from finalizer.admission import MAX_PACKAGE, Admission, original_layout, parse
from finalizer.continue_finalizer import prepare_usb
from finalizer.output_host import verify_output
from firmware.sb_gate import inspect
from migration.msc_archive import verify_backup
from migration.removal_protocol import Binding
from tools.json_data import int_value, object_value, str_value

IMAGE_NAME = "aspex-finalizer-model-only-rev19148.sb"


def bounded_file(path: Path, maximum: int) -> bytes:
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= maximum:
        raise ValueError("Expected a bounded regular recovery file: " + str(path))
    with path.open("rb") as stream:
        data = stream.read(maximum + 1)
    if not 0 < len(data) <= maximum:
        raise ValueError("Recovery file changed extent: " + str(path))
    return data


def exact_image(
    directory: Path, expected_sha256: str, *, image_name: str = IMAGE_NAME, physical: bool = False
) -> Admission:
    """Bind the actual embedded admission to the independently selected SB."""
    if re.fullmatch(r"[0-9a-f]{64}", expected_sha256) is None:
        raise ValueError("Enter the exact lowercase image SHA-256 from the image review")
    if Path(image_name).name != image_name or any(c in image_name for c in "\\:/"):
        raise ValueError("The exact image must be a direct kit member")
    raw = bounded_file(directory / image_name, 16 * 1024 * 1024)
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("Finalizer image differs from the selected image SHA-256")
    candidate = object_value(json.loads(bounded_file(directory / "candidate.json", 1024 * 1024)))
    package = bounded_file(directory / "admission.bin", MAX_PACKAGE)
    admission = parse(package)
    expected_schema = (
        "aspex.finalizer.native-image.v1" if physical else "aspex.finalizer.native-model-image.v2"
    )
    if (
        candidate.get("schema") != expected_schema
        or candidate.get("status") != "built-and-verified"
        or candidate.get("model_only") is not (not physical)
        or candidate.get("candidate_sha256") != expected_sha256
        or candidate.get("admission_sha256") != admission.sha256
        or candidate.get("admission_bytes") != len(package)
    ):
        raise ValueError("Image review does not bind this exact finalizer admission")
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
        hashlib.sha256(addon).hexdigest() != str_value(candidate.get("addon_sha256"))
        or not 0 <= offset <= len(addon) - len(package)
        or addon[offset : offset + len(package)] != package
    ):
        raise ValueError("The selected image does not embed this admission package")
    return admission


def verify_recovery(
    image: Path, image_sha256: str, usb_output: Path, backup: Path
) -> dict[str, object]:
    admission = exact_image(image, image_sha256)
    backup_hash = admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
    saved = verify_backup(backup, backup_hash)
    if (backup / "receipt.json").read_bytes() != admission.segments[Binding.BACKUP_RECEIPT]:
        raise ValueError("The external backup differs from the admitted backup receipt")
    output = verify_output(usb_output, admission)
    if exact_image(image, image_sha256) != admission:
        raise ValueError("The selected image changed during evidence verification")
    terminal = admission.control_proof is not None
    return {
        "image_sha256": image_sha256,
        "admission_sha256": admission.sha256,
        "backup": saved,
        "usb_output": output,
        "stage": "controls-removed" if terminal else "sealed-before-control-removal",
        "device_writes_performed": False,
        "physical_device_acceptance": False,
        "removal_authorized": False,
        "next_step": (
            "Terminal proof and external backup verified. Keep these files together. "
            "Factory firmware restoration still requires a separately admitted physical "
            "profile and the complete restoration gate."
            if terminal
            else "Sealed proof and external backup verified. Prepare the immutable continuation "
            "package next. Installing it still requires a separately admitted physical profile; "
            "Manager has not changed the calculator."
        ),
    }


def prepare_continuation(
    image: Path, image_sha256: str, usb_output: Path, backup: Path, output: Path
) -> dict[str, object]:
    verified = verify_recovery(image, image_sha256, usb_output, backup)
    if verified["stage"] != "sealed-before-control-removal":
        raise ValueError("A completed terminal stage cannot create another continuation")
    digest = prepare_usb(image, usb_output, output)
    original = exact_image(image, image_sha256)
    continued = parse(bounded_file(output, MAX_PACKAGE))
    if (
        continued.sha256 != digest
        or continued.ready_record != original.ready_record
        or continued.segments != original.segments
        or continued.original_bytes != original.original_bytes
        or continued.installed_bytes != original.installed_bytes
        or continued.installed_sha256 != original.installed_sha256
        or continued.source_nand_sha256 != original.source_nand_sha256
        or continued.control_proof != (usb_output / "control-proof.bin").read_bytes()
    ):
        raise ValueError("Reopened continuation differs from the selected image and USB proof")
    return {
        **verified,
        "continuation_package": str(output.resolve(strict=True)),
        "continuation_sha256": digest,
        "next_step": (
            "Immutable continuation package prepared and reopened. Keep it with the exact "
            "image, USB proof and external backup. This package is an input to the existing "
            "image builder; it is not a flashable firmware image or permission to install one."
        ),
    }
