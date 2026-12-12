"""Reconstruct task-ring and selected fault/pager evidence from original RSP.

This verifier does not import the live collector or pager accumulator.
"""

from __future__ import annotations

import hashlib
import struct
from typing import Any, Protocol

from finalizer.profile import LOCK_FAULT_PC, LOCK_FAULT_POINTS
from finalizer.verify_capture import Wire, check, u32


class View(Protocol):
    wire: Wire
    stop_event: dict[str, Any] | None
    thread: int | None
    sections: dict[str, bytes]

    def raw_pair(self, sequence: int, address: int, value: bytes) -> None: ...
    def mutex_snapshot(self, event: dict[str, Any]) -> None: ...


class LockAudit:
    def __init__(self, audit: View) -> None:
        self.a = audit
        self.snapshot: dict[str, Any] | None = None
        self.snapshots: dict[str, Any] = {}
        self.faults: list[dict[str, Any]] = []
        self.target: dict[str, Any] | None = None
        self.page: dict[str, Any] | None = None
        self.page_done = self.resumed = False
        self.lock_pending: list[dict[str, Any]] = []
        self.takes = self.gives = self.handler_points = self.handler_steps = 0
        self.last_step: dict[str, Any] | None = None

    def task(self, event: dict[str, Any]) -> None:
        name, kind, seq = event["snapshot"], event["kind"], event["wire_seq"]
        if kind == "original_task_list_header":
            check(
                self.snapshot is None
                and name not in self.snapshots
                and name in ("entry", "before_release"),
                "Unexpected task snapshot scope",
            )
            for i, (key, address) in enumerate(
                (("head", 0x1BB94), ("count", 0x1BB7C), ("current", 0x1BB90), ("execute", 0x1BB8C))
            ):
                self.a.raw_pair(seq - 6 + i * 2, address, struct.pack("<I", event[key]))
            check(
                event["count"] <= 64 and bool(event["head"]) == bool(event["count"]),
                "Task header extent differs",
            )
            self.snapshot = {
                "header": event,
                "next": event["head"],
                "nodes": {},
                "hash": hashlib.sha256(),
            }
            return
        check(self.snapshot is not None, "Task record without actual header")
        assert self.snapshot is not None
        state, header = self.snapshot, self.snapshot["header"]
        check(name == header["snapshot"], "Task snapshot name changed")
        nodes = state["nodes"]
        if kind == "original_task_list_node":
            address, raw = event["address"], bytes.fromhex(event["raw_hex"])
            check(
                address == state["next"]
                and address not in nodes
                and address % 4 == 0
                and 0x1000 <= address <= 0x80000 - 156
                and len(raw) == 156
                and event["index"] == len(nodes) < header["count"],
                "Task ring node extent differs",
            )
            self.a.raw_pair(seq, address, raw)
            fields = {
                "next": 144,
                "previous": 148,
                "stack_start": 12,
                "stack_end": 16,
                "stack_bytes": 20,
                "saved_sp": 8,
                "name_pointer": 44,
                "entry": 72,
                "input": 76,
                "state": 52,
                "suspending": 60,
            }
            check(
                u32(raw, 0) == 0x54485244
                and all(event[key] == u32(raw, offset) for key, offset in fields.items()),
                "Task fields differ from complete raw TCB",
            )
            nodes[address] = (event["next"], event["previous"])
            state["hash"].update(struct.pack("<I", address) + raw)
            state["next"] = event["next"]
            return
        check(kind == "original_task_list_complete", "Unknown task record")
        self.a.raw_pair(seq - 2, 0x1BB94, struct.pack("<I", header["head"]))
        self.a.raw_pair(seq, 0x1BB7C, struct.pack("<I", header["count"]))
        check(
            state["next"] == header["head"]
            and len(nodes) == header["count"]
            and all(
                n in nodes and p in nodes and nodes[n][1] == address and nodes[p][0] == address
                for address, (n, p) in nodes.items()
            ),
            "Created ring is not exact reciprocal cycle",
        )
        check(
            all(event[key] == header[key] for key in ("head", "count", "current", "execute"))
            and event["created_objects"] == len(nodes)
            and event["address_and_record_stream_sha256"] == state["hash"].hexdigest()
            and event["current_is_created"] == (header["current"] in nodes)
            and event["execute_is_created"] == (header["execute"] in nodes)
            and event["complete_created_ring"]
            and not event["interrupts_and_deferred_callbacks_enumerated"]
            and not event["global_writer_exclusion_proven"],
            "Task-ring completion receipt differs",
        )
        self.snapshots[name] = {
            key: value for key, value in event.items() if key not in ("kind", "snapshot")
        }
        self.snapshot = None

    def system(self, values: dict[str, str], sequence: int) -> None:
        check({"DFAR", "DFSR", "IFSR"} <= set(values), "Missing exact fault status registers")
        for i, (key, value) in enumerate(values.items()):
            check(key in self.a.wire.system_fields and len(value) == 8, "Unbound fault register")
            self.a.wire.exact_pair(
                sequence - 2 * (len(values) - 1 - i), f"p{self.a.wire.system_fields[key]:x}", value
            )

    def mutex(self, row: dict[str, Any]) -> dict[str, Any]:
        raw = bytes.fromhex(row["raw_hex"])
        check(
            row["address"] == 0x22050
            and len(raw) == 64
            and (row["count"], row["owner"]) == (u32(raw, 8), u32(raw, 12)),
            "Pager mutex fields differ",
        )
        self.a.raw_pair(row["wire_seq"] - 2, 0x22050, raw)
        self.a.raw_pair(row["wire_seq"], 0x8001C0C0, struct.pack("<I", row["guest_us"]))
        return row

    def handler(self, event: dict[str, Any]) -> None:
        name, r, thread = event["name"], event["registers"], event["thread"]
        assert self.a.stop_event is not None
        address, code = LOCK_FAULT_POINTS[name]
        check(
            r["r15"] == address
            and not event["exception_is_failure"]
            and self.a.wire.memory(address, 8, self.a.stop_event["wire_seq"]).hex() == code,
            "Handler instruction differs from pinned source",
        )
        self.a.mutex_snapshot(event)
        self.handler_points += 1
        check(self.handler_points <= 512, "Handler event bound exceeded")
        fs, nand = event["mutexes"]["fs"], event["mutexes"]["nand"]
        if name == "fault_resume":
            check(
                self.target is not None and self.page_done and not self.resumed,
                "Resume lacks target fault and completed fill",
            )
            assert self.target is not None
            check(
                thread == self.target["thread"] == self.a.thread
                and r["cpsr"] & 31 != 0x17
                and fs["count"] > 0
                and fs["owner"] == thread
                and not (nand["count"] and nand["owner"] == thread)
                and event["matched_abort_ordinal"] == self.target["ordinal"]
                and event["exact_target_resumed"],
                "Target original context not naturally resumed",
            )
            self.resumed = True
            return
        family, role = name.split("_", 1)
        adjust = 8 if family == "data" else 4
        check(
            event["abort_kind"] == family
            and event["handler_role"] == role
            and event["fault_status_register"] == ("DFSR" if family == "data" else "IFSR"),
            "Handler family or status field changed",
        )
        if role == "entry":
            check(r["cpsr"] & 31 == 0x17 and len(self.faults) < 64, "Abort mode/bound differs")
            self.system(event["system_registers_raw"], event["system_wire_seq"])
            item = {
                "ordinal": len(self.faults) + 1,
                "family": family,
                "thread": thread,
                "sp": r["r13"],
                "lr": r["r14"],
                "fault_pc": (r["r14"] - adjust) & 0xFFFFFFFF,
            }
            self.faults.append(item)
            selected = (
                self.target is None
                and family == "prefetch"
                and item["fault_pc"] == LOCK_FAULT_PC
                and fs["count"] > 0
                and fs["owner"] == thread
            )
            check(
                event["abort_ordinal"] == item["ordinal"]
                and event["fault_pc"] == item["fault_pc"]
                and event["selected"] == selected,
                "Fault association differs",
            )
            if selected:
                detail = event["selected_page_fault"]
                self.system(detail["system_registers_raw"], detail["wire_seq"])
                mutex = self.mutex(detail["nand_mutex"])
                check(
                    thread == self.a.thread
                    and detail["selected"]
                    and detail["registers"] == r
                    and detail["thread"] == thread
                    and detail["family"] == "prefetch_abort_entry"
                    and detail["fault_pc"] == LOCK_FAULT_PC
                    and not (mutex["count"] and mutex["owner"] == thread),
                    "Selected fault did not own FS without owning NAND",
                )
                self.target = item
        elif role in ("nested_spsr", "first_spsr", "nested_return", "first_return"):
            saved = role.endswith("spsr")
            matches = [
                item
                for item in self.faults
                if item["family"] == family
                and item["thread"] == thread
                and item["sp"] == r["r13"] + (16 if saved else 0)
                and item["lr"] == (r["r14"] + adjust) & 0xFFFFFFFF
            ]
            check(
                event["matched_abort_ordinal"] == (matches[-1]["ordinal"] if matches else None),
                "Nested/first exception frame association differs",
            )
            if saved:
                register = "r0" if role == "nested_spsr" else "r2"
                check(
                    event["spsr_source"] == register and event["observed_spsr"] == r[register],
                    "SPSR source differs",
                )
        else:
            check(
                role in ("defer", "defer_without_thread")
                and event["classification"]
                == "handler_deferred_to_scheduler; resolution not established",
                "Unbound scheduler branch",
            )

    def returned(self, event: dict[str, Any]) -> None:
        before, after = event["before_registers"], event["post_step_registers"]
        check(
            self.a.stop_event is not None
            and before == self.a.stop_event["registers"]
            and self.last_step is not None
            and self.last_step["address"] == before["r15"]
            and self.last_step["after_pc"] == after["r15"]
            and LOCK_FAULT_POINTS[event["name"]][0] == before["r15"]
            and event["name"].endswith("_return"),
            "Exception step is not its original stop",
        )
        for i, key in enumerate([f"r{i}" for i in range(16)] + ["cpsr"]):
            number = i if i < 16 else 25
            self.a.wire.exact_pair(
                event["post_step_wire_seq"] - 32 + 2 * i,
                f"p{number:x}",
                struct.pack("<I", after[key]).hex(),
            )
        if after["r15"] in (0xFFFF000C, 0xFFFF0010):
            expected = (
                "step_reentered_prefetch_abort_vector"
                if after["r15"] == 0xFFFF000C
                else "step_reentered_data_abort_vector"
            )
        elif after["r15"] != before["r14"] & ~1:
            expected = "step_target_requires_review"
        else:
            expected = (
                "returned_to_abort_context"
                if after["cpsr"] & 31 == 0x17
                else "direct_exception_return_observed"
            )
        check(event["classification"] == expected, "Exception return classification differs")
        self.handler_steps += 1

    def pool(self, value: dict[str, Any], physical: int) -> None:
        assert self.a.stop_event is not None
        after = self.a.stop_event["wire_seq"]
        pointer = self.a.wire.memory(0x57D8, 4, after)
        descriptor = self.a.wire.memory(value["descriptor"], 28, after)
        bits = self.a.wire.memory(0x1D1C4, 16, after)
        highest, free, unlocked = struct.unpack_from("<3H", descriptor, 16)
        locked = int.from_bytes(bits, "little")
        check(
            u32(pointer, 0) == value["descriptor"]
            and descriptor.hex() == value["descriptor_hex"]
            and struct.unpack_from("<II", descriptor) == (0x1D1B4, 0x1D1C4)
            and bits.hex() == value["locked_bitmap_hex"]
            and highest == 74
            and max(free, unlocked) <= 75
            and unlocked
            == value["not_locked_count"]
            == 75 - sum(bool(locked & (1 << i)) for i in range(75))
            and value["page_locked"] == bool(locked & (1 << ((physical - 0x35000) // 4096))),
            "Pager physical-pool ownership differs from raw bitmap",
        )

    def pager(self, event: dict[str, Any]) -> None:
        check(self.target is not None and not self.resumed, "Pager evidence outside selected fault")
        name, r, thread, data = (
            event["name"],
            event["registers"],
            event["thread"],
            event["evidence"],
        )
        assert self.a.stop_event is not None
        after = self.a.stop_event["wire_seq"]
        if name == "pager_sector_read":
            if not data["selected"]:
                check(self.page is None, "Target request interleaved before completion")
                return
            state = data["request"]
            raw = bytes.fromhex(data["request_hex"])
            self.a.raw_pair(data["request_wire_seq"], r["r4"], raw)
            backing = self.a.wire.memory(0x1C7E4, 20, after)
            io = self.a.wire.memory(0x1C94C, 20, after)
            sector = u32(self.a.wire.memory(0x57AC, 4, after), 0)
            check(
                len(raw) == 28
                and (u32(raw, 0), u32(raw, 4), u32(raw, 8))
                == (state["va"], state["relative_sector"], state["physical"])
                and state["va"] == LOCK_FAULT_PC & ~4095
                and sector in (512, 1024, 2048, 4096)
                and backing.hex() == data["backing_hex"]
                and io.hex() == data["io_hex"]
                and struct.unpack("<5I", backing)[:4] == (0x68766D69, 0x50, 0x6BA000, 0xE8000)
                and state["relative_sector"] == (state["va"] - 0xE8000) // sector
                and 0x35000 <= state["physical"] <= 0x7F000
                and state["physical"] % 4096 == 0
                and state["cache_record"] == r["r5"]
                and state["request"] == r["r4"]
                and state["thread"] == thread
                and state["stack"] == r["r13"]
                and (state["window"], state["section_sector"], state["sector_bytes"])
                == (u32(io, 4), u32(io, 16), sector),
                "Target page request/backing differs",
            )
            check(
                any(
                    start <= r["r4"] < start + count * 28 and (r["r4"] - start) % 28 == 0
                    for start, count in ((0x1C960, 4), (0x1C9D0, 10))
                ),
                "Pager request ring differs",
            )
            cache = u32(backing, 16)
            check(
                0x1000 <= cache <= 0x80000 - 1200
                and cache <= r["r5"] <= cache + 1184
                and (r["r5"] - cache) % 16 == 0
                and self.a.wire.memory(r["r5"], 16, after).hex() == data["cache_hex"],
                "Pager cache record differs",
            )
            if self.page is None:
                check(not self.page_done, "Target page completed more than once")
                self.page = {**state, "reads": 0, "returns": 0}
                # The accumulator's pool-before is retained at page completion;
                # verify its actual source bytes now, before the wire window advances.
                descriptor = u32(self.a.wire.memory(0x57D8, 4, after), 0)
                raw_pool = self.a.wire.memory(descriptor, 28, after)
                bits = self.a.wire.memory(0x1D1C4, 16, after)
                pool = {
                    "descriptor": descriptor,
                    "descriptor_hex": raw_pool.hex(),
                    "locked_bitmap_hex": bits.hex(),
                    "not_locked_count": int.from_bytes(raw_pool[20:22], "little"),
                    "page_locked": True,
                }
                self.pool(pool, state["physical"])
                self.page["pool_before"] = pool
            check(
                all(self.page[key] == value for key, value in state.items()),
                "Page worker/frame changed",
            )
            index = self.page["reads"]
            check(
                index == self.page["returns"] == data["sector_index"] < 4096 // sector
                and not self.lock_pending
                and (r["r0"], r["r1"], r["r2"])
                == (
                    0x50,
                    state["relative_sector"] + state["section_sector"] + index,
                    state["window"] + index * sector,
                ),
                "Target sector arguments/order differ",
            )
            self.mutex(data["nand_mutex"])
            self.page["reads"] += 1
            return
        check(self.page is not None, "Pager return without active request")
        assert self.page is not None
        if name.startswith("nand_"):
            mutex = self.mutex(data["nand_mutex"])
            check(data["selected"] == (thread == self.page["thread"]), "NAND scope owner differs")
            if not data["selected"]:
                return
            if name in ("nand_take", "nand_give"):
                check(len(self.lock_pending) < 8, "NAND nested-call bound")
                if name == "nand_give":
                    check(
                        mutex["count"] > 0 and mutex["owner"] == thread, "NAND give without owner"
                    )
                self.lock_pending.append(
                    {
                        "name": name,
                        "r": r,
                        "thread": thread,
                        "mutex": mutex,
                        "seq": event["wire_seq"],
                    }
                )
            else:
                check(bool(self.lock_pending), "NAND return without call")
                call = self.lock_pending.pop()
                saved = self.a.wire.memory(r["r13"], 4, after)
                check(
                    name == call["name"] + "_return"
                    and r["r13"] == call["r"]["r13"] - 4
                    and u32(saved, 0) == call["r"]["r14"]
                    and r["r0"] == 0
                    and thread == call["thread"]
                    and data["entry_wire_seq"] == call["seq"],
                    "NAND wrapper did not return on original frame",
                )
                change = 1 if name == "nand_take_return" else -1
                check(
                    mutex["count"] == call["mutex"]["count"] + change
                    and (change < 0 or mutex["owner"] == thread),
                    "NAND ownership count did not balance",
                )
                self.takes += change > 0
                self.gives += change < 0
            return
        check(
            (thread, r["r4"], r["r5"], r["r13"])
            == (
                self.page["thread"],
                self.page["request"],
                self.page["cache_record"],
                self.page["stack"],
            ),
            "Pager return lost exact worker/request/frame",
        )
        mutex = self.mutex(data["nand_mutex"])
        check(
            not self.lock_pending and self.takes == self.gives and mutex["count"] == 0,
            "Pager completed with outstanding NAND lock",
        )
        if name == "pager_sector_return":
            check(
                r["r0"] == 0
                and self.page["reads"] == self.page["returns"] + 1
                and data["sector_index"] == self.page["returns"],
                "Sector read did not return successfully",
            )
            self.page["returns"] += 1
            return
        check(
            name == "pager_page_complete"
            and self.page["reads"] == self.page["returns"] == 4096 // self.page["sector_bytes"]
            and self.takes > 0,
            "Incomplete target-page read sequence",
        )
        physical = self.a.wire.memory(self.page["physical"], 4096, after, physical=True)
        offset = self.page["va"] - 0xE8000
        check(
            physical == self.a.sections["hvmi"][offset : offset + 4096]
            and physical.hex() == data["physical_page_hex"]
            and hashlib.sha256(physical).hexdigest() == data["physical_sha256"]
            and all(data[key] == value for key, value in self.page.items())
            and (data["takes"], data["gives"]) == (self.takes, self.gives)
            and self.a.wire.memory(self.page["cache_record"], 16, after).hex()
            == data["cache_after_hex"],
            "Completed original code page differs from exact source/readback",
        )
        self.pool(data["pool_after"], self.page["physical"])
        check(not data["pool_after"]["page_locked"], "Completed original page remains locked")
        self.page_done = True
        self.page = None

    def event(self, event: dict[str, Any]) -> None:
        kind = event["kind"]
        if kind.startswith("original_task_list_"):
            self.task(event)
        elif kind == "lock_fault_point":
            self.handler(event)
        elif kind == "lock_fault_return_step":
            self.returned(event)
        elif kind == "lock_fault_pager":
            self.pager(event)
        elif kind == "single_step":
            self.last_step = event

    def result(self) -> dict[str, Any]:
        check(
            self.snapshot is None
            and set(self.snapshots) == {"entry", "before_release"}
            and self.target is not None
            and self.page_done
            and self.resumed
            and self.page is None
            and not self.lock_pending
            and self.takes == self.gives,
            "Independent task/fault/pager/resume lifecycle incomplete",
        )
        return {
            "task_lists": self.snapshots,
            "abort_entries": len(self.faults),
            "handler_points": self.handler_points,
            "handler_return_steps": self.handler_steps,
            "target_fault": self.target,
            "target_page_completed": self.page_done,
            "original_instruction_resumed": self.resumed,
            "nand_takes": self.takes,
            "nand_gives": self.gives,
            "arbitrary_lock_held_paging_proven": False,
            "global_writer_exclusion_proven": False,
        }
