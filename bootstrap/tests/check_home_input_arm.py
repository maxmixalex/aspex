#!/usr/bin/env python3
"""Execute the optional Bootstrap exit path in ARM/Thumb with strict mock OS boundaries.

No original firmware or native editor code executes. The ordinary production
Bootstrap, stack-owned capture, unload and commit sequencing are real code;
native editor inspection/insertion and Runtime return are explicit fixtures.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_SP,
)

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from bootstrap.tests.check_runtime_gate import RETURN, SCRATCH, STACK, Stock
from catalog.tests.check_alias_sync import REGS, ArmMachine

READY = 0x4158494E
CAPTURE_RETURN = RETURN + 8


class HomeStock(Stock):
    def __init__(self, image: bytes, symbols: dict[str, int], scenario: str) -> None:
        super().__init__(image, symbols)
        self.scenario = scenario
        self.events: list[str] = []
        self.capture_status: int | None = None
        self.inspect_count = 0
        self.insert_count = 0
        self.caller_return = 0
        self.copied = ""
        self.minimum_sp = STACK

    def reply(self, value: int) -> None:
        self.uc.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        self.uc.reg_write(UC_ARM_REG_PC, self.uc.reg_read(UC_ARM_REG_LR))

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        self.minimum_sp = min(self.minimum_sp, uc.reg_read(UC_ARM_REG_SP))
        a, b, c, _ = [uc.reg_read(reg) for reg in REGS]
        if address == self.symbols["ax_boot_call"]:
            assert self.live
            api = struct.unpack("<12I", uc.mem_read(b, 48))
            assert api[:4] == (0x31544241, 0x10006, 48, 19148)
            if self.scenario == "non-shell":
                assert self.word(c) == 3 and not (api[5] & 64) and not api[11]
                self.reply(0)
                return
            assert self.word(c) == 6
            assert api[5] & 64 and api[11]
            if self.scenario == "no-request":
                self.reply(0)
                return
            descriptor = struct.unpack("<3I", uc.mem_read(api[11], 12))
            assert descriptor[0] == 12 and descriptor[2] == self.symbols["ax_boot_home_capture"] | 1
            self.caller_return = uc.reg_read(UC_ARM_REG_LR)
            uc.mem_write(SCRATCH + 512, b"1/2\0")
            uc.reg_write(UC_ARM_REG_R0, descriptor[1])
            uc.reg_write(UC_ARM_REG_R1, SCRATCH + 512)
            uc.reg_write(UC_ARM_REG_LR, CAPTURE_RETURN)
            uc.reg_write(UC_ARM_REG_PC, descriptor[2])
            self.events.append("capture-with-runtime-live")
            return
        if address == CAPTURE_RETURN:
            assert self.live
            self.capture_status = a if a < 0x80000000 else a - 0x100000000
            uc.mem_write(SCRATCH + 512, b"xxx\0")
            returned = READY if not self.capture_status else 0
            if self.scenario == "cleanup-failed":
                returned = -7
            uc.reg_write(UC_ARM_REG_R0, returned & 0xFFFFFFFF)
            uc.reg_write(UC_ARM_REG_PC, self.caller_return)
            self.events.append("runtime-return")
            return
        if address == (self.symbols["ax_boot_home_inspect"] & ~1):
            self.inspect_count += 1
            assert bool(self.live) == (self.inspect_count == 1)
            self.events.append("inspect-live" if self.live else "inspect-after-unload")
            if self.scenario == "nonhome" or (self.scenario == "input-changed" and not self.live):
                self.reply(-11)
            else:
                capacity = 4 if self.scenario == "capacity-equality" else 32
                uc.mem_write(a, struct.pack("<2I", 0x12345678, capacity))
                self.reply(0)
            return
        if address == (self.symbols["ax_boot_home_insert"] & ~1):
            assert not self.live and not self.handles and a == 0x12345678
            self.insert_count += 1
            self.copied = bytes(uc.mem_read(b, 8)).decode("utf-16le")
            assert self.copied == "1/2\0"
            self.events.append("insert-after-unload")
            self.reply(0)
            return
        super().hook(uc, address, size, user)


def check(build: Path, output: Path) -> dict[str, object]:
    receipt = json.loads((build / "build.json").read_text())
    assert receipt["experimental_home_input"] is True
    image = (build / "addon.bin").read_bytes()
    assert hashlib.sha256(image).hexdigest() == receipt["binary_sha256"]
    cases = []
    for scenario, result, inspections, inserted in (
        ("success", 0, 2, 1),
        ("cleanup-failed", -7, 1, 0),
        ("nonhome", 0, 1, 0),
        ("capacity-equality", 0, 1, 0),
        ("input-changed", -100, 2, 0),
        ("no-request", 0, 0, 0),
        ("non-shell", 0, 0, 0),
    ):
        stock = HomeStock(image, receipt["symbols"], scenario)
        stock.install(0x30117, bank=0, slot=0, sequence=1)
        assert stock.manage(0, 6) == (0, 0x10006)
        query_allocations = stock.allocations
        assert query_allocations == 1 and not stock.live
        if scenario == "non-shell":
            stock.uc.mem_write(SCRATCH + 32, struct.pack("<8I", 3, 0, 0, 7, 0, 0, 0, 0))
            returned = stock.invoke("ax_boot_dispatch", SCRATCH + 32)
        else:
            returned = stock.dispatch()
        assert returned == result
        assert stock.inspect_count == inspections and stock.insert_count == inserted
        assert stock.allocations - query_allocations == 1 and not stock.live and not stock.handles
        cases.append(
            {
                "scenario": scenario,
                "status": result,
                "events": stock.events,
                "query_allocations": query_allocations,
                "dispatch_allocations": stock.allocations - query_allocations,
                "inserted": inserted,
                "capture_status": stock.capture_status,
                "stack_peak_bytes": STACK - stock.minimum_sp,
            }
        )
    report = {
        "schema": "aspex.home-input.bootstrap-arm.v1",
        "binary_sha256": receipt["binary_sha256"],
        "cases": cases,
        "original_editor_executed": False,
        "original_os_acceptance": False,
        "stack_and_callee_saved_registers": "preserved",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(check(args.build, args.output), indent=2))
