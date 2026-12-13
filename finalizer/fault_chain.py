"""Passive source-bound handler and one FS-held prefetch/pager/resume chain.

The selected instruction came from the actual incomplete F6 r1 trace. This
does not generalize a successful page-in to arbitrary locks or other pages.
"""

from __future__ import annotations

from typing import Any

from finalizer.pager_identity import ExpandedPageEvidence, Reader
from finalizer.profile import BASE, LOCK_FAULT_PC, LOCK_FAULT_POINTS, OLD_PAGE_END
from finalizer.raw_directory import require
from finalizer.update_io import mutexes


def return_class(before: dict[str, int], after: dict[str, int]) -> str:
    if after["r15"] == 0xFFFF000C:
        return "step_reentered_prefetch_abort_vector"
    if after["r15"] == 0xFFFF0010:
        return "step_reentered_data_abort_vector"
    if after["r15"] != before["r14"] & ~1:
        return "step_target_requires_review"
    return (
        "returned_to_abort_context"
        if after["cpsr"] & 31 == 0x17
        else "direct_exception_return_observed"
    )


class LockFaultEvidence:
    def __init__(self, page: bytes) -> None:
        self.page = ExpandedPageEvidence(page, target_page=LOCK_FAULT_PC & ~4095)
        self.entries: list[dict[str, Any]] = []
        self.points = 0
        self.selected: dict[str, Any] | None = None
        self.resumed: dict[str, Any] | None = None

    def wanted(self) -> set[str]:
        result = set(LOCK_FAULT_POINTS) - {"fault_resume"}
        if self.selected is not None and self.resumed is None:
            result.add("fault_resume")
        return result

    def pager_wanted(self) -> set[str]:
        if self.selected is None or self.resumed is not None:
            return set()
        return self.page.wanted() - {"data_abort_entry", "prefetch_abort_entry"}

    def point(
        self, name: str, regs: dict[str, int], thread: int, reader: Reader, primary: int
    ) -> dict[str, Any]:
        self.points += 1
        require(self.points <= 512, "Exception observation point bound exhausted")
        locks = mutexes(reader)
        result: dict[str, Any] = {
            "name": name,
            "registers": regs,
            "thread": thread,
            "mutexes": locks,
            "exception_is_failure": False,
        }
        if name == "fault_resume":
            require(
                self.selected is not None and self.resumed is None, "Resume without target fault"
            )
            assert self.selected is not None
            require(
                thread == self.selected["thread"] == primary
                and regs["r15"] == LOCK_FAULT_PC
                and regs["cpsr"] & 31 != 0x17
                and len(self.page.fills) == 1
                and self.page.current is None,
                "Faulting original instruction resumed without exact page completion",
            )
            fs, nand = locks["fs"], locks["nand"]
            require(
                fs["count"] > 0
                and fs["owner"] == thread
                and not (nand["count"] and nand["owner"] == thread),
                "Natural resume changed FS-held / NAND-not-held context",
            )
            result.update(matched_abort_ordinal=self.selected["ordinal"], exact_target_resumed=True)
            self.resumed = dict(result, wire_seq=reader.seq)
            return result
        family, role = name.split("_", 1)
        adjustment = 8 if family == "data" else 4
        result.update(
            abort_kind=family,
            handler_role=role,
            fault_status_register="DFSR" if family == "data" else "IFSR",
        )
        if role == "entry":
            require(len(self.entries) < 64 and regs["cpsr"] & 31 == 0x17, "Abort entry mode/bound")
            system = reader.system_registers()
            system_seq = reader.seq
            require(
                all(key in system and len(system[key]) == 8 for key in ("DFAR", "DFSR", "IFSR")),
                "Exact abort lacks fault-register values",
            )
            item = {
                "ordinal": len(self.entries) + 1,
                "family": family,
                "thread": thread,
                "sp": regs["r13"],
                "lr": regs["r14"],
                "fault_pc": (regs["r14"] - adjustment) & 0xFFFFFFFF,
                "wire_seq": reader.seq,
            }
            self.entries.append(item)
            selected = (
                self.selected is None
                and family == "prefetch"
                and item["fault_pc"] == LOCK_FAULT_PC
                and locks["fs"]["count"] > 0
                and locks["fs"]["owner"] == thread
            )
            result.update(
                abort_ordinal=item["ordinal"],
                fault_pc=item["fault_pc"],
                system_registers_raw=system,
                system_wire_seq=system_seq,
                selected=selected,
            )
            if selected:
                require(thread == primary, "Selected fault is not the fenced primary thread")
                self.selected = item
                detail = self.page.abort(
                    "prefetch_abort_entry", regs, thread, reader, primary, BASE, OLD_PAGE_END
                )
                require(detail["selected"], "Selected target fault did not bind original page")
                result["selected_page_fault"] = detail
        elif role in ("nested_spsr", "first_spsr", "nested_return", "first_return"):
            saved = role.endswith("spsr")
            matches = [
                item
                for item in self.entries
                if item["family"] == family
                and item["thread"] == thread
                and item["sp"] == regs["r13"] + (16 if saved else 0)
                and item["lr"] == (regs["r14"] + adjustment) & 0xFFFFFFFF
            ]
            result["matched_abort_ordinal"] = matches[-1]["ordinal"] if matches else None
            if saved:
                register = "r0" if role == "nested_spsr" else "r2"
                result.update(spsr_source=register, observed_spsr=regs[register])
        else:
            require(role in ("defer", "defer_without_thread"), "Unknown bound handler role")
            result["classification"] = "handler_deferred_to_scheduler; resolution not established"
        return result

    def pager(self, name: str, regs: dict[str, int], thread: int, reader: Reader) -> dict[str, Any]:
        if name == "pager_sector_read":
            return self.page.sector(regs, thread, reader)
        if name == "pager_sector_return":
            return self.page.returned(regs, thread, reader)
        if name == "pager_page_complete":
            return self.page.complete(regs, thread, reader)
        return self.page.mutex_point(name, regs, thread, reader)

    def summary(self) -> dict[str, Any]:
        return {
            "target_instruction": LOCK_FAULT_PC,
            "handler_points": self.points,
            "abort_entries": len(self.entries),
            "selected_abort_ordinal": self.selected["ordinal"] if self.selected else None,
            "selected_fault_resumed": self.resumed is not None,
            "target_page": self.page.summary(),
            "complete_observed_chain": self.resumed is not None and len(self.page.fills) == 1,
            "arbitrary_lock_held_paging_proven": False,
            "global_writer_exclusion_proven": False,
        }
