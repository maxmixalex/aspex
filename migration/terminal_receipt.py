"""Bind a real resident finalizer's terminal state to a model-only stock restore.

The v2 receipt is reproducibility evidence, not a device flashing permission.
It reopens the external backup, reconstructs the immutable executable and SB,
and checks the relevant actual replies in the complete passive RSP stream.
No ordinary SAVE may run after the finalizer has removed its controls.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import struct
from dataclasses import dataclass
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from finalizer.admission import (
    RESIDENT_FORMAT,
    Admission,
    original_layout,
    reconstruct_package,
    relocated_image,
    resident_layout,
    validate_control_proof,
)
from finalizer.admission import parse as parse_admission
from finalizer.immutable_image import assemble
from finalizer.verify_capture import Wire
from firmware.delta_image import SECTOR_BYTES
from migration.msc_archive import verify_backup
from migration.removal_protocol import Binding, Phase, Record, decode
from tools.arm_image import read_arm_image
from tools.json_data import int_value, list_value, load_object, object_value, str_value
from tools.model_checkpoint import NAND_BYTES, digest, identity, source_stream, stream_copy

SCHEMA = "aspex.bootstrap-removal-model.v2"
INITIAL_SCHEMA = "aspex.bootstrap-removal-model.v3"
REPORT_SCHEMA = "aspex.finalizer.native-terminal.v2"
REPORT_BYTES = 1024
GUARD = struct.pack("<I", 0x41585053) * 4


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def terminal_frame(
    raw: bytes, admission: Admission, *, precontrol: bool = False
) -> tuple[Record, dict[str, object]]:
    require(len(raw) == REPORT_BYTES, "Incomplete native terminal report")
    magic, version, size, stage, status = struct.unpack_from("<8s3Ii", raw)
    require(
        (magic, version, size, stage, status)
        == (b"AXFTERM2", 2, REPORT_BYTES, 7 if precontrol else 9, 0),
        "Native finalizer did not reach its successful terminal park",
    )
    require(not any(raw[220:256]) and not any(raw[800:]), "Terminal reserved bytes differ")
    expected = (
        admission.sha256,
        admission.code["sha256"],
        admission.ready_record.hashes[Binding.PLAN].hex(),
        admission.ready_record.hashes[Binding.EXPECTED_CAPSULE].hex(),
        admission.ready_record.hashes[Binding.TERMINAL_INVENTORY].hex(),
    )
    require(
        tuple(raw[24 + 32 * i : 56 + 32 * i].hex() for i in range(5)) == expected,
        "Terminal report belongs to different code, admission or inventory",
    )
    removed, absent, freed, members, fs, producer, worker, poison, unknown = struct.unpack_from(
        "<9I", raw, 184
    )
    require(
        (removed, absent, fs, producer, worker, poison, unknown)
        == (0 if precontrol else 2, 0 if precontrol else 2, 1, 1, 1, 0, 0)
        and (freed == 0 if precontrol else 2 <= freed <= 65536)
        and 0 < members <= 65534
        and any(raw[768:800]),
        "Incomplete control cleanup or lost native finalizer owner",
    )
    sealed = decode(raw[256:768])
    ready = admission.ready_record
    require(
        sealed.phase == Phase.TERMINAL_SEALED
        and sealed.status == sealed.typed == 0
        and sealed.cursor == sealed.total == ready.total
        and sealed.transaction == ready.transaction
        and sealed.capture_sequence == ready.capture_sequence
        and sealed.boot_sequence == ready.boot_sequence
        and sealed.generation > ready.generation
        and sealed.hashes[:11] == ready.hashes[:11],
        "Sealed native journal does not complete the admitted transaction",
    )
    return sealed, {
        "sealed_record_sha256": hashlib.sha256(raw[256:768]).hexdigest(),
        "transaction": sealed.transaction.hex(),
        "generation": sealed.generation,
        "resource_actions": sealed.total,
        "removed_controls": removed,
        "freed_control_clusters": freed,
        "member_count": members,
        "terminal_inventory_sha256": raw[152:184].hex(),
        "control_manifest_sha256": raw[768:800].hex(),
        "native_outer_owners_retained": True,
    }


def symbols_and_image(elf_path: Path, admission: Admission) -> dict[str, int]:
    image = read_arm_image(
        elf_path, entry_symbol="ax_runtime_dispatch", instruction_set="arm-thumb-v5tej"
    )
    code = admission.segments[Binding.FINALIZER_IMAGE]
    metadata = admission.code
    relocations = struct.unpack_from(
        f"<{metadata['reloc_count']}I", code, 64 + metadata["image_bytes"]
    )
    require(
        image["entry"] == 0
        and image["data"] == 0
        and image["payload"] == code[64 : 64 + metadata["image_bytes"]]
        and image["bss"] == metadata["bss_bytes"]
        and image["relocations"] == relocations,
        "Terminal ELF differs from the admitted executable",
    )
    with elf_path.open("rb") as stream:
        table = ELFFile(stream).get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("Terminal ELF lacks its symbol table")
        symbols = {row.name: int(row["st_value"]) for row in table.iter_symbols()}
    for name in (
        "ax_finalizer_terminal_park",
        "ax_finalizer_terminal_report",
        "ax_purge_stack_bottom",
        "ax_purge_stack_top",
        "ax_purge_stack_guard_low",
        "ax_purge_stack_guard_high",
    ):
        require(name in symbols, "Terminal ELF lacks " + name)
    require(
        symbols["ax_purge_stack_top"] - symbols["ax_purge_stack_bottom"] == 16384,
        "Finalizer stack extent differs",
    )
    return symbols


def verify_native_registers(wire: Wire, sequence: int, values: dict[str, object]) -> int:
    """Bind every core register and explicit CPSR to either existing RSP form."""
    wire.exact_pair(sequence, "p19", struct.pack("<I", int_value(values["cpsr"])).hex())
    rows = {row["seq"]: row for row in wire.tail}
    previous = rows.get(sequence - 3)
    if previous is not None and previous["direction"] == "tx" and previous["body"] == "g":
        reply = rows.get(sequence - 2)
        require(reply is not None and reply["direction"] == "rx", "Missing bulk register reply")
        assert reply is not None
        raw = str_value(reply["body"])
        expected = struct.pack("<16I", *(int_value(values[f"r{i}"]) for i in range(16)))
        require(
            len(raw) >= 128 and bytes.fromhex(raw[:128]) == expected,
            "Bulk core register values differ",
        )
        wire.exact_pair(sequence - 2, "g", raw)
        # The negotiated FPA/VFP tail is deliberately not decoded as CPSR.
        return sequence - 3
    for index in range(16):
        wire.exact_pair(
            sequence - 2 * (16 - index),
            f"p{index:x}",
            struct.pack("<I", int_value(values[f"r{index}"])).hex(),
        )
    return sequence - 33


def verify_native_wire(
    report: dict[str, object],
    admission: Admission,
    elf_path: Path,
    wire_path: Path,
    *,
    precontrol: bool = False,
) -> dict[str, object]:
    require(report.get("schema") == REPORT_SCHEMA, "Unsupported native terminal observation")
    require(report.get("error") is None, "Native observation contains a failure")
    layout = original_layout(admission)
    symbols = symbols_and_image(elf_path, admission)
    resident = object_value(report["resident"])
    base = int_value(resident["base"])
    image = relocated_image(admission, base)
    terminal = object_value(report["terminal"])
    raw = bytes.fromhex(str_value(terminal["raw_hex"]))
    sealed, facts = terminal_frame(raw, admission, precontrol=precontrol)
    address = base + symbols["ax_finalizer_terminal_report"]
    require(int_value(terminal["address"]) == address, "Unexpected native report address")
    entry, park = object_value(report["entry"]), object_value(report["park"])
    entry_seq, park_seq = int_value(report["entry_seq"]), int_value(report["park_seq"])
    require(
        int_value(entry["r15"]) == layout.addon_address
        and int_value(park["r15"]) == base + (symbols["ax_finalizer_terminal_park"] & ~1)
        and int_value(park["r0"]) == address
        and int_value(park["cpsr"]) & 0x20 == 0
        and base + symbols["ax_purge_stack_bottom"]
        < int_value(park["r13"])
        <= base + symbols["ax_purge_stack_top"]
        and entry_seq < park_seq,
        "The model did not naturally enter and park in the resident finalizer",
    )
    checks: list[tuple[int, str, str | dict[str, object]]] = []

    def memory(sequence: int, location: int, value: bytes) -> None:
        chunks = (len(value) + 1023) // 1024
        for i, offset in enumerate(range(0, len(value), 1024)):
            block = value[offset : offset + 1024]
            checks.append(
                (
                    sequence - 2 * (chunks - 1 - i),
                    f"m{location + offset:x},{len(block):x}",
                    block.hex(),
                )
            )

    def registers(sequence: int, values: dict[str, object]) -> None:
        checks.append((sequence, "registers", values))

    registers(entry_seq, entry)
    registers(park_seq, park)
    require(
        entry_seq < int_value(resident["wire_seq"]) < park_seq,
        "Resident bytes were not observed after the early fence and before execution",
    )
    memory(int_value(resident["wire_seq"]), base, image)
    package = object_value(report["package_memory"])
    require(
        entry_seq < int_value(package["wire_seq"]) < park_seq
        and int_value(package["address"])
        == base + admission.code["image_bytes"] + admission.code["bss_bytes"]
        and int_value(terminal["wire_seq"]) > park_seq,
        "Admission/terminal evidence is outside its actual execution phase",
    )
    package_raw = bytes.fromhex(str_value(package["raw_hex"]))
    canonical = reconstruct_package(package_raw, image, base)
    storage = resident_layout(admission, len(canonical))
    require(
        package.get("format") == RESIDENT_FORMAT
        and package.get("canonical_bytes") == len(canonical)
        and package.get("stored_bytes") == storage.stored_bytes == len(package_raw)
        and package.get("canonical_sha256")
        == hashlib.sha256(canonical).hexdigest()
        == admission.sha256,
        "Observed resident evidence does not reconstruct the selected canonical admission",
    )
    memory(int_value(package["wire_seq"]), int_value(package["address"]), package_raw)
    memory(int_value(terminal["wire_seq"]), address, raw)
    if precontrol:
        require("ax_finalizer_control_proof" in symbols, "Missing actual control-proof symbol")
        proof_memory = object_value(report["control_proof_memory"])
        proof = bytes.fromhex(str_value(proof_memory["raw_hex"]))
        require(
            validate_control_proof(proof, admission.ready_record) == sealed
            and int_value(proof_memory["address"]) == base + symbols["ax_finalizer_control_proof"]
            and int_value(proof_memory["wire_seq"]) > park_seq,
            "Precontrol proof was not captured from its actual native terminal state",
        )
        memory(int_value(proof_memory["wire_seq"]), int_value(proof_memory["address"]), proof)
        facts["control_proof_sha256"] = hashlib.sha256(proof).hexdigest()
    guards = object_value(report["stack_guard_sequences"])
    for side in ("low", "high"):
        require(int_value(guards[side]) > park_seq, "Stack guard was not checked at terminal park")
        memory(int_value(guards[side]), base + symbols["ax_purge_stack_guard_" + side], GUARD)
    require(len({seq for seq, _, _ in checks}) == len(checks), "Overlapping native observations")
    require(min(seq for seq, _, _ in checks) > 1, "Invalid native wire sequence")
    opener = gzip.open if wire_path.suffix == ".gz" else Path.open
    with opener(wire_path, "rb") as stream:
        wire = Wire(stream)
        for seq, command, value in sorted(checks):
            while wire.seq < seq:
                require(wire.next(), "Native evidence extends past the closed wire")
                if wire.seq >= entry_seq:
                    wire.fence_started = True
            if command == "registers":
                verify_native_registers(wire, seq, object_value(value))
            else:
                wire.exact_pair(seq, command, str_value(value))
            require(
                not command.startswith("m") or not wire.physical,
                "Resident evidence was read using physical rather than native virtual addresses",
            )
        while wire.next():
            pass
        require(not wire.physical, "The native observation left physical memory mode enabled")
        require(
            wire.hash.hexdigest() == report["wire_sha256"] and wire.seq == report["wire_records"],
            "The full native wire differs from the closed observation",
        )
    facts.update(wire_sha256=wire.hash.hexdigest(), wire_records=wire.seq)
    return facts


@dataclass(frozen=True)
class EvidenceFiles:
    native_report: Path
    admission: Path
    component_elf: Path
    addon: Path
    installation_report: Path
    backup_directory: Path
    source_nand: Path
    installed_image: Path
    wire: Path
    model_binary: Path
    control_proof: Path
    precontrol_admission: Path
    precontrol_addon: Path
    precontrol_image: Path
    precontrol_installation_report: Path
    precontrol_native_report: Path
    precontrol_wire: Path
    precontrol_stopped_nand: Path
    continuation_source_nand: Path
    semantic_report: Path | None = None

    def items(self) -> tuple[tuple[str, Path], ...]:
        return tuple(
            (name, path)
            for name in self.__dataclass_fields__
            if (path := getattr(self, name)) is not None
        )


def semantic_source_paths(report: dict[str, object]) -> dict[str, Path]:
    rows = object_value(report["source_files"])
    require(
        set(rows)
        == {
            "backup_receipt",
            "backup_native_manifest",
            "post_capture",
            "post_independent_audit",
            "catalog_mutation",
        },
        "The semantic comparison lacks its complete actual source set",
    )
    return {name: Path(str_value(object_value(row)["path"])) for name, row in rows.items()}


def verify_semantic_header(report_path: Path, header: bytes, backup: Path) -> None:
    report = load_object(report_path)
    semantic = object_value(report["semantic"])
    require(
        report.get("schema") == "aspex.finalizer.archived-native-save-comparison.v1"
        and report.get("verified") is True
        and semantic.get("verified") is True
        and semantic.get("canonical_entry_absent") is True
        and semantic.get("retained_names_exact") is True
        and semantic.get("all_nonsettings_contents_and_attributes_exact") is True
        and semantic.get("all_retained_attributes_exact") is True
        and object_value(semantic["settings"]).get("verified") is True,
        "The actual archived/native SAVE comparison did not preserve the retained data",
    )
    paths = semantic_source_paths(report)
    require(
        paths["backup_receipt"].resolve() == (backup / "receipt.json").resolve()
        and paths["backup_native_manifest"].resolve()
        == (backup / "native/manifest.jsonl").resolve(),
        "The semantic comparison refers to another external backup",
    )
    sources = object_value(report["source_files"])
    for name, path in paths.items():
        require(
            path.is_absolute()
            and path.is_file()
            and not path.is_symlink()
            and digest(path) == object_value(sources[name])["sha256"],
            "An actual semantic-comparison source changed: " + name,
        )
    expected = {
        "schema": "aspex.finalizer.semantic-header.v1",
        "full_report_sha256": digest(report_path),
        "backup_receipt_sha256": digest(paths["backup_receipt"]),
        "f5_capture_manifest_sha256": digest(paths["post_capture"]),
    }
    require(
        header == (json.dumps(expected, sort_keys=True, separators=(",", ":")) + "\n").encode(),
        "Admission does not bind the complete actual semantic report and capture",
    )


def _check_install(
    report_path: Path,
    native: dict[str, object],
    *,
    source_hash: str,
    image_hash: str,
    model_hash: str,
) -> None:
    installed = load_object(report_path)
    if installed.get("schema") == "aspex.model-replica-install-source.v1":
        from tools.model_replica_source import validate_source

        verified = validate_source(
            report_path,
            candidate_sha256=image_hash,
            model_sha256=model_hash,
            source_sha256=source_hash,
        )
        require(
            native["candidate_sha256"] == image_hash
            and native["seed_sha256"] == verified["final_nand_sha256"]
            and native["qemu_sha256"] == model_hash,
            "Native finalizer does not match its completed full-replica installation",
        )
        return
    nand = object_value(installed["nand"])
    copies = [
        object_value(row)
        for row in list_value(object_value(installed["usb_session"])["firmware_transfers"])
    ]
    require(
        installed.get("schema") == "aspex.runtime.model-install.v1"
        and installed.get("status") == "installed-and-readback-verified"
        and installed.get("error") is None
        and installed.get("exit_code") == 0
        and installed.get("seed_unchanged") is True
        and installed["seed_sha256"] == source_hash
        and nand["before_sha256"] == source_hash
        and installed["candidate_sha256"] == image_hash
        and native["candidate_sha256"] == image_hash
        and native["seed_sha256"] == nand["after_sha256"]
        and len(copies) == 3
        and {row["tag"] for row in copies} == {"0x50", "0x60", "0x70"}
        and all(
            row.get("matches_input") is True and row["original_bytes_sha256"] == image_hash
            for row in copies
        ),
        "A finalizer stage was not installed into its exact preceding copied NAND",
    )
    require(installed["qemu_sha256"] == native["qemu_sha256"] == model_hash, "Model binary changed")


def _closed_medium(report: dict[str, object], path: Path) -> str:
    require(path.stat().st_size == NAND_BYTES, "Invalid stopped terminal NAND geometry")
    closed = object_value(report["closed"])
    nand_hash = digest(path)
    require(
        closed.get("process_exit") == 0
        and closed.get("normal_save") is False
        and closed["nand_sha256"] == nand_hash
        and closed["bytes"] == NAND_BYTES,
        "A terminal model was not closed without an intervening SAVE",
    )
    return nand_hash


def create_model_receipt(
    files: EvidenceFiles,
    *,
    stopped_nand: Path,
    base_image: Path,
    target_image: Path,
    provenance: Path | None = None,
) -> dict[str, object]:
    inputs = [path for name, path in files.items() if name != "backup_directory"]
    from migration import terminal_provenance

    require(
        (provenance is None) != (files.semantic_report is None),
        "Select exactly one legacy semantic or initial-cleanup provenance contract",
    )
    ancestry = terminal_provenance.load(provenance) if provenance is not None else None
    if files.semantic_report is not None:
        inputs.extend(semantic_source_paths(load_object(files.semantic_report)).values())
    if ancestry is not None:
        inputs.extend((ancestry.path, *ancestry.references))
    inputs.extend((stopped_nand, base_image, target_image))
    for path in inputs:
        require(path.is_file() and not path.is_symlink(), "Evidence must be a regular file")
    before = {path: identity(path) for path in inputs}
    require(
        files.backup_directory.is_dir() and not files.backup_directory.is_symlink(),
        "The actual external backup directory is required",
    )
    require(stopped_nand.stat().st_size == NAND_BYTES, "Invalid stopped terminal NAND geometry")
    admission = parse_admission(files.admission.read_bytes())
    layout = original_layout(admission)
    precontrol = parse_admission(files.precontrol_admission.read_bytes())
    proof = files.control_proof.read_bytes()
    require(
        precontrol.control_proof is None
        and admission.control_proof == proof
        and precontrol.ready_record == admission.ready_record
        and precontrol.segments == admission.segments
        and precontrol.original_bytes == admission.original_bytes
        and precontrol.installed_bytes == admission.installed_bytes
        and precontrol.installed_sha256 == admission.installed_sha256
        and precontrol.source_nand_sha256 == admission.source_nand_sha256,
        "Continuation changed the original transaction or lacks its actual external control proof",
    )
    target = target_image.read_bytes()
    base = base_image.read_bytes()
    require(
        hashlib.sha256(target).hexdigest() == layout.original_sha256
        and len(target) == admission.original_bytes
        and admission.ready_record.hashes[Binding.ORIGINAL_IMAGE].hex() == layout.original_sha256,
        "Only the exact supported stock image may complete this terminal transaction",
    )
    rebuilt, _ = assemble(target, files.addon.read_bytes(), revision=layout.revision)
    require(rebuilt == base, "The finalizer SB differs from its immutable builder inputs")
    precontrol_image = files.precontrol_image.read_bytes()
    precontrol_rebuilt, _ = assemble(
        target, files.precontrol_addon.read_bytes(), revision=layout.revision
    )
    require(
        precontrol_rebuilt == precontrol_image,
        "The precontrol finalizer SB differs from its immutable builder inputs",
    )
    require(
        files.installed_image.stat().st_size == admission.installed_bytes
        and digest(files.installed_image) == admission.installed_sha256,
        "The earlier installed image/extent differs from the admitted source",
    )
    with source_stream(files.source_nand) as stream:
        _, source_hash = stream_copy(stream)
    require(source_hash == admission.source_nand_sha256, "Original admitted model NAND changed")
    backup_hash = admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
    backup = verify_backup(files.backup_directory, backup_hash)
    require(
        (files.backup_directory / "receipt.json").read_bytes()
        == admission.segments[Binding.BACKUP_RECEIPT],
        "Admission contains a different external backup receipt",
    )
    precontrol_report = load_object(files.precontrol_native_report)
    precontrol_facts = verify_native_wire(
        precontrol_report, precontrol, files.component_elf, files.precontrol_wire, precontrol=True
    )
    require(
        bytes.fromhex(str_value(object_value(precontrol_report["control_proof_memory"])["raw_hex"]))
        == proof,
        "The external control proof differs from the actual native capture",
    )
    model_hash = digest(files.model_binary)
    ancestry_facts = None
    if ancestry is None:
        _check_install(
            files.precontrol_installation_report,
            precontrol_report,
            source_hash=source_hash,
            image_hash=hashlib.sha256(precontrol_image).hexdigest(),
            model_hash=model_hash,
        )
    else:
        ancestry_facts = terminal_provenance.verify_precontrol_chain(
            ancestry, files, precontrol, precontrol_report
        )
    precontrol_nand_hash = _closed_medium(precontrol_report, files.precontrol_stopped_nand)
    # A cold retry may start after a control unlink or a partial stock-image
    # transfer. The exact installed continuation and its fresh native inventory
    # proof remain mandatory; the original precontrol capture is not replaced.
    with source_stream(files.continuation_source_nand) as stream:
        _, continuation_source_hash = stream_copy(stream)
    report = load_object(files.native_report)
    facts = verify_native_wire(report, admission, files.component_elf, files.wire)
    require(
        facts["control_manifest_sha256"] == precontrol_facts["control_manifest_sha256"]
        and facts["sealed_record_sha256"] == precontrol_facts["sealed_record_sha256"]
        and facts["member_count"] == precontrol_facts["member_count"],
        "The cold continuation did not complete its exact precontrol state",
    )
    base_hash = hashlib.sha256(base).hexdigest()
    continuation_facts = None
    if ancestry is None:
        _check_install(
            files.installation_report,
            report,
            source_hash=continuation_source_hash,
            image_hash=base_hash,
            model_hash=model_hash,
        )
    else:
        continuation_facts = terminal_provenance.verify_continuation(
            ancestry, files, admission, report, base_image, precontrol_nand_hash
        )
    initial_facts = None
    if files.semantic_report is not None:
        verify_semantic_header(
            files.semantic_report,
            admission.segments[Binding.SEMANTIC_HEADER],
            files.backup_directory,
        )
    else:
        assert ancestry is not None
        initial_facts = terminal_provenance.verify_initial_cleanup(
            ancestry, files, precontrol, target_image, files.installed_image
        )
    nand_hash = _closed_medium(report, stopped_nand)
    references: dict[str, object] = {}
    for name, path in files.items():
        if name == "backup_directory":
            references[name] = {"path": str(path.resolve()), "receipt_sha256": backup_hash}
        else:
            references[name] = {
                "path": str(path.resolve()),
                "bytes": path.stat().st_size,
                "sha256": digest(path),
            }
    require(
        all(identity(path) == state for path, state in before.items()),
        "An evidence input changed during terminal verification",
    )
    if ancestry is not None:
        ancestry.unchanged()
    extent = max(admission.installed_bytes, len(precontrol_image), len(base), len(target))
    result: dict[str, object] = {
        "schema": SCHEMA if ancestry is None else INITIAL_SCHEMA,
        "physical_device_test": False,
        "evidence": references,
        "native_precontrol": precontrol_facts,
        "native_terminal": facts,
        "admission_sha256": admission.sha256,
        "precontrol_admission_sha256": precontrol.sha256,
        "precontrol_stopped_nand_sha256": precontrol_nand_hash,
        "continuation_source_nand_sha256": continuation_source_hash,
        "continuation_revalidated_by_native_full_inventory": True,
        "control_proof_sha256": hashlib.sha256(proof).hexdigest(),
        "backup_receipt_sha256": backup["receipt_sha256"],
        "stopped_nand_sha256": nand_hash,
        "stopped_nand_bytes": NAND_BYTES,
        "base_image_sha256": base_hash,
        "target_image_sha256": hashlib.sha256(target).hexdigest(),
        "earlier_installed_image_sha256": admission.installed_sha256,
        "terminal_span_sectors": (extent + SECTOR_BYTES - 1) // SECTOR_BYTES,
        "terminal_tail_padding": "0xff; require actual complete system-drive readback",
        "model_stopped": True,
        "normal_save_after_migration": False,
        "following_stock_restore_user_data_drive_writes": False,
    }
    if ancestry is not None:
        result["provenance"] = {
            "path": str(ancestry.path.resolve()),
            "bytes": ancestry.path.stat().st_size,
            "sha256": digest(ancestry.path),
        }
        result["initial_cleanup"] = initial_facts
        result["precontrol_ancestry"] = ancestry_facts
        result["continuation_cut"] = continuation_facts
    return result


def validate_model_receipt(
    receipt: Path, *, stopped_nand: Path, base_image: Path, target_image: Path
) -> dict[str, object]:
    supplied = load_object(receipt)
    schema = supplied.get("schema")
    require(schema in (SCHEMA, INITIAL_SCHEMA), "Unsupported terminal removal receipt")
    rows = object_value(supplied["evidence"])
    expected_fields = set(EvidenceFiles.__dataclass_fields__)
    provenance = None
    if schema == INITIAL_SCHEMA:
        expected_fields.remove("semantic_report")
        row = object_value(supplied["provenance"])
        require(set(row) == {"path", "bytes", "sha256"}, "Incomplete terminal provenance")
        provenance = Path(str_value(row["path"]))
        if not provenance.is_absolute():
            provenance = receipt.parent / provenance
        require(
            provenance.is_file()
            and not provenance.is_symlink()
            and provenance.stat().st_size == row["bytes"]
            and digest(provenance) == row["sha256"],
            "Terminal provenance changed",
        )
    require(set(rows) == expected_fields, "Terminal evidence set differs")
    paths: dict[str, Path] = {}
    for name, value in rows.items():
        row = object_value(value)
        path = Path(str_value(row["path"]))
        if not path.is_absolute():
            path = receipt.parent / path
        require(not path.is_symlink(), "Terminal evidence cannot be a symbolic link")
        if name != "backup_directory":
            require(
                path.stat().st_size == row["bytes"] and digest(path) == row["sha256"],
                "Terminal evidence changed: " + name,
            )
        paths[name] = path
    expected = create_model_receipt(
        EvidenceFiles(**paths),
        stopped_nand=stopped_nand,
        base_image=base_image,
        target_image=target_image,
        provenance=provenance,
    )
    require(supplied == expected, "Terminal receipt differs from the actual native evidence")
    return expected
