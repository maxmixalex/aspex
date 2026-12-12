"""Synthetic raw-wire fault/sector/mutex/resume and task-ring rejection tests."""

from __future__ import annotations

import copy
import io
import json
import struct
import unittest
from collections.abc import Callable
from typing import Any

from finalizer.fault_chain import LockFaultEvidence, return_class
from finalizer.profile import LOCK_FAULT_PC, LOCK_FAULT_POINTS, PAGER_POINTS
from finalizer.stock_tasks import collect
from finalizer.verify_capture import Wire, check
from finalizer.verify_lock_evidence import LockAudit
from finalizer.verify_update_io import UpdateAudit
from tests.test_finalizer_pager_identity import PRIMARY, WORKER, Reader


class Trace(Reader):
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        super().__init__()
        page = bytearray(self.page)
        page[LOCK_FAULT_PC & 4095 : (LOCK_FAULT_PC & 4095) + 8] = bytes.fromhex(
            LOCK_FAULT_POINTS["fault_resume"][1]
        )
        self.page = bytes(page)
        self.put(
            0x1C960,
            LOCK_FAULT_PC & ~4095,
            ((LOCK_FAULT_PC & ~4095) - 0xE8000) // 2048,
            0x35000,
            0,
            0,
            0,
            0,
        )
        self.put(0x1F878, 0x1F84C)
        self.put(0x1F84C, 0, 0, 1, PRIMARY)
        self.put(0x1BB94, PRIMARY)
        self.put(0x1BB7C, 2)
        self.put(0x1BB90, PRIMARY)
        self.put(0x1BB8C, PRIMARY)
        self.put(0x1939C, 7)
        for address, other in ((PRIMARY, WORKER), (WORKER, PRIMARY)):
            raw = [0] * 39
            raw[0], raw[36], raw[37] = 0x54485244, other, other
            self.put_bytes(address, struct.pack("<39I", *raw))
        for address, code in (LOCK_FAULT_POINTS | PAGER_POINTS).values():
            self.put_bytes(address, bytes.fromhex(code))
        xml = (
            "<feature>"
            + "".join(
                f'<reg name="{name}" regnum="{40 + i}"/>'
                for i, name in enumerate(("DFAR", "DFSR", "IFSR"))
            )
            + "</feature>"
        )
        self.pair("qXfer:features:read:system-registers.xml:0,fff", "l" + xml)

    def pair(self, command: str, reply: str) -> None:
        for direction, body in (("tx", command), ("rx", reply)):
            self.seq += 1
            self.rows.append({"seq": self.seq, "direction": direction, "body": body})

    def read(self, address: int, size: int) -> bytes:
        result = bytearray()
        for offset in range(0, size, 1024):
            length, at = min(1024, size - offset), address + offset
            if self.physical and 0x35000 <= at < 0x36000:
                data = self.page[at - 0x35000 : at - 0x35000 + length]
            else:
                data = bytes(self.memory.get(at + i, 0) for i in range(length))
            self.pair(f"m{at:x},{length:x}", data.hex())
            result.extend(data)
        return bytes(result)

    def command(self, body: str) -> str:
        self.physical = body.endswith(":1")
        self.commands.append(body)
        self.pair(body, "OK")
        return "OK"

    def system_registers(self) -> dict[str, str]:
        result = {"DFAR": "00000000", "DFSR": "07000000", "IFSR": "05000000"}
        for i, value in enumerate(result.values()):
            self.pair(f"p{40 + i:x}", value)
        return result

    def registers(self, value: dict[str, int]) -> None:
        for i, key in enumerate([f"r{i}" for i in range(16)] + ["cpsr"]):
            self.pair(f"p{i if i < 16 else 25:x}", struct.pack("<I", value[key]).hex())


def fixture() -> tuple[list[dict[str, Any]], bytes, bytes]:
    reader = Trace()
    value = LockFaultEvidence(reader.page)
    events: list[dict[str, Any]] = []

    def emit(kind: str, **data: Any) -> None:
        events.append(copy.deepcopy({"kind": kind, "wire_seq": reader.seq, **data}))

    def stop(pc: int, thread: int, **fields: int) -> dict[str, int]:
        r = {f"r{i}": 0 for i in range(16)} | {"cpsr": 0x13, "r15": pc, "r13": 0x76000}
        r.update(fields)
        reader.put(0x1BB90, thread)
        reader.registers(r)
        reader.word(0x1BB90)
        reader.word(0x1939C)
        emit("stop", registers=r, thread=thread, allocation_count=7)
        reader.read(pc, 8)
        return r

    def point(name: str, **fields: int) -> dict[str, int]:
        r = stop(LOCK_FAULT_POINTS[name][0], PRIMARY, **fields)
        emit("lock_fault_point", **value.point(name, r, PRIMARY, reader, PRIMARY))
        return r

    def pager(name: str, **fields: int) -> None:
        r = stop(PAGER_POINTS[name][0], WORKER, **fields)
        emit(
            "lock_fault_pager",
            name=name,
            registers=r,
            thread=WORKER,
            evidence=value.pager(name, r, WORKER, reader),
        )

    collect(reader, lambda kind, data: emit(kind, snapshot="entry", **data))
    point("prefetch_entry", r14=LOCK_FAULT_PC + 4, r13=0x12000, cpsr=0x17)
    point("prefetch_first_spsr", r14=LOCK_FAULT_PC, r13=0x11FF0, r2=0x33, cpsr=0x17)
    before = point("prefetch_first_return", r14=LOCK_FAULT_PC, r13=0x12000, cpsr=0x17)
    after = before | {"r15": 0xFFFF000C}
    reader.pair("s", "T05")
    reader.pair("pf", struct.pack("<I", after["r15"]).hex())
    emit("single_step", address=before["r15"], response="T05", after_pc=after["r15"], attempt=1)
    reader.registers(after)
    emit(
        "lock_fault_return_step",
        name="prefetch_first_return",
        before_registers=before,
        post_step_registers=after,
        post_step_wire_seq=reader.seq,
        classification=return_class(before, after),
    )
    relative = ((LOCK_FAULT_PC & ~4095) - 0xE8000) // 2048
    state = {"r4": 0x1C960, "r5": 0x30000, "r13": 0x76000}
    for index in range(2):
        pager(
            "pager_sector_read",
            **state,
            r0=0x50,
            r1=relative + 10 + index,
            r2=0x50000 + 2048 * index,
        )
        nested = {"r13": 0x755F0, "r14": 0x26251}
        reader.put(nested["r13"] - 4, nested["r14"])
        pager("nand_take", **nested)
        reader.mutex(1, WORKER)
        pager("nand_take_return", **(nested | {"r13": nested["r13"] - 4}), r0=0)
        pager("nand_give", **nested)
        reader.mutex(0, WORKER)
        pager("nand_give_return", **(nested | {"r13": nested["r13"] - 4}), r0=0)
        pager("pager_sector_return", **state, r0=0)
    reader.pool(False)
    pager("pager_page_complete", **state)
    point("fault_resume", r13=0x3F000, cpsr=0x33)
    collect(reader, lambda kind, data: emit(kind, snapshot="before_release", **data))
    assert value.summary()["complete_observed_chain"]
    wire = b"".join((json.dumps(row) + "\n").encode() for row in reader.rows)
    return events, wire, reader.page


def replay(events: list[dict[str, Any]], wire: bytes, page: bytes) -> dict[str, Any]:
    view = UpdateAudit.__new__(UpdateAudit)
    view.wire = Wire(io.BytesIO(wire))
    view.stop_event = None
    view.thread = PRIMARY
    view.sections = {"hvmi": bytes((LOCK_FAULT_PC & ~4095) - 0xE8000) + page}
    audit = LockAudit(view)
    for event in events:
        view.wire.advance(event["wire_seq"])
        if event["kind"] == "stop":
            view.wire.stop(event)
            view.stop_event = event
        elif "registers" in event:
            check(
                view.stop_event is not None and event["registers"] == view.stop_event["registers"],
                "Synthetic stop differs",
            )
        audit.event(event)
    view.wire.finish()
    return audit.result()


class LockEvidence(unittest.TestCase):
    def test_two_task_rings_fault_frame_exact_page_two_nand_pairs_and_natural_resume(self) -> None:
        result = replay(*fixture())
        self.assertTrue(result["original_instruction_resumed"])
        self.assertEqual((result["nand_takes"], result["nand_gives"]), (2, 2))
        self.assertEqual(set(result["task_lists"]), {"entry", "before_release"})
        self.assertFalse(result["global_writer_exclusion_proven"])

    def test_changed_raw_tcb_pool_sector_and_fault_associations_are_rejected(self) -> None:
        events, wire, page = fixture()
        mutations: tuple[tuple[str, str | None, Callable[[dict[str, Any]], None]], ...] = (
            ("original_task_list_node", None, lambda row: row.update(raw_hex=bytes(156).hex())),
            (
                "lock_fault_point",
                "prefetch_first_spsr",
                lambda row: row.update(matched_abort_ordinal=99),
            ),
            (
                "lock_fault_return_step",
                None,
                lambda row: row.update(classification="step_reentered_data_abort_vector"),
            ),
            (
                "lock_fault_pager",
                "pager_sector_return",
                lambda row: row["evidence"].update(sector_index=9),
            ),
            (
                "lock_fault_pager",
                "pager_page_complete",
                lambda row: row["evidence"]["pool_after"].update(page_locked=True),
            ),
            (
                "lock_fault_point",
                "fault_resume",
                lambda row: row["mutexes"]["fs"].update(owner=WORKER),
            ),
        )
        for kind, name, mutate in mutations:
            with self.subTest(kind=kind, name=name):
                altered = copy.deepcopy(events)
                row = next(
                    row
                    for row in altered
                    if row["kind"] == kind and (name is None or row["name"] == name)
                )
                mutate(row)
                with self.assertRaises(ValueError):
                    replay(altered, wire, page)

    def test_prefetch_and_data_vectors_have_distinct_return_classifications(self) -> None:
        before = {"r14": LOCK_FAULT_PC}
        self.assertEqual(
            return_class(before, {"r15": 0xFFFF000C}), "step_reentered_prefetch_abort_vector"
        )
        self.assertEqual(
            return_class(before, {"r15": 0xFFFF0010}), "step_reentered_data_abort_vector"
        )


if __name__ == "__main__":
    unittest.main()
