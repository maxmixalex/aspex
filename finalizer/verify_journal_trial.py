"""Verify the journal component's actual original I/O from its complete RSP wire.

This offline verifier does not import the live observer or start a model. It
checks exact register/memory replies, resident bytes, original instructions,
all call/return frames and the reopened journal chain. It grants no removal.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import struct
from collections import Counter
from itertools import pairwise
from pathlib import Path
from typing import Any

from finalizer.verify_capture import Wire, check
from firmware.compatibility import profile_bytes
from firmware.sb_gate import inspect
from migration.removal_protocol import PairState, Phase, classify_pair, decode, transition
from tools.arm_image import read_arm_image


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(run: Path, candidate: Path) -> dict[str, Any]:
    report = json.loads((run / "journal-run.json").read_text())
    image = json.loads((candidate / "candidate.json").read_text())
    check(
        report["status"] == "journal-component-completed" and not report.get("error"),
        "Trial did not complete",
    )
    check(sha(run / "observer.py") == report["observer_sha256"], "Observer source changed")
    sb = candidate / "aspex-journal-model-only-rev19148.sb"
    check(sha(sb) == image["candidate_sha256"] == report["candidate_sha256"], "Image identity")
    gate: Any = {}
    sections = inspect(sb.read_bytes(), gate)
    component = Path(image["component_directory"])
    check(sha(component / "build.json") == image["component_receipt_sha256"], "Component receipt")
    build = json.loads((component / "build.json").read_text())
    check(sha(component / "purge-core.elf") == build["elf_sha256"], "Component ELF")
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
        for i, off in enumerate(range(0, len(value), 1024)):
            block = value[off : off + 1024]
            pair(seq - 2 * (chunks - 1 - i), f"m{address + off:x},{len(block):x}", block)

    check(report["entry"]["r15"] == image["symbols"]["ax_fence_entry"], "Early entry PC")
    check(report["park"]["r15"] == image["symbols"]["ax_journal_trial_park"], "Natural park PC")
    registers(report["entry_seq"], report["entry"])
    registers(report["park_seq"], report["park"])
    check(
        report["park"]["r0"] == 0 and report["park_manager"] == 0,
        "Failed return or manager restored",
    )
    memory(report["park_manager_seq"], 0x91A4, bytes(4))
    mutex = bytes.fromhex(report["park_fs_mutex"])
    memory(report["park_fs_mutex_seq"], 0x1F84C, mutex)
    check(struct.unpack_from("<I", mutex, 8)[0] == 0, "FS lease remains held")
    symbol_lines = (component / "symbols.txt").read_text().splitlines()
    check(sha(component / "symbols.txt") == build["symbols_sha256"], "Symbol identity")
    symbols = {
        parts[2]: int(parts[0], 16) for line in symbol_lines if len(parts := line.split()) == 3
    }
    for side in ("low", "high"):
        guard = bytes.fromhex(report["stack_guards"][side])
        check(guard == struct.pack("<I", 0x41585053) * 4, "Stack guard differs")
        memory(
            report["stack_guard_sequences"][side],
            report["resident"]["base"] + symbols["ax_purge_stack_guard_" + side],
            guard,
        )
    resident = report["resident"]
    expected = bytearray(obj["payload"])
    for offset in obj["relocations"]:
        value = struct.unpack_from("<I", expected, offset)[0]
        struct.pack_into("<I", expected, offset, value + resident["base"])
    expected.extend(bytes(obj["bss"]))
    check(
        len(expected) == resident["bytes"]
        and hashlib.sha256(expected).hexdigest() == resident["sha256"],
        "Resident relocation identity",
    )
    memory(resident["wire_seq"], resident["base"], bytes(expected))
    stages = [row["stage"] for row in report["stages"]]
    check(stages in ([1, 2, 3, 4, 5], [1, 2, 6, 5]), "Incomplete journal lifecycle")
    for row in report["stages"]:
        check(row["status"] == 0, "Guest reported a failed boundary")
        memory(row["wire_seq"], row["state"], struct.pack("<Ii", row["stage"], row["status"]))
    with gzip.open(run / "original-io.json.gz", "rt") as io_stream:
        events = json.load(io_stream)
    writes = []
    handles: dict[int, tuple[int, bytes]] = {}
    latest: dict[int, bytes] = {}
    modes: Counter[str] = Counter()
    counts: Counter[str] = Counter()
    previous_sequence = 0
    for event in events:
        name, r = event["api"], event["registers"]
        counts[name] += 1
        check(event["registers_seq"] > previous_sequence, "I/O entry order changed")
        previous_sequence = event["registers_seq"]
        check(r["r15"] == event["pc"], "Original call PC differs")
        registers(event["registers_seq"], r)
        original = profile_bytes(
            sections, gate, 0xE8000, "host" if event["pc"] < 0x100000 else "hvmi", event["pc"], 8
        )
        check(original.hex() == event["instruction_hex"], "Original instruction mismatch")
        memory(event["instruction_seq"], event["pc"], original)
        check("returned" in event and event["return_sp"] == r["r13"], "Incomplete original call")
        register(event["return_pc_seq"], 15, r["r14"] & ~1)
        register(event["returned_seq"], 0, event["returned"])
        register(event["return_sp_seq"], 13, event["return_sp"])
        if name == "open":
            leaf = bytes.fromhex(event["name_hex"])
            mode = bytes.fromhex(event["mode_hex"]).split(b"\0", 1)[0]
            check(
                leaf in [(f"AXUR{i}.DAT\0").encode("utf-16le") for i in range(2)],
                "Foreign file opened",
            )
            slot = leaf[8] - ord("0")
            check(
                mode in (b"r", b"r+", b"w") and event["returned"] < 0x80000000,
                "Unknown/failed file mode",
            )
            memory(event["name_seq"], r["r0"], leaf)
            memory(event["mode_seq"], r["r1"], bytes.fromhex(event["mode_hex"]))
            descriptor = bytes.fromhex(event["handle_hex"])
            memory(event["handle_seq"], event["handle_address"], descriptor)
            check(
                descriptor[0] == 1 and descriptor[2] == {b"r": 1, b"r+": 3, b"w": 2}[mode],
                "Actual descriptor mode mismatch",
            )
            handles[event["returned"]] = (slot, mode)
            modes[mode.decode()] += 1
        elif name == "write":
            check(r["r0"] in handles and handles[r["r0"]][1] in (b"w", b"r+"), "Unowned write")
            check(r["r2"] == event["returned"] == 512, "Short original record write")
            value = bytes.fromhex(event["wire_hex"])
            memory(event["wire_seq"], r["r1"], value)
            record = decode(value)
            check(
                record.phase == Phase.PREPARING and record.transaction == b"MODEL-JOURNAL-01",
                "Trial escaped synthetic PREPARING scope",
            )
            writes.append(value)
        elif name == "read":
            check(r["r0"] in handles and r["r2"] in (1, 512), "Unowned/unbounded journal read")
            value = bytes.fromhex(event["output_hex"])
            check(event["returned"] == (512 if r["r2"] == 512 else 0), "Missing exact EOF/record")
            memory(event["output_seq"], r["r1"], value)
            if value:
                decode(value)
                latest[handles[r["r0"]][0]] = value
        elif name in ("close", "cache", "media"):
            check(event["returned"] == 0, "Original close/flush failed")
            if name == "close":
                handles.pop(r["r0"], None)
        elif name in ("raw_slot", "long_name"):
            memory(event["output_seq"], r["r2"], bytes.fromhex(event["output_hex"]))
    check(not handles, "File owners remain open")
    check(
        classify_pair(latest.get(0), latest.get(1)) == (PairState.CHAIN, 0), "Reopened pair differs"
    )
    check([decode(latest[i]).generation for i in (0, 1)] == [3, 2], "Wrong persisted generations")
    if stages == [1, 2, 3, 4, 5]:
        check([decode(w).generation for w in writes] == [1, 2, 3], "Wrong publication order")
        check(modes["w"] == 2 and modes["r+"] == 1, "Unexpected creation/update calls")
        for before, after in pairwise(writes):
            transition(decode(before), decode(after))
        check(writes[2] == latest[0] and writes[1] == latest[1], "Write/readback bytes differ")
    else:
        check(not writes and not modes["w"] and not modes["r+"], "Cold inspection mutated records")
    with gzip.open(run / "rsp-wire.jsonl.gz", "rb") as stream:
        wire = Wire(stream)
        for seq, command, value in sorted(checks):
            if seq > report["entry_seq"] and not wire.fence_started:
                wire.advance(report["entry_seq"])
                wire.fence_started = True
            wire.advance(seq)
            wire.exact_pair(seq, command, value)
            check(not wire.physical, "Physical-memory observer mode is not admitted")
        while wire.next():
            pass
    panel = report["panel"]
    check(panel["closed"] and panel["exit_code"] == 0 and panel["seed_unchanged"], "Model cleanup")
    return {
        "schema": "aspex.finalizer.journal-wire-verification.v1",
        "status": "verified",
        "candidate_sha256": image["candidate_sha256"],
        "wire_sha256": wire.hash.hexdigest(),
        "wire_records": wire.seq,
        "wire_bytes": wire.bytes,
        "exact_replies_checked": len(checks),
        "original_calls": dict(counts),
        "open_modes": dict(modes),
        "stages": stages,
        "journal_generations": [3, 2],
        "source_sha256": sha(Path(__file__)),
        "physical_device_test": False,
        "uninstall_accepted": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Preserve prior verification evidence")
    result = verify(args.run, args.candidate)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
