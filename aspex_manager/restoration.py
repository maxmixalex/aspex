"""Manager stock-restoration bridge; all USB work stays in the existing updater."""

from __future__ import annotations

from pathlib import Path

from aspex_manager import deployment, lifecycle
from aspex_manager.recovery import bounded_file
from finalizer.admission import MAX_PACKAGE
from finalizer.output_host import verify_owned_output
from tools.json_data import decode_object, int_value, object_value, str_value
from tools.model_deploy_journal import MAX_SPAN, TargetProof
from tools.stock_restore import create, sha
from tools.windows_deploy_admission import Admission
from tools.windows_existing_backup import restore_proof
from tools.windows_transaction_directory import WindowsDirectory
from tools.windows_updater import Endpoint


def prepare_proof(
    config: Path,
    admission_path: Path,
    admission_sha256: str,
    original_backup: Path,
    kit_path: Path,
    kit_sha256: str,
    user_archive: Path,
    usb_output: Path,
) -> TargetProof:
    kit = lifecycle.load_kit(kit_path, kit_sha256)
    if kit.admission.control_proof is None:
        raise ValueError("Complete both cleanup stages before preparing stock restoration")
    document = decode_object(bounded_file(config, 65536))
    if document.get("schema") != "aspex.windows.deployment-input.v1":
        raise ValueError("The reviewed original-updater configuration is required")
    device = object_value(document.get("endpoint"))
    endpoint = Endpoint(
        str_value(device["path"]),
        str_value(device["instance_sha256"]),
        str_value(device["port_sha256"]),
    )
    bindings = {
        key: str_value(value) for key, value in object_value(document.get("bindings")).items()
    }
    selected = Admission(bounded_file(admission_path, 65536), admission_sha256).inspect(
        endpoint, bindings
    )
    if (
        selected["revision"] != kit.admission.code["firmware_revision"]
        or endpoint.port_sha256 != kit.endpoint.port_sha256
        or selected.get("backup_kind") != "existing-user-backup"
        or kit.predeployment_review_sha256 is None
        or bindings.get("predeployment_review_sha256") != kit.predeployment_review_sha256
    ):
        raise ValueError(
            "The restoration kit, retained original backup, revision or physical port differs"
        )
    # The existing retained-backup verifier rechecks these same bytes and the
    # full raw dump under native ownership before any updater command.
    provenance_raw = bounded_file(original_backup / "provenance.json", 65536)
    if sha(provenance_raw) != bindings["backup_receipt_sha256"]:
        raise ValueError("The retained original backup differs from the reviewed deployment")
    provenance = decode_object(provenance_raw)
    recovery = restore_proof(
        bounded_file(original_backup / "restore-proof.json", 65536),
        bindings["stock_recovery_evidence_sha256"],
        provenance,
    )
    maximum = int_value(document.get("maximum_image_bytes"))
    if recovery["status"] != "verified" or maximum != recovery["maximum_modified_span_bytes"]:
        raise ValueError("Restoration must use the independently verified maximum historical span")
    verified = lifecycle.verify_saved(kit_path, kit_sha256, user_archive, usb_output)
    if verified["stage"] != "controls-removed":
        raise ValueError("Only a complete stage-nine terminal proof can restore stock firmware")
    base = bounded_file(kit.image / kit.image_name, MAX_SPAN)
    if bounded_file(Path(str_value(document["base_image"])), MAX_SPAN) != base:
        raise ValueError("The updater base differs from the exact admitted terminal image")
    target = bounded_file(Path(str_value(document["target_image"])), MAX_SPAN)
    if target != bounded_file(original_backup / "original.sb", MAX_SPAN):
        raise ValueError("The target differs from the independently retained original SB")
    with WindowsDirectory(usb_output, create=False) as directory:
        verify_owned_output(directory, kit.admission)
        files = {name: directory.read(name) for name in directory.names() if name != ".lock"}
        if sha(files["receipt.json"]) != verified["usb_receipt_sha256"]:
            raise ValueError("Terminal USB receipt changed before restoration proof creation")
        receipt, evidence = create(
            base,
            target,
            bounded_file(kit.image / "candidate.json", 1024 * 1024),
            bounded_file(kit.image / "admission.bin", MAX_PACKAGE),
            files,
            maximum_image_bytes=maximum,
            context="windows",
            predeployment_review_sha256=kit.predeployment_review_sha256,
        )
    facts = decode_object(receipt)
    for key in (
        "terminal_evidence_sha256",
        "terminal_admission_sha256",
        "terminal_usb_receipt_sha256",
        "user_archive_receipt_sha256",
        "predeployment_review_sha256",
    ):
        if facts[key] != bindings.get(key):
            raise ValueError(
                "The separate updater admission does not bind this terminal proof and archive"
            )
    if lifecycle.load_kit(kit_path, kit_sha256) != kit:
        raise ValueError("The read kit changed while preparing restoration")
    return TargetProof(receipt, evidence)


def run(
    config: Path,
    admission_path: Path,
    admission_sha256: str,
    original_backup: Path,
    journal_path: Path,
    trace_path: Path,
    *,
    kit_path: Path,
    kit_sha256: str,
    user_archive: Path,
    usb_output: Path,
    job_sha256: str | None = None,
) -> dict[str, object]:
    proof = prepare_proof(
        config,
        admission_path,
        admission_sha256,
        original_backup,
        kit_path,
        kit_sha256,
        user_archive,
        usb_output,
    )
    selection = {
        "kit": str(kit_path.resolve()),
        "kit_sha256": kit_sha256,
        "backup": str(user_archive.resolve()),
        "usb_output": str(usb_output.resolve()),
    }
    result = deployment.run(
        config,
        admission_path,
        admission_sha256,
        original_backup,
        journal_path,
        trace_path,
        job_sha256=job_sha256,
        target_proof=proof,
        restore_archive_path=user_archive,
        restoration_selection=selection,
    )
    return {
        **result,
        "restoration": selection,
        "physical_device_acceptance": False,
        "next_step": (
            "Stock restoration was prepared with the complete terminal proof and retained backups. Select its separate restore-stock write admission, then Write or resume stock restoration."
            if job_sha256 is None
            else "The exact original system image and historical tail were verified in all three copies. Keep both backups and the transaction. Confirm the original system restarts normally; transfer completion alone does not prove restart or safe ejection."
        ),
    }
