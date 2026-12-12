"""Execute the exact Memory Benchmark AXF against explicit ARM API boundaries.

This is target library/application execution, not an original OS or physical
device run. The file fixture and logical pixel raster are labelled accordingly.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

from PIL import Image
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
from tools.lcd_fixture import gray8_raster, logical_code

CODE, STACK, DATA, TRAPS, HEAP = 0x1000000, 0x2000000, 0x3000000, 0x4000000, 0x5000000
RETURN = TRAPS + 0xFFC
CONTEXT, SURFACE, RESULT, TEMP = DATA + 256, DATA + 512, DATA + 768, DATA + 1280


class RegionMachine(ArmMachine, Protocol):
    def hook_add(
        self,
        kind: int,
        callback: Callable[[ArmMachine, int, int, object], None],
        *,
        begin: int = 1,
        end: int = 0,
    ) -> int: ...


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(value & 0xFFFFFFFF for value in values))


def signed(value: int) -> int:
    return value if value < 0x80000000 else value - 0x100000000


def run(path: Path, folder: Path, scenario: str) -> dict[str, object]:
    app = parse(path.read_bytes())
    image = bytearray(app.payload)
    for offset in app.relocations:
        struct.pack_into("<I", image, offset, struct.unpack_from("<I", image, offset)[0] + CODE)
    extent = len(image) + app.metadata["bss_bytes"]
    machine = cast(RegionMachine, create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM))
    for address, size in (
        (CODE, (extent + 4095) & ~4095),
        (STACK, app.metadata["stack_bytes"]),
        (DATA, 4096),
        (TRAPS, 4096),
        (HEAP, 65536),
    ):
        machine.mem_map(address, size)
    machine.mem_write(CODE, bytes(image))
    minor = 7 if scenario == "older-runtime" else 8
    table = bytearray(136)
    table[:20] = words(
        0x31505841,
        1 | (minor << 16),
        132 if minor == 7 else 136,
        19148,
        24354 | (131072 if minor == 8 else 0),
    )
    for offset in range(20, 124, 4):
        if offset != 68:
            struct.pack_into("<I", table, offset, TRAPS + offset)
    struct.pack_into("<I", table, 68, CONTEXT)
    struct.pack_into("<I", table, 132, TRAPS + 132)
    machine.mem_write(DATA, bytes(table))
    machine.mem_write(TEMP, words(8, TRAPS + 256))
    machine.mem_write(TEMP + 16, words(8, TRAPS + 260))
    machine.mem_write(RESULT, bytes(8))
    allocations: dict[int, int] = {}
    next_allocation, peak_allocation = HEAP, 0
    file: bytearray | None = None
    position = 0
    opened = closed = reads = writes = read_bytes = write_bytes = 0
    menu_calls = progress_calls = redraws = 0
    canvas = bytearray(256 * 127)
    frame_hashes: list[str] = []
    saved_files: list[dict[str, object]] = []
    allocation_requests: list[int] = []
    calls: dict[int, int] = {}
    logical = 1024 * 1024 if scenario == "one-mib" else 256 * 1024

    def pixel(x: int, y: int, shade: int) -> None:
        assert 0 <= x < 256 and 0 <= y < 127 and 0 <= shade <= 7
        canvas[y * 256 + x] = logical_code(shade)

    def capture() -> None:
        frame_hashes.append(hashlib.sha256(canvas).hexdigest())
        raster = gray8_raster(canvas)
        Image.frombytes("L", (256, 127), raster).save(folder / f"{scenario}-{menu_calls}.png")

    def hook(uc: ArmMachine, address: int, size: int, user: object) -> None:
        nonlocal next_allocation, peak_allocation, file, position, opened, closed
        nonlocal reads, writes, read_bytes, write_bytes, menu_calls, progress_calls, redraws
        del size, user
        offset = address - TRAPS
        calls[offset] = calls.get(offset, 0) + 1
        a, b, c, d = [
            uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        ]
        value = 0
        if offset == 36:
            assert a in (0, 100)
            if a == 0:
                progress_calls += 1
                value = 5 if scenario == "cancel" and progress_calls == 2 else 0xFFFFFFFF
            else:
                menu_calls += 1
                capture()
                if menu_calls == 1:
                    value = 3 if scenario == "allocation" else 1 if scenario == "one-mib" else 0
                elif scenario in ("older-runtime", "cancel", "oom", "allocation"):
                    value = 5
                elif menu_calls == 2:
                    value = 1  # Show counters, then repeat the same bounded workload.
                elif menu_calls == 3:
                    value = 0
                else:
                    assert menu_calls == 4
                    value = 5
        elif offset == 56:
            assert a == SURFACE
            pixel(signed(b), signed(c), d)
        elif offset == 60:
            y2, shade = struct.unpack("<II", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 8))
            assert a == SURFACE and c == y2 and b <= d
            for x in range(b, d + 1):
                pixel(x, c, shade)
        elif offset == 96:
            assert a == CONTEXT
            value = SURFACE
        elif offset == 100:
            assert a == CONTEXT
            redraws += 1
        elif offset == 88:
            assert a == CONTEXT and 0 < b <= (262144 if scenario == "allocation" else 16384)
            allocation_requests.append(b)
            if scenario == "oom" or (scenario == "allocation" and b >= 32768):
                value = 0
            else:
                assert next_allocation + b <= HEAP + 65536
                value = next_allocation
                next_allocation += (b + 15) & ~15
                allocations[value] = b
                peak_allocation = max(peak_allocation, sum(allocations.values()))
        elif offset == 92:
            assert a == CONTEXT and b in allocations
            if scenario == "allocation" and len(allocation_requests) < 7:
                raw = bytes(uc.mem_read(b, allocations[b]))
                for i in range(0, len(raw), 1024):
                    assert raw[i] == ((i >> 10) & 255)
                    assert raw[i + 1023] == (~(i >> 10) & 255)
            del allocations[b]
            if not allocations:
                next_allocation = HEAP
        elif offset == 132:
            assert a == CONTEXT and b in (1, 3, 5) and c == 1 and minor == 8
            assert struct.unpack("<I", uc.mem_read(d, 4))[0] == 28
            if b == 1 or (b == 5 and scenario == "display-unavailable"):
                value = -6
            else:
                uc.mem_write(d, words(28, b, 1, 2, 8, TEMP + (16 if b == 5 else 0), CONTEXT))
        elif offset == 260:
            assert a == CONTEXT
        elif offset == 256:
            assert a == CONTEXT and file is None
            file = bytearray()
            opened += 1
            position = 0
            value = opened
        elif offset == 116:
            assert a == CONTEXT and b == opened and file is not None and d == 0
            assert c <= logical
            position = c
            value = c
        elif offset in (76, 80):
            assert a == CONTEXT and b == opened and file is not None
            assert 0 < d <= 4096 and position + d <= logical
            if offset == 76:
                reads += 1
                count = min(d, len(file) - position)
                assert count >= 0
                uc.mem_write(c, bytes(file[position : position + count]))
                read_bytes += count
            else:
                writes += 1
                count = d
                if position + count > len(file):
                    file.extend(bytes(position + count - len(file)))
                file[position : position + count] = uc.mem_read(c, count)
                write_bytes += count
            position += count
            value = count
        elif offset == 84:
            assert a == CONTEXT and b == opened and file is not None
            if scenario in ("normal", "one-mib", "display-unavailable"):
                assert len(file) == logical
                expected = bytes(
                    ((i * 37) ^ (i >> 8) ^ (i >> 16) ^ 0xA5) & 255 for i in range(logical)
                )
                assert bytes(file) == expected
            saved_files.append({"bytes": len(file), "sha256": hashlib.sha256(file).hexdigest()})
            file = None
            closed += 1
        else:
            raise AssertionError(f"Unexpected API call offset {offset}")
        uc.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    machine.hook_add(UC_HOOK_CODE, hook, begin=TRAPS, end=RETURN - 1)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    initial_sp = STACK + app.metadata["stack_bytes"]
    machine.reg_write(UC_ARM_REG_SP, initial_sp)
    preserved = [0xA5300000 + i for i in range(len(SAVED))]
    for register, value in zip(SAVED, preserved, strict=True):
        machine.reg_write(register, value)
    for register, value in (
        (UC_ARM_REG_R0, DATA),
        (UC_ARM_REG_R1, DATA + 1024),
        (UC_ARM_REG_R2, RESULT),
        (UC_ARM_REG_LR, RETURN),
    ):
        machine.reg_write(register, value)
    machine.emu_start(CODE + app.metadata["entry_offset"], RETURN, count=200000000)
    assert machine.reg_read(UC_ARM_REG_PC) == RETURN, "Instruction budget exhausted"
    assert machine.reg_read(UC_ARM_REG_R0) == 0
    assert struct.unpack("<II", machine.mem_read(RESULT, 8)) == (0, 0)
    assert machine.reg_read(UC_ARM_REG_SP) == initial_sp
    assert [machine.reg_read(r) for r in SAVED] == preserved
    assert redraws == 1 and file is None and opened == closed and not allocations
    if scenario in ("normal", "one-mib", "display-unavailable"):
        assert opened == 2 and menu_calls == 4
        assert write_bytes == logical * 2 and read_bytes >= logical * 2
        assert len(set(frame_hashes)) == 3 and frame_hashes[1] == frame_hashes[3]
    elif scenario == "cancel":
        assert opened == 1 and 0 < write_bytes < logical
    else:
        assert opened == 0 and write_bytes == 0
    if scenario == "allocation":
        assert allocation_requests == [1024, 4096, 8192, 16384, 24576, 32768, 1024]
    if scenario in ("older-runtime", "display-unavailable"):
        assert 260 not in calls
    else:
        assert calls[260] == menu_calls + progress_calls
    return {
        "scenario": scenario,
        "status": "PASS",
        "logical_workload_bytes": logical,
        "api_file_opens": opened,
        "api_file_closes": closed,
        "api_reads": reads,
        "api_writes": writes,
        "api_read_bytes": read_bytes,
        "api_write_bytes": write_bytes,
        "peak_fixture_scope_allocation_bytes": peak_allocation,
        "allocation_requests": allocation_requests,
        "final_owned_allocations": len(allocations),
        "backstores_after_return": 0,
        "managed_redraws": redraws,
        "frame_sha256": frame_hashes,
        "closed_fixture_backstores": saved_files,
        "api_calls_by_offset": calls,
    }


def check(path: Path, output: Path) -> dict[str, object]:
    output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "schema": "aspex.sdk.memory-benchmark.arm.v1",
        "status": "PASS",
        "axf_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "arm_packaged_axf_execution": True,
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "graphics": "logical API raster; not an original LCD capture",
        "clock_measurement": None,
        "cases": [
            run(path, output.parent, scenario)
            for scenario in (
                "normal",
                "one-mib",
                "cancel",
                "older-runtime",
                "oom",
                "allocation",
                "display-unavailable",
            )
        ],
    }
    output.write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--axf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = check(args.axf, args.out)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
