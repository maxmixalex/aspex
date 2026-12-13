"""Observe the F4 extra data page through the unchanged original pager.

No mapping, exception, NAND lock or guest register is supplied. This is a
bounded observation of this image's natural read-only page fills, not a claim
that arbitrary code can fault while holding an original storage lock.
"""

from __future__ import annotations

import hashlib
import struct
from typing import Any, Protocol

from finalizer.profile import OLD_PAGE_END
from finalizer.raw_directory import require


class Reader(Protocol):
    seq: int

    def read(self, address: int, size: int) -> bytes: ...
    def word(self, address: int) -> int: ...
    def command(self, body: str) -> str: ...
    def system_registers(self) -> dict[str, str]: ...


class ExpandedPageEvidence:
    def __init__(self, expected: bytes, *, target_page: int = OLD_PAGE_END) -> None:
        require(len(expected) == 4096, "Expanded page must be a complete exact HVMI page")
        require(
            0xE8000 <= target_page <= OLD_PAGE_END and target_page % 4096 == 0,
            "Exact pager target must be a pinned HVMI page",
        )
        self.expected = expected
        self.target_page = target_page
        self.faults: list[dict[str, Any]] = []
        self.fills: list[dict[str, Any]] = []
        self.current: dict[str, Any] | None = None
        self.mutex_pending: list[dict[str, Any]] = []
        self.other_reads = self.other_aborts = 0
        self.takes = self.gives = 0

    def wanted(self) -> set[str]:
        points = {"pager_sector_read", "data_abort_entry", "prefetch_abort_entry"}
        if self.current is not None:
            points |= {
                "pager_sector_return",
                "pager_page_complete",
                "nand_take",
                "nand_take_return",
                "nand_give",
                "nand_give_return",
            }
        return points

    @staticmethod
    def mutex(reader: Reader) -> dict[str, Any]:
        raw = reader.read(0x22050, 64)
        count, owner = struct.unpack_from("<II", raw, 8)
        # Owner may remain historical when count is zero in this original ABI.
        return {
            "address": 0x22050,
            "raw_hex": raw.hex(),
            "count": count,
            "owner": owner,
            "guest_us": reader.word(0x8001C0C0),
            "wire_seq": reader.seq,
        }

    @staticmethod
    def pool(reader: Reader, physical: int) -> dict[str, Any]:
        pointer = reader.word(0x57D8)
        require(0x1000 <= pointer <= 0x80000 - 28 and pointer % 4 == 0, "Class-0 descriptor bound")
        descriptor = reader.read(pointer, 28)
        require(
            struct.unpack_from("<II", descriptor) == (0x1D1B4, 0x1D1C4), "Class-0 bitmap identity"
        )
        highest, free, unlocked = struct.unpack_from("<3H", descriptor, 16)
        require(highest == 74 and max(free, unlocked) <= 75, "Class-0 pool counts")
        bits = reader.read(0x1D1C4, 16)
        locked = int.from_bytes(bits, "little")
        require(
            sum(bool(locked & (1 << i)) for i in range(75)) + unlocked == 75,
            "Class-0 lock bitmap/count disagreement",
        )
        return {
            "descriptor": pointer,
            "descriptor_hex": descriptor.hex(),
            "locked_bitmap_hex": bits.hex(),
            "page_locked": bool(locked & (1 << ((physical - 0x35000) // 4096))),
            "not_locked_count": unlocked,
        }

    def abort(
        self,
        name: str,
        regs: dict[str, int],
        thread: int,
        reader: Reader,
        primary_thread: int,
        code_begin: int,
        code_end: int,
    ) -> dict[str, Any]:
        system = reader.system_registers()
        require(
            all(name in system and len(system[name]) == 8 for name in ("DFAR", "DFSR", "IFSR")),
            "Original abort lacks raw fault registers",
        )
        target = int.from_bytes(bytes.fromhex(system["DFAR"]), "little")
        fault_pc = regs["r14"] - (8 if name == "data_abort_entry" else 4)
        item = {
            "family": name,
            "registers": regs,
            "system_registers_raw": system,
            "thread": thread,
            "fault_pc": fault_pc,
            "fault_address": target,
            "wire_seq": reader.seq,
        }
        if name == "prefetch_abort_entry":
            require(
                not OLD_PAGE_END <= fault_pc < OLD_PAGE_END + 4096,
                "Original prefetch abort attempted to execute the added data-only page",
            )
        selected = (
            name == "data_abort_entry" and target // 4096 == OLD_PAGE_END // 4096
            if self.target_page == OLD_PAGE_END
            else name == "prefetch_abort_entry" and fault_pc // 4096 == self.target_page // 4096
        )
        if not selected:
            self.other_aborts += 1
            return dict(item, selected=False)
        require(
            len(self.faults) < 16
            and thread == primary_thread
            and code_begin <= fault_pc < code_end
            and regs["cpsr"] & 31 == 0x17,
            "Expanded data fault lacks its original primary-thread code owner",
        )
        mutex = self.mutex(reader)
        require(
            not mutex["count"] or mutex["owner"] != thread,
            "Expanded glyph fault occurred while its caller held the NAND mutex",
        )
        item.update(selected=True, nand_mutex=mutex, faulting_thread_did_not_own_nand=True)
        self.faults.append(item)
        return item

    def sector(self, regs: dict[str, int], thread: int, reader: Reader) -> dict[str, Any]:
        request = regs["r4"]
        require(
            any(
                start <= request < start + count * 28 and (request - start) % 28 == 0
                for start, count in ((0x1C960, 4), (0x1C9D0, 10))
            ),
            "Pager request outside fixed rings",
        )
        raw = reader.read(request, 28)
        request_wire_seq = reader.seq
        va, relative, physical = struct.unpack_from("<III", raw)
        if va != self.target_page:
            require(self.current is None, "Target fill was interleaved with another request")
            self.other_reads += 1
            return {"selected": False, "va": va}
        require(
            bool(self.faults) and len(self.fills) < 16,
            "Target page read lacks a natural data fault",
        )
        backing = reader.read(0x1C7E4, 20)
        identity, device, end, begin, cache = struct.unpack("<5I", backing)
        io = reader.read(0x1C94C, 20)
        window, section_sector = (
            struct.unpack_from("<I", io, 4)[0],
            struct.unpack_from("<I", io, 16)[0],
        )
        sector_bytes = reader.word(0x57AC)
        require(
            (identity, device, begin, end) == (0x68766D69, 0x50, 0xE8000, OLD_PAGE_END + 4096),
            "Target fill is not the exact extended fixed-image backing",
        )
        require(
            sector_bytes in (512, 1024, 2048, 4096)
            and relative == ((va - begin) >> 12) * (4096 // sector_bytes),
            "Target relative-sector calculation differs",
        )
        require(
            0x35000 <= physical <= 0x7F000
            and physical % 4096 == 0
            and 0x1000 <= cache <= 0x80000 - 1200
            and cache % 4 == 0
            and cache <= regs["r5"] <= cache + 1184
            and (regs["r5"] - cache) % 16 == 0,
            "Target physical/cache record extent",
        )
        state = {
            "request": request,
            "va": va,
            "relative_sector": relative,
            "physical": physical,
            "cache_record": regs["r5"],
            "thread": thread,
            "stack": regs["r13"],
            "sector_bytes": sector_bytes,
            "section_sector": section_sector,
            "window": window,
        }
        if self.current is None:
            require(len(self.faults) > len(self.fills), "Target fill reused an old fault")
            self.current = dict(
                state,
                reads=0,
                returns=0,
                takes_before=self.takes,
                gives_before=self.gives,
                first_wire_seq=reader.seq,
                fault=self.faults[-1],
                pool_before=self.pool(reader, physical),
            )
            require(
                self.current["pool_before"]["page_locked"],
                "Original fill did not own a locked physical page",
            )
        require(
            all(self.current[key] == value for key, value in state.items()),
            "Target fill ownership changed",
        )
        index = self.current["reads"]
        require(
            index == self.current["returns"] < 4096 // sector_bytes and not self.mutex_pending,
            "Target sector lacks the preceding natural return",
        )
        require(
            (regs["r0"], regs["r1"], regs["r2"])
            == (0x50, relative + section_sector + index, window + index * sector_bytes),
            "Original target read arguments differ",
        )
        self.current["reads"] += 1
        return {
            "selected": True,
            "request": state,
            "request_hex": raw.hex(),
            "request_wire_seq": request_wire_seq,
            "backing_hex": backing.hex(),
            "io_hex": io.hex(),
            "sector_index": index,
            "cache_hex": reader.read(regs["r5"], 16).hex(),
            "nand_mutex": self.mutex(reader),
        }

    def owner(self, regs: dict[str, int], thread: int) -> dict[str, Any]:
        require(self.current is not None, "No active target page fill")
        assert self.current is not None
        require(
            thread == self.current["thread"]
            and regs["r4"] == self.current["request"]
            and regs["r5"] == self.current["cache_record"]
            and regs["r13"] == self.current["stack"],
            "Pager completion lost original thread/frame ownership",
        )
        return self.current

    def returned(self, regs: dict[str, int], thread: int, reader: Reader) -> dict[str, Any]:
        state = self.owner(regs, thread)
        require(
            state["reads"] == state["returns"] + 1
            and regs["r0"] == 0
            and not self.mutex_pending
            and self.takes == self.gives,
            "Original target sector read or its NAND lock did not finish",
        )
        state["returns"] += 1
        return {"sector_index": state["returns"] - 1, "nand_mutex": self.mutex(reader)}

    def mutex_point(
        self, name: str, regs: dict[str, int], thread: int, reader: Reader
    ) -> dict[str, Any]:
        require(self.current is not None, "No target NAND operation scope")
        assert self.current is not None
        mutex = self.mutex(reader)
        if thread != self.current["thread"]:
            return {"selected": False, "nand_mutex": mutex}
        if name in ("nand_take", "nand_give"):
            require(len(self.mutex_pending) < 8, "NAND wrapper nesting bound")
            if name == "nand_give":
                require(
                    mutex["count"] > 0 and mutex["owner"] == thread,
                    "NAND give did not own its mutex",
                )
            self.mutex_pending.append(
                {
                    "name": name,
                    "thread": thread,
                    "registers": regs,
                    "before": mutex,
                    "entry_wire_seq": reader.seq,
                }
            )
            return {"selected": True, "nand_mutex": mutex}
        require(bool(self.mutex_pending), "NAND wrapper return has no natural entry")
        call = self.mutex_pending[-1]
        require(
            call["name"] + "_return" == name
            and call["thread"] == thread
            and regs["r13"] == call["registers"]["r13"] - 4
            and reader.word(regs["r13"]) == call["registers"]["r14"]
            and regs["r0"] == 0,
            "NAND wrapper did not return on its saved frame",
        )
        if name == "nand_take_return":
            require(
                mutex["count"] == call["before"]["count"] + 1 and mutex["owner"] == thread,
                "NAND take did not acquire the original mutex",
            )
            self.takes += 1
        else:
            require(
                mutex["count"] == call["before"]["count"] - 1,
                "NAND give did not release the original mutex count",
            )
            self.gives += 1
        self.mutex_pending.pop()
        return {"selected": True, "nand_mutex": mutex, "entry_wire_seq": call["entry_wire_seq"]}

    def complete(self, regs: dict[str, int], thread: int, reader: Reader) -> dict[str, Any]:
        state = self.owner(regs, thread)
        require(
            state["reads"] == state["returns"] == 4096 // state["sector_bytes"]
            and not self.mutex_pending
            and self.takes == self.gives
            and self.takes > state["takes_before"],
            "Target page completed without its successful read/lock sequence",
        )
        require(reader.command("Qqemu.PhyMemMode:1") == "OK", "Physical read mode unavailable")
        try:
            physical = reader.read(state["physical"], 4096)
        finally:
            require(reader.command("Qqemu.PhyMemMode:0") == "OK", "Physical read mode not restored")
        require(physical == self.expected, "Original filled page differs from exact F4 HVMI")
        pool = self.pool(reader, state["physical"])
        require(not pool["page_locked"], "Completed cache page remained class-0 locked")
        done = dict(
            state,
            physical_page_hex=physical.hex(),
            physical_sha256=hashlib.sha256(physical).hexdigest(),
            cache_after_hex=reader.read(state["cache_record"], 16).hex(),
            pool_after=pool,
            nand_mutex=self.mutex(reader),
            takes=self.takes - state["takes_before"],
            gives=self.gives - state["gives_before"],
            completed_wire_seq=reader.seq,
        )
        self.fills.append(done)
        self.current = None
        return done

    def summary(self) -> dict[str, Any]:
        complete = (
            bool(self.fills)
            and len(self.fills) == len(self.faults)
            and self.current is None
            and not self.mutex_pending
            and self.takes == self.gives
        )
        return {
            "target_page": self.target_page,
            "page_role": "immutable glyph and callback-table data; no added-page instructions"
            if self.target_page == OLD_PAGE_END
            else "pinned original code page; no guest code changed",
            "natural_data_faults": sum(row["family"] == "data_abort_entry" for row in self.faults),
            "natural_prefetch_faults": sum(
                row["family"] == "prefetch_abort_entry" for row in self.faults
            ),
            "exact_completed_fills": len(self.fills),
            "nand_takes": self.takes,
            "nand_gives": self.gives,
            "pending_fill": self.current is not None,
            "pending_mutex_calls": len(self.mutex_pending),
            "other_pager_reads": self.other_reads,
            "other_abort_entries": self.other_aborts,
            "exact_page_sha256": hashlib.sha256(self.expected).hexdigest(),
            "observed_extra_page_pass": complete and self.target_page == OLD_PAGE_END,
            "observed_exact_page_pass": complete,
            "arbitrary_lock_held_paging_proven": False,
        }
