"""Execute packaged C++ AXFs with owned synthetic memory, files and display."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from catalog.tests.check_alias_sync import SAVED, ArmMachine, create_arm_machine
from runtime.tools.axf import parse

CODE, STACK, DATA, TRAPS, HEAP = 0x1000000, 0x2000000, 0x3000000, 0x4000000, 0x5000000
RETURN = TRAPS + 0xFFC
CONTEXT, SURFACE, RESULT = DATA + 256, DATA + 512, DATA + 768
DISPLAY_TABLE, DISPLAY_CONTEXT, PRESENT_TRAP = DATA + 1280, CONTEXT + 64, 512
HEAP_BYTES = 65536


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(value & 0xFFFFFFFF for value in values))


def c_string(machine: ArmMachine, address: int) -> str:
    data = bytearray()
    for index in range(256):
        value = bytes(machine.mem_read(address + index, 1))
        if value == b"\0":
            return data.decode("utf-8")
        data.extend(value)
    raise AssertionError("Unbounded private filename")


def execute(
    path: Path, *, mode: int | None, display: int | None = None, plus_glyph: bool = True
) -> dict[str, object]:
    assert display is None or mode is None, "Allocation contract keeps the ABI 1.4 prefix"
    app = parse(path.read_bytes())
    image = bytearray(app.payload)
    for offset in app.relocations:
        value = struct.unpack_from("<I", image, offset)[0]
        struct.pack_into("<I", image, offset, value + CODE)
    extent = len(image) + app.metadata["bss_bytes"]
    machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    for address, size in (
        (CODE, (extent + 4095) & ~4095),
        (STACK, app.metadata["stack_bytes"]),
        (DATA, 4096),
        (TRAPS, 4096),
        (HEAP, HEAP_BYTES),
    ):
        machine.mem_map(address, size)
    machine.mem_write(CODE, bytes(image))
    # Keep ABI 1.4 coverage; only the optional display cases expose API 1.8.
    table_bytes, minor, capabilities = (112, 4, 7970) if display is None else (136, 8, 139042)
    table = bytearray(table_bytes)
    table[:20] = words(0x31505841, 1 | (minor << 16), table_bytes, 19148, capabilities)
    struct.pack_into("<I", table, 68, CONTEXT)
    for offset in range(20, table_bytes, 4):
        if offset != 68:
            struct.pack_into("<I", table, offset, TRAPS + offset)
    machine.mem_write(DATA, bytes(table))
    machine.mem_write(DISPLAY_TABLE, words(8, TRAPS + PRESENT_TRAP))
    machine.mem_write(RESULT, bytes(8))
    allocations: dict[int, int] = {}
    handles: dict[int, str] = {}
    files: dict[str, bytearray] = {}
    next_allocation = HEAP
    peak_heap = failed_allocations = allocation_calls = free_calls = 0
    acquired = False
    cleanup_restores = key_calls = queries = present_requests = 0
    display_error = display is not None and display not in (0, -6)
    canvas = bytearray(256 * 127)

    def allocate(size: int) -> int:
        nonlocal next_allocation, peak_heap, failed_allocations, allocation_calls
        allocation_calls += 1
        assert size > 0
        if size > HEAP_BYTES or next_allocation + size > HEAP + HEAP_BYTES:
            failed_allocations += 1
            return 0
        pointer = next_allocation
        next_allocation += (size + 15) & ~15
        allocations[pointer] = size
        machine.mem_write(pointer, bytes(size))
        peak_heap = max(peak_heap, sum(allocations.values()))
        return pointer

    def pixel(x: int, y: int, shade: int) -> None:
        assert acquired and 0 <= x < 256 and 0 <= y < 127 and 0 <= shade <= 7
        canvas[y * 256 + x] = shade

    def hook(uc: ArmMachine, address: int, size: int, user: object) -> None:
        nonlocal acquired, cleanup_restores, key_calls, free_calls, queries, present_requests
        del size, user
        if not TRAPS <= address < RETURN:
            return
        offset = address - TRAPS
        a, b, c, d = (
            uc.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        )
        value = 0
        if offset == 132:
            assert display is not None and a == CONTEXT and b == 5 and c == 1
            assert acquired and not key_calls and not cleanup_restores and not handles
            assert struct.unpack("<7I", uc.mem_read(d, 28)) == (28, 0, 0, 0, 0, 0, 0)
            queries += 1
            if display == -6:
                value = -6
            else:
                uc.mem_write(d, words(28, 5, 1, 3, 8, DISPLAY_TABLE, DISPLAY_CONTEXT))
        elif offset == PRESENT_TRAP:
            assert display is not None and display != -6 and queries == 1
            assert a == DISPLAY_CONTEXT and acquired and not key_calls and not cleanup_restores
            assert not handles and any(canvas)
            present_requests += 1
            value = display
        elif offset == 36:
            key_calls += 1
            if mode is None:
                assert (
                    a == 100 and acquired and not cleanup_restores and not handles and any(canvas)
                )
                assert not display_error and present_requests == (1 if display == 0 else 0)
                value = 5  # ABI F6 after logical drawing; this does not prove LCD publication.
            else:
                assert a == 0 and key_calls == 1
                value = mode
        elif offset in (56, 60):
            assert a == SURFACE
            if offset == 56:
                pixel(b, c, d)
            else:
                y2, shade = struct.unpack("<II", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 8))
                assert c == y2 and b <= d
                for x in range(b, d + 1):
                    pixel(x, c, shade)
        elif offset == 96:
            assert a == CONTEXT
            acquired = True
            value = SURFACE
        elif offset == 100:
            assert a == CONTEXT and acquired and key_calls == (0 if display_error else 1)
            acquired = False
            cleanup_restores += 1
        elif offset == 88:
            assert a == CONTEXT
            value = allocate(b)
        elif offset == 92:
            assert a == CONTEXT and b in allocations
            del allocations[b]
            free_calls += 1
        elif offset == 108:
            assert a == CONTEXT and b in allocations
            old = allocations[b]
            value = allocate(c)
            if value:
                uc.mem_write(value, bytes(uc.mem_read(b, min(c, old))))
                del allocations[b]
                free_calls += 1
        elif offset == 104:
            assert a == CONTEXT and c == 2 and not handles
            name = c_string(uc, b)
            handles[7] = name
            files[name] = bytearray()
            value = 7
        elif offset == 80:
            assert a == CONTEXT and b in handles
            count = min(d, 3)  # Exercise actual short writes of the 17-byte sample.
            files[handles[b]].extend(bytes(uc.mem_read(c, count)))
            value = count
        elif offset == 84:
            assert a == CONTEXT and b in handles
            del handles[b]
        else:
            raise AssertionError(f"Unexpected API call at byte {offset}")
        uc.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    machine.hook_add(UC_HOOK_CODE, hook)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    initial_sp = STACK + app.metadata["stack_bytes"]
    machine.reg_write(UC_ARM_REG_SP, initial_sp)
    preserved = [0xA5300000 + index for index in range(len(SAVED))]
    for register, value in zip(SAVED, preserved, strict=True):
        machine.reg_write(register, value)
    machine.reg_write(UC_ARM_REG_R0, DATA)
    machine.reg_write(UC_ARM_REG_R1, DATA + 1024)
    machine.reg_write(UC_ARM_REG_R2, RESULT)
    machine.reg_write(UC_ARM_REG_LR, RETURN)
    machine.emu_start(CODE + app.metadata["entry_offset"], RETURN, count=30000000)
    assert machine.reg_read(UC_ARM_REG_PC) == RETURN, "Instruction budget exhausted"
    assert machine.reg_read(UC_ARM_REG_R0) == 0
    exit_value = 125 if mode == 2 else 6 if display_error else 0
    assert struct.unpack("<II", machine.mem_read(RESULT, 8)) == (0, exit_value)
    assert machine.reg_read(UC_ARM_REG_SP) == initial_sp
    assert [machine.reg_read(register) for register in SAVED] == preserved
    assert not handles and key_calls == (0 if display_error else 1)
    expected = b"C++17: 1 2 5 7 9\n" if mode is None else (b"BD", b"BND", b"B")[mode]
    name = "cpp-hello.txt" if mode is None else "cpp-contract.txt"
    assert bytes(files[name]) == expected, files
    assert failed_allocations == (1 if mode in (1, 2) else 0)
    assert cleanup_restores == 0, "The example must return before Runtime UI restoration"
    assert acquired == (mode is None)
    if mode is None:
        expected_plus = (0, 4, 4, 31, 4, 4, 0) if plus_glyph else (14, 17, 1, 2, 4, 0, 4)
        for x, y in ((48, 12), (54, 12), (12, 36), (18, 36)):
            actual = tuple(
                sum((16 >> dx) if canvas[(y + dy) * 256 + x + dx] == 7 else 0 for dx in range(5))
                for dy in range(7)
            )
            assert actual == expected_plus
    assert queries == (0 if display is None else 1)
    assert present_requests == (0 if display is None or display == -6 else 1)
    retained = sum(allocations.values())
    allocations.clear()  # Explicit Runtime scope teardown, not C++ unwinding.
    return {
        "axf_sha256": app.sha256,
        "mode": mode,
        "exit_value": exit_value,
        "api_minor": minor,
        "display_provider_status": display,
        "optional_display_queries": queries,
        "display_requests": present_requests,
        "file": name,
        "file_text": expected.decode(),
        "handles_after_return": len(handles),
        "peak_scope_heap_bytes": peak_heap,
        "allocation_calls": allocation_calls,
        "failed_allocations": failed_allocations,
        "free_calls": free_calls,
        "retained_before_scope_end": retained,
        "retained_after_scope_end": sum(allocations.values()),
        "frame_sha256": hashlib.sha256(canvas).hexdigest(),
        "exit_ui_restorations": cleanup_restores,
        "surface_retained_for_runtime_cleanup": acquired,
        "local_plus_glyph_verified": mode is None and plus_glyph,
        "lcd_publication_validated": False,
        "callee_saved_registers_preserved": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    records = [
        execute(args.sample, mode=None),
        *(execute(args.sample, mode=None, display=status) for status in (0, -6, -8)),
        *(execute(args.contract, mode=mode) for mode in range(3)),
    ]
    report = {
        "schema": "aspex.cpp-profile.arm.v1",
        "status": "PASS",
        "arm_packaged_axf_execution": True,
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "cases": records,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
