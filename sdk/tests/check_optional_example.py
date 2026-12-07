"""Execute the packaged optional-library AXF against an explicit ARM API fixture."""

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


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(value & 0xFFFFFFFF for value in values))


def signed(value: int) -> int:
    return value if value < 0x80000000 else value - 0x100000000


def check(path: Path) -> dict[str, object]:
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
        (HEAP, 65536),
    ):
        machine.mem_map(address, size)
    machine.mem_write(CODE, bytes(image))
    assert bytes(machine.mem_read(CODE + len(image), app.metadata["bss_bytes"])) == bytes(
        app.metadata["bss_bytes"]
    )
    table = bytearray(132)
    table[:20] = words(0x31505841, 1 | (7 << 16), 132, 19148, 7970)
    struct.pack_into("<I", table, 68, CONTEXT)
    for offset in range(20, 124, 4):
        if offset != 68:
            struct.pack_into("<I", table, offset, TRAPS + offset)
    machine.mem_write(DATA, bytes(table))
    machine.mem_write(RESULT, bytes(8))
    canvas = bytearray(256 * 127)
    frames: list[str] = []
    allocations: dict[int, int] = {}
    next_allocation = HEAP
    peak_heap = 0
    calls: dict[int, int] = {}
    redraws = 0

    def pixel(x: int, y: int, shade: int) -> None:
        if not (0 <= x < 256 and 0 <= y < 127 and 0 <= shade <= 7):
            raise AssertionError(f"Unexpected drawing extent {(x, y, shade)}")
        canvas[y * 256 + x] = shade

    def line(x: int, y: int, x2: int, y2: int, shade: int) -> None:
        dx, dy = abs(x2 - x), -abs(y2 - y)
        sx, sy, error = 1 if x < x2 else -1, 1 if y < y2 else -1, dx + dy
        while True:
            pixel(x, y, shade)
            if (x, y) == (x2, y2):
                return
            twice = 2 * error
            if twice >= dy:
                error += dy
                x += sx
            if twice <= dx:
                error += dx
                y += sy

    def hook(uc: ArmMachine, address: int, size: int, user: object) -> None:
        nonlocal next_allocation, peak_heap, redraws
        del size, user
        if not TRAPS <= address < RETURN:
            return
        offset = address - TRAPS
        calls[offset] = calls.get(offset, 0) + 1
        a, b, c, d = (
            uc.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        )
        value = 0
        if offset == 36:
            assert a == 100 and len(frames) < 6
            frames.append(hashlib.sha256(canvas).hexdigest())
            value = 0 if len(frames) < 6 else 5  # Public ABI F1 / F6.
        elif offset in (56, 60):
            assert a == SURFACE
            if offset == 56:
                pixel(signed(b), signed(c), d)
            else:
                y2, shade = struct.unpack("<II", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 8))
                line(signed(b), signed(c), signed(d), signed(y2), shade)
        elif offset == 96:
            assert a == CONTEXT
            value = SURFACE
        elif offset == 100:
            assert a == CONTEXT
            redraws += 1
        elif offset == 88:
            assert a == CONTEXT and 0 < b <= 65536
            if next_allocation + b > HEAP + 65536:
                raise AssertionError("Unexpected example allocation budget")
            value = next_allocation
            next_allocation += (b + 15) & ~15
            allocations[value] = b
            peak_heap = max(peak_heap, sum(allocations.values()))
        elif offset == 92:
            assert a == CONTEXT and b in allocations
            del allocations[b]
        else:
            raise AssertionError(f"Unexpected API call at offset {offset}")
        uc.reg_write(UC_ARM_REG_R0, value)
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
    assert struct.unpack("<II", machine.mem_read(RESULT, 8)) == (0, 0)
    assert machine.reg_read(UC_ARM_REG_SP) == initial_sp
    assert [machine.reg_read(register) for register in SAVED] == preserved
    assert len(frames) == len(set(frames)) == 6 and redraws == 1
    retained = sum(allocations.values())
    allocations.clear()  # Model the Runtime's invocation-scope reclamation.
    return {
        "schema": "aspex.sdk.optional-example.arm.v1",
        "status": "PASS",
        "axf_sha256": app.sha256,
        "arm_packaged_axf_execution": True,
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "graphics": "logical API raster; not an original LCD capture",
        "templates": ["fraction", "power", "root", "matrix2", "integral", "sum"],
        "frame_sha256": frames,
        "managed_redraws": redraws,
        "stack_bytes": app.metadata["stack_bytes"],
        "image_bss_bytes": extent,
        "peak_scope_heap_bytes": peak_heap,
        "retained_before_scope_end": retained,
        "retained_after_scope_end": sum(allocations.values()),
        "callee_saved_registers_preserved": True,
        "api_calls_by_offset": calls,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--axf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = check(args.axf)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
