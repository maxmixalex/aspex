"""Interleave exact ARM newlib jobs at instruction boundaries; no original OS."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
)
from unicorn.unicorn import Uc


class WorkerMachine(Protocol):
    """Local type boundary for the untyped Unicorn context API."""

    def mem_map(self, address: int, size: int) -> None: ...
    def mem_read(self, address: int, size: int) -> bytearray: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def hook_add(self, kind: int, callback: Callable[..., None]) -> int: ...
    def context_save(self) -> object: ...
    def context_restore(self, context: object) -> None: ...
    def emu_start(self, begin: int, until: int, *, count: int = 0) -> None: ...
    def emu_stop(self) -> None: ...


create_arm_machine = cast(Callable[[int, int], WorkerMachine], Uc)


def run(path: Path, mode: int, stack_remainder: int = 0) -> dict[str, object]:
    if stack_remainder not in (0, 4):
        raise ValueError("Original task SP must be word aligned")
    uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    with path.open("rb") as source:
        elf = ELFFile(source)
        segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        extent = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        uc.mem_map(0, (extent + 4095) & ~4095)
        for segment in segments:
            uc.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
        table = elf.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("Target fixture has no symbol table")
        symbols = {str(s.name): int(s["st_value"]) for s in table.iter_symbols()}
    for forbidden in ("__malloc_av_", "__malloc_sbrk_base", "_sbrk_r"):
        if forbidden in symbols:
            raise AssertionError("An unbounded fallback allocator was linked: " + forbidden)
    foreground = symbols["fixture_foreground"]
    stack, stops = 0x3000000, 0x4000000
    uc.mem_map(stack, 0x4000)
    uc.mem_map(stops, 0x10000)
    uc.mem_write(stack, bytes([0xA5]) * 0x4000)

    def word(address: int) -> int:
        return int(struct.unpack("<I", uc.mem_read(address, 4))[0])

    def put(address: int, value: int) -> None:
        uc.mem_write(address, struct.pack("<I", value))

    put(symbols["fixture_mode"], mode)
    uc.reg_write(UC_ARM_REG_CPSR, 0x10)
    uc.reg_write(UC_ARM_REG_SP, stack + 0x4000)
    uc.reg_write(UC_ARM_REG_PC, symbols["newlib_workers_test_entry"])
    uc.reg_write(UC_ARM_REG_LR, stops)
    contexts: dict[int, object] = {foreground: uc.context_save()}
    limits = {foreground: (stack, stack + 0x4000)}
    low_water = {foreground: stack + 0x4000}
    returns = {foreground: stops}
    saved_registers = (
        UC_ARM_REG_R4,
        UC_ARM_REG_R5,
        UC_ARM_REG_R6,
        UC_ARM_REG_R7,
        UC_ARM_REG_R8,
        UC_ARM_REG_R9,
        UC_ARM_REG_R10,
        UC_ARM_REG_R11,
    )
    native_frames: dict[int, tuple[int, tuple[int, ...]]] = {}
    generations: set[tuple[int, int]] = set()
    transitions: dict[int, int] = {}
    selected = foreground
    finished = False
    entered_asserts = 0
    switches = steps = 0
    aligned_c_entries = restored_native_frames = 0

    def instruction(machine: WorkerMachine, address: int, size: int, unused: object) -> None:
        nonlocal finished, entered_asserts, steps, aligned_c_entries, restored_native_frames
        steps += 1
        sp = machine.reg_read(UC_ARM_REG_SP)
        lo, hi = limits[selected]
        if not lo <= sp <= hi:
            raise AssertionError("Worker/foreground escaped its independently reserved stack")
        low_water[selected] = min(low_water[selected], sp)
        if address == (symbols.get("ax_thread_worker_body", 0xFFFFFFFF) & ~1):
            if selected == foreground or sp & 7:
                raise AssertionError("Native worker gate failed to align the C boundary")
            aligned_c_entries += 1
        if address == symbols["fixture_fail"]:
            raise AssertionError(
                "ARM worker contract failed at C line " + str(machine.reg_read(UC_ARM_REG_R0))
            )
        if address == symbols["__assert_func"]:
            text = bytes(machine.mem_read(machine.reg_read(UC_ARM_REG_R3), 64)).split(b"\0")[0]
            if text != b"Balloc succeeded" or selected == foreground:
                raise AssertionError("Unexpected newlib assertion: " + repr(text))
            entered_asserts += 1
        if address == (returns[selected] & ~1):
            if selected == foreground:
                if machine.reg_read(UC_ARM_REG_R0):
                    raise AssertionError("Target entry returned failure")
                finished = True
            else:
                initial_sp, preserved = native_frames[selected]
                if (
                    sp != initial_sp
                    or tuple(machine.reg_read(r) for r in saved_registers) != preserved
                ):
                    raise AssertionError(
                        "Native worker did not restore exact SP/callee-saved registers"
                    )
                if bool(machine.reg_read(UC_ARM_REG_CPSR) & 32) != bool(returns[selected] & 1):
                    raise AssertionError("Native worker did not restore original return state")
                restored_native_frames += 1
                put(selected + 16, 1)
                put(selected + 20, 1)
                transitions[selected] = 2
            machine.emu_stop()

    def protected_write(
        machine: WorkerMachine, access: int, address: int, size: int, value: int, unused: object
    ) -> None:
        del machine, access, value, unused
        impure = symbols["_impure_ptr"]
        if address < impure + 4 and impure < address + size:
            raise AssertionError("A context switch rewrote shared _impure_ptr")
        main_errno = word(impure)
        if selected != foreground and address < main_errno + 4 and main_errno < address + size:
            raise AssertionError("A worker overwrote foreground errno")

    uc.hook_add(UC_HOOK_CODE, instruction)
    uc.hook_add(UC_HOOK_MEM_WRITE, protected_write)
    cursor = 0
    for _quantum in range(500000):
        candidates = list(contexts)
        if not candidates:
            raise AssertionError("All tasks stopped without the foreground returning")
        selected = candidates[cursor % len(candidates)]
        cursor += 1
        uc.context_restore(contexts[selected])
        put(symbols["fixture_current"], selected)
        put(symbols["fixture_executing"], selected)
        uc.emu_start(uc.reg_read(UC_ARM_REG_PC), 0xFFFFFFFF, count=37)
        while word(symbols["fixture_critical"]):
            uc.emu_start(uc.reg_read(UC_ARM_REG_PC), 0xFFFFFFFF, count=1)
        if finished:
            break
        if selected in transitions:
            del contexts[selected]
        else:
            contexts[selected] = uc.context_save()
        # A returned callback remains unretired through a later scheduling
        # boundary, exercising the actual provider's suspending/execute guard.
        for pointer in list(transitions):
            transitions[pointer] -= 1
            if not transitions[pointer]:
                put(pointer + 20, 0)
                del transitions[pointer]
        for pointer in struct.unpack("<8I", uc.mem_read(symbols["fixture_tasks"], 32)):
            if not pointer:
                continue
            entry, argument, bottom, size, state, suspending, priority, generation = struct.unpack(
                "<8I", uc.mem_read(pointer, 32)
            )
            del suspending, priority
            if state != 0 or (pointer, generation) in generations:
                continue
            generations.add((pointer, generation))
            uc.mem_write(bottom, bytes([0xA5]) * size)
            uc.reg_write(UC_ARM_REG_CPSR, 0x10)
            uc.reg_write(UC_ARM_REG_PC, entry)
            uc.reg_write(UC_ARM_REG_R0, argument)
            original_sp = bottom + size - stack_remainder
            uc.reg_write(UC_ARM_REG_SP, original_sp)
            preserved = tuple(0x54320000 + i * 256 + len(generations) for i in range(8))
            for register, value in zip(saved_registers, preserved, strict=True):
                uc.reg_write(register, value)
            native_frames[pointer] = (original_sp, preserved)
            # Exercise both original return instruction states independently
            # of the original task's ARM entry and four/eight-byte SP alignment.
            returns[pointer] = (stops + len(generations) * 4) | (len(generations) & 1)
            uc.reg_write(UC_ARM_REG_LR, returns[pointer])
            contexts[pointer] = uc.context_save()
            limits[pointer] = (bottom, bottom + size)
            low_water[pointer] = bottom + size
        switches += 1
    else:
        raise AssertionError("Bounded ARM instruction-interleaving budget exhausted")
    if not finished or (not mode and entered_asserts != 1):
        raise AssertionError("The expected bounded OOM job boundary was not exercised")
    if "ax_thread_worker_body" in symbols and aligned_c_entries != word(symbols["fixture_created"]):
        raise AssertionError("Every created native worker must enter the aligned C body")
    return {
        "mode": "retirement-busy-retains-owners" if mode else "normal-and-failed-jobs",
        "original_entry_sp_mod8": stack_remainder,
        "aligned_c_entries": aligned_c_entries,
        "restored_native_frames": restored_native_frames,
        "status": "PASS",
        "instructions": steps,
        "instruction_quanta": switches,
        "created": word(symbols["fixture_created"]),
        "deleted": word(symbols["fixture_deleted"]),
        "finalizers": word(symbols["fixture_finalized"]),
        "remaining_native_allocations": word(symbols["fixture_live"]),
        "actual_mprec_oom_assertions": entered_asserts,
        "stack_used_bytes": [limits[p][1] - low_water[p] for p in limits],
        "shared_impure_ptr_never_switched": True,
        "worker_writes_to_foreground_errno": 0,
        "original_os_execution": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = {
        "schema": "aspex.arm.newlib-worker-contract.v1",
        "elf_sha256": hashlib.sha256(args.elf.read_bytes()).hexdigest(),
        "cases": [run(args.elf, mode, alignment) for alignment in (0, 4) for mode in (0, 1)],
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
