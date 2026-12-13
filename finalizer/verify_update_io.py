"""Independently audit a stopped r+ probe using its complete original RSP.

No live accumulator is imported. Base directory, constructor and release
checks are shared with the F5 verifier; all additional r+ storage boundaries,
mutex snapshots and equal-length branches are reconstructed here.
"""

from __future__ import annotations

import argparse
import hashlib
import struct
from collections import Counter
from pathlib import Path
from typing import Any

from finalizer.profile import LOCK_FAULT_POINTS, STOCK_TASK_BINDINGS, UPDATE_IO_POINTS
from finalizer.verify_capture import Audit, check, u32
from finalizer.verify_lock_evidence import LockAudit
from firmware.compatibility import profile_bytes
from tools.model_checkpoint import digest
from tools.run_resources import atomic_json


class UpdateAudit(Audit):
    def __init__(self, run: Path, image: Path) -> None:
        super().__init__(run, image, open_mode="r+")
        expected = {
            name: {"address": address, "bytes_hex": data}
            for name, (address, data) in UPDATE_IO_POINTS.items()
        }
        check(self.bindings.get("original_io_points") == expected, "Original I/O binding differs")
        self.io_pending: dict[int, dict[str, Any]] = {}
        self.io_calls: Counter[str] = Counter()
        self.io_returns: Counter[str] = Counter()
        self.open_slots: dict[int, bytes] = {}
        self.close_slots: dict[int, bytes] = {}
        self.equal_branches: set[int] = set()
        self.branch_pending: int | None = None
        self.closed = self.metadata_changes = self.aborts = 0
        self.fs_faults = self.nand_faults = 0
        self.sectors: set[tuple[int, int]] = set()
        self.stack_evidence: dict[str, Any] | None = None
        self.lock_audit = LockAudit(self) if "lock_fault_points" in self.bindings else None
        if self.lock_audit is not None:
            for key, profile in (
                ("lock_fault_points", LOCK_FAULT_POINTS),
                ("stock_task_layout_bindings", STOCK_TASK_BINDINGS),
            ):
                expected_points = {}
                for name, (address, code) in profile.items():
                    check(
                        profile_bytes(
                            self.sections,
                            self.gate,
                            0xE8000,
                            "host" if address < 0x100000 else "hvmi",
                            address,
                            8,
                        ).hex()
                        == code,
                        "Independent task/exception source fingerprint differs",
                    )
                    expected_points[name] = {"address": address, "bytes_hex": code}
                check(
                    self.bindings.get(key) == expected_points,
                    "Independent diagnostic binding differs",
                )

    def raw_pair(self, sequence: int, address: int, value: bytes) -> None:
        self.wire.exact_pair(sequence, f"m{address:x},{len(value):x}", value.hex())
        row = next(item for item in self.wire.tail if item["seq"] == sequence)
        check(not row["physical"], "Original I/O field was read in physical mode")

    def mutex_snapshot(self, event: dict[str, Any]) -> None:
        locks = event["mutexes"]
        check(set(locks) == {"fs", "nand"}, "I/O mutex set differs")
        for name, fixed in (("fs", 0x1F84C), ("nand", 0x22050)):
            row = locks[name]
            raw = bytes.fromhex(row["raw_hex"])
            check(
                len(raw) == 16 and (u32(raw, 8), u32(raw, 12)) == (row["count"], row["owner"]),
                "Mutex fields differ from raw object",
            )
            if name == "fs":
                check(row["address"] in (0, fixed), "FS mutex identity differs")
                self.raw_pair(
                    row["wire_seq"] - (2 if row["address"] else 0),
                    0x1F878,
                    struct.pack("<I", row["address"]),
                )
            else:
                check(row["address"] == fixed, "NAND mutex identity differs")
            if row["address"]:
                self.raw_pair(row["wire_seq"], fixed, raw)
            else:
                check(raw == bytes(16), "Uninitialized mutex invented fields")

    def update_handle(self, row: dict[str, Any]) -> bytes:
        raw = bytes.fromhex(row["raw_hex"])
        check(
            len(raw) == 44
            and 0 < row["handle"] < row["count"] <= 4096
            and row["address"] == row["table"] + 44 * row["handle"],
            "Update handle index differs",
        )
        self.raw_pair(row["wire_seq"] - 4, 0x1F87C, struct.pack("<I", row["table"]))
        self.raw_pair(row["wire_seq"] - 2, 0x24068, struct.pack("<I", row["count"]))
        self.raw_pair(row["wire_seq"], row["address"], raw)
        return raw

    def io_event(self, event: dict[str, Any]) -> None:
        assert self.stop_event is not None
        name, r = event["name"], event["registers"]
        self.mutex_snapshot(event)
        if event["kind"] == "original_io_return":
            sequence = event["entry_wire_seq"]
            check(sequence in self.io_pending, "I/O return has no natural call")
            before = self.io_pending[sequence]
            call = before["registers"]
            check(
                name == before["name"]
                and event["thread"] == before["thread"]
                and r["r13"] == call["r13"]
                and r["r15"] == call["r14"] & ~1
                and event["parent_owned_sequence"] == before["parent_owned_sequence"],
                "I/O return frame or owner differs",
            )
            check(
                not any(
                    seq > sequence and item["thread"] == event["thread"]
                    for seq, item in self.io_pending.items()
                ),
                "I/O returned over nested owner",
            )
            if name in ("io_fs_take", "io_nand_take"):
                lock = event["mutexes"]["fs" if name == "io_fs_take" else "nand"]
                check(
                    r["r0"] == 0 and lock["count"] > 0 and lock["owner"] == event["thread"],
                    "Mutex take lacks actual ownership",
                )
            del self.io_pending[sequence]
            self.io_returns[name] += 1
            return
        check(
            name in UPDATE_IO_POINTS and r["r15"] == UPDATE_IO_POINTS[name][0],
            "I/O point address differs",
        )
        expected_code = bytes.fromhex(UPDATE_IO_POINTS[name][1])
        check(
            self.wire.memory(r["r15"], 8, self.stop_event["wire_seq"]) == expected_code,
            "I/O instruction differs from pinned original source",
        )
        sequence = event.get("parent_owned_sequence")
        parent = self.pending.get(sequence) if sequence is not None else None
        if sequence is not None:
            check(
                parent is not None
                and event["thread"] == parent["thread"] == self.thread
                and self.arena is not None
                and self.arena + 4096 < r["r13"] <= parent["registers"]["r13"],
                "I/O parent is not a live owned original call",
            )
        if name.startswith("io_") and name not in (
            "io_sector_dispatch",
            "io_data_abort",
            "io_prefetch_abort",
        ):
            entry = event["entry_wire_seq"]
            check(
                entry not in self.io_pending and len(self.io_pending) < 64,
                "Repeated or unbounded I/O entry",
            )
            self.io_pending[entry] = event
            self.io_calls[name] += 1
            check(
                parent is None or name not in ("io_file_write", "io_truncate"),
                "Owned no-write probe reached write or truncate",
            )
            if name == "io_sector_write":
                self.sectors.add((r["r0"], r["r1"]))
            elif name == "io_directory_write":
                stack = self.wire.memory(r["r13"], 12, self.stop_event["wire_seq"])
                offset, length, flags = struct.unpack("<3I", stack)
                check(
                    stack.hex() == event["stack_hex"]
                    and length <= 4096
                    and flags == event["flags"],
                    "Directory write extent differs",
                )
                actual = (
                    self.wire.memory(r["r3"] + offset, length, self.stop_event["wire_seq"])
                    if length
                    else b""
                )
                check(actual.hex() == event["body_hex"], "Directory write bytes differ")
            elif name == "io_close_update" and parent and parent["name"] == "close":
                raw = self.update_handle(event["handle"])
                check(
                    r["r14"] == 0x3DAE31
                    and self.live is not None
                    and r["r0"] == event["handle"]["handle"] == self.live["handle"]
                    and raw[0] == 1,
                    "Close-update is not the live original file owner",
                )
            return
        if name in ("io_data_abort", "io_prefetch_abort"):
            system = event["system_registers_raw"]
            check(
                {"DFAR", "DFSR", "IFSR"} <= set(system),
                "Original abort lacks precise fault registers",
            )
            for i, (key, value) in enumerate(system.items()):
                check(
                    key in self.wire.system_fields and len(value) == 8,
                    "Fault field lacks original XML identity",
                )
                self.wire.exact_pair(
                    event["wire_seq"] - 2 * (len(system) - 1 - i),
                    f"p{self.wire.system_fields[key]:x}",
                    value,
                )
            check(
                event["fault_pc"] == r["r14"] - (8 if name == "io_data_abort" else 4),
                "Abort return correction differs",
            )
            fs, nand = (
                event["mutexes"][key]["count"] > 0
                and event["mutexes"][key]["owner"] == event["thread"]
                for key in ("fs", "nand")
            )
            check(
                event["fs_owned_by_faulting_thread"] == fs
                and event["nand_owned_by_faulting_thread"] == nand,
                "Fault lock ownership differs",
            )
            self.aborts += 1
            self.fs_faults += fs
            self.nand_faults += nand
            return
        if name == "io_sector_dispatch":
            call = self.io_pending.get(event["wrapper_entry_wire_seq"])
            check(
                call is not None
                and call["name"] == "io_sector_write"
                and call["thread"] == event["thread"],
                "Sector dispatch has no actual wrapper",
            )
            assert call is not None
            check(
                r["r13"] == call["registers"]["r13"] - 28
                and (r["r1"], r["r2"]) == (call["registers"]["r1"], call["registers"]["r2"]),
                "Sector dispatch arguments differ",
            )
            raw = self.wire.memory(r["r0"], 56, self.stop_event["wire_seq"])
            check(
                raw.hex() == event["descriptor_hex"]
                and r["r0"] == event["descriptor_address"]
                and u32(raw, 0) == event["vtable"],
                "Sector descriptor differs",
            )
            target = self.wire.memory(u32(raw, 0) + 28, 4, self.stop_event["wire_seq"])
            check(u32(target, 0) == r["r7"] == event["callback"], "Actual write callback differs")
            return
        if not event.get("selected"):
            check(parent is None or self.selected is None, "Owned update slot was discarded")
            return
        check(
            parent is not None and self.selected is not None,
            "Selected update point lacks live parent",
        )
        assert parent is not None and self.selected is not None
        assert sequence is not None
        expected = bytes.fromhex(self.selected["raw_slot_hex"])
        if name == "update_open_slot":
            h = self.update_handle(event["handle"])
            check(
                parent["name"] == "open_readonly"
                and r["r13"] == parent["registers"]["r13"] - 84
                and [r["r0"], r["r1"]] == self.selected["token"]
                and h[0] == 1
                and r["r4"] == event["handle"]["handle"],
                "Update-open frame, raw token or handle differs",
            )
            raw = self.wire.memory(r["r13"] + 32, 32, self.stop_event["wire_seq"])
            self.open_slots[sequence] = raw
        elif name in ("update_close_slot", "update_close_equal"):
            calls = [
                row
                for row in self.io_pending.values()
                if row["name"] == "io_close_update" and row["thread"] == event["thread"]
            ]
            check(
                len(calls) == 1 and self.live is not None and parent["name"] == "close",
                "Close-slot has no unique close-update owner",
            )
            assert self.live is not None
            check(
                r["r13"] == calls[0]["registers"]["r13"] - 40
                and r["r7"] == self.live["handle"] == parent["registers"]["r0"],
                "Close-slot frame or handle differs",
            )
            if name == "update_close_equal":
                check(
                    sequence in self.close_slots
                    and r["r4"] == r["r3"] == u32(expected, 28) == event["length"]
                    and bool(r["cpsr"] & (1 << 30)),
                    "Close equality is not actual raw/handle length equality",
                )
                self.branch_pending = sequence
                return
            h = self.update_handle(event["handle"])
            check(
                (u32(h, 28), (h[1] << 12) | u32(h, 32)) == tuple(self.selected["token"])
                and u32(h, 32) <= 4096 - 32
                and event["buffer_address"] == r["r0"] + u32(h, 32),
                "Close raw slot position differs",
            )
            fs = event["mutexes"]["fs"]
            check(
                fs["count"] > 0 and fs["owner"] == event["thread"],
                "Close cache read lacks FS ownership",
            )
            raw = self.wire.memory(event["buffer_address"], 32, self.stop_event["wire_seq"])
            pin = self.wire.memory(r["r13"] + 16, 4, self.stop_event["wire_seq"])
            check(u32(pin, 0) == event["cache_pin"], "Close cache pin differs")
            self.close_slots[sequence] = raw
        else:
            raise ValueError("Unexpected selected update point")
        check(
            raw[:11] == expected[:11]
            and raw[20:22] == expected[20:22]
            and raw[26:32] == expected[26:32],
            "Raw SFN, cluster or length changed",
        )
        check(
            raw.hex() == event["raw_slot_hex"]
            and expected.hex() == event["selected_raw_slot_hex"]
            and event["metadata_equal"] == (raw == expected),
            "Raw metadata evidence differs",
        )
        self.metadata_changes += raw != expected

    def event(self, event: dict[str, Any]) -> None:
        before_live = dict(self.live) if self.live else None
        super().event(event)
        kind = event["kind"]
        if kind in ("original_io_point", "original_io_return"):
            self.io_event(event)
        elif (
            kind == "single_step"
            and event["address"] == 0x3B322E
            and event["after_pc"] != event["address"]
            and self.branch_pending is not None
        ):
            check(event["after_pc"] == 0x3B3268, "Close did not take exact no-length-update branch")
            self.equal_branches.add(self.branch_pending)
            self.branch_pending = None
        elif (
            kind == "call_return" and event["name"] == "close" and before_live and self.live is None
        ):
            open_sequence, close_sequence = (
                before_live["open_entry_wire_seq"],
                event["entry_wire_seq"],
            )
            check(
                open_sequence in self.open_slots
                and close_sequence in self.close_slots
                and close_sequence in self.equal_branches,
                "Closed update handle lacks complete raw-slot chain",
            )
            before, after = self.open_slots.pop(open_sequence), self.close_slots.pop(close_sequence)
            self.equal_branches.remove(close_sequence)
            check(
                event.get("update_io")
                == {
                    "closed": True,
                    "ordinal": before_live["ordinal"],
                    "open_slot_hex": before.hex(),
                    "close_slot_hex": after.hex(),
                    "metadata_equal": before == after,
                },
                "Update close summary differs from actual source reads",
            )
            self.closed += 1
        elif kind == "call_entry" and event["name"] == "release_raw":
            check(
                not self.io_pending
                and not self.open_slots
                and not self.close_slots
                and not self.equal_branches,
                "Arena release with retained I/O owner",
            )
        elif kind == "pre_release":
            assert self.arena is not None and self.stop_event is not None
            row = event["stack_evidence"]
            check(
                (row["address"], row["bytes"]) == (self.arena + 4100, 16380),
                "Stack readback extent differs",
            )
            raw = self.wire.memory(row["address"], row["bytes"], self.stop_event["wire_seq"])
            first = next((i for i, value in enumerate(raw) if value != 0xA5), len(raw))
            expected = {
                "address": self.arena + 4100,
                "bytes": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "first_overwritten_address": self.arena + 4100 + first
                if first < len(raw)
                else None,
                "observed_overwrite_depth": len(raw) - first,
                "worst_case_stack_bound_proven": False,
            }
            check(
                row == expected
                and (self.run / "owned-stack-before-release.bin").read_bytes() == raw,
                "Stack evidence differs from actual complete RSP readback",
            )
            self.stack_evidence = expected
        if self.lock_audit is not None:
            self.lock_audit.event(event)

    def verify(self) -> dict[str, Any]:
        result = super().verify()
        check(
            self.closed == len(self.files) * 2 > 0
            and self.io_calls == self.io_returns
            and not self.io_pending
            and not self.open_slots
            and not self.close_slots
            and not self.equal_branches
            and self.branch_pending is None,
            "Independent update lifecycle incomplete",
        )
        observed = self.report["assessment"]["original_update_io"]
        independent = {
            "closed_files": self.closed,
            "equal_length_branches": self.closed,
            "calls": dict(self.io_calls),
            "returns": dict(self.io_returns),
            "metadata_differences": self.metadata_changes,
            "logical_sector_write_set": [list(item) for item in sorted(self.sectors)],
            "observed_aborts": self.aborts,
            "aborts_while_fs_owned": self.fs_faults,
            "aborts_while_nand_owned": self.nand_faults,
        }
        check(
            all(observed[key] == value for key, value in independent.items()),
            "I/O summary differs from independent wire reconstruction",
        )
        result.update(
            original_update_io=independent,
            explicit_content_reads=0,
            all_possible_write_paths_observed=False,
            global_writer_exclusion_proven=False,
            model_only=True,
            stack_evidence=self.stack_evidence,
        )
        check(self.stack_evidence is not None, "Missing independent whole-stack readback")
        if self.lock_audit is not None:
            result["independent_lock_fault_and_tasks"] = self.lock_audit.result()
            check(
                self.report["assessment"]["original_created_task_lists"]
                == self.lock_audit.snapshots,
                "Task snapshot report differs from independent wire reconstruction",
            )
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    check(not args.out.exists(), "A new independent verification receipt is required")
    result = UpdateAudit(args.run, args.candidate_dir).verify()
    result["verifier_sha256"] = digest(Path(__file__))
    result["base_verifier_sha256"] = digest(Path(__file__).with_name("verify_capture.py"))
    atomic_json(args.out, result)
    print(
        {
            "verified": True,
            "out": str(args.out),
            "closed_files": result["original_update_io"]["closed_files"],
        }
    )


if __name__ == "__main__":
    main()
