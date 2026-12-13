"""Run the packaged Standard C AXF with bounded public-API fixtures.

Files persist across two fresh AXF invocations, each with an F1 repeat. This
executes pinned ARM newlib and the complete example, but not original firmware,
FatFs or physical hardware. Stack writes and fixture heap use are observations,
not worst-case stack bounds or measurements of original available RAM.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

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

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from apps.diagnostics.tests.check_arm import alphabet
from apps.generate_resources import RESOURCE_BYTES, resource_bytes
from catalog.tests.check_alias_sync import SAVED, ArmMachine, create_arm_machine
from runtime.tools.axf import parse

CODE, STACK, DATA, TRAPS, HEAP = 0x1000000, 0x2000000, 0x3000000, 0x4000000, 0x5000000
RETURN = TRAPS + 0xFFC
CONTEXT, SURFACE, RESULT, PATHS, DISPLAY = (DATA + n for n in (256, 512, 768, 1536, 2048))
PRIVATE = "/Data/00000006/"
LARGE = "/Resources/sdk-large.dat"
COUNTERS = (PRIVATE + "stdio-runs.dat", "/Documents/stdio-runs.dat")


class RegionMachine(ArmMachine, Protocol):
    def hook_add(
        self,
        kind: int,
        callback: Callable[[ArmMachine, int, int, object], None],
        *,
        begin: int = 1,
        end: int = 0,
    ) -> int: ...


@dataclass
class File:
    path: str
    flags: int
    position: int = 0


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(value & 0xFFFFFFFF for value in values))


def signed(value: int) -> int:
    return value if value < 0x80000000 else value - 0x100000000


def execute(path: Path, files: dict[str, bytearray], first_count: int) -> dict[str, object]:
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
    machine.mem_write(STACK, b"\xa5" * app.metadata["stack_bytes"])
    api = bytearray(136)
    api[:20] = words(0x31505841, 1 | (8 << 16), len(api), 19148, 57122 | 131072)
    for offset in range(20, 124, 4):
        if offset != 68:
            struct.pack_into("<I", api, offset, TRAPS + offset)
    struct.pack_into("<I", api, 68, CONTEXT)
    struct.pack_into("<I", api, 124, PATHS)
    struct.pack_into("<I", api, 132, TRAPS + 132)
    machine.mem_write(DATA, bytes(api))
    machine.mem_write(PATHS, words(36, TRAPS + 256, 0, TRAPS + 260, TRAPS + 264, TRAPS + 268))
    machine.mem_write(DISPLAY, words(8, TRAPS + 272))
    handles: dict[int, File] = {}
    allocations: dict[int, int] = {}
    next_handle = 1
    opened = closed = directory_index = key_calls = redraws = peak_heap = 0
    large_read = large_max_read = allocation_failures = 0
    directory_open = False
    frames: list[dict[str, object]] = []
    canvas = bytearray(256 * 127)
    glyphs = alphabet()

    def string(pointer: int) -> str:
        value = bytearray()
        for _ in range(1024):
            byte = machine.mem_read(pointer + len(value), 1)[0]
            if not byte:
                return value.decode("ascii")
            value.append(byte)
        raise AssertionError("Unterminated API string")

    def allocate(size: int) -> int:
        nonlocal peak_heap, allocation_failures
        assert size > 0
        if size > 65536:
            assert size == 0x08000000 + 19, "Unexpected allocation failure"
            allocation_failures += 1
            return 0
        pointer = HEAP
        for existing, length in sorted(allocations.items()):
            if pointer + size <= existing:
                break
            pointer = (existing + length + 15) & ~15
        assert pointer + size <= HEAP + 65536, "Fixture heap exhausted"
        allocations[pointer] = size
        machine.mem_write(pointer, bytes(size))
        peak_heap = max(peak_heap, sum(allocations.values()))
        return pointer

    def open_file(name: str, flags: int) -> int:
        nonlocal next_handle, opened
        assert flags & 3 and not (flags & ~63)
        if name not in files:
            if not (flags & 4):
                return -14  # AX_E_NOT_FOUND
            files[name] = bytearray()
        if flags & 8:
            assert flags & 2
            files[name].clear()
        handle = next_handle
        next_handle += 1
        opened += 1
        handles[handle] = File(name, flags)
        return handle

    def line_text(y: int) -> str:
        text = ""
        for x in range(8, 248, 6):
            glyph = tuple(
                sum(16 >> col for col in range(5) if canvas[(y + row) * 256 + x + col])
                for row in range(7)
            )
            text += " " if not any(glyph) else glyphs.get(glyph, "~")
        return text.rstrip()

    def frame() -> None:
        count = first_count + len(frames)
        lines = {str(y): line_text(y) for y in (23, 39, 55, 71, 87, 99, 110)}
        assert lines == {
            "23": "C LIBRARY PASS 21",
            "39": f"PRIVATE RUN PASS {count}",
            "55": f"PUBLIC RUN PASS {count}",
            "71": "OOM RECOVERY PASS",
            "87": "RESOURCE FILE PASS",
            "99": "1 MIB RESOURCE PASS",
            "110": "F1 RUN AGAIN    F6 SHELL",
        }, lines
        frames.append({"sha256": hashlib.sha256(canvas).hexdigest(), "lines": lines})

    def hook(uc: ArmMachine, address: int, size: int, user: object) -> None:
        nonlocal key_calls, redraws, closed, directory_open, directory_index
        nonlocal large_read, large_max_read
        del size, user
        offset = address - TRAPS
        a, b, c, d = [
            uc.reg_read(register)
            for register in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        ]
        value = 0
        if offset == 36:
            assert a == 100 and len(frames) == key_calls + 1
            key_calls += 1
            value = 0 if key_calls == 1 else 5
        elif offset == 56:
            assert a == SURFACE and b < 256 and c < 127 and d <= 7
            canvas[c * 256 + b] = d
        elif offset == 60:
            y2, shade = struct.unpack("<II", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 8))
            assert a == SURFACE and c == y2 and b <= d < 256 and c < 127 and shade <= 7
            canvas[c * 256 + b : c * 256 + d + 1] = bytes([shade]) * (d - b + 1)
        else:
            assert a == CONTEXT, (offset, a)
            if offset == 88:
                value = allocate(b)
            elif offset == 92:
                del allocations[b]
            elif offset == 108:
                assert b in allocations
                value = allocate(c)
                if value:
                    uc.mem_write(value, bytes(uc.mem_read(b, min(c, allocations[b]))))
                    del allocations[b]
            elif offset == 96:
                value = SURFACE
            elif offset == 100:
                assert not handles and not directory_open
                redraws += 1
            elif offset == 104:
                flags = {1: 1, 2: 14, 3: 3, 4: 15, 5: 38, 6: 39}
                value = open_file(PRIVATE + string(b), flags[c])
            elif offset == 256:
                value = open_file(string(b), c)
            elif offset == 84:
                del handles[b]
                closed += 1
            elif offset in (76, 80, 116, 120):
                handle = handles[b]
                data = files[handle.path]
                if offset == 120:
                    value = len(data)
                elif offset == 116:
                    start = (0, handle.position, len(data))[d]
                    handle.position = start + signed(c)
                    assert handle.position >= 0
                    value = handle.position
                elif offset == 76:
                    assert handle.flags & 1
                    chunk = data[handle.position : handle.position + d]
                    if chunk:
                        uc.mem_write(c, bytes(chunk))
                    handle.position += len(chunk)
                    value = len(chunk)
                    if handle.path == LARGE:
                        large_read += value
                        large_max_read = max(large_max_read, d)
                else:
                    assert handle.flags & 2 and d <= 512
                    if handle.flags & 32:
                        handle.position = len(data)
                    end = handle.position + d
                    if end > len(data):
                        data.extend(bytes(end - len(data)))
                    data[handle.position : end] = uc.mem_read(c, d)
                    handle.position = end
                    value = d
            elif offset == 260:
                assert string(b) == "/Resources" and not directory_open
                directory_open, directory_index = True, 0
                value = 1000000
            elif offset == 264:
                assert b == 1000000 and directory_open
                if directory_index < 2:
                    name = ("SDK.TXT", "SDK-LARGE.DAT")[directory_index]
                    uc.mem_write(c, bytes(12) + name.encode() + b"\0")
                    directory_index += 1
                    value = 1
            elif offset == 268:
                assert b == 1000000 and directory_open
                directory_open = False
            elif offset == 132:
                assert b == 5 and c == 1 and struct.unpack("<I", uc.mem_read(d, 4))[0] == 28
                uc.mem_write(d, words(28, 5, 1, 3, 8, DISPLAY, CONTEXT))
            elif offset == 272:
                frame()
            else:
                raise AssertionError(f"Unexpected public API offset {offset}")
        uc.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    machine.hook_add(UC_HOOK_CODE, hook, begin=TRAPS, end=TRAPS + 4095)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    initial_sp = STACK + app.metadata["stack_bytes"]
    machine.reg_write(UC_ARM_REG_SP, initial_sp)
    preserved = [0xA5000000 + i for i in range(len(SAVED))]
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
    assert not handles and not directory_open and opened == closed
    assert key_calls == 2 and redraws == 1 and len(frames) == 2
    assert allocation_failures == 4 and large_max_read <= 512
    assert large_read >= 2 * RESOURCE_BYTES
    assert files[PRIVATE + "standard-c.txt"] == b"Aspex C: sorted sum=21\n"
    for prefix in (PRIVATE, "/Documents/"):
        assert files[prefix + "stdio-seek.txt"] == b"0123AB67Q9XY\0\0\0Z"
        counts = struct.unpack(
            "<" + "I" * (len(files[prefix + "stdio-runs.dat"]) // 4),
            files[prefix + "stdio-runs.dat"],
        )
        assert counts[-2:] == (first_count, first_count + 1)
    stack = bytes(machine.mem_read(STACK, app.metadata["stack_bytes"]))
    first_written = next(i for i, byte in enumerate(stack) if byte != 0xA5)
    return {
        "status": "PASS",
        "frames": frames,
        "stdio_opens": opened,
        "stdio_closes": closed,
        "expected_oom_failures": allocation_failures,
        "large_resource_bytes_read": large_read,
        "large_resource_max_read_bytes": large_max_read,
        "stack_budget_bytes": app.metadata["stack_bytes"],
        "observed_stack_written_bytes": len(stack) - first_written,
        "peak_fixture_scope_allocation_bytes": peak_heap,
        "allocations_retained_for_runtime_scope_cleanup": list(allocations.values()),
    }


def check(path: Path, first_count: int) -> dict[str, object]:
    assert 1 <= first_count <= 0xFFFFFFFF - 3
    files = {
        "/Resources/sdk.txt": bytearray(b"Aspex standard C external resource\n"),
        LARGE: bytearray(resource_bytes()),
    }
    if first_count != 1:
        for name in COUNTERS:
            files[name] = bytearray(words(first_count - 1))
    runs = [execute(path, files, first_count), execute(path, files, first_count + 2)]
    return {
        "schema": "aspex.apps.standard-c.arm.v1",
        "status": "PASS",
        "axf_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "arm_packaged_axf_execution": True,
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "graphics": "logical API raster, not LCD capture",
        "stack_measurement": "written-byte sentinel in declared stack; not a worst-case bound",
        "first_count": first_count,
        "runs": runs,
        "final_file_sha256": {
            name: hashlib.sha256(data).hexdigest() for name, data in files.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--axf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--first-count", type=int, default=1)
    args = parser.parse_args()
    report = check(args.axf, args.first_count)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "report": str(args.out)}))


if __name__ == "__main__":
    main()
