"""Local selection and reconstruction of an independently reviewed uninstall program."""

from __future__ import annotations

import io
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from aspex_manager.recovery import bounded_file
from tools.json_data import decode_object, object_value, str_value
from tools.model_deploy_journal import MAX_SPAN, TargetProof, canonical, sha, validate_target_proof
from tools.platform_finalizer import PROGRAM, members, validate
from tools.windows_backup import digest_string
from tools.windows_deploy_admission import CONNECTION_BINDINGS
from tools.windows_updater import Endpoint


@dataclass(frozen=True)
class Program:
    path: Path
    review_sha256: str
    program_sha256: str
    facts: dict[str, object]

    @property
    def component(self) -> Path:
        return self.path.parent / "component"

    @property
    def template(self) -> Path:
        return self.path.parent / "template"


def select(path: Path, review_sha256: str) -> Program:
    expected = digest_string(review_sha256)

    def read(name: str) -> bytes:
        member = path if name == PROGRAM else path.parent / name.removeprefix("finalizer/")
        return bounded_file(member, 8 * 1024 * 1024)

    facts = validate(read, expected)
    return Program(path, expected, sha(read(PROGRAM)), facts)


def import_platform(raw: bytes, anchor: Program, output: Path) -> Program:
    from aspex_manager.platform_install import MAX_PLATFORM_BYTES, MAX_UNPACKED_BYTES
    from tools.bundle_platform import verify_archive

    if not 0 < len(raw) <= MAX_PLATFORM_BYTES or output.exists():
        raise ValueError("Select a bounded platform package and a new local destination")
    with tempfile.TemporaryDirectory(prefix="aspex-uninstall-program-") as temporary:
        path = Path(temporary) / "platform.zip"
        path.write_bytes(raw)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            rows = archive.infolist()
            if len(rows) > 10000 or sum(row.file_size for row in rows) > MAX_UNPACKED_BYTES:
                raise ValueError("Public platform extraction exceeds its bounded size")
        verify_archive(path)
        with zipfile.ZipFile(path) as archive:
            prefix = archive.namelist()[0].split("/", 1)[0] + "/"

            def read(name: str) -> bytes:
                try:
                    return archive.read(prefix + name)
                except KeyError as error:
                    raise ValueError(
                        "The platform has no complete reviewed uninstall program"
                    ) from error

            validate(read, anchor.review_sha256)
            selected = {name: read(name) for name in members(read)}
        output.mkdir(parents=True, exist_ok=False)
        for name, data in selected.items():
            destination = output / name.removeprefix("finalizer/")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(data)
    return select(output / "program-qualification.json", anchor.review_sha256)


def build(
    program: Program, original: Path, admission: Path, base: bytes, output: Path
) -> dict[str, object]:
    """Prepare files only; the updater still requires its own exact read/write admission."""
    from finalizer.template_qualification import build_image
    from firmware.compatibility import check

    if select(program.path, program.review_sha256) != program:
        raise ValueError("The independently reviewed uninstall program changed")
    result = build_image(
        original,
        program.component,
        program.template,
        admission,
        program.path,
        program.review_sha256,
        output,
    )
    target = bounded_file(output / "finalizer.sb", MAX_SPAN)
    proof = TargetProof(
        bounded_file(output / "candidate.json", 1024 * 1024),
        bounded_file(output / "admission.bin", 196608),
    )
    validate_target_proof(
        target,
        check(target),
        proof,
        base=base,
        context="windows",
        predeployment_review_sha256=program.review_sha256,
    )
    if select(program.path, program.review_sha256) != program:
        raise ValueError("The uninstall program changed during local reconstruction")
    return result


def deployment_config(
    source: Path,
    base: Path,
    image: Path,
    archive: Path,
    expected_port: str | None,
    program: Program,
    output: Path,
    *,
    connection_binding: str | None = None,
) -> dict[str, object]:
    """Project actual files into the existing config; this creates no admission."""
    from finalizer.admission import MAX_PACKAGE, parse

    document = decode_object(bounded_file(source, 65536))
    if document.get("schema") != "aspex.windows.deployment-input.v1":
        raise ValueError("Select the saved updater configuration for this calculator")
    mode = document.get("connection_binding", "fixed")
    if connection_binding is None:
        connection_binding = str_value(mode)
    if mode not in ("fixed", "current-loader-connection") or connection_binding not in (
        "fixed",
        "current-loader-connection",
    ):
        raise ValueError("Unknown uninstall connection binding")
    endpoint = None
    if mode == "fixed":
        device = object_value(document.get("endpoint"))
        endpoint = Endpoint(
            *(str_value(device[key]) for key in ("path", "instance_sha256", "port_sha256"))
        )
        endpoint.validate()
    elif "endpoint" in document:
        raise ValueError("Current updater configuration cannot preselect an endpoint")
    bindings = {
        key: str_value(value) for key, value in object_value(document.get("bindings")).items()
    }
    if mode == "current-loader-connection" and CONNECTION_BINDINGS & bindings.keys():
        raise ValueError("Current updater configuration contains old session bindings")
    if connection_binding == "fixed":
        if (
            endpoint is None
            or endpoint.port_sha256 != expected_port
            or bindings.get("physical_port_sha256") != expected_port
        ):
            raise ValueError("Uninstall configuration selects another fixed connection")
    else:
        document.pop("endpoint", None)
        for key in CONNECTION_BINDINGS:
            bindings.pop(key, None)
        document["connection_binding"] = connection_binding
    admission = parse(bounded_file(image / "admission.bin", MAX_PACKAGE))
    from migration.removal_protocol import Binding

    archive_hash = admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
    if (
        bindings.get("physical_profile_sha256") != program.facts["physical_profile_sha256"]
        or sha(bounded_file(archive / "receipt.json", 1024 * 1024)) != archive_hash
    ):
        raise ValueError("Uninstall configuration selects different device, profile or backup")
    bindings.update(
        base_sha256=sha(bounded_file(base, MAX_SPAN)),
        target_sha256=sha(bounded_file(image / "finalizer.sb", MAX_SPAN)),
        finalizer_admission_sha256=admission.sha256,
        user_archive_receipt_sha256=archive_hash,
        predeployment_review_sha256=program.review_sha256,
    )
    prepared = {
        **document,
        "bindings": bindings,
        "base_image": str(base.resolve()),
        "target_image": str((image / "finalizer.sb").resolve()),
        "image_receipt": str((image / "candidate.json").resolve()),
        "bootstrap_receipt": str((image / "admission.bin").resolve()),
        "user_archive": str(archive.resolve()),
    }
    raw = canonical(prepared)
    with output.open("xb") as stream:
        stream.write(raw)
    if bounded_file(output, 65536) != raw:
        raise OSError("Reopened uninstall configuration differs")
    return prepared
