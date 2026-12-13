"""Exact initial-cleanup and interrupted-model provenance for terminal v3.

This module replays existing host verification. It grants no device write and
never promotes an interrupted native attempt to a successful terminal state.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from finalizer.admission import (
    RESIDENT_FORMAT,
    Admission,
    original_layout,
    reconstruct_package,
    relocated_image,
    resident_layout,
)
from finalizer.verify_capture import Wire
from migration.msc_format import hash_file
from migration.removal_protocol import Binding
from tools.json_data import int_value, list_value, load_object, object_value, str_value
from tools.model_checkpoint import NAND_BYTES, digest

if TYPE_CHECKING:
    from migration.terminal_receipt import EvidenceFiles

SCHEMA = "aspex.finalizer.initial-cleanup-provenance.v1"
MAX_LINKS = 16


def require(value: bool, message: str) -> None:
    if not value:
        raise ValueError(message)


@dataclass
class Provenance:
    path: Path
    record: dict[str, object]
    references: dict[Path, tuple[int, str]]

    def ref(self, value: object) -> Path:
        row = object_value(value)
        require(set(row) == {"path", "bytes", "sha256"}, "Incomplete provenance reference")
        path = Path(str_value(row["path"]))
        if not path.is_absolute():
            path = self.path.parent / path
        require(path.is_file() and not path.is_symlink(), "Regular provenance file required")
        size, expected = int_value(row["bytes"]), str_value(row["sha256"])
        require(
            0 < size <= 256 * 1024 * 1024
            and len(expected) == 64
            and all(c in "0123456789abcdef" for c in expected)
            and path.stat().st_size == size
            and digest(path) == expected,
            "Provenance file identity changed",
        )
        path = path.resolve()
        previous = self.references.setdefault(path, (size, expected))
        require(previous == (size, expected), "Conflicting provenance references")
        return path

    def unchanged(self) -> None:
        for path, expected in self.references.items():
            require(hash_file(path) == expected, "Provenance file changed during validation")


def load(path: Path) -> Provenance:
    require(
        path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= 1024 * 1024,
        "Bounded regular initial-cleanup provenance required",
    )
    raw = path.read_bytes()
    record = object_value(json.loads(raw))
    require(
        set(record)
        == {"schema", "census", "install_chain", "interrupted", "revalidation_nand", "cut"}
        and record["schema"] == SCHEMA,
        "Unsupported initial-cleanup provenance",
    )
    result = Provenance(path, record, {path.resolve(): (len(raw), hashlib.sha256(raw).hexdigest())})
    census = object_value(record["census"])
    require(
        set(census)
        in (
            {"summary", "inventory", "active_container", "archive"},
            {"summary", "inventory", "active_container", "archive", "maintenance_history"},
        ),
        "Incomplete independent container proof",
    )
    for value in census.values():
        result.ref(value)
    links = list_value(record["install_chain"])
    require(0 < len(links) <= MAX_LINKS, "Unbounded or empty installation ancestry")
    for item in links:
        link = object_value(item)
        require(
            set(link) == {"report", "nand", "base_image", "target_image"},
            "Incomplete system-install ancestry",
        )
        for value in link.values():
            result.ref(value)
    interrupted = record["interrupted"]
    require(
        (interrupted is None) == (record["revalidation_nand"] is None),
        "Interrupted execution requires its exact zero-write revalidation",
    )
    if interrupted is not None:
        row = object_value(interrupted)
        require(set(row) == {"report", "wire", "nand"}, "Incomplete interrupted native attempt")
        for value in row.values():
            result.ref(value)
        result.ref(record["revalidation_nand"])
    if record["cut"] is not None:
        row = object_value(record["cut"])
        require(
            set(row) == {"report", "wire", "nand", "model_receipt"},
            "Incomplete native control-cut ancestry",
        )
        for value in row.values():
            result.ref(value)
    return result


def verify_initial_cleanup(
    proof: Provenance,
    files: EvidenceFiles,
    admission: Admission,
    original: Path,
    installed: Path,
) -> dict[str, object]:
    from aspex_manager.initial_cleanup import prepare as prepare_cleanup
    from finalizer.backup_inventory import CapturedInventory, from_verified
    from finalizer.container_backup import verify_existing
    from finalizer.inventory_plan import decode, encode
    from migration.msc_archive import verify_backup

    census = object_value(proof.record["census"])
    summary = load_object(proof.ref(census["summary"]))
    inventory = proof.ref(census["inventory"]).read_bytes()
    roots, tree = decode(inventory)
    require(
        encode(roots, tree=tree) == inventory == admission.segments[Binding.PLAN],
        "Provenance inventory differs from the admitted native plan",
    )
    captured = CapturedInventory(
        roots, tree, proof.ref(census["active_container"]), inventory, summary
    )
    backup_sha = admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
    backup = from_verified(
        files.backup_directory, backup_sha, verify_backup(files.backup_directory, backup_sha)
    )
    history = None
    if "maintenance_history" in census:
        from migration.maintenance_history import load_history

        history_path = proof.ref(census["maintenance_history"])
        history = load_history(
            history_path,
            digest(history_path),
            revision=backup.revision,
            census_summary=summary,
        )
    selected = object_value(json.loads(admission.segments[Binding.INITIAL_AUTHORIZATION]))
    resources = [str_value(value) for value in list_value(selected["selected_resources"])]
    with tempfile.TemporaryDirectory(prefix="terminal-container-reopen-") as temporary:
        temporary_path = Path(temporary)
        exported = verify_existing(backup, captured, proof.ref(census["archive"]))
        prepare_cleanup(
            backup,
            captured,
            exported,
            original_image=original,
            installed_image=installed,
            component=files.component_elf.parent,
            recovery_nand=files.source_nand,
            selected_resources=resources,
            maintenance_history=history,
            transaction=admission.ready_record.transaction,
            boot_sequence=admission.ready_record.boot_sequence,
            output=temporary_path / "cleanup",
        )
        rebuilt = (temporary_path / "cleanup/admission.bin").read_bytes()
        require(
            hashlib.sha256(rebuilt).hexdigest() == admission.sha256,
            "Initial cleanup does not regenerate the exact admitted transaction",
        )
    return {
        "inventory_sha256": hashlib.sha256(inventory).hexdigest(),
        "container_export_sha256": exported["archive_sha256"],
        "complete_container_and_fat_reopened": True,
        "initial_admission_regenerated": True,
    }


def system_link(
    report_path: Path,
    nand: Path,
    base: Path,
    target: Path,
    source_sha: str,
    model_sha: str,
    *,
    zero_write: bool = False,
) -> str:
    report = load_object(report_path)
    if report.get("schema") == "aspex.model-replica-install-source.v1":
        from tools.model_replica_source import validate_source

        verified = validate_source(
            report_path,
            candidate_sha256=digest(target),
            model_sha256=model_sha,
            source_sha256=source_sha,
            stopped_nand=nand,
            zero_write=zero_write,
        )
        require(
            verified["base_image_sha256"] == digest(base),
            "Full-replica installation has a different complete base image",
        )
        return str_value(verified["final_nand_sha256"])
    medium = object_value(report["nand"])
    copies = [
        object_value(row)
        for row in list_value(object_value(report["usb_session"])["firmware_transfers"])
    ]
    base_sha, target_sha = digest(base), digest(target)
    span = (max(base.stat().st_size, target.stat().st_size) + 2047) // 2048
    require(
        report.get("schema") == "aspex.runtime.model-install.v1"
        and report.get("status") == "installed-and-readback-verified"
        and report.get("error") is None
        and report.get("exit_code") == 0
        and report.get("physical_device_test") is False
        and report.get("data_volume_formatted") is False
        and report.get("input_seed_overwritten") is False
        and report.get("seed_unchanged") is True
        and report.get("seed_sha256") == medium.get("before_sha256") == source_sha
        and report.get("candidate_sha256") == target_sha
        and report.get("qemu_sha256") == model_sha
        and medium.get("bytes") == nand.stat().st_size == NAND_BYTES
        and medium.get("after_sha256") == digest(nand),
        "System installation does not bind its exact closed source and result",
    )
    require(
        len(copies) == 3
        and {row.get("tag") for row in copies} == {"0x50", "0x60", "0x70"}
        and all(
            row.get("matches_input") is True
            and row.get("base_matches_input") is True
            and row.get("base_original_sha256") == base_sha
            and row.get("original_bytes_sha256") == target_sha
            and row.get("sector_size") == 2048
            and int_value(row["preflight_reads"]) >= span
            and int_value(row["reads"]) >= span
            for row in copies
        ),
        "System installation lacks three complete matching base/target readbacks",
    )
    if zero_write:
        require(
            base_sha == target_sha
            and all(
                row.get("writes") == 0
                and row.get("changed_sectors") == 0
                and row.get("changed_runs") == []
                for row in copies
            ),
            "Interrupted continuation requires an actual zero-System-write verification",
        )
    return str_value(medium["after_sha256"])


def interrupted_wire(
    report: dict[str, object], admission: Admission, elf: Path, wire_path: Path
) -> dict[str, object]:
    from migration.terminal_receipt import symbols_and_image, verify_native_registers

    require(
        report.get("schema") == "aspex.finalizer.native-terminal.v2"
        and report.get("status") == "failed"
        and report.get("error") is not None
        and "terminal" not in report
        and "failed_owner_snapshot" not in report,
        "A product terminal failure cannot be relabelled as an environment interruption",
    )
    symbols_and_image(elf, admission)
    layout = original_layout(admission)
    resident = object_value(report["resident"])
    base = int_value(resident["base"])
    image = relocated_image(admission, base)
    entry = object_value(report["entry"])
    entry_seq = int_value(report["entry_seq"])
    package = object_value(report["package_memory"])
    require(
        int_value(entry["r15"]) == layout.addon_address
        and int_value(entry["cpsr"]) & 255 == 0x13
        and entry_seq < int_value(resident["wire_seq"]) < int_value(package["wire_seq"])
        and int_value(package["address"])
        == base + admission.code["image_bytes"] + admission.code["bss_bytes"],
        "Interrupted attempt lacks its real unmasked entry and resident admission",
    )
    raw = bytes.fromhex(str_value(package["raw_hex"]))
    canonical = reconstruct_package(raw, image, base)
    storage = resident_layout(admission, len(canonical))
    require(
        package.get("format") == RESIDENT_FORMAT
        and package.get("canonical_bytes") == len(canonical)
        and package.get("stored_bytes") == storage.stored_bytes == len(raw)
        and package.get("canonical_sha256")
        == hashlib.sha256(canonical).hexdigest()
        == admission.sha256,
        "Interrupted attempt loaded a different canonical transaction",
    )
    checks: list[tuple[int, str, str]] = []
    for sequence, address, value in (
        (int_value(resident["wire_seq"]), base, image),
        (int_value(package["wire_seq"]), int_value(package["address"]), raw),
    ):
        chunks = (len(value) + 1023) // 1024
        for i, offset in enumerate(range(0, len(value), 1024)):
            block = value[offset : offset + 1024]
            checks.append(
                (
                    sequence - 2 * (chunks - 1 - i),
                    f"m{address + offset:x},{len(block):x}",
                    block.hex(),
                )
            )
    require(
        len({seq for seq, _, _ in checks}) == len(checks)
        and min(seq for seq, _, _ in checks) > entry_seq,
        "Interrupted memory observations overlap or precede entry",
    )
    opener = gzip.open if wire_path.suffix == ".gz" else Path.open
    with opener(wire_path, "rb") as stream:
        wire = Wire(stream)
        while wire.seq < entry_seq:
            require(wire.next(), "Interrupted evidence ends before native entry")
        wire.fence_started = True
        verify_native_registers(wire, entry_seq, entry)
        for seq, command, expected_hex in sorted(checks):
            while wire.seq < seq:
                require(wire.next(), "Interrupted evidence ends before resident verification")
            wire.exact_pair(seq, command, expected_hex)
            require(not wire.physical, "Interrupted evidence used physical memory access")
        while wire.next():
            pass
        require(
            not wire.physical
            and wire.hash.hexdigest() == report.get("wire_sha256")
            and wire.seq == report.get("wire_records"),
            "Interrupted complete passive wire differs",
        )
    return {
        "wire_sha256": wire.hash.hexdigest(),
        "wire_records": wire.seq,
        "resident_admission_verified": True,
        "terminal_success": False,
    }


def verify_precontrol_chain(
    proof: Provenance,
    files: EvidenceFiles,
    admission: Admission,
    native: dict[str, object],
) -> dict[str, object]:
    from migration.terminal_receipt import _check_install

    source_sha = admission.source_nand_sha256
    image_sha = admission.installed_sha256
    model_sha = digest(files.model_binary)
    links = list_value(proof.record["install_chain"])
    last_report = files.precontrol_installation_report
    last_source = source_sha
    full_replica_verified = False
    report_sha: str | None = None
    for item in links:
        row = object_value(item)
        base, target = proof.ref(row["base_image"]), proof.ref(row["target_image"])
        require(digest(base) == image_sha, "Installation ancestry changed its preceding image")
        last_report = proof.ref(row["report"])
        report_sha = digest(last_report)
        last_source = source_sha
        source_sha = system_link(
            last_report, proof.ref(row["nand"]), base, target, source_sha, model_sha
        )
        full_replica_verified = (
            load_object(last_report).get("schema") == "aspex.model-replica-install-source.v1"
        )
        require(digest(last_report) == report_sha, "Verified installation source changed")
        image_sha = digest(target)
    require(image_sha == digest(files.precontrol_image), "Ancestry ends at another finalizer")
    interruption: dict[str, object] | None = None
    if proof.record["interrupted"] is not None:
        full_replica_verified = False
        row = object_value(proof.record["interrupted"])
        report_path, medium = proof.ref(row["report"]), proof.ref(row["nand"])
        report = load_object(report_path)
        closed = object_value(report["closed"])
        panel = object_value(report["panel"])
        require(
            report.get("seed_sha256") == source_sha
            and report.get("candidate_sha256") == image_sha
            and report.get("qemu_sha256") == model_sha
            and report.get("admission_sha256") == admission.sha256
            and report.get("installation_report_sha256") == digest(last_report)
            and panel.get("physical_device_test") is False
            and panel.get("actions") == []
            and closed.get("normal_save") is False
            and closed.get("process_exit") == -24
            and closed.get("bytes") == medium.stat().st_size == NAND_BYTES
            and closed.get("nand_sha256") == digest(medium)
            and panel.get("closed") is True
            and panel.get("exit_code") == -24
            and panel.get("seed_unchanged") is True
            and panel.get("post_boot_guest_write_guard") is True,
            "Interruption is not the exact closed CPU-limited native attempt",
        )
        interruption = interrupted_wire(
            report, admission, files.component_elf, proof.ref(row["wire"])
        )
        last_source = digest(medium)
        source_sha = system_link(
            files.precontrol_installation_report,
            proof.ref(proof.record["revalidation_nand"]),
            files.precontrol_image,
            files.precontrol_image,
            last_source,
            model_sha,
            zero_write=True,
        )
        last_report = files.precontrol_installation_report
    require(
        last_report.resolve() == files.precontrol_installation_report.resolve()
        and native.get("seed_sha256") == source_sha
        and native.get("installation_report_sha256") == digest(last_report),
        "Successful precontrol run is not the exact verified successor",
    )
    if full_replica_verified:
        require(
            native.get("candidate_sha256") == image_sha
            and native.get("qemu_sha256") == model_sha
            and digest(last_report) == report_sha,
            "Native finalizer differs from its verified full-replica installation",
        )
    else:
        _check_install(
            last_report, native, source_hash=last_source, image_hash=image_sha, model_hash=model_sha
        )
    return {
        "system_install_links": len(links),
        "interrupted_attempt": interruption,
        "zero_system_write_revalidation": interruption is not None,
        "precontrol_execution_source_sha256": source_sha,
    }


def verify_continuation(
    proof: Provenance,
    files: EvidenceFiles,
    admission: Admission,
    native: dict[str, object],
    base_image: Path,
    precontrol_nand_sha: str,
) -> dict[str, object] | None:
    from finalizer.control_cut import validate_cut_source
    from migration.terminal_receipt import _check_install
    from tools.model_identity import check_model

    require(
        digest(files.continuation_source_nand) == precontrol_nand_sha,
        "Continuation source is not the successful native precontrol closure",
    )
    cut = proof.record["cut"]
    if cut is None:
        _check_install(
            files.installation_report,
            native,
            source_hash=precontrol_nand_sha,
            image_hash=digest(base_image),
            model_hash=digest(files.model_binary),
        )
        require(native.get("resume_cut") is None, "Unbound native control cut")
        return None
    row = object_value(cut)
    report_path = proof.ref(row["report"])
    medium, wire, model_receipt = (
        proof.ref(row["nand"]),
        proof.ref(row["wire"]),
        proof.ref(row["model_receipt"]),
    )
    require(
        report_path.name == "report.json"
        and wire == report_path.parent / "rsp-wire.jsonl.gz"
        and medium == report_path.parent / "nand-working.bin",
        "Control-cut files do not belong to one closed observation",
    )
    cut_report = load_object(report_path)
    _check_install(
        files.installation_report,
        cut_report,
        source_hash=precontrol_nand_sha,
        image_hash=digest(base_image),
        model_hash=digest(files.model_binary),
    )
    model_identity = check_model(files.model_binary, model_receipt, require_usb_inputs=True)
    verified = validate_cut_source(
        seed=medium,
        installation_report=files.installation_report,
        cut_run=report_path.parent,
        candidate=base_image,
        admission=admission,
        elf_path=files.component_elf,
        binary=files.model_binary,
        binary_receipt=model_receipt,
        model_identity=model_identity,
    )
    require(
        native.get("resume_cut") == verified
        and native.get("seed_sha256") == digest(medium)
        and native.get("candidate_sha256") == digest(base_image)
        and native.get("qemu_sha256") == digest(files.model_binary)
        and native.get("installation_report_sha256") == digest(files.installation_report),
        "Terminal continuation does not bind the independently replayed control cut",
    )
    return verified
