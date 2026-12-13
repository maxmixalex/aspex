"""Verify one native control-unlink interruption before a cold model resume.

This is a dedicated finalizer boundary, not a new stopped-seed provenance
schema. A cut is never a successful terminal park or stock-restoration proof.
"""

from __future__ import annotations

import gzip
import hashlib
import re
from pathlib import Path

from finalizer.admission import (
    RESIDENT_FORMAT,
    Admission,
    original_layout,
    reconstruct_package,
    relocated_image,
    resident_layout,
)
from finalizer.verify_capture import Wire
from migration.terminal_receipt import (
    GUARD,
    REPORT_SCHEMA,
    symbols_and_image,
    verify_native_registers,
)
from tools.json_data import int_value, list_value, load_object, object_value, str_value
from tools.model_checkpoint import NAND_BYTES, digest, identity, source_stream, stream_copy

CUT_STATUS = "interrupted-before-second-control-unlink"


def require(value: bool, message: str) -> None:
    if not value:
        raise ValueError(message)


def verify_native_cut_wire(
    report: dict[str, object], admission: Admission, elf_path: Path, wire_path: Path
) -> dict[str, object]:
    """Replay actual entry, code, admission, both unlink calls and cut guards."""
    require(
        report.get("schema") == REPORT_SCHEMA
        and report.get("status") == CUT_STATUS
        and report.get("cut_before_second_control") is True
        and report.get("preflight_only") is False
        and report.get("error") is None
        and admission.control_proof is not None
        and report.get("admission_sha256") == admission.sha256
        and not any(name in report for name in ("terminal", "park", "usb_output", "resume_cut")),
        "Expected a mode1 native cut, not a terminal or failed observation",
    )
    symbols = symbols_and_image(elf_path, admission)
    require("ax_sp_unlink" in symbols, "Missing actual control-unlink symbol")
    resident = object_value(report["resident"])
    base = int_value(resident["base"])
    image = relocated_image(admission, base)
    entry = object_value(report["entry"])
    entry_seq = int_value(report["entry_seq"])
    require(
        int_value(entry["r15"]) == original_layout(admission).addon_address
        and int_value(entry["cpsr"]) & 255 == 0x13,
        "Cut did not naturally enter the immutable finalizer",
    )
    events = [object_value(row) for row in list_value(report["control_unlink_entries"])]
    require(len(events) == 2, "Cut requires exactly two control-unlink entries")
    checks: list[tuple[int, str, str | dict[str, object]]] = []

    def memory(sequence: int, address: int, value: bytes) -> None:
        chunks = (len(value) + 1023) // 1024
        for index, offset in enumerate(range(0, len(value), 1024)):
            block = value[offset : offset + 1024]
            checks.append(
                (
                    sequence - 2 * (chunks - 1 - index),
                    f"m{address + offset:x},{len(block):x}",
                    block.hex(),
                )
            )

    def registers(sequence: int, values: dict[str, object]) -> None:
        checks.append((sequence, "registers", values))

    registers(entry_seq, entry)
    first_seq = int_value(events[0]["registers_seq"])
    require(
        entry_seq < int_value(resident["wire_seq"]) < first_seq,
        "Resident code was not read before the first control call",
    )
    memory(int_value(resident["wire_seq"]), base, image)
    package = object_value(report["package_memory"])
    package_raw = bytes.fromhex(str_value(package["raw_hex"]))
    canonical = reconstruct_package(package_raw, image, base)
    storage = resident_layout(admission, len(canonical))
    require(
        int_value(resident["wire_seq"]) < int_value(package["wire_seq"]) < first_seq
        and int_value(package["address"])
        == base + admission.code["image_bytes"] + admission.code["bss_bytes"]
        and package.get("format") == RESIDENT_FORMAT
        and package.get("canonical_bytes") == len(canonical)
        and package.get("stored_bytes") == storage.stored_bytes == len(package_raw)
        and package.get("canonical_sha256")
        == hashlib.sha256(canonical).hexdigest()
        == admission.sha256,
        "Cut admission evidence differs from the immutable package",
    )
    memory(int_value(package["wire_seq"]), int_value(package["address"]), package_raw)
    previous = int_value(package["wire_seq"])
    for index, event in enumerate(events):
        values = object_value(event["registers"])
        sequence = int_value(event["registers_seq"])
        name_seq = int_value(event["name_seq"])
        name = f"AXUR{index}.DAT\0".encode("utf-16le")
        require(
            previous < sequence
            and name_seq == sequence + 2
            and event.get("name_hex") == name.hex()
            and int_value(values["r15"]) == base + (symbols["ax_sp_unlink"] & ~1)
            and int_value(values["cpsr"]) & 0x3F
            == (0x13 | (0x20 if symbols["ax_sp_unlink"] & 1 else 0))
            and base + symbols["ax_purge_stack_bottom"]
            < int_value(values["r13"])
            <= base + symbols["ax_purge_stack_top"]
            and int_value(values["r13"]) % 8 == 0,
            "Control call order, name, PC or owned stack differs",
        )
        registers(sequence, values)
        memory(name_seq, int_value(values["r0"]), name)
        previous = name_seq
    cut_sequence = int_value(events[1]["registers_seq"])
    register_starts: dict[int, int] = {}
    guards = object_value(report["cut_stack_guard_sequences"])
    require(
        int_value(guards["low"]) == previous + 2 and int_value(guards["high"]) == previous + 4,
        "Both stack guards must be read at the stopped second control entry",
    )
    for side in ("low", "high"):
        memory(int_value(guards[side]), base + symbols["ax_purge_stack_guard_" + side], GUARD)
    require(
        len({seq for seq, _, _ in checks}) == len(checks) and min(seq for seq, _, _ in checks) > 1,
        "Overlapping or invalid cut observations",
    )
    opener = gzip.open if wire_path.suffix == ".gz" else Path.open
    with opener(wire_path, "rb") as stream:
        wire = Wire(stream)

        def advance() -> bool:
            if not wire.next():
                return False
            if wire.seq >= entry_seq:
                wire.fence_started = True
                row = wire.tail[-1]
                if row["direction"] == "tx":
                    body = str_value(row["body"])
                    readonly = (
                        body in {"?", "g"}
                        or re.fullmatch(r"p[0-9a-f]+|m[0-9a-f]+,[0-9a-f]+", body) is not None
                    )
                    allowed = (
                        readonly
                        or body in {"c", "s"}
                        or re.fullmatch(r"[Zz]1,[0-9a-f]+,2", body) is not None
                    )
                    require(allowed, "Unapproved command after native entry")
                    require(
                        wire.seq < cut_sequence or readonly,
                        "Resume or guest mutation after the second control entry",
                    )
            return True

        for sequence, command, value in sorted(checks):
            while wire.seq < sequence:
                require(advance(), "Cut evidence extends past the complete wire")
            if command == "registers":
                register_starts[sequence] = verify_native_registers(
                    wire, sequence, object_value(value)
                )
            else:
                wire.exact_pair(sequence, command, str_value(value))
            require(not wire.physical, "Cut evidence used physical memory mode")
        while advance():
            pass
        require(
            not wire.physical
            and wire.hash.hexdigest() == report["wire_sha256"]
            and wire.seq == int_value(report["wire_records"]),
            "Full cut wire differs from the closed observation",
        )
    require(
        register_starts[first_seq] > int_value(package["wire_seq"])
        and register_starts[cut_sequence] > int_value(events[0]["name_seq"]),
        "Control register snapshot overlaps earlier evidence",
    )
    return {
        "verified": True,
        "admission_sha256": admission.sha256,
        "wire_sha256": wire.hash.hexdigest(),
        "wire_records": wire.seq,
        "second_control_entry_sequence": register_starts[cut_sequence],
        "second_control_unexecuted": True,
        "stack_guards_verified": True,
    }


def validate_cut_source(
    seed: Path,
    installation_report: Path,
    cut_run: Path,
    *,
    candidate: Path,
    admission: Admission,
    elf_path: Path,
    binary: Path,
    binary_receipt: Path,
    model_identity: dict[str, object],
) -> dict[str, object]:
    """Accept only this closed native cut and its real updater ancestor."""
    report_path = cut_run / "report.json"
    wire_path = cut_run / "rsp-wire.jsonl.gz"
    cut_nand = cut_run / "nand-working.bin"
    files = (
        seed,
        installation_report,
        report_path,
        wire_path,
        cut_nand,
        candidate,
        candidate.parent / "candidate.json",
        candidate.parent / "admission.bin",
        elf_path,
        binary,
        binary_receipt,
    )
    before = {path: (identity(path), digest(path)) for path in files}
    report = load_object(report_path)
    ancestor = load_object(installation_report)
    candidate_sha = before[candidate][1]
    model_sha = before[binary][1]
    if ancestor.get("schema") == "aspex.model-replica-install-source.v1":
        from tools.model_replica_source import validate_source

        verified = validate_source(
            installation_report, candidate_sha256=candidate_sha, model_sha256=model_sha
        )
        ancestor_model = object_value(verified["model_identity"])
        ancestor_after = str_value(verified["final_nand_sha256"])
    else:
        require(
            ancestor.get("schema") == "aspex.runtime.model-install.v1"
            and ancestor.get("status") == "installed-and-readback-verified"
            and ancestor.get("error") is None
            and int_value(ancestor["exit_code"]) == 0
            and ancestor.get("seed_unchanged") is True
            and ancestor.get("physical_device_test") is False
            and ancestor.get("candidate_sha256") == candidate_sha
            and ancestor.get("qemu_sha256") == model_sha,
            "Cut ancestor is not the exact completed model installation",
        )
        copies = [
            object_value(row)
            for row in list_value(object_value(ancestor["usb_session"])["firmware_transfers"])
        ]
        require(
            len(copies) == 3
            and {str_value(row["tag"]) for row in copies} == {"0x50", "0x60", "0x70"}
            and all(
                row.get("matches_input") is True
                and row.get("original_bytes_sha256") == candidate_sha
                for row in copies
            ),
            "Cut ancestor lacks all three exact system readbacks",
        )
        ancestor_model = object_value(ancestor["qemu_identity"])
        ancestor_after = str_value(object_value(ancestor["nand"]).get("after_sha256"))
    require(
        object_value(ancestor_model["receipt"]).get("sha256") == before[binary_receipt][1]
        and ancestor_model.get("binary_sha256") == model_sha
        and all(
            ancestor_model.get(key) == model_identity.get(key)
            for key in ("vendor_manifest_sha256", "source_lock_sha256", "model_revision")
        )
        and report.get("model_identity") == model_identity,
        "Cut model or its build identity changed",
    )
    image = load_object(candidate.parent / "candidate.json")
    require(
        image.get("candidate_sha256") == candidate_sha
        and image.get("admission_sha256") == admission.sha256
        and before[candidate.parent / "admission.bin"][1] == admission.sha256
        and report.get("candidate_sha256") == candidate_sha
        and report.get("qemu_sha256") == model_sha
        and report.get("installation_report_sha256") == before[installation_report][1]
        and report.get("seed_sha256") == ancestor_after,
        "Cut candidate, admission or installation ancestry differs",
    )
    closed = object_value(report["closed"])
    panel = object_value(report["panel"])
    require(
        int_value(closed["process_exit"]) == 0
        and closed.get("normal_save") is False
        and int_value(closed["bytes"]) == NAND_BYTES
        and panel.get("closed") is True
        and int_value(panel["exit_code"]) == 0
        and panel.get("seed_unchanged") is True
        and panel.get("physical_device_test") is False
        and not panel.get("shutdown_errors")
        and panel.get("actions") == []
        and panel.get("candidate_sha256") == candidate_sha
        and panel.get("binary_sha256") == model_sha
        and panel.get("initial_nand_sha256") == report["seed_sha256"]
        and int_value(panel["nand_bytes"]) == NAND_BYTES
        and panel.get("final_nand_sha256") == closed.get("nand_sha256") == before[cut_nand][1]
        and cut_nand.stat().st_size == NAND_BYTES,
        "Cut did not close without SAVE on its exact stopped NAND",
    )
    with source_stream(seed) as stream:
        size, raw_sha = stream_copy(stream)
    require(raw_sha == closed["nand_sha256"], "Resume NAND differs from the closed cut")
    facts = verify_native_cut_wire(report, admission, elf_path, wire_path)
    require(report.get("independent_cut") == facts, "Cut lacks its independent closed-wire proof")
    for path, expected in before.items():
        require((identity(path), digest(path)) == expected, "Cut input changed during validation")
    return {
        "receipt_sha256": before[installation_report][1],
        "cut_report_sha256": before[report_path][1],
        "cut_wire_file_sha256": before[wire_path][1],
        "raw_sha256": raw_sha,
        "raw_bytes": size,
        "independent_cut": facts,
    }
