#!/usr/bin/env python3
"""Check production Thumb transfer veneers with original-OS boundary fixtures.

This validates AAPCS arguments, section bounds and collision routing. It does
not run the original OS or establish Connectivity Kit or hardware acceptance.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_CPSR, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from catalog.tests.check_alias_sync import REGS, SAVED, ArmMachine, create_arm_machine
from catalog.tools.build_hooks import catalog_build_hooks
from catalog.tools.hpapp import package
from tests.test_distribution import executable

CODE, HEAP, STACK, RETURN = 0x6B85B0, 0x2000000, 0x300FF00, 0x4000000
APP, BODY, NAME, MESSAGE, OUTGOING = (HEAP + offset for offset in (0, 512, 1024, 2048, 4096))
VIEW, ARRAY, SURFACE, HEIGHT = (HEAP + offset for offset in (0x4000, 0x5000, 0x6000, 0x7000))


def words(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}I", *values)


class Fixture:
    def __init__(self, image: bytes, symbols: dict[str, int]) -> None:
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for address, size in (
            (0, 0x500000),
            (0x600000, 0x100000),
            (HEAP, 0x10000),
            (0x3000000, 0x10000),
            (RETURN, 0x1000),
        ):
            self.uc.mem_map(address, size)
        self.uc.mem_write(CODE, image)
        for patch in catalog_build_hooks(symbols):
            self.uc.mem_write(
                int(str(patch["virtual_address"])), bytes.fromhex(str(patch["after_hex"]))
            )
        self.uc.mem_write(0x91A4, words(HEAP + 8192))
        self.uc.mem_write(APP + 0x48, words(15))
        self.uc.mem_write(APP + 0x60, words(BODY))
        self.uc.mem_write(BODY, words(0x41435841, 1, 32, 9, 0x10000, 1, 1, 0))
        self.uc.mem_write(NAME, "Example\0".encode("utf-16le"))
        self.symbols = symbols
        self.existing = 0
        self.status = 0
        self.original: list[tuple[int, ...]] = []
        self.received: list[tuple[int, ...]] = []
        self.sent: list[tuple[int, ...]] = []
        self.errors = 0
        self.released: list[int] = []
        self.runtime_queries = 0
        self.runtime_state = 1
        self.real_invalidation = False
        self.real_body_load = False
        self.allocations: list[int] = []
        self.typed_files: set[int] = set()
        self.typed_error = 0xF030500C
        self.typed_queries: list[int] = []
        self.typed_closed: list[int] = []
        self.stopped = False
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    def word(self, address: int) -> int:
        return int.from_bytes(self.uc.mem_read(address, 4), "little")

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.stopped = True
            uc.emu_stop()
            return
        if 0x1401A6 <= address < 0x1401B0 or 0x13F412 <= address < 0x13F41C:
            return
        a, b, c, d = (uc.reg_read(register) for register in REGS)
        stack = uc.reg_read(UC_ARM_REG_SP)
        if address in (0x1401B0, 0x13F41C):
            frame = 136 if address == 0x1401B0 else 36
            saved = struct.unpack("<5I", uc.mem_read(stack + frame, 20))
            if address == 0x1401B0:
                self.original.append(
                    (uc.reg_read(SAVED[0]), uc.reg_read(SAVED[1]), c, d, self.word(stack + 156))
                )
                assert uc.reg_read(SAVED[2]) == 0x91A4
            else:
                self.original.append(
                    (uc.reg_read(SAVED[3]), uc.reg_read(SAVED[0]), self.word(stack + 32), d)
                )
            for register, value in zip(SAVED[:4], saved[:4], strict=True):
                uc.reg_write(register, value)
            uc.reg_write(UC_ARM_REG_SP, stack + frame + 20)
            uc.reg_write(REGS[0], 1)
            uc.reg_write(UC_ARM_REG_PC, saved[4])
            return
        if address == 0x10B64E:
            result = self.existing
        elif address == 0x165710:
            assert a in (2, 7, 8) and d == 0
            self.typed_queries.append(a)
            present = a in self.typed_files
            uc.mem_write(c, words(100 + a if present else self.typed_error))
            result = int(present)
        elif address == 0x28F58:
            assert a - 100 in self.typed_files
            self.typed_closed.append(a - 100)
            result = 0
        elif address == self.symbols["ax_catalog_load_body"]:
            if self.real_body_load:
                return
            assert a == APP
            result = BODY
        elif address == 0x10C49C:
            assert a == APP
            uc.mem_write(APP + 0x50, words(0, 0, 4, 0))
            uc.mem_write(APP + 0x60, words(BODY))
            result = 0
        elif address == self.symbols["ax_boot_catalog_receive"]:
            self.received.append((a, b, c, d))
            assert stack % 8 == 0
            result = self.status
        elif address == self.symbols["ax_boot_catalog_export"]:
            assert (a, b) == (APP, 9) and stack % 8 == 0
            uc.mem_write(c, words(OUTGOING))
            result = 120
        elif address == self.symbols["ax_catalog_message"]:
            self.errors += 1
            result = 0
        elif address == self.symbols["ax_catalog_invalidate_view"]:
            if self.real_invalidation:
                return
            result = 0
        elif address == self.symbols["ax_boot_catalog_state"]:
            self.runtime_queries += 1
            result = self.runtime_state
        elif address == 0xEF4C0:
            assert (c, d) == (1, 2)
            self.allocations.append(b)
            uc.mem_write(VIEW, bytes(b))
            uc.mem_write(a, words(VIEW))
            result = 0
        elif address == 0xEF3D0:
            assert a == VIEW
            result = 0
        elif address == 0x13CEEC:
            assert a == SURFACE
            result = VIEW
        elif address in (0x1A42D6, 0x1A3B26, 0x1A5C4A):
            result = 0
        elif address == 0x13B6A6:
            self.sent.append((a, b, c, d))
            result = 0
        elif address == 0xEF3FA:
            self.released.append(a)
            result = 0
        elif address < 0x400000:
            raise AssertionError(f"Unexpected original boundary {address:#x}")
        else:
            return
        uc.reg_write(REGS[0], result & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def invoke(self, address: int, *arguments: int) -> int:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        for index, register in enumerate(SAVED):
            self.uc.reg_write(register, 0x12340000 + index)
        for register, value in zip(REGS, arguments[:4], strict=False):
            self.uc.reg_write(register, value)
        if len(arguments) > 4:
            self.uc.mem_write(STACK, words(*arguments[4:]))
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN | 1)
        self.stopped = False
        self.uc.emu_start(address | 1, 0, count=2000000)
        assert self.stopped and self.uc.reg_read(UC_ARM_REG_SP) == STACK
        assert [self.uc.reg_read(register) for register in SAVED] == [
            0x12340000 + index for index in range(8)
        ]
        return self.uc.reg_read(REGS[0])

    def receive(self, message: bytes) -> int:
        self.uc.mem_write(MESSAGE, message)
        return self.invoke(0x1401A6, 0x12345678, MESSAGE, MESSAGE + 6, len(message) - 6, 1000)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    image = (args.build_dir / "addon.bin").read_bytes()
    symbols = {
        parts[2]: int(parts[0], 16)
        for line in (args.build_dir / "symbols.txt").read_text().splitlines()
        if len(parts := line.split()) == 3
    }
    message = package(executable()).item.message
    checks: list[str] = []
    stock = Fixture(image, symbols)
    assert stock.receive(message) == 1
    assert stock.received and stock.received[0][:2] == (0, 9)
    assert stock.original == [(0x12345678, MESSAGE, MESSAGE + 6, len(message) - 6, 1000)]
    assert stock.typed_queries == [2, 7, 8] and not stock.typed_closed
    checks.append("new native F7 forwards all five original arguments after validation")
    stock = Fixture(image, symbols)
    stock.existing = APP
    assert stock.receive(message) == 1
    assert stock.received[0][:2] == (APP, 9) and not stock.original and not stock.errors
    assert not stock.typed_queries
    assert bytes(stock.uc.mem_read(0x4600, 1)) == b"\x01"
    checks.append("same-ID update bypasses destructive original replacement")
    for wrong_type, wrong_id in ((0, 9), (15, 10)):
        stock = Fixture(image, symbols)
        stock.existing = APP
        stock.uc.mem_write(APP + 0x48, words(wrong_type))
        stock.uc.mem_write(BODY + 12, words(wrong_id))
        assert stock.receive(message) == 0
        assert stock.errors == 1 and not stock.received and not stock.original
    checks.append("stock and different-ID name collisions never reach the original deleter")
    for kind in (2, 7, 8):
        stock = Fixture(image, symbols)
        stock.typed_files.add(kind)
        assert stock.receive(message) == 0
        assert stock.errors == 1 and not stock.received and not stock.original
        assert stock.typed_closed == [kind]
    checks.append("orphaned App, Note and Program files reject a new native F7 name")
    stock = Fixture(image, symbols)
    stock.typed_error = 0xF030500D
    assert stock.receive(message) == 0
    assert stock.errors == 1 and not stock.received and not stock.original
    assert stock.typed_queries == [2]
    checks.append("a storage query failure never counts as an available native App name")

    def named(value: str) -> bytes:
        encoded = value.encode("utf-16le")
        payload = bytes((2, len(encoded), 0, 0)) + encoded + message[10 + message[7] :]
        return b"\xf7\x01" + struct.pack(">I", len(payload)) + payload

    for invalid_name in ("&Example", "Example.", "Example "):
        stock = Fixture(image, symbols)
        assert stock.receive(named(invalid_name)) == 0
        assert stock.errors == 1 and not stock.received and not stock.original
        assert not stock.typed_queries
    checks.append("reserved leading and trailing native App name characters fail unchanged")
    stock = Fixture(image, symbols)
    builtin = bytearray(named("&Function"))
    struct.pack_into("<I", builtin, 14 + builtin[7], 0)
    assert stock.receive(bytes(builtin)) == 1
    assert stock.original and not stock.received and not stock.typed_queries
    checks.append("native name checks preserve the original built-in App transfer branch")
    for damaged in (
        message[:-1],
        message[:7] + b"\xff" + message[8:],
        message[:8] + b"\x01" + message[9:],
    ):
        stock = Fixture(image, symbols)
        assert stock.receive(damaged) == 0
        assert stock.errors == 1 and not stock.received and not stock.original
    checks.append("incomplete sections, oversized names and nonzero App indices fail closed")
    stock = Fixture(image, symbols)
    stock.status = -6
    assert stock.receive(message) == 0
    assert stock.errors == 1 and stock.received and not stock.original
    checks.append("Runtime validation failure does not register an incoming App")
    stock = Fixture(image, symbols)
    stock.existing = APP
    stock.uc.mem_write(APP + 0x48, words(0))
    stock.invoke(0x13F412, NAME, 2, 0x12345678, 0x87654321)
    assert stock.original == [(NAME, 2, 0x12345678, 0x87654321)]
    checks.append("stock SEND trampoline preserves its live fourth argument")
    stock = Fixture(image, symbols)
    stock.existing = APP
    stock.invoke(0x13F412, NAME, 2, 0x12345678, 0x87654321)
    assert stock.sent == [(OUTGOING, 120, 0x12345678, 0x21)]
    assert stock.released == [OUTGOING] and not stock.original
    checks.append("native SEND releases the stock-owned message after synchronous transport")
    stock = Fixture(image, symbols)
    stock.real_body_load = True
    stock.uc.mem_write(APP + 0x60, words(0))
    stock.uc.mem_write(APP + 0x50, words(1, 2, 7, 1))
    assert stock.invoke(symbols["ax_catalog_load_body"], APP) == BODY
    assert bytes(stock.uc.mem_read(APP + 0x50, 16)) == words(1, 2, 7, 1)
    checks.append("permanent lazy body load preserves all four unsaved numeric settings")
    stock = Fixture(image, symbols)
    stock.real_invalidation = True
    assert stock.invoke(symbols["ax_catalog_view_allocate"]) == VIEW
    assert stock.allocations == [420]
    stock.uc.mem_write(VIEW + 0xB8, words(0x425728))
    stock.uc.mem_write(HEAP + 8192 + 0x1C, words(ARRAY))
    stock.uc.mem_write(HEAP + 8192 + 0x370, words(1, 0))
    stock.uc.mem_write(ARRAY, words(APP))
    stock.uc.mem_write(0x91A8, words(SURFACE))
    stock.uc.mem_write(HEIGHT, words(16))

    def redraw() -> None:
        assert (
            stock.invoke(
                symbols["ax_catalog_draw_row"], VIEW, 0, 0, 0, SURFACE, 0, 0, 256, HEIGHT, 0
            )
            == 1
        )

    for _ in range(40):
        redraw()
    assert stock.runtime_queries == 1
    stock.runtime_state = 2
    stock.invoke(symbols["ax_catalog_invalidate_view"])
    for _ in range(40):
        redraw()
    assert stock.runtime_queries == 2
    assert stock.word(VIEW + 416) == 2
    checks.append(
        "forty Catalog row redraws share one Runtime check; invalidation refreshes state once"
    )
    assert stock.invoke(symbols["ax_catalog_view_allocate"]) == VIEW
    stock.uc.mem_write(VIEW + 0xB8, words(0x425728))
    redraw()
    assert stock.runtime_queries == 3
    stock.uc.mem_write(VIEW + 0xB8, words(0))
    redraw()
    assert stock.runtime_queries == 4
    checks.append(
        "a new Catalog widget starts uncached and unrelated widgets never reuse its state"
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(
            {
                "schema": "aspex.catalog.transfer-hooks.arm-regression.v1",
                "status": "PASS",
                "original_os_acceptance": False,
                "binary_sha256": hashlib.sha256(image).hexdigest(),
                "checks": checks,
            },
            indent=2,
        )
        + "\n"
    )
    print(json.dumps({"status": "PASS", "checks": len(checks), "out": str(args.out)}))


if __name__ == "__main__":
    main()
