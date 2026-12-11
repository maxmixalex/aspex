#!/usr/bin/env python3
"""Execute the permanent environment hooks against original UI boundary fixtures.

This checks production Thumb code, modifier precedence, return conventions and
factory ordering. Original firmware UI/cold tests remain separate acceptance.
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
from firmware.layout import image_layout

CODE, HEAP, STACK, RETURN = 0x6B85B0, 0x2000000, 0x300FF00, 0x4000000
MANAGER, EVENT, WIDGET = HEAP, HEAP + 0x1000, HEAP + 0x2000


def words(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}I", *values)


class Fixture:
    def __init__(self, image: bytes, symbols: dict[str, int], revision: int = 19148) -> None:
        self.factory, self.choose, self.sort, self.refresh, self.descriptor = {
            19148: (0x14145C, 0x13CEEC, 0x1409F4, 0x19E366, 0x425728),
            17818: (0x14143C, 0x13CEB4, 0x1409C8, 0x19E2A6, 0x4250E0),
        }[revision]
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for address, size in (
            (0, 0x500000),
            (0x600000, 0x100000),
            (HEAP, 0x10000),
            (0x3000000, 0x10000),
            (RETURN, 0x1000),
        ):
            self.uc.mem_map(address, size)
        self.uc.mem_write(image_layout(revision).addon_address, image)
        self.uc.mem_write(0x91A4, words(MANAGER))
        self.symbols = symbols
        self.consumed = 0
        self.translated: int | None = None
        self.calls: list[str] = []
        self.stopped = False
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.stopped = True
            uc.emu_stop()
            return
        first = uc.reg_read(REGS[0])
        if address == 0x109CD6:
            assert first == EVENT
            self.calls.append("original-preprocess")
            # Latch cleanup proves the wrapper captured modifier eligibility
            # before the original callback, without bypassing that callback.
            uc.mem_write(MANAGER + 4, bytes(3))
            if self.translated is not None:
                uc.mem_write(EVENT + 8, bytes((self.translated,)))
            result = self.consumed
        elif address == 0x109F18:
            assert first == EVENT
            self.calls.append("original-final")
            result = 7  # Preserve the original dispatcher's return convention.
        elif address == self.symbols["ax_boot_open_shell"]:
            self.calls.append("shell")
            result = 91  # Final wrapper must consume, regardless of callee R0.
        elif address == self.symbols["ax_platform_entry_ensure"]:
            self.calls.append("ensure")
            result = 0
        elif address == self.factory:
            assert self.calls == ["ensure"]
            self.calls.append("original-factory-sort-and-create")
            result = WIDGET
        elif address == self.choose:
            assert first == HEAP + 0x4000
            self.calls.append("current-choose")
            result = WIDGET
        elif address == self.sort:
            self.calls.append("original-sort")
            count = struct.unpack("<I", bytes(uc.mem_read(MANAGER + 0x370, 4)))[0]
            source = struct.unpack("<I", bytes(uc.mem_read(MANAGER + 0x1C, 4)))[0]
            target = struct.unpack("<I", bytes(uc.mem_read(MANAGER + 0x178, 4)))[0]
            entries = struct.unpack(f"<{count}I", bytes(uc.mem_read(source, 4 * count)))
            uc.mem_write(target, words(*reversed(entries)))
            result = 0
        elif address == self.refresh:
            assert first == WIDGET
            self.calls.append("original-row-refresh")
            uc.mem_write(WIDGET + 0x78, bytes(uc.mem_read(MANAGER + 0x370, 4)))
            result = 0
        elif address == self.symbols["ax_stock_allocate"]:
            assert first == 420
            self.calls.append("allocate-cache")
            uc.mem_write(WIDGET, bytes(first))
            result = WIDGET
        elif 0x600000 <= address < 0x700000:
            return
        else:
            raise AssertionError(f"unexpected original UI boundary {address:#x}")
        uc.reg_write(REGS[0], result)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def event(self, kind: int, key: int, shift: int = 0, alpha: int = 0, lock: int = 0) -> None:
        self.uc.mem_write(MANAGER + 4, bytes((shift, alpha, lock)))
        self.uc.mem_write(EVENT, words(WIDGET, kind) + bytes((key, 0, 0, 0)))

    def key(self) -> int:
        return bytes(self.uc.mem_read(EVENT + 8, 1))[0]

    def invoke(self, name: str, argument: int = EVENT) -> int:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        expected = [0x12340000 + index for index in range(8)]
        for register, value in zip(SAVED, expected, strict=True):
            self.uc.reg_write(register, value)
        self.uc.reg_write(REGS[0], argument)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN | 1)
        self.stopped = False
        self.uc.emu_start(self.symbols[name] | 1, 0, count=100000)
        assert self.stopped and self.uc.reg_read(UC_ARM_REG_SP) == STACK
        assert [self.uc.reg_read(register) for register in SAVED] == expected
        return self.uc.reg_read(REGS[0])


def check(image: bytes, symbols: dict[str, int], revision: int = 19148) -> list[str]:
    checks: list[str] = []

    def fixture() -> Fixture:
        return Fixture(image, symbols, revision)

    for shift in (0, 1):
        for alpha in (0, 1):
            for lock in (0, 1):
                stock = fixture()
                stock.event(1, 12, shift, alpha, lock)
                assert stock.invoke("ax_platform_preprocess") == 0
                assert stock.calls == ["original-preprocess"]
                assert stock.key() == (114 if not shift and (alpha or lock) else 12)
    checks.append("all eight Shift/Alpha/latch combinations preserve original preprocessing")
    for kind, key in ((1, 36), (1, 41), (1, 20), (1, 0), (1, 11), (7, 12), (2, 12)):
        stock = fixture()
        stock.event(kind, key, alpha=1)
        stock.translated = 89
        assert stock.invoke("ax_platform_preprocess") == 0 and stock.key() == 89
    checks.append("ordinary keys, non-key events and original translations pass unchanged")
    stock = fixture()
    stock.event(1, 12, alpha=1)
    stock.consumed, stock.translated = 1, 93
    assert stock.invoke("ax_platform_preprocess") == 1 and stock.key() == 93
    assert stock.calls == ["original-preprocess"]
    checks.append("a consumed original event never becomes a platform shortcut")
    stock = fixture()
    stock.event(1, 114)
    assert stock.invoke("ax_platform_event") == 0 and stock.calls == ["shell"]
    checks.append("final shortcut consumes with zero, preventing same-event redispatch")
    for kind, key in ((1, 12), (1, 63), (1, 36), (7, 114)):
        stock = fixture()
        stock.event(kind, key)
        assert stock.invoke("ax_platform_event") == 7 and stock.calls == ["original-final"]
    checks.append("normal Apps, Shift events and Alpha keep original final-handler results")
    stock = fixture()
    assert stock.invoke("ax_catalog_view_factory") == WIDGET
    assert stock.calls == ["ensure", "original-factory-sort-and-create"]
    stock = fixture()
    assert stock.invoke("ax_catalog_view_allocate") == WIDGET
    assert stock.calls == ["allocate-cache"]
    assert bytes(stock.uc.mem_read(WIDGET + 412, 8)) == words(0x43565841, 0xFFFFFFFF)
    checks.append(
        "platform registration precedes original sort; allocation cannot change app count"
    )
    stock = fixture()
    assert stock.invoke("ax_catalog_class_activate", WIDGET) == 0 and stock.calls == ["shell"]
    checks.append("Catalog START and shortcut use the same permanent Shell entry")
    for mode in (0, 1, 2):
        stock = fixture()
        stock.uc.mem_write(0x91A8, words(HEAP + 0x4000))
        stock.uc.mem_write(WIDGET + 0xB8, words(stock.descriptor))
        stock.uc.mem_write(WIDGET + 0x64, words(14))
        stock.uc.mem_write(WIDGET + 0x78, words(15))
        stock.uc.mem_write(MANAGER + 0x370, words(16, mode))
        stock.uc.mem_write(MANAGER + 0x1C, words(HEAP + 0x5000))
        stock.uc.mem_write(MANAGER + 0x178, words(HEAP + 0x6000))
        entries = [HEAP + 0x7000 + index * 256 for index in range(16)]
        stock.uc.mem_write(HEAP + 0x5000, words(*entries))
        stock.uc.mem_write(HEAP + 0x6000, words(*entries[:15]))
        # A restored original widget has no Aspex allocation tail.
        stock.uc.mem_write(WIDGET + 412, b"original")
        stock.event(1, 36)
        assert stock.invoke("ax_platform_preprocess") == 0
        assert stock.calls == [
            "original-preprocess",
            "current-choose",
            *(["original-sort"] if mode else []),
            "original-row-refresh",
        ]
        assert bytes(stock.uc.mem_read(WIDGET + 0x78, 4)) == words(16)
        assert bytes(stock.uc.mem_read(WIDGET + 0x64, 4)) == words(1 if mode else 14)
        assert bytes(stock.uc.mem_read(WIDGET + 412, 8)) == b"original"
        stock.calls.clear()
        assert stock.invoke("ax_platform_preprocess") == 0
        assert stock.calls == ["original-preprocess", "current-choose"]
        stock.uc.mem_write(WIDGET + 0x78, words(15))
        stock.uc.mem_write(WIDGET + 0xB8, words(stock.descriptor + 4))
        stock.calls.clear()
        assert stock.invoke("ax_platform_preprocess") == 0
        assert stock.calls == ["original-preprocess", "current-choose"]
        assert bytes(stock.uc.mem_read(WIDGET + 0x78, 4)) == words(15)
    checks.append("cold-restored Apps refresh once, retain selected App and never touch cache tail")
    patches = catalog_build_hooks(symbols, revision=revision)
    addresses = {int(str(patch["virtual_address"])) for patch in patches}
    assert {0x453C68 if revision == 19148 else 0x453620, 0x10ABE8, 0x10A878} <= addresses
    assert not {0x1401A6, 0x13F412, 0x140D76} & addresses
    for name in (
        "ax_catalog_send_entry",
        "ax_catalog_receive_entry",
        "ax_boot_catalog_export",
        "ax_boot_catalog_receive",
        "ax_boot_catalog_activate",
    ):
        assert name not in symbols
    checks.append("production Bootstrap has no per-application SEND/RECEIVE/activation gateway")
    return checks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--revision", type=int, choices=(17818, 19148), default=19148)
    args = parser.parse_args()
    image = (args.build_dir / "addon.bin").read_bytes()
    symbols = {
        parts[2]: int(parts[0], 16)
        for line in (args.build_dir / "symbols.txt").read_text().splitlines()
        if len(parts := line.split()) == 3
    }
    checks = check(image, symbols, args.revision)
    report = {
        "schema": "aspex.bootstrap.environment-hooks.v1",
        "scope": "production ARM code with original UI boundary fixtures",
        "original_os_acceptance": False,
        "device_acceptance": False,
        "binary_sha256": hashlib.sha256(image).hexdigest(),
        "firmware_revision": args.revision,
        "checks": checks,
        "success": True,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
