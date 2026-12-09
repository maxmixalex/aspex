"""Reconstruct original FAT-chain evidence from a complete natural-boot wire.

This verifier does not import the live observer or execute a model. It checks
all native call/return and marker bytes, the real volume geometry, every raw
directory slot to zero, and every actual normalized FAT value. Allocation
evidence alone never authorizes file transformation, deletion or restoration.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import struct
from collections import Counter
from pathlib import Path
from typing import Any

from finalizer.verify_capture import Wire, check
from firmware.compatibility import profile_bytes
from firmware.sb_gate import inspect
from tools.arm_image import read_arm_image

EOF = 0xF0305008


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(run: Path, candidate: Path) -> dict[str, Any]:
    report = json.loads((run / "chain-run.json").read_text())
    image = json.loads((candidate / "candidate.json").read_text())
    check(
        report["schema"] == "aspex.finalizer.chain-model-observation.v1"
        and report["status"] == "chain-component-completed"
        and not report.get("error")
        and image["schema"] == "aspex.finalizer.chain-model-image.v1",
        "Read-only allocation trial did not complete",
    )
    check(sha(run / "observer.py") == report["observer_sha256"], "Observer source changed")
    sb = candidate / "aspex-chain-model-only-rev19148.sb"
    check(sha(sb) == image["candidate_sha256"] == report["candidate_sha256"], "Image identity")
    gate: Any = {}
    sections = inspect(sb.read_bytes(), gate)
    component = Path(image["component_directory"])
    check(sha(component / "build.json") == image["component_receipt_sha256"], "Component receipt")
    build = json.loads((component / "build.json").read_text())
    check(
        build["entry_target"] == "ax_stock_chain_trial"
        and build["stock_chain_adapter_linked"]
        and not build["stock_purge_adapter_linked"]
        and sha(component / "purge-core.elf") == build["elf_sha256"],
        "Wrong or changed component",
    )
    obj = read_arm_image(component / "purge-core.elf", entry_symbol="ax_runtime_dispatch")
    checks: list[tuple[int, str, str]] = []

    def pair(seq: int, command: str, value: bytes) -> None:
        checks.append((seq, command, value.hex()))

    def register(seq: int, index: int, value: int) -> None:
        pair(seq, f"p{index:x}", struct.pack("<I", value))

    def registers(seq: int, values: dict[str, int]) -> None:
        for i in range(16):
            register(seq - 2 * (16 - i), i, values[f"r{i}"])
        register(seq, 25, values["cpsr"])

    def memory(seq: int, address: int, value: bytes) -> None:
        chunks = (len(value) + 1023) // 1024
        for i, offset in enumerate(range(0, len(value), 1024)):
            block = value[offset : offset + 1024]
            pair(seq - 2 * (chunks - 1 - i), f"m{address + offset:x},{len(block):x}", block)

    check(report["entry"]["r15"] == image["symbols"]["ax_fence_entry"], "Early entry PC")
    check(report["park"]["r15"] == image["symbols"]["ax_journal_trial_park"], "Natural park PC")
    registers(report["entry_seq"], report["entry"])
    registers(report["park_seq"], report["park"])
    check(report["park"]["r0"] == report["park_manager"] == 0, "Failed park or restored manager")
    memory(report["park_manager_seq"], 0x91A4, bytes(4))
    mutex = bytes.fromhex(report["park_fs_mutex"])
    memory(report["park_fs_mutex_seq"], 0x1F84C, mutex)
    check(struct.unpack_from("<I", mutex, 8)[0] == 0, "FS owner was not released")
    symbol_lines = (component / "symbols.txt").read_text().splitlines()
    check(sha(component / "symbols.txt") == build["symbols_sha256"], "Symbol identity")
    symbols = {
        parts[2]: int(parts[0], 16) for line in symbol_lines if len(parts := line.split()) == 3
    }
    resident = report["resident"]
    expected = bytearray(obj["payload"])
    for offset in obj["relocations"]:
        value = struct.unpack_from("<I", expected, offset)[0]
        struct.pack_into("<I", expected, offset, value + resident["base"])
    expected.extend(bytes(obj["bss"]))
    check(
        len(expected) == resident["bytes"]
        and hashlib.sha256(expected).hexdigest() == resident["sha256"],
        "Resident bytes/relocations/BSS differ",
    )
    memory(resident["wire_seq"], resident["base"], bytes(expected))
    for side in ("low", "high"):
        guard = bytes.fromhex(report["stack_guards"][side])
        check(guard == struct.pack("<I", 0x41585053) * 4, "Stack guard differs")
        memory(
            report["stack_guard_sequences"][side],
            resident["base"] + symbols["ax_purge_stack_guard_" + side],
            guard,
        )
    stages = report["stages"]
    stage_ids = [row["stage"] for row in stages]
    check(
        stage_ids[:2] == [1, 2]
        and len(stages) > 3
        and stage_ids[2:-1] == [4] * (len(stages) - 3)
        and stage_ids[-1] == 6,
        "Incomplete chain census lifecycle",
    )
    volume = bytes.fromhex(stages[1]["volume_hex"])
    memory(stages[1]["volume_seq"], 0x1A6B4, volume)
    check(
        stages[1]["volume_pointer"] == 0x1A6B4 and stages[1]["volume_count"] == 1,
        "Original filesystem does not own the single fixed drive table",
    )
    memory(stages[1]["volume_pointer_seq"], 0x1F884, struct.pack("<I", 0x1A6B4))
    memory(stages[1]["volume_count_seq"], 0x24064, struct.pack("<I", 1))
    geometry = (
        struct.unpack_from("<I", volume, 0)[0],
        volume[4],
        struct.unpack_from("<I", volume, 16)[0],
        volume[44],
        struct.unpack_from("<H", volume, 6)[0],
        struct.unpack_from("<I", volume, 40)[0],
        struct.unpack_from("<I", volume, 60)[0],
        struct.unpack_from("<I", volume, 64)[0],
    )
    sector_bytes, cluster_sectors, total_sectors, kind, fat, data, shift, mask = geometry
    check(
        sector_bytes in (512, 1024, 2048, 4096)
        and cluster_sectors in (1, 2, 4, 8, 16, 32, 64, 128)
        and kind in (1, 2, 3)
        and 0 < fat < data < total_sectors
        and shift in (9, 10, 11, 12)
        and 1 << shift == sector_bytes
        and mask == sector_bytes - 1
        and volume[68] != 0,
        "Original volume geometry is not the validated fixed drive",
    )
    cluster_limit = (total_sectors - data) // cluster_sectors + 2
    check(cluster_limit <= 65536, "Volume exceeds fixed allocation bound")
    with gzip.open(run / "original-io.json.gz", "rt") as stream:
        events = json.load(stream)
    counts: Counter[str] = Counter()
    previous = 0
    apis = {
        "first": 0x3B0D58,
        "chain_next": 0x108720,
        "raw_slot": 0x108D34,
        "close": 0x28F58,
        "cache": 0x108408,
        "media": 0x3B5A80,
    }
    for event in events:
        name, r = event["api"], event["registers"]
        check(name in apis and event["pc"] == r["r15"] == apis[name], "Unexpected original call")
        check(
            resident["base"] <= (r["r14"] & ~1) < resident["base"] + len(obj["payload"]),
            "Native call was not owned by the resident census",
        )
        check(event["registers_seq"] > previous, "Native call order differs")
        previous = event["registers_seq"]
        counts[name] += 1
        registers(event["registers_seq"], r)
        original = profile_bytes(
            sections, gate, 0xE8000, "host" if r["r15"] < 0x100000 else "hvmi", r["r15"], 8
        )
        check(original.hex() == event["instruction_hex"], "Native instruction differs")
        memory(event["instruction_seq"], r["r15"], original)
        check("returned" in event and event["return_sp"] == r["r13"], "Unclosed native frame")
        register(event["return_pc_seq"], 15, r["r14"] & ~1)
        register(event["returned_seq"], 0, event["returned"])
        register(event["return_sp_seq"], 13, event["return_sp"])
        if name == "raw_slot":
            register(event["returned_r1_seq"], 1, event["returned_r1"])
            memory(event["output_seq"], r["r2"], bytes.fromhex(event["output_hex"]))
        elif name == "chain_next":
            check(r["r0"] == 0 and 2 <= r["r1"] < cluster_limit, "Wrong native drive/cluster")
        elif name == "first":
            check(event["returned"] < 4096 and event["pattern_hex"] == "2a2e2a00", "Directory open")
            memory(event["pattern_seq"], r["r1"], b"*.*\0")
            memory(event["output_seq"], r["r0"], bytes.fromhex(event["output_hex"]))
        else:
            check(event["returned"] == 0, "Original close/flush failed")
    files: list[dict[str, Any]] = []
    all_slots: list[dict[str, Any]] = []
    allocated: set[int] = set()
    last_sequence = 0
    event_at = 0
    directory: int | None = None
    terminated = False
    for row in stages:
        check(row["status"] == 0, "Failed guest stage")
        state = resident["base"] + symbols["ax_stock_chain_trial_state"]
        check(row["state"] == state, "Marker owner differs")
        memory(row["wire_seq"], state, struct.pack("<Ii", row["stage"], row["status"]))
        header = bytes.fromhex(row["header_hex"])
        memory(row["header_seq"], state, header)
        stage, status, index, low, high, count, prior_files = struct.unpack_from("<7I", header)
        check((stage, status) == (row["stage"], 0), "Marker fields differ")
        group = []
        while event_at < len(events) and events[event_at]["registers_seq"] < row["wire_seq"]:
            event = events[event_at]
            check(event["registers_seq"] > last_sequence, "Call crosses marker ordering")
            check(event["return_sp_seq"] < row["wire_seq"], "Marker preceded native return")
            group.append(event)
            event_at += 1
        last_sequence = row["header_seq"]
        if stage == 1:
            check(not group and not count and not prior_files, "Unexpected pre-census operation")
            continue
        check(struct.unpack_from("<8I", header, 60) == geometry, "Guest geometry differs")
        if stage == 2:
            check(not group, "Geometry admission invoked filesystem operations")
            continue
        if stage == 6:
            check(
                terminated
                and prior_files == len(files)
                and [item["api"] for item in group] == ["close", "cache", "media"]
                and group[0]["registers"]["r0"] == directory,
                "Incomplete final directory close and barriers",
            )
            continue
        check(not terminated and index == len(all_slots), "Raw traversal skipped or repeated slot")
        if directory is None:
            check(bool(group) and group[0]["api"] == "first", "Missing actual directory owner")
            directory = group.pop(0)["returned"]
        check(bool(group) and group[0]["api"] == "raw_slot", "Marker lacks its original raw read")
        raw_call, *chain_calls = group
        raw = header[28:60]
        check(
            raw_call["registers"]["r0"] == directory
            and raw_call["registers"]["r1"] == index
            and raw_call["registers"]["r2"] == state + 28
            and raw_call["returned"] == low
            and raw_call["returned_r1"] == high
            and (low or high)
            and not high & 0x80000000
            and bytes.fromhex(raw_call["output_hex"]) == raw
            and prior_files == len(files),
            "Raw slot/token/order differs from the actual native result",
        )
        slot = {"index": index, "token": [low, high], "raw_hex": raw.hex()}
        all_slots.append(slot)
        if raw[0] in (0, 0xE5) or raw[11] == 15:
            check(not count and not chain_calls, "Non-file raw slot owns a chain")
            terminated = raw[0] == 0
            continue
        check(not raw[11] & 0x18, "Non-file entry cannot be purged as a file")
        links_raw = bytes.fromhex(row.get("links_hex", ""))
        check(len(links_raw) == count * 8 == len(chain_calls) * 8, "Partial allocation list")
        if count:
            address = resident["base"] + symbols["ax_stock_chain_trial_links"]
            check(row["links_address"] == address, "Links outside resident owner")
            memory(row["links_seq"], address, links_raw)
        links = list(struct.iter_unpack("<II", links_raw))
        first = int.from_bytes(raw[20:22], "little") << 16 | int.from_bytes(raw[26:28], "little")
        size = int.from_bytes(raw[28:32], "little")
        cluster_bytes = sector_bytes * cluster_sectors
        check(
            (first == 0 and size == 0 and count == 0)
            or (
                count
                and first == links[0][0]
                and count >= (size + cluster_bytes - 1) // cluster_bytes
            ),
            "Complete chain does not cover the file's original extent",
        )
        for i, ((cluster, following), call) in enumerate(zip(links, chain_calls, strict=True)):
            check(
                call["api"] == "chain_next"
                and call["registers"]["r1"] == cluster
                and call["returned"] == following
                and 2 <= cluster < cluster_limit
                and cluster not in allocated
                and following == (EOF if i + 1 == count else links[i + 1][0]),
                "Native allocation differs, cycles, overlaps, or lacks exact EOF",
            )
            allocated.add(cluster)
        files.append(
            slot
            | {
                "ordinal": len(files) + 1,
                "bytes": size,
                "first_cluster": first,
                "links": links,
                "links_sha256": hashlib.sha256(links_raw).hexdigest(),
            }
        )
    check(
        event_at == len(events) and terminated and bool(files),
        "Unaccounted native I/O or missing EOF",
    )
    with gzip.open(run / "rsp-wire.jsonl.gz", "rb") as wire_stream:
        wire = Wire(wire_stream)
        for seq, command, value in sorted(checks):
            if seq > report["entry_seq"] and not wire.fence_started:
                wire.advance(report["entry_seq"])
                wire.fence_started = True
            wire.advance(seq)
            wire.exact_pair(seq, command, value)
            check(not wire.physical, "Physical memory mode is not admitted")
        while wire.next():
            pass
    panel = report["panel"]
    check(panel["closed"] and panel["exit_code"] == 0 and panel["seed_unchanged"], "Model cleanup")
    return {
        "schema": "aspex.finalizer.original-chain-verification.v1",
        "status": "verified",
        "candidate_sha256": image["candidate_sha256"],
        "run_sha256": sha(run / "chain-run.json"),
        "wire_sha256": wire.hash.hexdigest(),
        "wire_records": wire.seq,
        "wire_bytes": wire.bytes,
        "exact_replies_checked": len(checks),
        "original_calls": dict(counts),
        "volume_hex": volume.hex(),
        "geometry": list(geometry),
        "files": files,
        "raw_slots": all_slots,
        "allocated_clusters": len(allocated),
        "source_sha256": sha(Path(__file__)),
        "physical_device_test": False,
        "global_writer_exclusion_proven": False,
        "uninstall_accepted": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("run", "candidate", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Preserve previous verification evidence")
    result = verify(args.run, args.candidate)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(
        json.dumps(
            {key: result[key] for key in ("status", "wire_records", "allocated_clusters")}
            | {"files": len(result["files"])}
        )
    )


if __name__ == "__main__":
    main()
