"""Narrow Manager bridge for an independently reviewed physical proof-read kit.

A read permit is predeployment authorization, not a claim that a physical test
already passed. This module cannot launch a finalizer or issue updater writes.
No current model-only image is eligible for this physical adapter.
"""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from aspex_manager.ownership import retain_owners
from aspex_manager.recovery import bounded_file, exact_image
from finalizer.admission import Admission
from finalizer.output_host import read_owned_output, verify_owned_output
from finalizer.windows_output import UnconfirmedWorkerExitError, WindowsFeatures
from firmware.compatibility import profile_path
from migration.msc_archive import verify_backup
from migration.removal_protocol import Binding
from tools.json_data import decode_object, int_value, object_value, str_value
from tools.model_deploy_journal import canonical, sha
from tools.usb_journal import EventJournal
from tools.windows_archive import ArchiveOwner
from tools.windows_backup import digest_string
from tools.windows_deploy_admission import CONNECTION_BINDINGS, source_identity
from tools.windows_transaction_directory import WindowsDirectory, require_windows
from tools.windows_updater import Endpoint

if TYPE_CHECKING:
    from aspex_manager.uninstall_program import Program


@dataclass(frozen=True)
class ReadKit:
    path: Path
    digest: str
    image: Path
    image_name: str
    image_sha256: str
    endpoint: Endpoint | None
    admission: Admission
    restoration_config: Path | None = None
    predeployment_review_sha256: str | None = None
    connection_binding: str = "fixed"


def load_kit(path: Path, expected_sha256: str) -> ReadKit:
    """The digest comes from independent review, never from the selected file."""
    expected = digest_string(expected_sha256)
    raw = bounded_file(path, 65536)
    if sha(raw) != expected:
        raise ValueError("The physical read kit differs from its independent review")
    document = decode_object(raw)
    if (
        document.get("schema") != "aspex.windows.finalizer-read-permit.v1"
        or document.get("operation") != "collect-terminal-proof"
        or document.get("predeployment_authorized") is not True
        or document.get("model_only") is not False
        or document.get("firmware_writes_permitted") is not False
    ):
        raise ValueError("An independently reviewed physical read permit is required")
    # Resolve only a direct child, preserving the private kit's portable layout.
    name = str_value(document.get("image_directory"))
    if name in ("", ".", "..") or Path(name).name != name or any(c in name for c in "\\:/"):
        raise ValueError("The immutable image must be a direct read-kit directory")
    image = path.parent / name
    if image.is_symlink() or not image.is_dir():
        raise ValueError("The read kit has no regular immutable image directory")
    bindings = object_value(document.get("bindings"))
    image_hash = digest_string(bindings.get("candidate_sha256"))
    image_name = str_value(document.get("image_name"))
    candidate = bounded_file(image / "candidate.json", 1024 * 1024)
    if sha(candidate) != digest_string(bindings.get("candidate_receipt_sha256")):
        raise ValueError("The read kit's immutable image receipt differs")
    review_hash = digest_string(bindings.get("predeployment_review_sha256"))
    admission = exact_image(
        image,
        image_hash,
        image_name=image_name,
        physical=True,
        predeployment_review_sha256=review_hash,
    )
    revision = int_value(document.get("revision"))
    if (
        revision != admission.code["firmware_revision"]
        or admission.sha256 != digest_string(bindings.get("admission_sha256"))
        or admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
        != digest_string(bindings.get("backup_receipt_sha256"))
        or sha(profile_path(revision).read_bytes())
        != digest_string(bindings.get("physical_profile_sha256"))
        or source_identity() != digest_string(bindings.get("transport_source_sha256"))
    ):
        raise ValueError("Physical read kit revision, backup, profile or maintained host differs")
    mode = document.get("connection_binding", "fixed")
    if mode not in ("fixed", "current-loader-connection"):
        raise ValueError("Unknown finalizer connection binding")
    endpoint = None
    if mode == "current-loader-connection":
        if "endpoint" in document or CONNECTION_BINDINGS & bindings.keys():
            raise ValueError("Current finalizer read kit cannot preselect a connection")
    else:
        device = object_value(document.get("endpoint"))
        endpoint = Endpoint(
            str_value(device.get("path")),
            str_value(device.get("instance_sha256")),
            str_value(device.get("port_sha256")),
        )
        endpoint.validate()
    restoration_config = None
    if document.get("restoration_config") is not None:
        name = str_value(document["restoration_config"])
        if name in ("", ".", "..") or Path(name).name != name or any(c in name for c in "\\:/"):
            raise ValueError("The optional restoration configuration must be a direct kit member")
        restoration_config = path.parent / name
    return ReadKit(
        path,
        expected,
        image,
        image_name,
        image_hash,
        endpoint,
        admission,
        restoration_config,
        review_hash,
        str_value(mode),
    )


def check_backup(kit: ReadKit, backup: Path) -> dict[str, object]:
    admission = kit.admission
    expected = admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
    result = verify_backup(backup, expected)
    if (
        bounded_file(backup / "receipt.json", 1024 * 1024)
        != admission.segments[Binding.BACKUP_RECEIPT]
    ):
        raise ValueError("The complete external backup differs from the immutable admission")
    return result


def describe(kit: ReadKit, backup: Path) -> dict[str, object]:
    saved = check_backup(kit, backup)
    return {
        "schema": "aspex.manager.finalizer-selection.v1",
        "kit": str(kit.path.resolve()),
        "kit_sha256": kit.digest,
        "backup": str(backup.resolve()),
        "backup_verified": saved,
        "image": str(kit.image.resolve()),
        "image_name": kit.image_name,
        **(
            {"restoration_config": str(kit.restoration_config.resolve())}
            if kit.restoration_config is not None
            else {}
        ),
        "candidate_sha256": kit.image_sha256,
        "candidate_receipt_sha256": sha(bounded_file(kit.image / "candidate.json", 1024 * 1024)),
        "admission_sha256": kit.admission.sha256,
        "backup_receipt_sha256": kit.admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex(),
        "revision": kit.admission.code["firmware_revision"],
        "stage": "controls-removed"
        if kit.admission.control_proof
        else "sealed-before-control-removal",
        "physical_device_acceptance": False,
        "firmware_writes_performed": False,
        "connection_binding": kit.connection_binding,
        "next_step": "Reviewed read kit and complete backup verified. With its separately admitted finalizer already running, collect the USB proof.",
    }


def collect(
    kit_path: Path, kit_sha256: str, backup: Path, output: Path, trace_path: Path
) -> dict[str, object]:
    kit = load_kit(kit_path, kit_sha256)
    selected = describe(kit, backup)
    require_windows()
    with ExitStack() as owners:
        directory = owners.enter_context(WindowsDirectory(output, create=True))
        trace_owner = owners.enter_context(WindowsDirectory(trace_path, create=True))
        trace = EventJournal(trace_path)
        transport: WindowsFeatures | None = None
        try:
            # Reopen all immutable inputs after output ownership, before USB.
            if load_kit(kit_path, kit_sha256) != kit:
                raise ValueError("The selected read kit changed before USB open")
            transport = WindowsFeatures(kit.endpoint, trace)
            actual_endpoint = asdict(transport.endpoint)
            try:
                result = read_owned_output(transport, kit.admission, directory)
                receipt_hash = sha(directory.read("receipt.json"))
            finally:
                if transport._failed and not transport._exit_confirmed:
                    raise UnconfirmedWorkerExitError(transport)
                transport.close()
        except UnconfirmedWorkerExitError as error:
            retain_owners(error, owners, (directory, trace_owner, trace))
            raise
        check_backup(kit, backup)
        if load_kit(kit_path, kit_sha256) != kit:
            raise ValueError("The selected read kit changed during proof export")
        result = {
            **selected,
            "schema": "aspex.manager.finalizer-proof.v1",
            "usb_output": str(output.resolve()),
            "trace": str(trace_path.resolve()),
            "usb_proof": result,
            "usb_receipt_sha256": receipt_hash,
            "actual_endpoint": actual_endpoint,
            "event_log": trace.seal(),
            "next_step": (
                "Terminal USB proof and backup verified. Preserve these files. Exact factory-image restoration remains gated by its separate reviewed updater transaction."
                if kit.admission.control_proof
                else "The sealed first-stage proof was saved and independently reopened before STOP. Prepare the immutable continuation next; its installation needs a separately reviewed update."
            ),
        }
        trace_owner.publish("result.json", canonical(result))
        return result


def verify_saved(
    kit_path: Path, kit_sha256: str, backup: Path, usb_output: Path
) -> dict[str, object]:
    """Reopen the exact native store for continuation or the separate restore gate."""
    kit = load_kit(kit_path, kit_sha256)
    selected = describe(kit, backup)
    require_windows()
    with WindowsDirectory(usb_output, create=False) as directory:
        verified = verify_owned_output(directory, kit.admission)
        receipt_hash = sha(directory.read("receipt.json"))
    if load_kit(kit_path, kit_sha256) != kit:
        raise ValueError("The reviewed read kit changed during saved proof verification")
    return {
        **selected,
        "schema": "aspex.manager.finalizer-proof-verified.v1",
        "usb_output": str(usb_output.resolve()),
        "usb_proof": verified,
        "usb_receipt_sha256": receipt_hash,
        "next_step": (
            "Terminal proof and complete backup verified. Factory restoration still requires the separately reviewed exact updater transaction."
            if kit.admission.control_proof
            else "The saved first-stage USB proof and complete backup are verified. Prepare the immutable cleanup continuation next."
        ),
    }


def continue_cleanup(
    kit_path: Path,
    kit_sha256: str,
    backup: Path,
    usb_output: Path,
    output: Path,
    *,
    program: Program | None = None,
    original_backup: Path | None = None,
    config: Path | None = None,
) -> dict[str, object]:
    from aspex_manager import uninstall_program
    from finalizer.continue_finalizer import publish
    from tools.model_deploy_journal import MAX_SPAN

    if program is None or original_backup is None:
        raise ValueError("Select the reviewed uninstall program and saved original-system backup")
    kit = load_kit(kit_path, kit_sha256)
    selected = describe(kit, backup)
    source_config = config or kit.restoration_config
    if source_config is None:
        raise ValueError("Open the saved installation operation before preparing uninstall files")
    if kit.admission.control_proof is not None:
        raise ValueError("Terminal cleanup is complete; no further continuation may be created")
    require_windows()
    archive_hash = kit.admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
    with (
        ArchiveOwner(backup) as archive,
        WindowsDirectory(usb_output, create=False) as directory,
        WindowsDirectory(output, create=True) as prepared,
    ):
        archive.verify(archive_hash)
        verified = verify_owned_output(directory, kit.admission)
        proof = directory.read("control-proof.bin")
        if (
            sha(proof)
            != object_value(object_value(verified["files"])["control-proof.bin"])["sha256"]
        ):
            raise ValueError("The continuation proof changed after reopening")
        digest = publish(kit.admission, proof, output / "admission.bin")
        original = bounded_file(original_backup / "original.sb", MAX_SPAN)
        base = bounded_file(kit.image / kit.image_name, MAX_SPAN)
        if sha(base) != kit.image_sha256:
            raise ValueError("The installed first-stage image changed before continuation")
        prepared.publish("original.sb", original)
        prepared.publish("base.sb", base)
        image = output / "image"
        uninstall_program.build(
            program, output / "original.sb", output / "admission.bin", base, image
        )
        config_path = output / "deployment.json"
        uninstall_program.deployment_config(
            source_config,
            output / "base.sb",
            image,
            backup,
            kit.endpoint.port_sha256 if kit.endpoint is not None else None,
            program,
            config_path,
            connection_binding=kit.connection_binding,
        )
        if load_kit(kit_path, kit_sha256) != kit:
            raise ValueError("The read kit changed during continuation preparation")
        archive.check()
        result = {
            **selected,
            "continuation_package": str((output / "admission.bin").resolve()),
            "continuation_sha256": digest,
            "continuation_image": str((image / "finalizer.sb").resolve()),
            "usb_output": str(usb_output.resolve()),
            "deployment_inputs": {
                "config": str(config_path.resolve()),
                "backup": str(original_backup.resolve()),
                "admission": "",
                "admission_sha256": "",
            },
            "compiler_executed": False,
            "review_generated": False,
            "next_step": "The reviewed uninstall program and this device's saved results produced the continuation image and installation files. Its exact read/write authorization is still required; no USB command was sent.",
        }
        prepared.publish("result.json", canonical(result))
        return result
