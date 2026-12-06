#!/usr/bin/env python3
"""Read-only audit of original Apps START, AXRT/AXF execution and GraphPad saves.

The package image is relocated here from its on-disk offsets and compared byte
for byte with the image observed after the real original-OS loader returned.
No emulator, guest operation, compiler or original firmware is required.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import struct
import sys
import zlib
from pathlib import Path
from typing import Literal, TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from emulator.contracts import (
    Call,
    Capture,
    CatalogSnapshot,
    CatalogUI,
    LoadedImage,
    RuntimeModule,
    ScopeState,
    Snapshot,
)
from tools.json_data import (
    bool_value,
    decode_object,
    int_value,
    list_value,
    load_object,
    object_value,
    str_value,
)


class Package(TypedDict):
    path: str
    sha256: str
    app_id: int
    version: int
    image_bytes: int
    bss_bytes: int
    entry_offset: int
    stack_bytes: int
    metadata_bytes: int
    relocations: list[int]
    payload: bytes


class PageRecord(TypedDict):
    bytes: int
    sha256: str
    sequence: int
    cursor: list[int]
    crc32: str
    set_pixels: list[list[int]]


class FileSequence(TypedDict):
    file: str
    mode: int
    open_call: int
    close_call: int
    close_status: int
    eof_call: int | None
    eof_return: int | None


def snapshot(value: object) -> Snapshot:
    record = object_value(value, "CPU snapshot")
    registers = object_value(record["registers"], "registers")
    return {
        "wire_seq": int_value(record["wire_seq"]),
        "registers": {name: int_value(number) for name, number in registers.items()},
    }


def capture_record(value: object) -> Capture:
    record = object_value(value, "capture")
    result: Capture = {}
    if "hex" in record:
        result["hex"] = str_value(record["hex"])
    if "sha256" in record:
        result["sha256"] = str_value(record["sha256"])
    if "captured_bytes" in record:
        result["captured_bytes"] = int_value(record["captured_bytes"])
    if "truncated" in record:
        result["truncated"] = bool_value(record["truncated"])
    if "text" in record:
        result["text"] = str_value(record["text"])
    return result


def image_record(value: object) -> LoadedImage:
    record = object_value(value, "loaded image")
    return {
        "app_id": int_value(record["app_id"]),
        "version": int_value(record["version"]),
        "image_bytes": int_value(record["image_bytes"]),
        "bss_bytes": int_value(record["bss_bytes"]),
        "entry_offset": int_value(record["entry_offset"]),
        "allocation": int_value(record["allocation"]),
        "allocation_bytes": int_value(record["allocation_bytes"]),
        "base": int_value(record["base"]),
        "stack_bottom": int_value(record["stack_bottom"]),
        "stack_top": int_value(record["stack_top"]),
    }


def module_record(value: object) -> RuntimeModule:
    record = object_value(value, "Runtime module")
    return {
        "base": int_value(record["base"]),
        "entry": int_value(record["entry"]),
        "version": int_value(record["version"]),
        "file_sha256": str_value(record["file_sha256"]),
        "image_bytes": int_value(record["image_bytes"]),
        "image_sha256": str_value(record["image_sha256"]),
        "expected_relocated_sha256": str_value(record["expected_relocated_sha256"]),
        "relocation_matches": bool_value(record["relocation_matches"]),
        "bss_bytes": int_value(record["bss_bytes"]),
        "fresh_bss_zero": bool_value(record["fresh_bss_zero"]),
    }


def catalog_record(value: object) -> CatalogSnapshot:
    record = object_value(value, "Catalog snapshot")
    result: CatalogSnapshot = {}
    if "ui" in record:
        ui = object_value(record["ui"], "Catalog UI")
        selected: CatalogUI = {"is_apps_catalog": bool_value(ui["is_apps_catalog"])}
        if selected["is_apps_catalog"]:
            selected["selected_type"] = int_value(ui["selected_type"])
            selected["selected_address"] = int_value(ui["selected_address"])
            selected["selected_name"] = str_value(ui["selected_name"])
            selected["selected_row"] = int_value(ui["selected_row"])
        result["ui"] = selected
    return result


def scope_record(value: object) -> ScopeState:
    record = object_value(value, "resource scope")
    return {
        "address": int_value(record["address"]),
        "hex": str_value(record["hex"]),
        "magic": int_value(record["magic"]),
        "app_id": int_value(record["app_id"]),
        "owned_bytes": int_value(record["owned_bytes"]),
        "next_token": int_value(record["next_token"]),
        "backend": int_value(record["backend"]),
        "files": int_value(record["files"]),
        "blocks": int_value(record["blocks"]),
        "surface": int_value(record["surface"]),
    }


def memory_record(value: object) -> str | dict[str, str]:
    if isinstance(value, str):
        return value
    return {key: str_value(item) for key, item in object_value(value, "memory capture").items()}


def observed_call(value: object) -> Call:
    """Validate the JSON fields used by this audit without inventing evidence."""
    record = object_value(value, "completed call")
    result: Call = {
        "id": int_value(record["id"]),
        "name": str_value(record["name"]),
        "entry": snapshot(record["entry"]),
        "return": snapshot(record["return"]),
        "return_signed": int_value(record["return_signed"]),
    }
    if "loaded_image" in record:
        result["loaded_image"] = image_record(record["loaded_image"])
    if "module" in record:
        result["module"] = module_record(record["module"]) if record["module"] is not None else None
    if "catalog_before" in record:
        result["catalog_before"] = catalog_record(record["catalog_before"])
    if "scope_after" in record:
        result["scope_after"] = scope_record(record["scope_after"])
    if "read_data" in record:
        result["read_data"] = capture_record(record["read_data"])
    if "write_data" in record:
        result["write_data"] = capture_record(record["write_data"])
    if "file_name" in record:
        result["file_name"] = capture_record(record["file_name"])
    if "image_hex" in record:
        result["image_hex"] = memory_record(record["image_hex"])
    if "bss_hex" in record:
        result["bss_hex"] = memory_record(record["bss_hex"])
    if "call_hex" in record:
        result["call_hex"] = memory_record(record["call_hex"])
    if "request_hex" in record:
        result["request_hex"] = memory_record(record["request_hex"])
    if "g0_before_hex" in record:
        result["g0_before_hex"] = memory_record(record["g0_before_hex"])
    if "g0_after_hex" in record:
        result["g0_after_hex"] = memory_record(record["g0_after_hex"])
    return result


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition: object, message: str) -> None:
    if not condition:
        raise ValueError(message)


def relocate(payload: bytes, offsets: list[int], base: int, memory_bytes: int) -> bytes:
    result = bytearray(payload)
    require(offsets == sorted(set(offsets)), "relocations must be sorted and unique")
    for offset in offsets:
        require(offset % 4 == 0 and offset + 4 <= len(result), "relocation site outside image")
        target = struct.unpack_from("<I", result, offset)[0]
        require(target < memory_bytes and target + base <= 0xFFFFFFFF, "relocation target")
        struct.pack_into("<I", result, offset, target + base)
    return bytes(result)


def package(path: Path) -> Package:
    data = path.read_bytes()
    require(len(data) >= 128 and data[:8] == b"AXF5APP\0", "AXF magic and length")
    version, header_bytes = struct.unpack_from("<HH", data, 8)
    require(version == 2 and header_bytes == 128, "this GUI audit requires AXF v2")
    h = struct.unpack_from("<19I", data, 12)
    metadata_bytes, entry_kind = struct.unpack_from("<II", data, 120)
    require(entry_kind == 1 and metadata_bytes % 4 == 0, "AXF GUI metadata layout")
    require(h[0] == 0x50926 and h[7] == sum(h[8:11]), "AXF architecture/section sizes")
    image_offset = 128 + metadata_bytes
    end = image_offset + h[7]
    require(end + 4 * h[13] == len(data), "AXF exact length")
    require(zlib.crc32(data[:84] + bytes(4) + data[88:]) & 0xFFFFFFFF == h[18], "AXF CRC")
    relocs = list(struct.unpack_from(f"<{h[13]}I", data, end))
    return {
        "path": str(path),
        "sha256": digest(data),
        "app_id": h[4],
        "version": h[5],
        "image_bytes": h[7],
        "bss_bytes": h[11],
        "entry_offset": h[12],
        "stack_bytes": h[14],
        "metadata_bytes": metadata_bytes,
        "relocations": relocs,
        "payload": data[image_offset:end],
    }


def interval(call: Call) -> tuple[int, int]:
    return call["entry"]["wire_seq"], call["return"]["wire_seq"]


def contains(parent: Call, child: Call) -> bool:
    a, b = interval(parent)
    c, d = interval(child)
    return a < c < d < b


def registers_preserved(call: Call) -> bool:
    before = call["entry"]["registers"]
    after = call["return"]["registers"]
    return all(before[f"r{i}"] == after[f"r{i}"] for i in (*range(4, 12), 13))


def successful_capture(call: Call, key: Literal["write_data", "read_data"]) -> bytes:
    capture = call[key]
    data = bytes.fromhex(capture["hex"])
    require(not capture["truncated"], "file capture is truncated")
    require(len(data) == capture["captured_bytes"] == call["return_signed"], "actual byte count")
    require(digest(data) == capture["sha256"], "captured file SHA")
    return data


def page_record(data: bytes) -> PageRecord:
    require(len(data) == 752, "GraphPad page length")
    words = struct.unpack_from("<8I", data)
    require(words[0] == 0x44505841 and words[1] == 1, "GraphPad page magic/version")
    require(words[3:5] == (120, 48), "GraphPad page dimensions")
    require(words[5] < 120 and words[6] < 48, "GraphPad cursor bounds")
    require(zlib.crc32(data[:28] + bytes(4) + data[32:]) & 0xFFFFFFFF == words[7], "page CRC")
    pixels = [
        [bit % 120, bit // 120]
        for bit in range(120 * 48)
        if data[32 + (bit >> 3)] & (1 << (bit & 7))
    ]
    return {
        "bytes": len(data),
        "sha256": digest(data),
        "sequence": words[2],
        "cursor": list(words[5:7]),
        "crc32": f"{words[7]:08x}",
        "set_pixels": pixels,
    }


def file_sequence(call: Call, entry: Call, calls: list[Call], mode: int) -> FileSequence:
    token = call["entry"]["registers"]["r1"]
    opened = max(
        (
            c
            for c in calls
            if c["name"] == "ax_app_file_open_named"
            and contains(entry, c)
            and c["return_signed"] == token
            and c["return"]["wire_seq"] < call["entry"]["wire_seq"]
        ),
        key=lambda c: c["return"]["wire_seq"],
    )
    require(opened["entry"]["registers"]["r2"] == mode, "original named file open mode")
    closed = min(
        (
            c
            for c in calls
            if c["name"] == "ax_app_file_close"
            and contains(entry, c)
            and c["entry"]["registers"]["r1"] == token
            and c["entry"]["wire_seq"] > call["return"]["wire_seq"]
        ),
        key=lambda c: c["entry"]["wire_seq"],
    )
    require(closed["return_signed"] == 0, "file close failed")
    eof = None
    if mode == 1:
        eof = next(
            c
            for c in calls
            if c["name"] == "ax_app_file_read"
            and contains(entry, c)
            and c["entry"]["registers"]["r1"] == token
            and call["return"]["wire_seq"] < c["entry"]["wire_seq"] < closed["entry"]["wire_seq"]
            and c["return_signed"] == 0
        )
    return {
        "file": opened["file_name"]["text"],
        "mode": mode,
        "open_call": opened["id"],
        "close_call": closed["id"],
        "close_status": closed["return_signed"],
        "eof_call": eof["id"] if eof else None,
        "eof_return": eof["return_signed"] if eof else None,
    }


def audit(
    run_dir: Path,
    package_path: Path,
    *,
    ui_review: Path | None = None,
    require_save: bool = False,
    expected_page_sha256: str | None = None,
) -> dict[str, object]:
    run_dir = run_dir.resolve()
    run_path, calls_path = run_dir / "run.json", run_dir / "observations.json"
    run, observed = load_object(run_path), load_object(calls_path)
    calls = [observed_call(value) for value in list_value(observed["calls"])]
    app = package(package_path.resolve())
    require(run["exit_code"] == 0 and not run.get("error"), "run did not complete normally")
    require(not observed["pending"], "unfinished observed calls")
    require(run["physical_device_test"] is False, "unexpected evidence environment")
    require(
        bool_value(run["post_jump_write_guard_enabled"]), "post-boot observer guard not enabled"
    )
    command = [str_value(value) for value in list_value(run["qemu_command"])]
    require("tcg,tb-size=64" in command, "unexpected host TCG budget")
    observer = run_dir / "observer-source.py"
    source_hashes = object_value(run["sources"], "observer sources")
    require(
        file_digest(observer) == source_hashes["catalog/tools/observe_catalog.py"],
        "observer snapshot identity",
    )
    wire_path = run_dir / "rsp-wire.jsonl.gz"
    wire_records = 0
    last_write_sequence = int_value(run["last_allowed_guest_write_wire_seq"])
    with gzip.open(wire_path, "rt") as stream:
        for line in stream:
            item = decode_object(line, "RSP wire record")
            wire_records += 1
            sequence = int_value(item["seq"])
            require(sequence == wire_records, "RSP wire sequence discontinuity")
            if item["direction"] != "tx" or sequence <= last_write_sequence:
                continue
            body = str_value(item["body"])
            require(not body.startswith(("M", "X", "P", "G", "Z0")), "post-boot guest write")
            require(
                not (len(body) > 1 and body[0] in "cs" and body[1] in "0123456789abcdef"),
                "forced guest resume address",
            )
    require(wire_records > 0, "empty observation wire")
    runtime_hashes = {
        str_value(object_value(value, "Runtime input")["sha256"])
        for value in list_value(run["runtime_inputs"])
    }

    invocations = []
    for entry in calls:
        if entry["name"] != "file_app_entry" or entry["loaded_image"]["app_id"] != app["app_id"]:
            continue
        image = entry["loaded_image"]
        require(image["version"] == app["version"], "observed application version")
        load = max(
            (
                c
                for c in calls
                if c["name"] == "axl_load"
                and c.get("loaded_image") == image
                and c["return"]["wire_seq"] < entry["entry"]["wire_seq"]
            ),
            key=lambda c: c["return"]["wire_seq"],
        )
        expected = relocate(
            app["payload"], app["relocations"], image["base"], app["image_bytes"] + app["bss_bytes"]
        )
        actual = bytes.fromhex(str_value(load["image_hex"]))
        require(expected == actual, "actual AXF image differs from independently relocated package")
        require(
            bytes.fromhex(str_value(load["bss_hex"])) == bytes(app["bss_bytes"]), "fresh AXF BSS"
        )
        regs = entry["entry"]["registers"]
        require(regs["r15"] == image["base"] + app["entry_offset"], "actual ARM entry address")
        require(regs["cpsr"] & 0x20 == 0, "entry was not ARM state")
        require(regs["r13"] == image["stack_top"] and regs["r13"] % 8 == 0, "private stack entry")
        require(image["stack_top"] - image["stack_bottom"] == app["stack_bytes"], "stack extent")
        require(bytes.fromhex(str_value(entry["call_hex"])) == bytes(12), "GUI argc/argv contract")
        require(entry["return_signed"] == 0 and registers_preserved(entry), "ARM result/registers")
        require(
            str_value(entry["g0_before_hex"]) == str_value(entry["g0_after_hex"]),
            "GraphPad G0 surface ownership",
        )
        boot = next(c for c in calls if c["name"] == "ax_boot_call" and contains(c, entry))
        activate = next(
            c for c in calls if c["name"] == "ax_catalog_class_activate" and contains(c, boot)
        )
        start = next(
            c for c in calls if c["name"] == "original_catalog_start" and contains(c, activate)
        )
        native = next(c for c in calls if c["name"] == "axl_native_call" and contains(c, entry))
        require(
            all(registers_preserved(c) for c in [boot, activate, native]), "call-chain registers"
        )
        selected = start["catalog_before"]["ui"]
        require(
            selected["is_apps_catalog"] and selected["selected_type"] == 15, "stock Apps selection"
        )
        require(
            selected["selected_address"] == activate["entry"]["registers"]["r0"],
            "selected App callback",
        )
        require(boot["return_signed"] == activate["return_signed"] == 0, "stock activation return")
        request = struct.unpack("<8I", bytes.fromhex(str_value(boot["request_hex"])))
        require(request[:5] == (2, 0, 0, app["app_id"], 0), "boot GUI request")
        module = boot["module"]
        if module is None:
            raise ValueError("missing AXRT module evidence")
        require(module["relocation_matches"] and module["fresh_bss_zero"], "AXRT image evidence")
        require(module["file_sha256"] in runtime_hashes, "AXRT identity")
        scope = next(c for c in calls if c["name"] == "ax_services_end" and contains(boot, c))
        require(scope["return_signed"] == 0, "scope cleanup return")
        require(
            all(
                scope["scope_after"][key] == 0
                for key in ("magic", "owned_bytes", "files", "blocks", "surface")
            ),
            "scope cleanup state",
        )
        allocations = {}
        allocation_count = release_count = 0
        for call in sorted(
            (c for c in calls if contains(boot, c)), key=lambda c: c["entry"]["wire_seq"]
        ):
            if call["name"] == "ax_stock_allocate" and call["return"]["registers"]["r0"]:
                pointer = call["return"]["registers"]["r0"]
                require(pointer not in allocations, "allocation alias before release")
                allocations[pointer] = call["entry"]["registers"]["r0"]
                allocation_count += 1
            elif call["name"] == "ax_stock_release":
                pointer = call["entry"]["registers"]["r0"]
                require(pointer in allocations, "unmatched observed release")
                del allocations[pointer]
                release_count += 1
        require(not allocations, "outstanding observed Runtime-owned allocation")
        keys = [
            c["return_signed"]
            for c in sorted(calls, key=lambda c: c["entry"]["wire_seq"])
            if c["name"] == "key_wait" and contains(entry, c)
        ]
        writes = [c for c in calls if c["name"] == "ax_app_file_write" and contains(entry, c)]
        reads = [
            c
            for c in calls
            if c["name"] == "ax_app_file_read" and contains(entry, c) and c["return_signed"] == 752
        ]
        saves = []
        for write in writes:
            content = successful_capture(write, "write_data")
            page = page_record(content)
            read = min(
                (c for c in reads if c["entry"]["wire_seq"] > write["return"]["wire_seq"]),
                key=lambda c: c["entry"]["wire_seq"],
            )
            require(successful_capture(read, "read_data") == content, "save readback differs")
            write_file = file_sequence(write, entry, calls, 2)
            read_file = file_sequence(read, entry, calls, 1)
            require(write_file["file"] == read_file["file"], "save and readback file names")
            saves.append(
                dict(
                    file=write_file["file"],
                    write_call=write["id"],
                    read_call=read["id"],
                    write_sequence=write_file,
                    read_sequence=read_file,
                    **page,
                )
            )
        if require_save:
            require(saves and 4 in keys, "no actual SAVE interaction")
        first_write = min(
            (c["entry"]["wire_seq"] for c in writes), default=entry["return"]["wire_seq"]
        )
        initial_pages = []
        for read in reads:
            if read["return"]["wire_seq"] >= first_write:
                continue
            content = successful_capture(read, "read_data")
            page = page_record(content)
            initial_pages.append(
                dict(
                    read_call=read["id"],
                    before_first_write=True,
                    read_sequence=file_sequence(read, entry, calls, 1),
                    **page,
                )
            )
        if expected_page_sha256:
            require(
                any(page["sha256"] == expected_page_sha256 for page in initial_pages),
                "expected page was not loaded before this invocation's first write",
            )
        invocations.append(
            {
                "native_call": entry["id"],
                "original_start_call": start["id"],
                "selected_name": selected["selected_name"],
                "selected_row": selected["selected_row"],
                "app_id": app["app_id"],
                "app_version": app["version"],
                "module_version": module["version"],
                "module_sha256": module["file_sha256"],
                "actual_image_sha256": digest(actual),
                "independently_relocated_sha256": digest(expected),
                "relocation_count": len(app["relocations"]),
                "image_base": image["base"],
                "private_stack_bottom": image["stack_bottom"],
                "private_stack_top": image["stack_top"],
                "arm_state": True,
                "argc_zero": True,
                "return_status": entry["return_signed"],
                "callee_saved_and_sp_preserved": True,
                "fresh_bss_bytes": app["bss_bytes"],
                "g0_exact_at_application_return": True,
                "scope_after": scope["scope_after"],
                "observed_allocations": allocation_count,
                "observed_releases": release_count,
                "key_values": keys,
                "saves": saves,
                "initial_pages": initial_pages,
            }
        )
    require(invocations, "no GraphPad invocation observed")
    actions = [
        object_value(value, "normal UI action") for value in list_value(run["normal_ui_actions"])
    ]
    require(
        [a["action"] for a in actions[-2:]] == ["key:shift", "key:esc"], "normal OFF input missing"
    )
    require(
        all(
            int_value(interval["elapsed_us"]) >= int_value(interval["requested_us"])
            for action in actions
            for interval in [object_value(action["down_interval"], "key down interval")]
        ),
        "input hold timing",
    )
    checkpoint = run_dir / "nand-checkpoint.bin.gz"
    require(file_digest(checkpoint) == run["checkpoint_sha256"], "checkpoint gzip identity")
    with gzip.open(checkpoint, "rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest() == run["nand_final_sha256"],
            "checkpoint raw identity",
        )
    ui = load_object(ui_review) if ui_review else None
    if ui:
        require(ui["run_sha256"] == file_digest(run_path), "visual review run identity")
        for value in list_value(ui["screens"]):
            screen = object_value(value, "reviewed screenshot")
            require(
                file_digest(run_dir / str_value(screen["file"])) == screen["sha256"],
                "reviewed screenshot identity",
            )
    return {
        "schema": "aspex.catalog.graphpad-audit.v1",
        "passed": True,
        "physical_device_test": False,
        "run": str(run_dir),
        "run_sha256": file_digest(run_path),
        "observations_sha256": file_digest(calls_path),
        "wire_sha256": file_digest(wire_path),
        "wire_records": wire_records,
        "post_boot_guest_writes": 0,
        "bootstrap_sha256": run["bootstrap_sha256"],
        "candidate_sha256": run["candidate_sha256"],
        "qemu_sha256": run["qemu_sha256"],
        "runtime_inputs": run["runtime_inputs"],
        "package": {k: v for k, v in app.items() if k != "payload"},
        "invocations": invocations,
        "checkpoint_sha256": run["checkpoint_sha256"],
        "nand_sha256": run["nand_final_sha256"],
        "normal_off_inputs": True,
        "visual_review": ui,
        "limitations": [
            "This is original Rev19148 OS execution in the stated model, not physical Rev17818 hardware.",
            "The baseline bootstrap and Runtime hashes remain distinct from the later final revisions.",
            "A zero-length BSS has no bytes to test; this app does not establish nonempty BSS initialization.",
            "Allocation pairing covers the instrumented Runtime adapter; the bootstrap's outer AXRT allocation is outside those dynamic breakpoints.",
            "File readback proves the observed write/read/close sequence; cross-process page persistence requires the later cold-run comparison.",
            "UI meanings come from the separately hash-bound visual review, not image recognition inside this audit.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ui-review", type=Path)
    parser.add_argument("--require-save", action="store_true")
    parser.add_argument("--expected-page-sha256")
    args = parser.parse_args()
    try:
        result = audit(
            args.run,
            args.package,
            ui_review=args.ui_review,
            require_save=args.require_save,
            expected_page_sha256=args.expected_page_sha256,
        )
    except (ValueError, TypeError, KeyError, StopIteration, OSError, struct.error) as exc:
        result = {"schema": "aspex.catalog.graphpad-audit.v1", "passed": False, "error": repr(exc)}
    result["auditor_sha256"] = file_digest(Path(__file__))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(
        json.dumps(
            {"passed": result["passed"], "output": str(args.output), "error": result.get("error")}
        )
    )
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
