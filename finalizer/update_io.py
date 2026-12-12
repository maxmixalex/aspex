"""Passive observations of exact original r+ open/close and storage calls.

The caller supplies only real stops and read-only memory replies. This code
does not acquire a lease, call an original function or authorize a write.
Global call coverage is limited to the pinned entry points and observed
interval; it is not proof that all possible original writers are excluded.
"""

from __future__ import annotations

import struct
from collections import Counter
from typing import Any, Protocol

from finalizer.profile import UPDATE_IO_POINTS
from finalizer.raw_directory import require

CALL_NAMES = {
    name
    for name in UPDATE_IO_POINTS
    if name.startswith("io_")
    and name not in ("io_sector_dispatch", "io_data_abort", "io_prefetch_abort")
}


class Reader(Protocol):
    seq: int

    def read(self, address: int, size: int) -> bytes: ...
    def word(self, address: int) -> int: ...
    def system_registers(self) -> dict[str, str]: ...


def u32(data: bytes, offset: int) -> int:
    return int.from_bytes(data[offset : offset + 4], "little")


def handle(reader: Reader, descriptor: int) -> dict[str, Any]:
    table, count = reader.word(0x1F87C), reader.word(0x24068)
    require(0 < descriptor < count <= 4096, "Update handle outside original descriptor bounds")
    address = table + 44 * descriptor
    require(0x1000 <= table <= address <= 0xFFFFFFFF - 44, "Update handle table bound")
    raw = reader.read(address, 44)
    return {
        "table": table,
        "count": count,
        "handle": descriptor,
        "address": address,
        "raw_hex": raw.hex(),
        "wire_seq": reader.seq,
    }


def mutexes(reader: Reader) -> dict[str, Any]:
    fs = reader.word(0x1F878)
    require(fs in (0, 0x1F84C), "Original FS mutex pointer changed")
    result = {}
    for name, address in (("fs", fs), ("nand", 0x22050)):
        raw = reader.read(address, 16) if address else bytes(16)
        result[name] = {
            "address": address,
            "raw_hex": raw.hex(),
            "count": u32(raw, 8),
            "owner": u32(raw, 12),
            "wire_seq": reader.seq,
        }
    return result


def slot_identity(raw: bytes) -> tuple[bytes, int, int]:
    require(len(raw) == 32, "Update raw slot must be complete")
    cluster = int.from_bytes(raw[20:22], "little") << 16 | int.from_bytes(raw[26:28], "little")
    return raw[:11], cluster, u32(raw, 28)


class UpdateIOEvidence:
    def __init__(self) -> None:
        self.pending: list[dict[str, Any]] = []
        self.calls: Counter[str] = Counter()
        self.returns: Counter[str] = Counter()
        self.open_slots: dict[int, dict[str, Any]] = {}
        self.close_slots: dict[int, dict[str, Any]] = {}
        self.closed = self.branch_steps = self.faults = 0
        self.metadata_differences = self.faults_while_fs_owned = self.faults_while_nand_owned = 0
        self.lowest_owned_sp: int | None = None
        self.sectors: set[tuple[int, int]] = set()
        self.branch: dict[str, Any] | None = None

    def wanted_returns(self) -> set[int]:
        return {row["registers"]["r14"] & ~1 for row in self.pending}

    def returned(self, reader: Reader, regs: dict[str, int], thread: int) -> dict[str, Any] | None:
        for row in reversed(self.pending):
            before = row["registers"]
            if (
                regs["r15"] == before["r14"] & ~1
                and regs["r13"] == before["r13"]
                and thread == row["thread"]
            ):
                require(
                    not any(
                        other["thread"] == thread
                        for other in self.pending[self.pending.index(row) + 1 :]
                    ),
                    "Original I/O returned across an outstanding nested owner",
                )
                locks = mutexes(reader)
                name = row["name"]
                if name in ("io_fs_take", "io_nand_take"):
                    key = "fs" if name == "io_fs_take" else "nand"
                    require(
                        regs["r0"] == 0
                        and locks[key]["count"] > 0
                        and locks[key]["owner"] == thread,
                        "Original mutex take did not return with actual ownership",
                    )
                self.pending.remove(row)
                self.returns[name] += 1
                return {
                    "name": name,
                    "entry_wire_seq": row["entry_wire_seq"],
                    "parent_owned_sequence": row["parent_owned_sequence"],
                    "registers": regs,
                    "thread": thread,
                    "mutexes": locks,
                }
        return None

    def point(
        self,
        name: str,
        reader: Reader,
        regs: dict[str, int],
        thread: int,
        parent: dict[str, Any] | None,
        selected: dict[str, Any] | None,
    ) -> dict[str, Any]:
        locks = mutexes(reader)
        result: dict[str, Any] = {
            "name": name,
            "registers": regs,
            "thread": thread,
            "parent_owned_sequence": parent["sequence"] if parent else None,
            "mutexes": locks,
        }
        if parent:
            self.lowest_owned_sp = min(self.lowest_owned_sp or regs["r13"], regs["r13"])
        if name in CALL_NAMES:
            require(len(self.pending) < 64, "Original I/O pending-call bound")
            result["entry_wire_seq"] = reader.seq
            if name == "io_directory_write":
                # r3 + first stack argument points at the actual bounded write
                # body. Preserve it; do not interpret a successful return as a
                # complete transaction or a durable directory update.
                stack = reader.read(regs["r13"], 12)
                offset, length, flags = struct.unpack("<3I", stack)
                require(
                    length <= 4096 and regs["r3"] + offset <= 0xFFFFFFFF - length,
                    "Directory write bound",
                )
                body = reader.read(regs["r3"] + offset, length) if length else b""
                result.update(stack_hex=stack.hex(), body_hex=body.hex(), flags=flags)
            if name == "io_sector_write":
                self.sectors.add((regs["r0"], regs["r1"]))
            if name == "io_close_update" and parent and parent["name"] == "close":
                require(
                    regs["r14"] == 0x3DAE31, "Update close did not arrive through original close"
                )
                result["handle"] = handle(reader, regs["r0"])
            self.pending.append(dict(result))
            self.calls[name] += 1
            if parent:
                require(
                    name not in ("io_file_write", "io_truncate"),
                    "No-write probe reached write or truncate",
                )
            return result
        if name in ("io_data_abort", "io_prefetch_abort"):
            system = reader.system_registers()
            require(
                all(key in system and len(system[key]) == 8 for key in ("DFAR", "DFSR", "IFSR")),
                "Abort lacks original fault registers",
            )
            fs_owned = locks["fs"]["count"] > 0 and locks["fs"]["owner"] == thread
            nand_owned = locks["nand"]["count"] > 0 and locks["nand"]["owner"] == thread
            self.faults += 1
            self.faults_while_fs_owned += fs_owned
            self.faults_while_nand_owned += nand_owned
            result.update(
                system_registers_raw=system,
                fault_pc=regs["r14"] - (8 if name == "io_data_abort" else 4),
                fs_owned_by_faulting_thread=fs_owned,
                nand_owned_by_faulting_thread=nand_owned,
            )
            return result
        if name == "io_sector_dispatch":
            call = next(
                (
                    row
                    for row in reversed(self.pending)
                    if row["name"] == "io_sector_write" and row["thread"] == thread
                ),
                None,
            )
            require(call is not None, "Sector dispatch lacks actual wrapper entry")
            assert call is not None
            require(
                regs["r13"] == call["registers"]["r13"] - 28
                and regs["r1"] == call["registers"]["r1"]
                and regs["r2"] == call["registers"]["r2"],
                "Sector dispatch frame or arguments changed",
            )
            descriptor = reader.read(regs["r0"], 56)
            vtable = u32(descriptor, 0)
            require(
                reader.word(vtable + 28) == regs["r7"],
                "Sector callback differs from original vtable",
            )
            result.update(
                wrapper_entry_wire_seq=call["entry_wire_seq"],
                descriptor_address=regs["r0"],
                descriptor_hex=descriptor.hex(),
                vtable=vtable,
                callback=regs["r7"],
            )
            return result
        if parent is None or selected is None:
            return dict(result, selected=False)
        require(
            selected["open_entry_wire_seq"] == parent["sequence"] or parent["name"] == "close",
            "Update slot lacks selected open owner",
        )
        expected = bytes.fromhex(selected["raw_slot_hex"])
        if name == "update_open_slot":
            require(
                parent["name"] == "open_readonly"
                and regs["r13"] == parent["registers"]["r13"] - 84,
                "Update open slot has a different parent frame",
            )
            raw = reader.read(regs["r13"] + 32, 32)
            captured = handle(reader, regs["r4"])
            h = bytes.fromhex(captured["raw_hex"])
            # This copy has already advanced the directory handle by 32.
            # r0/r1 retain the raw-slot function's exact pre-advance token;
            # the later seek(-32) and constructor independently bind the
            # saved handle position. Do not confuse these two boundaries.
            require(
                h[0] == 1 and (regs["r0"], regs["r1"]) == tuple(selected["token"]),
                "Update open slot returned a different original directory token",
            )
            self.open_slots[parent["sequence"]] = result
        elif name in ("update_close_slot", "update_close_equal"):
            call = next(
                (
                    row
                    for row in reversed(self.pending)
                    if row["name"] == "io_close_update" and row["thread"] == thread
                ),
                None,
            )
            require(
                call is not None and parent["name"] == "close",
                "Update close slot lacks a natural close owner",
            )
            assert call is not None
            require(
                regs["r13"] == call["registers"]["r13"] - 40
                and regs["r7"] == selected["handle"] == parent["registers"]["r0"],
                "Update close frame or descriptor differs",
            )
            if name == "update_close_equal":
                size = u32(expected, 28)
                require(
                    parent["sequence"] in self.close_slots
                    and regs["r4"] == regs["r3"] == size
                    and bool(regs["cpsr"] & (1 << 30)),
                    "Update close length comparison changed or lacks actual equality",
                )
                self.branch = {"parent_sequence": parent["sequence"], "thread": thread}
                return dict(result, selected=True, length=size)
            captured = handle(reader, regs["r7"])
            h = bytes.fromhex(captured["raw_hex"])
            require(
                (u32(h, 28), (h[1] << 12) | u32(h, 32)) == tuple(selected["token"])
                and u32(h, 32) <= 4096 - 32,
                "Update close handle changed directory slot",
            )
            require(
                locks["fs"]["count"] > 0 and locks["fs"]["owner"] == thread,
                "Update close cache slot lacks original FS mutex owner",
            )
            address = regs["r0"] + u32(h, 32)
            require(
                0x1000 <= regs["r0"] <= address <= 0xFFFFFFFF - 32,
                "Update close cache buffer bound",
            )
            raw = reader.read(address, 32)
            result.update(buffer_address=address, cache_pin=reader.word(regs["r13"] + 16))
            self.close_slots[parent["sequence"]] = result
        else:
            raise ValueError("Unknown update I/O point: " + name)
        # All metadata bytes are retained separately. SFN, first cluster and
        # length are mandatory identities, not same-name/content heuristics.
        require(
            slot_identity(raw) == slot_identity(expected),
            "Update open/close changed SFN, cluster or length",
        )
        self.metadata_differences += raw != expected
        result.update(
            selected=True,
            handle=captured,
            raw_slot_hex=raw.hex(),
            selected_raw_slot_hex=expected.hex(),
            metadata_equal=raw == expected,
        )
        return result

    def stepped(self, address: int, after: int) -> None:
        if address == UPDATE_IO_POINTS["update_close_equal"][0] and self.branch is not None:
            require(after == 0x3B3268, "Original close did not take equal-length successor")
            self.close_slots[self.branch["parent_sequence"]]["equal_branch_stepped"] = True
            self.branch_steps += 1
            self.branch = None

    def file_closed(self, sequence: int, selected: dict[str, Any], result: int) -> dict[str, Any]:
        if result:
            return {"closed": False, "retained_owner": selected}
        before = self.open_slots.get(selected["open_entry_wire_seq"])
        after = self.close_slots.get(sequence)
        require(
            before is not None and after is not None and bool(after.get("equal_branch_stepped")),
            "Update file close lacks raw-slot and length-branch evidence",
        )
        assert before is not None and after is not None
        del self.open_slots[selected["open_entry_wire_seq"]]
        del self.close_slots[sequence]
        self.closed += 1
        return {
            "closed": True,
            "ordinal": selected["ordinal"],
            "open_slot_hex": before["raw_slot_hex"],
            "close_slot_hex": after["raw_slot_hex"],
            "metadata_equal": before["raw_slot_hex"] == after["raw_slot_hex"],
        }

    def summary(self, expected: int) -> dict[str, Any]:
        complete = (
            expected > 0
            and self.closed == self.branch_steps == expected
            and not self.open_slots
            and not self.close_slots
            and not self.pending
            and self.branch is None
            and self.calls == self.returns
        )
        return {
            "observed_update_open_close_pass": complete,
            "closed_files": self.closed,
            "equal_length_branches": self.branch_steps,
            "calls": dict(self.calls),
            "returns": dict(self.returns),
            "pending": [
                {
                    "name": row["name"],
                    "entry_wire_seq": row["entry_wire_seq"],
                    "thread": row["thread"],
                }
                for row in self.pending
            ],
            "retained_open_slots": len(self.open_slots),
            "retained_close_slots": len(self.close_slots),
            "metadata_differences": self.metadata_differences,
            "logical_sector_write_set": [list(key) for key in sorted(self.sectors)],
            "lowest_owned_call_sp": self.lowest_owned_sp,
            "observed_aborts": self.faults,
            "aborts_while_fs_owned": self.faults_while_fs_owned,
            "aborts_while_nand_owned": self.faults_while_nand_owned,
            "all_possible_write_paths_observed": False,
            "global_writer_exclusion_proven": False,
            "transaction_apply_available": False,
        }
