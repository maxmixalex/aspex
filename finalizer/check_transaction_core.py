"""Execute only the real ARM stack/guard entry with a synthetic step boundary.

The C engine has separate native fault tests. This checks actual linked entry
instructions and relocation, not original filesystem callbacks or a calculator
model. It creates no NAND, connects no port and performs no firmware operation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path
from typing import Any

from tools.arm_image import read_arm_image


def check_build(directory: Path) -> dict[str, Any]:
    from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
    from unicorn.arm_const import (
        UC_ARM_REG_CPSR,
        UC_ARM_REG_LR,
        UC_ARM_REG_PC,
        UC_ARM_REG_R0,
        UC_ARM_REG_SP,
    )

    from catalog.tests.check_alias_sync import ArmMachine, create_arm_machine

    build = json.loads((directory / "build.json").read_text())
    if build["status"] != "built-core-only" or build["firmware_adapter_linked"]:
        raise ValueError("Expected an unmodified core-only build")
    elf = directory / "purge-core.elf"
    if hashlib.sha256(elf.read_bytes()).hexdigest() != build["elf_sha256"]:
        raise ValueError("ELF identity changed")
    for name, expected in build["sources"].items():
        if (
            hashlib.sha256((directory / "source-snapshot" / name).read_bytes()).hexdigest()
            != expected
        ):
            raise ValueError("Frozen source identity changed")
    symbols_path = directory / "symbols.txt"
    if hashlib.sha256(symbols_path.read_bytes()).hexdigest() != build["symbols_sha256"]:
        raise ValueError("Symbol identity changed")
    symbols = {
        parts[2]: int(parts[0], 16)
        for row in symbols_path.read_text().splitlines()
        if len(parts := row.split()) == 3
    }
    obj = read_arm_image(elf, entry_symbol="ax_runtime_dispatch")
    base, caller, returned = 0x10000000, 0x20000000, 0x30000000
    payload = bytearray(obj["payload"])
    for offset in obj["relocations"]:
        value = struct.unpack_from("<I", payload, offset)[0]
        struct.pack_into("<I", payload, offset, value + base)
    cases = []
    mutations: list[tuple[str, int | None]] = [("success", None), ("step-error", None)]
    for side in ("low", "high"):
        mutations.extend(
            (f"guard-{side}-{index}", symbols[f"ax_purge_stack_guard_{side}"] + index * 4)
            for index in range(4)
        )
    for alignment in (0, 4):
        for thumb_return in (0, 1):
            for label, corrupt in mutations:
                machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
                machine.mem_map(base, (len(payload) + obj["bss"] + 4095) & ~4095)
                machine.mem_write(base, bytes(payload))
                machine.mem_map(caller, 0x10000)
                machine.mem_map(returned, 4096)
                original_sp = caller + 0x8000 + alignment
                preserved = [0x44440000 + i for i in range(4, 12)]
                for i, value in enumerate(preserved, 4):
                    machine.reg_write(UC_ARM_REG_R0 + i, value)
                machine.reg_write(UC_ARM_REG_SP, original_sp)
                machine.reg_write(UC_ARM_REG_LR, returned | thumb_return)
                entries: list[int] = []

                def step(
                    cpu: ArmMachine,
                    address: int,
                    size: int,
                    user: object,
                    entries: list[int] = entries,
                    corrupt: int | None = corrupt,
                    label: str = label,
                ) -> None:
                    del size, user
                    if address == base + symbols["ax_removal_purge_step"]:
                        entries.append(cpu.reg_read(UC_ARM_REG_SP))
                        if entries[-1] != base + symbols["ax_purge_stack_top"]:
                            raise ValueError("Core entered on the wrong stack")
                        if corrupt is not None:
                            cpu.mem_write(base + corrupt, b"\0" * 4)
                        cpu.reg_write(UC_ARM_REG_R0, 0xFFFFFFF9 if label == "step-error" else 0)
                        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

                machine.hook_add(UC_HOOK_CODE, step)
                machine.emu_start(base, returned, count=1000)
                result = machine.reg_read(UC_ARM_REG_R0)
                expected = (
                    0xFFFFFFF8
                    if corrupt is not None
                    else 0xFFFFFFF9
                    if label == "step-error"
                    else 0
                )
                busy = struct.unpack(
                    "<I", machine.mem_read(base + symbols["ax_purge_module_busy"], 4)
                )[0]
                if (
                    result != expected
                    or machine.reg_read(UC_ARM_REG_PC) != returned
                    or bool(machine.reg_read(UC_ARM_REG_CPSR) & 0x20) != bool(thumb_return)
                    or machine.reg_read(UC_ARM_REG_SP) != original_sp
                    or [machine.reg_read(UC_ARM_REG_R0 + i) for i in range(4, 12)] != preserved
                    or busy != bool(expected)
                    or len(entries) != 1
                ):
                    raise ValueError(
                        f"ARM entry/return mismatch: {label}/{alignment}/{thumb_return}"
                    )
                if expected:
                    # A second entry on the same allocation must not touch its
                    # private stack or silently reset the retained owner.
                    machine.reg_write(UC_ARM_REG_LR, returned | thumb_return)
                    machine.emu_start(base, returned, count=1000)
                    if (
                        machine.reg_read(UC_ARM_REG_R0) != 0xFFFFFFF6
                        or machine.reg_read(UC_ARM_REG_SP) != original_sp
                        or [machine.reg_read(UC_ARM_REG_R0 + i) for i in range(4, 12)] != preserved
                        or len(entries) != 1
                    ):
                        raise ValueError("Poisoned module was reentered")
                cases.append(
                    {
                        "case": label,
                        "entry_sp_mod8": alignment,
                        "thumb_return": bool(thumb_return),
                        "private_sp": entries[0],
                        "result": result,
                        "owner_retained": bool(busy),
                        "callee_registers_and_sp_restored": True,
                    }
                )
    return {
        "schema": "aspex.finalizer.transaction-core-entry-tests.v1",
        "elf_sha256": build["elf_sha256"],
        "checker_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "passed": len(cases),
        "cases": cases,
        "step_boundary": "synthetic ARM hook; C engine checked separately by ASan/UBSan",
        "original_firmware_callbacks_executed": False,
        "calculator_model_started": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        raise ValueError("Preserve previous test results; choose a new output")
    result = check_build(args.build)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"passed": result["passed"], "calculator_model_started": False}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
