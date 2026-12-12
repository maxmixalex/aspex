"""Append-only intent journal with separate model and admitted Windows contexts.

A Windows record does not authorize transport by itself: the physical adapter
requires an independent exact-device/job/backup admission. Both contexts derive
only one C123 extent at a time. Exact-stock removal additionally requires the
complete immutable terminal USB proof; a normal Bootstrap receipt cannot do it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import struct
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING, Literal, Protocol, Self, TypedDict, cast

from firmware.delta_image import SECTOR_BYTES, plan, ranges
from firmware.layout import image_layout
from tools.json_data import decode_object, int_value, object_value, str_value

if TYPE_CHECKING:
    from firmware.compatibility import FirmwareIdentity
    from firmware.sb_gate import GateReport
    from tools.usb_updater import ScsiEvent

TAGS = (0x70, 0x60, 0x50)
MAX_SPAN = 32 * 1024 * 1024
ZERO_HASH = "0" * 64
ROOT = Path(__file__).resolve().parents[1]
HVMI_BASE, BOOTSTRAP_VA, MAX_PAGE_END = 0xE8000, 0x6B85B0, 0x700000


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: object) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


Context = Literal["model", "windows"]


class NativeCompletion(TypedDict):
    completion: Literal["windows-scsi-pass-through"]
    transferred: int
    status: int


class Transport(Protocol):
    last_response: bytes
    log: dict[str, object]
    compact: bool
    delay: float

    def scsi(
        self,
        cdb: bytes,
        length: int = 0,
        data: bytes | None = None,
        timeout: float = 3,
        allow_failure: bool = False,
    ) -> ScsiEvent | NativeCompletion: ...

    def save(self, *, force: bool = False) -> None: ...


class JournalDirectory(Protocol):
    """Immutable byte store; its native backend owns paths, locks and durability."""

    def read(self, name: str) -> bytes: ...
    def publish(self, name: str, data: bytes) -> None: ...
    def names(self) -> tuple[str, ...]: ...
    def close(self) -> None: ...


class Directory:
    """No-follow directory access with a process-wide exclusive advisory lock.

    Publication uses link(), not rename/replace: an existing generation can
    never be overwritten. Leftover temporary files grant no write permission.
    """

    fd: int
    lock: int

    def __init__(self, path: Path, *, create: bool) -> None:
        if sys.platform == "win32":
            raise OSError("Use the explicit Windows journal directory backend")
        import fcntl

        self.fd = -1
        self.lock = -1
        absolute = path.absolute()
        if ".." in absolute.parts or absolute == Path("/"):
            raise ValueError("Journal needs a non-root path without parent traversal")
        parent = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for part in absolute.parts[1:-1]:
                next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                os.close(parent)
                parent = next_fd
            if create:
                os.mkdir(absolute.name, mode=0o700, dir_fd=parent)
                os.fsync(parent)
            self.fd = os.open(
                absolute.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
            )
            info = os.fstat(self.fd)
            if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
                raise ValueError("Journal directory must be owned by this user and private (0700)")
            self.lock = os.open(
                ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600, dir_fd=self.fd
            )
            info = os.fstat(self.lock)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) & 0o077
                or info.st_nlink != 1
            ):
                raise ValueError("Unsafe journal lock")
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.fsync(self.fd)
        except BaseException:
            self.close()
            raise
        finally:
            os.close(parent)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        if self.lock >= 0:
            os.close(self.lock)
            self.lock = -1
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def names(self) -> tuple[str, ...]:
        return tuple(os.listdir(self.fd))  # noqa: PTH208 -- retained directory fd

    def read(self, name: str) -> bytes:
        if sys.platform == "win32":
            raise OSError("POSIX directory cannot be used on Windows")
        if not re.fullmatch(r"[a-z0-9.-]+", name):
            raise ValueError("Unsafe journal filename")
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.fd)
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) & 0o077
                or info.st_size > MAX_SPAN
            ):
                raise ValueError("Unsafe or oversized journal file")
            with os.fdopen(fd, "rb", closefd=False) as stream:
                result = stream.read(MAX_SPAN + 1)
            if len(result) != info.st_size:
                raise ValueError("Journal file changed while reading")
            return result
        finally:
            os.close(fd)

    def publish(self, name: str, data: bytes) -> None:
        if sys.platform == "win32":
            raise OSError("POSIX directory cannot be used on Windows")
        if not re.fullmatch(r"[a-z0-9.-]+", name) or len(data) > MAX_SPAN:
            raise ValueError("Unsafe journal publication")
        temporary = ".tmp-" + uuid.uuid4().hex
        fd = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
            0o600,
            dir_fd=self.fd,
        )
        try:
            with os.fdopen(fd, "wb", closefd=False) as stream:
                stream.write(data)
                stream.flush()
                os.fsync(fd)
            os.link(temporary, name, src_dir_fd=self.fd, dst_dir_fd=self.fd, follow_symlinks=False)
            os.fsync(self.fd)
            os.unlink(temporary, dir_fd=self.fd)
            os.fsync(self.fd)
            if self.read(name) != data:
                raise ValueError("Published journal record differs from durable intent")
        finally:
            os.close(fd)


@dataclass(frozen=True)
class Batch:
    tag: int
    drive: int
    start: int
    count: int

    def record(self) -> dict[str, int]:
        return {"tag": self.tag, "drive": self.drive, "start": self.start, "count": self.count}


@dataclass(frozen=True)
class TargetProof:
    # For a normal installation these are the image and Bootstrap receipts.
    # For exact-stock restoration they hold the derived target receipt and
    # complete terminal evidence; their fixed journal names remain compatible.
    image_receipt: bytes
    bootstrap_receipt: bytes

    def hashes(self) -> dict[str, str]:
        return {
            "image_receipt_sha256": sha(self.image_receipt),
            "bootstrap_receipt_sha256": sha(self.bootstrap_receipt),
        }


def validate_target_proof(
    target: bytes,
    identity: FirmwareIdentity,
    proof: TargetProof,
    *,
    base: bytes | None = None,
    context: Context = "model",
    predeployment_review_sha256: str | None = None,
) -> int | None:
    """Recognize the retained Bootstrap build family, not arbitrary code semantics."""
    from firmware.compatibility import load_profile, profile_path
    from firmware.sb_gate import inspect

    if identity["exact_original_image"]:
        from tools.stock_restore import validate

        if base is None:
            raise ValueError("Exact-stock restoration requires its immutable terminal image")
        restored = validate(
            base,
            target,
            proof.image_receipt,
            proof.bootstrap_receipt,
            context=context,
            predeployment_review_sha256=predeployment_review_sha256,
        )
        if (
            restored["revision"] != identity["revision"]
            or restored["profile_sha256"] != identity["profile_sha256"]
        ):
            raise ValueError("Stock-restoration firmware binding differs")
        return int_value(restored["span_bytes"])
    if max(len(proof.image_receipt), len(proof.bootstrap_receipt)) > MAX_SPAN:
        raise ValueError("Oversized target build receipts")
    image = decode_object(proof.image_receipt)
    qualified_runtime: dict[str, object] | None = None
    if image.get("schema") == "aspex.runtime.qualified-image.v1":
        from firmware.qualify_runtime import preserved_model

        if context != "windows" or predeployment_review_sha256 is None:
            raise ValueError("Qualified Runtime targets require an independent Windows review")
        qualified_runtime = image
        image = decode_object(preserved_model(image))
    revision = int_value(identity.get("revision"), "Firmware revision")
    profile = load_profile(revision)
    binding = image_layout(revision)
    expected_profile_sha = sha(profile_path(revision).read_bytes())
    if identity["profile_sha256"] != expected_profile_sha:
        raise ValueError("Target firmware profile differs from its declared revision")
    if image.get("schema") == "aspex.finalizer.native-image.v1":
        from finalizer.qualification import verify_image_bytes

        if context != "windows" or predeployment_review_sha256 is None:
            raise ValueError("Qualified finalizer targets require a Windows predeployment review")
        admission = verify_image_bytes(
            target,
            image,
            proof.bootstrap_receipt,
            physical=True,
            predeployment_review_sha256=predeployment_review_sha256,
        )
        if admission.code["firmware_revision"] != revision or identity["image_sha256"] != sha(
            target
        ):
            raise ValueError("Finalizer target differs from its actual firmware profile")
        if object_value(image["qualification"]).get("schema") == (
            "aspex.finalizer.template-instance-qualification.v1"
        ):
            from finalizer.template_qualification import validate_previous

            if base is None:
                raise ValueError("Finalizer requires its exact prior image")
            validate_previous(base, image, admission, predeployment_review_sha256)
            return None
        expected_base = admission.installed_sha256
        if admission.control_proof is not None:
            preserved = object_value(image["qualification"])
            evidence = decode_object(bytes.fromhex(str_value(preserved["model_receipt_hex"])))
            expected_base = str_value(
                object_value(object_value(evidence["evidence"])["precontrol_image"])["sha256"]
            )
        if base is None or sha(base) != expected_base:
            raise ValueError("Finalizer target does not continue its exact admitted prior image")
        return None
    bootstrap = decode_object(proof.bootstrap_receipt)
    if context == "windows" and revision == 17818 and qualified_runtime is None:
        raise ValueError("Rev17818 model Runtime needs its separate reviewed qualification")
    variants = identity["verified_integration_variants"]
    expected_roles = {item["role"] for item in profile["integration_patches"]}
    if (
        not expected_roles
        or len(variants) != len(expected_roles)
        or {item["role"] for item in variants} != expected_roles
        or any(item["variant"] != "aspex" for item in variants)
    ):
        raise ValueError("Target lacks the complete recognized Aspex integration variants")
    if (
        image.get("schema") != "aspex.runtime.stock-image.v1"
        or image.get("status") != "built-and-verified"
        or image.get("stock_revision") != revision
        or image.get("candidate_sha256") != sha(target)
        or image.get("original_sha256") != profile["original_sb_sha256"]
        or image.get("build_receipt_sha256") != sha(proof.bootstrap_receipt)
        or image.get("candidate_compatibility") != identity
        or image.get("compatibility_profile_sha256") != identity["profile_sha256"]
        or bootstrap.get("schema") != "aspex.bootstrap.build.v1"
        or bootstrap.get("stock_revision") != revision
        or bootstrap.get("compatibility_profile_sha256") != expected_profile_sha
        or bootstrap.get("runtime_linked") is not False
        or bootstrap.get("applications_linked") != []
        or bootstrap.get("original_firmware_sha256") != profile["original_sb_sha256"]
    ):
        raise ValueError("Target is not bound to recognized Bootstrap and image build receipts")
    for field, relative in (
        ("builder_sha256", "firmware/build_image.py"),
        ("gate_sha256", "firmware/sb_gate.py"),
        ("host_load_resolver_sha256", "firmware/host_load.py"),
        ("compatibility_checker_sha256", "firmware/compatibility.py"),
    ):
        if image.get(field) != sha((ROOT / relative).read_bytes()):
            raise ValueError("Target image builder/parser source differs from its receipt")
    sources = object_value(bootstrap.get("sources"), "Bootstrap sources")
    required = {
        "bootstrap/build.py",
        "bootstrap/src/gateway.c",
        "bootstrap/src/runtime.c",
        "bootstrap/src/startup.S",
        "integration/entry.S",
        "integration/layout.ld",
        "catalog/tools/build_hooks.py",
    }
    if not required <= sources.keys():
        raise ValueError("Incomplete recognized Bootstrap source receipt")
    for relative, expected in sources.items():
        path = ROOT / relative
        if (
            Path(relative).is_absolute()
            or ".." in Path(relative).parts
            or not path.resolve().is_relative_to(ROOT.resolve())
            or sha(path.read_bytes()) != expected
        ):
            raise ValueError("Bootstrap build source differs from its frozen receipt")
    size = int_value(bootstrap.get("binary_bytes"), "Bootstrap byte length")
    end = binding.addon_address + size
    if (
        not binding.addon_address < end <= binding.maximum_page_end
        or image.get("appended_va") != binding.addon_address
        or image.get("addon_bytes") != size
        or image.get("addon_end") != end
        or image.get("addon_sha256") != bootstrap.get("binary_sha256")
    ):
        raise ValueError("Invalid exact Bootstrap append range")
    gate: GateReport = {}
    sections = inspect(target, gate)
    hvmi = sections["hvmi"]
    addon = hvmi[binding.addon_address - binding.hvmi_base : end - binding.hvmi_base]
    if len(addon) != size or sha(addon) != bootstrap.get("binary_sha256"):
        raise ValueError("Target Bootstrap bytes differ from the retained build receipt")
    entries = object_value(bootstrap.get("entry_points"), "Bootstrap entry points")
    for name, va, prefix in (
        ("aspex_identifier_entry", binding.identifier_entry, bytes.fromhex("004b1847")),
        ("aspex_rebind_entry", binding.rebind_entry, bytes.fromhex("014b1847c046")),
    ):
        entry = int_value(entries.get(name), name)
        if entry % 4 or not binding.addon_address <= entry < end:
            raise ValueError("Bootstrap veneer does not name an in-range ARM entry")
        wanted = prefix + struct.pack("<I", entry)
        if hvmi[va - binding.hvmi_base : va - binding.hvmi_base + len(wanted)] != wanted:
            raise ValueError("Target does not contain the exact recognized Bootstrap veneers")
    if qualified_runtime is not None:
        from firmware.qualify_runtime import validate_candidate

        if predeployment_review_sha256 is None:
            raise ValueError("Runtime review was not independently selected")
        validate_candidate(
            target, qualified_runtime, proof.bootstrap_receipt, predeployment_review_sha256
        )
    return None


def finalizer_installation(proof: TargetProof) -> dict[str, str] | None:
    """Derive archive/admission bindings after the exact target has been verified."""
    if decode_object(proof.image_receipt).get("schema") != "aspex.finalizer.native-image.v1":
        return None
    from finalizer.admission import parse
    from migration.removal_protocol import Binding

    admission = parse(proof.bootstrap_receipt)
    return {
        "finalizer_admission_sha256": admission.sha256,
        "user_archive_receipt_sha256": admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex(),
    }


@dataclass(frozen=True)
class BoundJob:
    data: bytes
    table: bytes
    before: dict[int, bytes]
    desired: bytes
    target: bytes
    drives: dict[int, int]
    batches: tuple[Batch, ...]
    context: Context = "model"

    @property
    def digest(self) -> str:
        return sha(self.data)


def geometry(table: bytes, span: int) -> dict[int, int]:
    count = int.from_bytes(table[:2], "big")
    if not 0 < count <= 8 or len(table) != 2 + count * 11:
        raise ValueError("Invalid complete logical-drive table")
    entries = [struct.unpack_from(">BBBQ", table, 2 + i * 11) for i in range(count)]
    if len({entry[0] for entry in entries}) != count:
        raise ValueError("Duplicate drive number in logical-drive table")
    drives: dict[int, int] = {}
    for tag in TAGS:
        matches = [entry for entry in entries if entry[2] == tag]
        if len(matches) != 1 or matches[0][1] != 1 or matches[0][3] < span:
            raise ValueError(f"Invalid original system-drive geometry for tag {tag:x}")
        drives[tag] = matches[0][0]
    return drives


def bind_job(
    base: bytes,
    target: bytes,
    table: bytes,
    before: dict[int, bytes],
    bindings: dict[str, str],
    seed: dict[str, str],
    proof: TargetProof,
    *,
    context: Context = "model",
) -> BoundJob:
    """Derive every range from immutable bytes; never accept a supplied plan."""
    if context not in ("model", "windows"):
        raise ValueError("Unknown journal backend context")
    if (
        context == "windows"
        and not {
            "device_instance_sha256",
            "physical_port_sha256",
            "storage_identity_sha256",
            "backup_receipt_sha256",
            "backup_raw_sha256",
            "physical_profile_sha256",
            "transport_source_sha256",
        }
        <= bindings.keys()
    ):
        raise ValueError("Incomplete Windows identity and backup bindings")
    proposed = plan(base, target)
    if proposed["target"]["exact_original_image"]:
        from tools.stock_restore import PROOF_SCHEMA

        if decode_object(proof.image_receipt).get("schema") != PROOF_SCHEMA:
            raise ValueError("Exact-stock targets require the separate terminal restoration proof")
    restored_span = validate_target_proof(
        target,
        proposed["target"],
        proof,
        base=base,
        context=context,
        predeployment_review_sha256=bindings.get("predeployment_review_sha256"),
    )
    if base[20:28] != target[20:28] or base[32:96] != target[32:96]:
        raise ValueError("Different SB header policy")
    span = (
        restored_span
        or ((max(len(base), len(target)) + SECTOR_BYTES - 1) // SECTOR_BYTES) * SECTOR_BYTES
    )
    if not 0 < span <= MAX_SPAN:
        raise ValueError("Journal V1 supports system spans up to 32 MiB")
    for group in (bindings, seed):
        if not group or any(not re.fullmatch(r"[0-9a-f]{64}", value) for value in group.values()):
            raise ValueError("Frozen identities must be nonempty SHA256 mappings")
    drives = geometry(table, span)
    if set(before) != set(TAGS):
        raise ValueError("All three exact replica preimages are required")
    desired = target.ljust(span, b"\xff")
    batches: list[Batch] = []
    replicas: list[dict[str, object]] = []
    for tag in TAGS:
        observed = before[tag]
        if len(observed) != span or observed[: len(base)] != base:
            raise ValueError(f"Exact base preflight failed in tag {tag:x}")
        changed = [
            i
            for i in range(span // SECTOR_BYTES)
            if observed[i * SECTOR_BYTES : (i + 1) * SECTOR_BYTES]
            != desired[i * SECTOR_BYTES : (i + 1) * SECTOR_BYTES]
        ]
        batches.extend(
            Batch(tag, drives[tag], r["start"], r["count"]) for r in ranges(changed, maximum=4)
        )
        replicas.append(
            {
                "tag": tag,
                "drive": drives[tag],
                "before_sha256": sha(observed),
                "tail_sha256": sha(observed[len(base) :]),
                "changed_sectors": changed,
            }
        )
    record = {
        "schema": f"aspex-{context}-sector-journal-v1",
        "base_sha256": sha(base),
        "target_sha256": sha(target),
        "span_bytes": span,
        "sector_bytes": SECTOR_BYTES,
        "logical_table_hex": table.hex(),
        "replicas": replicas,
        "batches": [batch.record() for batch in batches],
        "offline_plan": proposed,
        "bindings": bindings,
        ("initial_seed" if context == "model" else "initial_backup"): seed,
        "target_proof": proof.hashes(),
        "physical_device_write": context == "windows",
        "user_data_drive_writes": False,
    }
    if context == "windows":
        record["requires_independent_physical_admission"] = True
        finalizer = finalizer_installation(proof)
        if finalizer is not None:
            if any(bindings.get(key) != value for key, value in finalizer.items()):
                raise ValueError(
                    "Finalizer admission and complete archive require independent bindings"
                )
            record["finalizer_installation"] = finalizer
    if restored_span is not None:
        record["stock_restoration"] = decode_object(proof.image_receipt)
    return BoundJob(
        canonical(record), table, before, desired, target, drives, tuple(batches), context
    )


@dataclass(frozen=True)
class State:
    generation: int = -1
    cursor: int = 0
    pending: bool = False
    complete: bool = False
    digest: str = ZERO_HASH


class Journal:
    def __init__(self, directory: JournalDirectory, job: BoundJob) -> None:
        self.directory = directory
        self.job = job
        self.state = State()

    @classmethod
    def create(
        cls,
        directory: JournalDirectory,
        base: bytes,
        target: bytes,
        table: bytes,
        before: dict[int, bytes],
        bindings: dict[str, str],
        seed: dict[str, str],
        proof: TargetProof,
        *,
        context: Context = "model",
    ) -> Journal:
        job = bind_job(base, target, table, before, bindings, seed, proof, context=context)
        result = cls(directory, job)
        directory.publish("base.bin", base)
        directory.publish("target.bin", target)
        directory.publish("target-image-receipt.json", proof.image_receipt)
        directory.publish("target-bootstrap-receipt.json", proof.bootstrap_receipt)
        for tag in TAGS:
            directory.publish(f"before-{tag:x}.bin", before[tag])
        directory.publish("job.json", job.data)
        result.append("start")
        return result

    @classmethod
    def load(
        cls,
        directory: JournalDirectory,
        base: bytes,
        target: bytes,
        bindings: dict[str, str],
        expected_sha256: str,
        *,
        context: Context = "model",
    ) -> Journal:
        data = directory.read("job.json")
        if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256) or sha(data) != expected_sha256:
            raise ValueError("Journal job SHA256 differs from the explicit resume identity")
        document = decode_object(data)
        seed_value = document.get("initial_seed" if context == "model" else "initial_backup")
        if not isinstance(seed_value, dict):
            raise TypeError("Invalid initial seed identity")
        seed = {str_value(k): str_value(v) for k, v in seed_value.items()}
        table = bytes.fromhex(str_value(document.get("logical_table_hex")))
        if directory.read("base.bin") != base or directory.read("target.bin") != target:
            raise ValueError("Resume base or target differs from immutable journal bytes")
        before = {tag: directory.read(f"before-{tag:x}.bin") for tag in TAGS}
        proof = TargetProof(
            directory.read("target-image-receipt.json"),
            directory.read("target-bootstrap-receipt.json"),
        )
        job = bind_job(base, target, table, before, bindings, seed, proof, context=context)
        if job.data != data:
            raise ValueError("Journal arithmetic, identities or replica preimages changed")
        result = cls(directory, job)
        names = set(directory.names())
        fixed = {
            ".lock",
            "job.json",
            "base.bin",
            "target.bin",
            "target-image-receipt.json",
            "target-bootstrap-receipt.json",
        } | {f"before-{tag:x}.bin" for tag in TAGS}
        records = sorted(name for name in names if re.fullmatch(r"state-[0-9]{8}\.json", name))
        extras = names - fixed - set(records)
        if any(not re.fullmatch(r"\.tmp-[0-9a-f]{32}", name) for name in extras):
            raise ValueError("Unexpected journal entry")
        if not records or len(records) > 2 * len(job.batches) + 2:
            raise ValueError("Missing or excessive journal generations")
        for generation, name in enumerate(records):
            if name != f"state-{generation:08d}.json":
                raise ValueError("Non-contiguous journal generations")
            raw = directory.read(name)
            action = str_value(decode_object(raw).get("action"))
            wanted, next_state = result.transition(action)
            if raw != wanted:
                raise ValueError("Invalid journal chain or derived batch")
            result.state = next_state
        return result

    def transition(self, action: str) -> tuple[bytes, State]:
        old = self.state
        if old.generation == -1 and action != "start":
            raise ValueError("The first journal generation must start the job")
        cursor, pending, complete = old.cursor, old.pending, old.complete
        if action == "start" and old.generation == -1:
            pass
        elif action == "intent" and old.generation >= 0 and not pending and not complete:
            if cursor >= len(self.job.batches):
                raise ValueError("No remaining derived batch")
            pending = True
        elif action == "verified" and pending and not complete:
            cursor += 1
            pending = False
        elif (
            action == "complete"
            and not pending
            and not complete
            and cursor == len(self.job.batches)
        ):
            complete = True
        else:
            raise ValueError("Invalid journal state transition")
        record = {
            "schema": f"aspex-{self.job.context}-sector-state-v1",
            "generation": old.generation + 1,
            "job_sha256": self.job.digest,
            "previous_sha256": old.digest,
            "action": action,
            "cursor": cursor,
            "pending": pending,
            "complete": complete,
            "batch": self.job.batches[cursor].record() if pending else None,
        }
        data = canonical(record)
        return data, State(old.generation + 1, cursor, pending, complete, sha(data))

    def append(self, action: str) -> None:
        data, state = self.transition(action)
        self.directory.publish(f"state-{state.generation:08d}.json", data)
        self.state = state


def command(host: Transport, cdb: bytes, length: int, data: bytes | None = None) -> bytes:
    event = host.scsi(cdb, length, data=data)
    if "completion" in event:
        native = cast(NativeCompletion, event)
        if (
            native.get("completion") != "windows-scsi-pass-through"
            or type(native.get("status")) is not int
            or native["status"] != 0
            or type(native.get("transferred")) is not int
            or native["transferred"] != length
        ):
            raise RuntimeError("Incomplete Windows updater command")
    else:
        csw = event.get("csw")
        if csw is None or csw["residue"] != 0 or csw["status"] != 0:
            raise RuntimeError("Incomplete original updater command")
    if data is None and len(host.last_response) != length:
        raise RuntimeError("Incomplete original updater response")
    return host.last_response


def read_extent(host: Transport, drive: int, start: int, count: int) -> bytes:
    data = bytearray()
    for offset in range(start, start + count, 4):
        take = min(4, start + count - offset)
        cdb = bytes([0xC0, 0x13, drive]) + struct.pack(">QI", offset, take) + b"\0"
        data.extend(command(host, cdb, take * SECTOR_BYTES))
    return bytes(data)


def _inventory_geometry(
    host: Transport, span: int, *, expected_table: bytes | None = None
) -> tuple[bytes, dict[int, int]]:
    if not 0 < span <= MAX_SPAN or span % SECTOR_BYTES:
        raise ValueError("Unsupported journal span")
    count = int.from_bytes(command(host, bytes.fromhex("c00500").ljust(16, b"\0"), 2), "big")
    if not 0 < count <= 8:
        raise ValueError("Invalid original logical-drive count")
    table = command(host, bytes([0xC0, 5, count]).ljust(16, b"\0"), 2 + 11 * count)
    if expected_table is not None and table != expected_table:
        raise ValueError("Current complete logical-drive table differs from frozen table")
    drives = geometry(table, span)
    # Keep the exact observed table in both fresh and resumed session receipts.
    host.log["logical_table_hex"] = table.hex()
    for tag in TAGS:
        size = command(host, bytes([0xC0, 0x12, drives[tag], 0]).ljust(16, b"\0"), 4)
        if int.from_bytes(size, "big") != SECTOR_BYTES:
            raise ValueError("Original drive sector size changed")
    return table, drives


def inventory(
    host: Transport, span: int, *, expected_table: bytes | None = None
) -> tuple[bytes, dict[int, bytes]]:
    table, drives = _inventory_geometry(host, span, expected_table=expected_table)
    before = {tag: read_extent(host, drives[tag], 0, span // SECTOR_BYTES) for tag in TAGS}
    return table, before


def create_and_execute(
    host: Transport,
    directory: JournalDirectory,
    base: bytes,
    target: bytes,
    bindings: dict[str, str],
    seed: dict[str, str],
    proof: TargetProof,
) -> Journal:
    """Create and execute a model job within one exclusive synchronous session.

    The complete inventory never leaves this call. Only local publication occurs
    before the same transport rechecks its complete table and sector geometry.
    There is no callback, reconnect, persisted inventory ticket, or resume route.
    """
    host.compact, host.delay = True, 0.001
    span = ((max(len(base), len(target)) + SECTOR_BYTES - 1) // SECTOR_BYTES) * SECTOR_BYTES
    table, before = inventory(host, span)
    journal = Journal.create(directory, base, target, table, before, bindings, seed, proof)
    host.log["write_input"] = {"sha256": sha(target), "bytes": len(target)}
    host.log["journal_job_sha256"] = journal.job.digest
    # Publication succeeded: preserve recovery identity even if execution fails.
    print(json.dumps({"journal_job_sha256": journal.job.digest}), flush=True)
    host.save(force=True)
    _inventory_geometry(host, len(journal.job.desired), expected_table=journal.job.table)
    _execute_current(host, journal, before)
    return journal


def validate_media(job: BoundJob, state: State, observed: dict[int, bytes]) -> None:
    """Only the one durable pending batch may contain arbitrary torn bytes."""
    expected = {tag: bytearray(job.before[tag]) for tag in TAGS}
    for batch in job.batches[: state.cursor]:
        start, end = batch.start * SECTOR_BYTES, (batch.start + batch.count) * SECTOR_BYTES
        expected[batch.tag][start:end] = job.desired[start:end]
    for tag in TAGS:
        got = observed[tag]
        if len(got) != len(job.desired):
            raise ValueError("Incorrect current system span length")
        if state.pending and job.batches[state.cursor].tag == tag:
            batch = job.batches[state.cursor]
            start, end = batch.start * SECTOR_BYTES, (batch.start + batch.count) * SECTOR_BYTES
            if got[:start] != expected[tag][:start] or got[end:] != expected[tag][end:]:
                raise ValueError("Current bytes outside pending extent differ from frozen history")
        elif got != expected[tag]:
            raise ValueError("Current replica differs from frozen verified/before history")


def repair_pending(host: Transport, job: BoundJob, batch: Batch) -> bool:
    """Read, optionally replay exact frozen bytes, then verify before advancing."""
    payload = job.desired[batch.start * SECTOR_BYTES : (batch.start + batch.count) * SECTOR_BYTES]
    if read_extent(host, batch.drive, batch.start, batch.count) == payload:
        return False
    cdb = bytes([0xC1, 0x23, batch.drive]) + struct.pack(">QI", batch.start, batch.count) + b"\0"
    command(host, cdb, len(payload), payload)
    if read_extent(host, batch.drive, batch.start, batch.count) != payload:
        raise RuntimeError("Pending C123 extent readback failed; intent remains pending")
    return True


def execute(host: Transport, journal: Journal) -> None:
    job = journal.job
    host.compact, host.delay = True, 0.001
    host.log["write_input"] = {"sha256": sha(job.target), "bytes": len(job.target)}
    host.log["journal_job_sha256"] = job.digest
    _, current = inventory(host, len(job.desired), expected_table=job.table)
    _execute_current(host, journal, current)


def _execute_current(host: Transport, journal: Journal, current: dict[int, bytes]) -> None:
    job = journal.job
    validate_media(job, journal.state, current)
    host.log["preflight_complete_before_writes"] = True
    writes = dict.fromkeys(TAGS, 0)
    # Reuse only complete reads in this invocation since the last actual C123.
    # Any write invalidates every replica, including drives not written to.
    # A restart always obtains a fresh inventory before this set is created.
    verified = {tag for tag in TAGS if current[tag] == job.desired}

    def verify_replica(tag: int, failure: str) -> bytes:
        if tag not in verified:
            got = read_extent(host, job.drives[tag], 0, len(job.desired) // SECTOR_BYTES)
            if got != job.desired:
                raise RuntimeError(failure)
            verified.add(tag)
        return job.desired

    previous_tag = None
    while journal.state.cursor < len(job.batches):
        cursor = journal.state.cursor
        batch = job.batches[cursor]
        if batch.tag != previous_tag:
            for tag in TAGS[: TAGS.index(batch.tag)]:
                verify_replica(tag, "Completed replica changed before the next replica")
            previous_tag = batch.tag
        if not journal.state.pending:
            journal.append("intent")
        if repair_pending(host, job, batch):
            verified.clear()
            writes[batch.tag] += batch.count
        journal.append("verified")
        next_cursor = journal.state.cursor
        if next_cursor == len(job.batches) or job.batches[next_cursor].tag != batch.tag:
            verify_replica(batch.tag, "Complete replica target readback failed")
    transfers: list[dict[str, object]] = []
    for tag in TAGS:
        got = verify_replica(tag, "Final complete target readback failed")
        transfers.append(
            {
                "tag": hex(tag),
                "drive": job.drives[tag],
                "writes": writes[tag],
                "reads": len(got) // SECTOR_BYTES,
                "matches_input": True,
                "original_bytes_sha256": sha(got[: len(job.target)]),
                "padded_sha256": sha(got),
            }
        )
    if not journal.state.complete:
        journal.append("complete")
    host.log["firmware_transfers"] = transfers
    host.log["completed_operation"] = (
        f"{job.context} journal: three complete target spans read back"
    )
    host.log["user_data_drive_writes"] = False
    host.save(force=True)
