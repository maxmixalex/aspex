"""Prepare an exact reviewed system image from public binaries and the owner's stock SB.

This local operation never opens USB, issues a review, or compiles native code.
"""

from __future__ import annotations

import io
import tempfile
import zipfile
from pathlib import Path

from aspex_manager.deployment import reviewed_selection
from aspex_manager.recovery import bounded_file
from firmware.compatibility import check, load_profile
from tools.json_data import decode_object, int_value, list_value, object_value, str_value
from tools.model_deploy_journal import MAX_SPAN, TargetProof, canonical, sha, validate_target_proof
from tools.platform_image import RECIPE_BOOTSTRAP, RECIPE_CANDIDATE, RECIPE_RUNTIME, RECIPE_SOURCE
from tools.platform_image import validate as validate_recipe
from tools.windows_backup import digest_string
from tools.windows_deploy_admission import CURRENT_CONNECTION

MAX_PLATFORM_BYTES = 64 * 1024 * 1024
MAX_UNPACKED_BYTES = 256 * 1024 * 1024
ROOT = Path(__file__).resolve().parents[1]


def original_input(backup: Path, revision: int) -> bytes:
    original = bounded_file(backup / "original.sb", MAX_SPAN)
    if not check(original, revision=revision)["exact_original_image"]:
        raise ValueError("The selected backup has no exact original system image")
    return original


def saved_base(
    raw: bytes,
    bindings: dict[str, str],
    revision: int,
    *,
    expected_sha256: str | None = None,
    connection_binding: str = "fixed",
) -> bytes:
    """Select retained actual bytes by the independent base binding, never replica majority."""
    if not 0 < len(raw) <= 1024 * 1024:
        raise ValueError("Bounded saved system inspection required")
    expected = expected_sha256 or bindings["base_sha256"]
    digest_string(expected)
    result = decode_object(raw)
    endpoint = object_value(result.get("endpoint"))
    if connection_binding == CURRENT_CONNECTION:
        if sha(raw) != digest_string(bindings.get("saved_inspection_sha256")):
            raise ValueError("Saved inspection differs from its independent historical binding")
        for value in (
            endpoint.get("instance_sha256"),
            endpoint.get("port_sha256"),
            result.get("storage_identity_sha256"),
        ):
            if digest_string(value) == "0" * 64:
                raise ValueError("Saved inspection has an unknown acquisition identity")
    elif connection_binding == "fixed":
        if (
            endpoint.get("instance_sha256") != bindings["device_instance_sha256"]
            or endpoint.get("port_sha256") != bindings["physical_port_sha256"]
            or result.get("storage_identity_sha256") != bindings["storage_identity_sha256"]
        ):
            raise ValueError("Saved system inspection selects different device, storage or backup")
    else:
        raise ValueError("Unknown saved-inspection connection scope")
    if (
        result.get("schema") != "aspex.windows.original-updater-inspection.v1"
        or result.get("revision") != revision
        or result.get("backup_raw_sha256") != bindings["backup_raw_sha256"]
    ):
        raise ValueError("Saved system inspection selects different device, storage or backup")
    output = Path(str_value(result.get("output")))
    selected: bytes | None = None
    for value in list_value(result.get("systems")):
        record = object_value(value)
        if record.get("image_sha256") != expected:
            continue
        name = str_value(record.get("sb_file"))
        if name not in ("system-50.sb", "system-60.sb", "system-70.sb"):
            raise ValueError("Invalid retained system image member")
        image = bounded_file(output / name, MAX_SPAN)
        if (
            record.get("complete") is not True
            or record.get("image_bytes") != len(image)
            or sha(image) != expected
            or not check(image, revision=revision)
        ):
            raise ValueError("Retained base image differs from the selected readback")
        if selected is not None and selected != image:
            raise ValueError("Saved system images disagree on the exact selected base")
        selected = image
    if selected is None:
        raise ValueError("No actual system readback matches the independently reviewed base")
    return selected


def prepare(
    platform: bytes,
    config: Path,
    admission_path: Path,
    admission_sha256: str,
    backup: Path,
    output: Path,
    *,
    inspection_result: bytes | None = None,
) -> dict[str, object]:
    """Reconstruct and validate locally, then select the existing updater preparation flow."""
    from firmware.build_image import build
    from tools.bundle_platform import verify_archive

    if not 0 < len(platform) <= MAX_PLATFORM_BYTES:
        raise ValueError("Select one bounded public platform package")
    if output.exists():
        raise FileExistsError("Installation files already exist; choose a new output directory")
    document, _, bindings, _, selected = reviewed_selection(
        config, admission_path, admission_sha256
    )
    if selected.get("operation") != "inspect-system-replicas":
        raise ValueError("Local installation preparation requires its independent read admission")
    revision = int_value(selected.get("revision"))
    original_present = (backup / "original.sb").exists()
    if original_present:
        original = original_input(backup, revision)
    elif inspection_result is not None:
        original = saved_base(
            inspection_result,
            bindings,
            revision,
            expected_sha256=load_profile(revision)["original_sb_sha256"],
            connection_binding=str_value(selected.get("connection_binding", "fixed")),
        )
        if not check(original, revision=revision)["exact_original_image"]:
            raise ValueError("Saved system read is not the exact original firmware")
    else:
        raise ValueError("Select the retained original system file or its saved system read")
    base = original
    if sha(base) != bindings["base_sha256"]:
        if inspection_result is not None:
            base = saved_base(
                inspection_result,
                bindings,
                revision,
                connection_binding=str_value(selected.get("connection_binding", "fixed")),
            )
        else:
            base = bounded_file(Path(str_value(document.get("base_image"))), MAX_SPAN)
            if sha(base) != bindings["base_sha256"]:
                raise ValueError("Select the saved system readback matching this update")
            check(base, revision=revision)
    with tempfile.TemporaryDirectory(prefix="aspex-platform-install-") as temporary:
        work = Path(temporary)
        archive_path = work / "platform.zip"
        archive_path.write_bytes(platform)
        with zipfile.ZipFile(io.BytesIO(platform)) as archive:
            entries = archive.infolist()
            if len(entries) > 10000 or sum(item.file_size for item in entries) > MAX_UNPACKED_BYTES:
                raise ValueError("Public platform extraction exceeds its bounded size")
        verified_platform = verify_archive(archive_path)
        with zipfile.ZipFile(archive_path) as archive:
            prefix = archive.namelist()[0].split("/", 1)[0] + "/"
            receipt = decode_object(archive.read(prefix + "build.json"))
            if object_value(receipt.get("runtime")).get("firmware_revision") != revision:
                raise ValueError("Public platform and original backup revisions differ")
            bootstrap = validate_recipe(lambda name: archive.read(prefix + name))
            if bootstrap.get("stock_revision") != revision:
                raise ValueError("Platform reconstruction Bootstrap revision differs")
            bootstrap_raw = archive.read(prefix + RECIPE_BOOTSTRAP)
            proof_path = document.get("image_receipt")
            if isinstance(proof_path, str) and Path(proof_path).is_file():
                candidate_raw = bounded_file(Path(proof_path), MAX_SPAN)
            else:
                try:
                    candidate_raw = archive.read(prefix + RECIPE_CANDIDATE)
                except KeyError as error:
                    raise ValueError(
                        "The selected package is missing its reviewed installation proof"
                    ) from error
            candidate = decode_object(candidate_raw)
            if (
                candidate.get("schema")
                not in (
                    "aspex.runtime.stock-image.v1",
                    "aspex.runtime.qualified-image.v1",
                )
                or candidate.get("candidate_sha256") != bindings["target_sha256"]
            ):
                raise ValueError(
                    "An independently selected ordinary Runtime target proof is required"
                )
            source = work / "source"
            for name, expected in object_value(bootstrap.get("sources")).items():
                raw = archive.read(prefix + RECIPE_SOURCE + name)
                # TargetProof also reopens the frozen Manager's maintained source closure.
                if sha(raw) != expected or raw != bounded_file(ROOT / name, 8 * 1024 * 1024):
                    raise ValueError("Manager and platform Bootstrap sources differ: " + name)
                source_path = source / name
                source_path.parent.mkdir(parents=True, exist_ok=True)
                source_path.write_bytes(raw)
            build_dir = work / "bootstrap"
            build_dir.mkdir()
            for local, member in (
                ("addon.bin", "bootstrap/addon.bin"),
                ("addon.elf", "bootstrap/addon.elf"),
                ("build.json", RECIPE_BOOTSTRAP),
                ("recovery-runtime.axrt", "runtime/aspex-runtime.axrt"),
                ("recovery-runtime-build.json", RECIPE_RUNTIME),
            ):
                (build_dir / local).write_bytes(archive.read(prefix + member))
        original_path = work / "original.sb"
        original_path.write_bytes(original)
        rebuilt = work / "rebuilt"
        layout = candidate.get("image_layout")
        if layout not in ("preserved-original-gap", "expanded-paged-image"):
            raise ValueError("The reviewed Runtime image layout is missing")
        report = build(
            original_path,
            build_dir,
            rebuilt,
            source_root=source,
            layout="preserve" if layout == "preserved-original-gap" else "expand",
        )
        target = bounded_file(rebuilt / f"aspex-runtime-rev{revision}.sb", MAX_SPAN)
        if (
            report["candidate_sha256"] != bindings["target_sha256"]
            or sha(target) != bindings["target_sha256"]
        ):
            raise ValueError("Reconstructed Runtime differs from the independently reviewed target")
        proof = TargetProof(candidate_raw, bootstrap_raw)
        review = bindings.get("predeployment_review_sha256")
        validate_target_proof(
            target,
            check(target, revision=revision),
            proof,
            base=base,
            context="windows",
            predeployment_review_sha256=review,
        )
        # Recheck the supplied independent selection after local reconstruction.
        if reviewed_selection(config, admission_path, admission_sha256)[0] != document:
            raise ValueError("Independent installation selection changed during preparation")
        if original_present:
            if original_input(backup, revision) != original:
                raise ValueError("The original backup changed during local image preparation")
        else:
            # Add only the verified stock SB, without replacing or changing raw backup/receipts.
            # Existing NTFS ownership supplies no-reparse, no-overwrite and reopened durability.
            from tools.windows_transaction_directory import WindowsDirectory

            with WindowsDirectory(backup, create=False) as retained:
                retained.publish("original.sb", original)
        output.mkdir(parents=True, exist_ok=False)
        members = {
            "base.sb": base,
            "target.sb": target,
            "candidate.json": candidate_raw,
            "bootstrap-build.json": bootstrap_raw,
        }
        for name, raw in members.items():
            (output / name).write_bytes(raw)
        prepared = {
            **document,
            "base_image": str((output / "base.sb").resolve()),
            "target_image": str((output / "target.sb").resolve()),
            "image_receipt": str((output / "candidate.json").resolve()),
            "bootstrap_receipt": str((output / "bootstrap-build.json").resolve()),
        }
        prepared_path = output / "deployment.json"
        prepared_path.write_bytes(canonical(prepared))
        for name, raw in members.items():
            if bounded_file(output / name, MAX_SPAN) != raw:
                raise OSError("Reopened installation file differs")
        if decode_object(prepared_path.read_bytes()) != prepared:
            raise OSError("Reopened installation configuration differs")
    return {
        "output": str(output.resolve()),
        "platform": verified_platform,
        "candidate_sha256": digest_string(bindings["target_sha256"]),
        "revision": revision,
        "deployment_inputs": {
            "config": str(prepared_path.resolve()),
            "admission": str(admission_path.resolve()),
            "admission_sha256": admission_sha256,
            "backup": str(backup.resolve()),
        },
        "device_opened": False,
        "device_writes_performed": False,
        "compiler_executed": False,
        "review_generated": False,
        "next_step": "Installation files match the reviewed image. Choose Check and prepare installation to read the device and save the operation.",
    }
