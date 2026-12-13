#!/usr/bin/env python3
"""Exercise the real ARM bundled-update choice and its existing publication transaction."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import unittest
from pathlib import Path
from typing import ClassVar

from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from bootstrap.tests.check_runtime_gate import SCRATCH, Stock, words
from catalog.tests.check_alias_sync import REGS, ArmMachine
from tests.test_axrt import package

CURRENT = 0x30133
BUNDLED = 0x30134


class UpdateStock(Stock):
    """Stock boundary fixtures; Runtime selection/update code remains unmodified ARM."""

    def __init__(self, image: bytes, symbols: dict[str, int]) -> None:
        super().__init__(image, symbols)
        self.uc.mem_map(0x100000, 0x100000)
        self.keys: list[int] = []
        self.labels: list[str] = []
        self.shell_calls = 0
        surface = [0, 0, 256, 127, SCRATCH + 0x400, 0, 0, 0, 0, 86, 0, 0x54BD34]
        self.uc.mem_write(SCRATCH + 0x300, words(*surface))
        self.uc.mem_write(0x91A4, words(SCRATCH + 0x200, SCRATCH + 0x300))
        self.uc.mem_write(SCRATCH + 0x200 + 0x1D0, words(1))
        self.text_entry = next(
            value for key, value in symbols.items() if key.startswith("aspex_draw_text")
        )

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        if address in (
            self.symbols["ax_platform_entry_ensure"],
            self.symbols["ax_catalog_invalidate_view"],
            0x10B5AE,
            0x1A3A48,
            0x1A7162,
        ):
            result = 0
        elif address == 0x1A5C4A:
            pointer = uc.reg_read(REGS[1])
            units = bytearray()
            for offset in range(0, 256, 2):
                unit = bytes(uc.mem_read(pointer + offset, 2))
                if unit == b"\0\0":
                    break
                units.extend(unit)
            else:
                raise AssertionError("unbounded original text label")
            self.labels.append(units.decode("utf-16-le"))
            result = 0
        elif address == self.text_entry:
            # AAPCS puts the fifth argument (text) on the stack.
            from unicorn.arm_const import UC_ARM_REG_SP

            pointer = self.word(uc.reg_read(UC_ARM_REG_SP))
            raw = bytes(uc.mem_read(pointer, 80)).split(b"\0", 1)[0]
            self.labels.append(raw.decode("ascii"))
            result = 0
        elif address == 0x13A7BE:
            assert self.keys, "unexpected extra UI wait"
            result = self.keys.pop(0)
        elif address == self.symbols["ax_boot_dispatch"]:
            request = bytes(uc.mem_read(uc.reg_read(REGS[0]), 32))
            assert request == words(6, 0, 0, 0x41535058, 0, 0, 0, 0)
            self.shell_calls += 1
            result = 0
        else:
            super().hook(uc, address, size, user)
            return
        uc.reg_write(UC_ARM_REG_R0, result)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))


class PowerCutError(Exception):
    pass


class CutStock(Stock):
    cut_name = ""

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        name = self.handles[uc.reg_read(REGS[0])].name if address == 0x28F76 else None
        super().hook(uc, address, size, user)
        if name == self.cut_name:
            raise PowerCutError(name)


class RecoveryUpdate(unittest.TestCase):
    image: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]

    def stock(self, ui: bool = False) -> Stock:
        stock = (UpdateStock if ui else Stock)(self.image, self.symbols)
        stock.install(CURRENT, bank=0, slot=0, sequence=7)
        return stock

    def query(self, stock: Stock) -> tuple[int, int, int]:
        status = stock.invoke("ax_boot_bundled_update", SCRATCH + 16, SCRATCH + 20)
        return status, stock.word(SCRATCH + 16), stock.word(SCRATCH + 20)

    def test_newer_query_is_read_only_and_allocation_free(self) -> None:
        stock = self.stock()
        before = stock.snapshot()
        self.assertEqual(self.query(stock), (1, CURRENT, BUNDLED))
        self.assertEqual(stock.snapshot(), before)
        self.assertFalse(stock.writes or stock.allocations or stock.syncs)

    def test_same_or_older_bundle_never_offers(self) -> None:
        for installed in (BUNDLED, BUNDLED + 1):
            stock = self.stock()
            stock.install(installed, bank=1, slot=1, sequence=8)
            self.assertEqual(self.query(stock), (0, installed, BUNDLED))
            self.assertFalse(stock.writes or stock.allocations)

    def test_actual_usable_fallback_controls_offer(self) -> None:
        stock = self.stock()
        stock.install(BUNDLED + 1, bank=1, slot=1, sequence=8)
        stock.files["AXRT1.bin"][-1] ^= 1
        self.assertEqual(self.query(stock), (1, CURRENT, BUNDLED))
        self.assertFalse(stock.writes or stock.allocations)

    def test_uncertain_bank_or_journal_io_never_offers_or_writes(self) -> None:
        for name in ("AXRJ0.dat", "AXRT0.bin"):
            stock = self.stock()
            stock.read_failures.add((name, 0))
            before = stock.snapshot()
            self.assertEqual(self.query(stock), (-5, 0, 0))
            self.assertEqual(stock.snapshot(), before)
            self.assertFalse(stock.writes or stock.allocations)

    def test_bundle_damage_is_rejected_before_staging(self) -> None:
        for offset in (0, 12, 36, 40, 64):
            stock = self.stock()
            address = self.symbols["ax_boot_recovery_start"] + offset
            byte = bytes(stock.uc.mem_read(address, 1))[0]
            stock.uc.mem_write(address, bytes([byte ^ 1]))
            before = stock.snapshot()
            self.assertLess(self.query(stock)[0], 0)
            self.assertLess(stock.invoke("ax_boot_restore_builtin", SCRATCH + 16), 0)
            self.assertEqual(stock.snapshot(), before)
            self.assertFalse(stock.writes or stock.syncs or stock.allocations)

    def test_missing_and_disabled_banks_preserve_existing_status(self) -> None:
        stock = Stock(self.image, self.symbols)
        self.assertEqual(self.query(stock), (-9, 0, 0))
        stock = self.stock()
        self.assertEqual(stock.manage(4)[0], 0)
        before = stock.snapshot()
        self.assertEqual(self.query(stock), (-10, 0, 0))
        self.assertEqual(stock.snapshot(), before)

    def test_keep_and_cancel_confirmation_make_zero_writes(self) -> None:
        for keys in ([5], [46], [0, 5], [0, 46]):
            stock = self.stock(ui=True)
            assert isinstance(stock, UpdateStock)
            stock.keys = list(keys)
            before = stock.snapshot()
            stock.invoke("ax_boot_open_shell")
            self.assertEqual(stock.shell_calls, 1)
            self.assertFalse(stock.keys)
            self.assertIn("Current: 3.1.51", stock.labels)
            self.assertIn("New: 3.1.52", stock.labels)
            self.assertEqual(stock.snapshot(), before)
            self.assertFalse(stock.writes or stock.syncs or stock.allocations)

    def test_update_language_and_confirmation_keep_original_transaction(self) -> None:
        for language in (1, 2, 7, 0, 0xFFFFFFFF):
            stock = self.stock(ui=True)
            assert isinstance(stock, UpdateStock)
            stock.uc.mem_write(SCRATCH + 0x200 + 0x1D0, words(language))
            stock.keys = [0, 5]
            before = stock.snapshot()
            stock.invoke("ax_boot_open_shell")
            expected = (
                ("Aspex 更新", "确认更新？", "当前版本：3.1.51", "新版本：3.1.52", "保留当前")
                if language == 2
                else (
                    "Aspex update",
                    "Update now?",
                    "Current: 3.1.51",
                    "New: 3.1.52",
                    "Keep current",
                )
            )
            for label in expected:
                self.assertIn(label, stock.labels)
            self.assertFalse(
                any("RUNTIME" in label or "SYSTEM IMAGE" in label for label in stock.labels)
            )
            self.assertEqual(stock.shell_calls, 1)
            self.assertEqual(stock.snapshot(), before)
            self.assertFalse(stock.writes or stock.syncs or stock.allocations)

    def test_confirm_update_publishes_new_version_and_keeps_rollback(self) -> None:
        stock = self.stock(ui=True)
        assert isinstance(stock, UpdateStock)
        stock.keys = [0, 0]
        before = stock.snapshot()
        stock.invoke("ax_boot_open_shell")
        self.assertEqual(stock.shell_calls, 1)
        self.assertEqual(stock.word(SCRATCH + 16), 0)  # UI has its own local output.
        for name in ("AXRT0.bin", "AXRJ0.dat"):
            self.assertEqual(stock.files[name], before[name])
        self.assertEqual(stock.manage(0, 0), (0, BUNDLED))
        self.assertEqual(stock.invoke("ax_boot_rollback", SCRATCH + 16), 0)
        self.assertEqual(stock.word(SCRATCH + 16), CURRENT)
        self.assertEqual(stock.manage(0, 0), (0, CURRENT))
        self.assertEqual(stock.files["AXRT0.bin"], before["AXRT0.bin"])

    def test_restore_failures_leave_old_bank_usable(self) -> None:
        for fault in (
            "stage-write",
            "stage-close",
            "bank-write",
            "bank-crc",
            "journal-write",
            "sync",
        ):
            stock = self.stock()
            before = stock.snapshot()
            if fault == "stage-write":
                stock.write_limits["AXRTSTG.bin"] = 0
            elif fault == "stage-close":
                stock.close_failures.add("AXRTSTG.bin")
            elif fault == "bank-write":
                stock.write_limits["AXRT1.bin"] = 0
            elif fault == "bank-crc":
                stock.corrupt_written_bank = True
            elif fault == "journal-write":
                stock.write_limits["AXRJ1.dat"] = 0
            else:
                stock.fail_sync_on = 1
            self.assertLess(stock.invoke("ax_boot_restore_builtin", SCRATCH + 16), 0)
            self.assertEqual(stock.word(SCRATCH + 16), 0)
            for name in ("AXRT0.bin", "AXRJ0.dat"):
                self.assertEqual(stock.files[name], before[name])
            stock.close_failures.clear()
            self.assertEqual(stock.manage(0, 0), (0, CURRENT))

    def test_interrupted_staging_bank_and_journal_keep_recovery(self) -> None:
        for name in ("AXRTSTG.bin", "AXRT1.bin", "AXRJ1.dat"):
            stock = CutStock(self.image, self.symbols)
            stock.install(CURRENT, bank=0, slot=0, sequence=7)
            before = stock.snapshot()
            stock.cut_name = name
            with self.assertRaises(PowerCutError):
                stock.invoke("ax_boot_restore_builtin", SCRATCH + 16)
            reboot = Stock(self.image, self.symbols)
            reboot.files = {key: bytearray(data) for key, data in stock.snapshot().items()}
            for retained in ("AXRT0.bin", "AXRJ0.dat"):
                self.assertEqual(reboot.files[retained], before[retained])
            expected = BUNDLED if name == "AXRJ1.dat" else CURRENT
            self.assertEqual(reboot.manage(0, 0), (0, expected))
            if expected == BUNDLED:
                self.assertEqual(reboot.invoke("ax_boot_rollback", SCRATCH + 16), 0)
                self.assertEqual(reboot.word(SCRATCH + 16), CURRENT)

    def test_sync_failures_at_each_publication_boundary_preserve_old_bank(self) -> None:
        for boundary in (1, 2, 3):
            stock = self.stock()
            before = stock.snapshot()
            stock.fail_sync_on = boundary
            self.assertEqual(stock.invoke("ax_boot_restore_builtin", SCRATCH + 16), -5)
            reboot = Stock(self.image, self.symbols)
            reboot.files = {key: bytearray(data) for key, data in stock.snapshot().items()}
            for retained in ("AXRT0.bin", "AXRJ0.dat"):
                self.assertEqual(reboot.files[retained], before[retained])
            expected = CURRENT if boundary == 1 else BUNDLED
            self.assertEqual(reboot.manage(0, 0), (0, expected))
            if expected == BUNDLED:
                self.assertEqual(reboot.invoke("ax_boot_rollback", SCRATCH + 16), 0)
                self.assertEqual(reboot.word(SCRATCH + 16), CURRENT)

    def test_failed_confirmation_returns_to_recovery_without_launching(self) -> None:
        stock = self.stock(ui=True)
        assert isinstance(stock, UpdateStock)
        stock.keys = [0, 0, 5]
        stock.write_limits["AXRT1.bin"] = 0
        before = stock.snapshot()
        stock.invoke("ax_boot_open_shell")
        self.assertEqual(stock.shell_calls, 0)
        self.assertIn("ASPEX RECOVERY", stock.labels)
        for name in ("AXRT0.bin", "AXRJ0.dat"):
            self.assertEqual(stock.files[name], before[name])

    def test_absent_and_unsupported_keep_automatic_first_use_recovery(self) -> None:
        for previous in (None, 0x20205):
            stock = UpdateStock(self.image, self.symbols)
            if previous is not None:
                stock.install(previous, bank=0, slot=0, sequence=7)
            stock.invoke("ax_boot_open_shell")
            self.assertEqual(stock.shell_calls, 1)
            self.assertFalse(stock.labels or stock.keys)
            self.assertEqual(stock.manage(0, 0), (0, BUNDLED))

    def test_unavailable_execution_memory_cannot_replace_valid_bank(self) -> None:
        stock = self.stock()
        stock.fail_allocations = True
        before = stock.snapshot()
        self.assertEqual(self.query(stock), (1, CURRENT, BUNDLED))
        self.assertEqual(stock.invoke("ax_boot_restore_builtin", SCRATCH + 16), -4)
        self.assertEqual(stock.word(SCRATCH + 16), 0)
        for name in ("AXRT0.bin", "AXRJ0.dat"):
            self.assertEqual(stock.files[name], before[name])
        self.assertNotIn("AXRT1.bin", stock.writes)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.build_dir is None:
        from bootstrap.build import build

        args.out.parent.mkdir(parents=True, exist_ok=True)
        recovery = args.out.parent / "fixture-recovery.axrt"
        recovery.write_bytes(package(module_version=BUNDLED, bss=16))
        args.build_dir = args.out.parent / "bootstrap"
        build(args.build_dir, recovery)
    image = (args.build_dir / "addon.bin").read_bytes()
    receipt = json.loads((args.build_dir / "build.json").read_text())
    assert hashlib.sha256(image).hexdigest() == receipt["binary_sha256"]
    symbols = {
        f[2]: int(f[0], 16)
        for line in (args.build_dir / "symbols.txt").read_text().splitlines()
        if len(f := line.split()) == 3
    }
    data = package(module_version=BUNDLED, bss=16)
    start, end = (
        symbols[key] - 0x6B85B0 for key in ("ax_boot_recovery_start", "ax_boot_recovery_end")
    )
    assert image[start:end] == data, "Build must embed the exact bounded fixture AXRT"
    RecoveryUpdate.image, RecoveryUpdate.symbols = image, symbols
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(RecoveryUpdate)
    )
    report = {
        "schema": "aspex.bootstrap.recovery-update-arm.v1",
        "binary_sha256": hashlib.sha256(image).hexdigest(),
        "tests": result.testsRun,
        "failures": len(result.failures),
        "errors": len(result.errors),
        "success": result.wasSuccessful(),
        "original_os_acceptance": False,
        "device_acceptance": False,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
