#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Execute the standalone AXF and compare every software canvas against an oracle."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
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
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)
from unicorn.unicorn import Uc

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from runtime.tools.axf import parse
from tools.lcd_fixture import gray8_raster, logical_code

STACK, DATA, TRAPS, HEAP = 0x3000000, 0x4000000, 0x5000000, 0x6000000
CONTEXT, SURFACE, RESULT, DISPLAY = DATA + 256, DATA + 512, DATA + 768, DATA + 1024
RETURN = TRAPS + 0xFFC
F1, F2, F3, F4, F5, F6, UP, RIGHT, LEFT, DOWN, ON = 0, 1, 2, 3, 4, 5, 9, 10, 14, 15, 46
WIDTH, HEIGHT = 192, 48
BAYER = (0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5)


SAVED = (
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
)


class Machine(Protocol):
    def ctl_set_cpu_model(self, model: int) -> None: ...
    def mem_map(self, address: int, size: int) -> None: ...
    def mem_read(self, address: int, size: int) -> bytes: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def emu_start(self, begin: int, until: int, *, count: int) -> None: ...
    def hook_add(
        self, kind: int, callback: Callable[..., None], *, begin: int = 1, end: int = 0
    ) -> int: ...


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(v & 0xFFFFFFFF for v in values))


def quantize(value: int, levels: int) -> int:
    return ((value * levels + 127) // 255) * 255 // levels


def expected_shades(state: tuple[int, ...]) -> bytes:
    format_index, mask_index, alpha_index, key, dither, dx, dy = state
    levels = 15 if format_index else 3
    canvas = [quantize(x * 255 // 191, levels) for _ in range(HEIGHT) for x in range(WIDTH)]
    for y in range(3, HEIGHT - 3):
        for x in range(3, WIDTH - 3):
            if y in (3, HEIGHT - 4) or x in (3, WIDTH - 4):
                canvas[y * WIDTH + x] = 255
    for sy in range(24):
        for sx in range(32):
            x, y = dx + sx, dy + sy
            if not (4 <= x < WIDTH - 4 and 4 <= y < HEIGHT - 4):
                continue
            source = 255 - sx * 255 // 31 if (sx - 16) ** 2 + (sy - 12) ** 2 < 144 else 0
            source = quantize(source, 15)
            if key and not source:
                continue
            coverage = quantize(sx * 255 // 31, (1, 3, 15, 255)[mask_index])
            alpha = ((64, 128, 192, 255)[alpha_index] * coverage + 127) // 255
            old = canvas[y * WIDTH + x]
            canvas[y * WIDTH + x] = quantize(
                (source * alpha + old * (255 - alpha) + 127) // 255, levels
            )
    result = bytearray()
    for y in range(HEIGHT):
        for x in range(WIDTH):
            scaled = canvas[y * WIDTH + x] * 7
            value, remainder = divmod(scaled, 255)
            threshold = BAYER[(y % 4) * 4 + x % 4] * 16 + 8 if dither else 128
            result.append(value + int(value < 7 and remainder >= threshold))
    return bytes(result)


def check(axf: Path, elf_path: Path, output: Path, scenario: str, base: int) -> dict[str, object]:
    app = parse(axf.read_bytes())
    with elf_path.open("rb") as stream:
        elf = ELFFile(stream)
        table = elf.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {str(s.name): base + int(s["st_value"]) for s in table.iter_symbols()}
        sizes = {str(s.name): int(s["st_size"]) for s in table.iter_symbols()}
    assert sizes["state"] == 28 and sizes["shades"] == WIDTH * HEIGHT
    create = cast(Callable[[int, int], Machine], Uc)
    machine = create(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    extent = app.metadata["image_bytes"] + app.metadata["bss_bytes"]
    stack_bytes = app.metadata["stack_bytes"]
    for address, size in (
        (base, (extent + 4095) & ~4095),
        (STACK, stack_bytes),
        (DATA, 4096),
        (TRAPS, 4096),
        (HEAP, 16384),
    ):
        machine.mem_map(address, size)
    payload = bytearray(app.payload)
    for offset in app.relocations:
        struct.pack_into("<I", payload, offset, struct.unpack_from("<I", payload, offset)[0] + base)
    machine.mem_write(base, bytes(payload))
    machine.mem_write(STACK, b"\xa5" * stack_bytes)
    minor = 7 if scenario == "abi17" else 8
    api = bytearray(132 if minor == 7 else 136)
    api[:20] = words(
        0x31505841, 1 | (minor << 16), len(api), 19148, 7970 | (131072 if minor == 8 else 0)
    )
    for offset in range(20, 124, 4):
        struct.pack_into("<I", api, offset, TRAPS + offset)
    struct.pack_into("<I", api, 68, CONTEXT)
    struct.pack_into("<I", api, 128, 0)
    if minor == 8:
        struct.pack_into("<I", api, 132, TRAPS + 132)
    machine.mem_write(DATA, bytes(api))
    machine.mem_write(DISPLAY, words(8, TRAPS + 0x200))
    keys = [F5, F5, F2, F2, F2, F2, F1, F3, F3, F3, F3, F4, F4, F5, LEFT, UP, RIGHT, DOWN, F5, F6]
    if scenario == "clipped_edges":
        keys = [LEFT] * 25 + [UP] * 7 + [F6]
    if scenario == "cancel":
        keys = [ON]
    if scenario in ("no_surface", "display_error", "bad_display"):
        keys = []
    index = requests = redraws = writes = submitted = peak = 0
    borrowed = False
    frames: list[dict[str, object]] = []
    allocations: dict[int, int] = {}
    screen = bytearray(256 * 127)
    expected_state = [1, 2, 3, 1, 0, 80, 12]

    def pixel(x: int, y: int, shade: int) -> None:
        nonlocal writes
        assert borrowed and 0 <= x < 256 and 0 <= y < 127 and 0 <= shade <= 7
        screen[y * 256 + x] = logical_code(shade)
        writes += 1

    def hook(uc: Machine, address: int, size: int, user: object) -> None:
        nonlocal index, requests, redraws, writes, submitted, borrowed, peak
        del size, user
        offset = address - TRAPS
        a, b, c, d = (
            uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        )
        value = 0
        if offset == 36:
            assert a == 100 and index < len(keys)
            if minor == 8 and scenario != "display_unavailable":
                assert requests and submitted == writes
            state = struct.unpack("<5I2i", bytes(uc.mem_read(symbols["state"], 28)))
            assert tuple(expected_state) == state
            want = expected_shades(state)
            actual = bytes(uc.mem_read(symbols["shades"], WIDTH * HEIGHT))
            assert actual == want, "Packed ARM canvas differs from independent pixel oracle"
            for y in range(HEIGHT):
                assert screen[(31 + y) * 256 + 32 : (31 + y) * 256 + 32 + WIDTH] == bytes(
                    logical_code(v) for v in want[y * WIDTH : (y + 1) * WIDTH]
                )
            frames.append(
                {
                    "state": state,
                    "canvas_sha256": hashlib.sha256(actual).hexdigest(),
                    "raster_sha256": hashlib.sha256(screen).hexdigest(),
                }
            )
            if scenario == "controls" and index in (0, 1, 6, 7, 14):
                Image.frombytes("L", (256, 127), gray8_raster(screen)).save(
                    output / f"{scenario}-{base:08x}-{index:02}.png"
                )
            value = keys[index]
            index += 1
            if value == F1:
                expected_state[0] ^= 1
            elif value == F2:
                expected_state[1] = (expected_state[1] + 1) % 4
            elif value == F3:
                expected_state[2] = (expected_state[2] + 1) % 4
            elif value == F4:
                expected_state[3] ^= 1
            elif value == F5:
                expected_state[4] ^= 1
            elif value == LEFT:
                expected_state[5] = max(-16, expected_state[5] - 4)
            elif value == RIGHT:
                expected_state[5] = min(WIDTH - 16, expected_state[5] + 4)
            elif value == UP:
                expected_state[6] = max(-12, expected_state[6] - 4)
            elif value == DOWN:
                expected_state[6] = min(HEIGHT - 12, expected_state[6] + 4)
        elif offset == 56:
            assert a == SURFACE
            pixel(b, c, d)
        elif offset == 60:
            assert a == SURFACE and b <= d < 256
            y2, shade = struct.unpack("<II", bytes(uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 8)))
            assert c == y2
            for x in range(b, d + 1):
                pixel(x, c, shade)
        elif offset == 64:
            raise AssertionError("Legacy redraw used as a frame presentation")
        elif offset == 96:
            assert a == CONTEXT
            borrowed = scenario != "no_surface"
            value = SURFACE if borrowed else 0
        elif offset == 100:
            assert a == CONTEXT and borrowed
            redraws += 1
            borrowed = False
        elif offset == 88:
            assert a == CONTEXT and 0 < b <= 16384 and not allocations
            value = HEAP
            allocations[value] = b
            peak = max(peak, b)
        elif offset == 92:
            assert a == CONTEXT and b in allocations
            del allocations[b]
        elif offset == 132:
            assert a == CONTEXT and b in (1, 5) and c == 1 and bytes(uc.mem_read(d, 4)) == words(28)
            if b == 1 or scenario == "display_unavailable":
                value = -6
            else:
                uc.mem_write(
                    d, words(28, 5, 1, 3, 7 if scenario == "bad_display" else 8, DISPLAY, CONTEXT)
                )
        elif offset == 0x200:
            assert a == CONTEXT and borrowed
            requests += 1
            submitted = writes
            if scenario == "display_error":
                value = -7
        else:
            raise AssertionError(f"Unexpected API operation {offset:#x}")
        uc.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    machine.hook_add(UC_HOOK_CODE, hook, begin=TRAPS, end=RETURN - 1)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, STACK + stack_bytes)
    preserved = [0xC0DE0000 + i for i in range(len(SAVED))]
    for reg, value in zip(SAVED, preserved, strict=True):
        machine.reg_write(reg, value)
    for reg, value in (
        (UC_ARM_REG_R0, DATA),
        (UC_ARM_REG_R1, DATA + 2048),
        (UC_ARM_REG_R2, RESULT),
        (UC_ARM_REG_LR, RETURN),
    ):
        machine.reg_write(reg, value)
    machine.emu_start(base + app.metadata["entry_offset"], RETURN, count=250000000)
    assert machine.reg_read(UC_ARM_REG_PC) == RETURN, "Instruction budget exhausted"
    code = (
        1 if scenario == "no_surface" else 2 if scenario in ("display_error", "bad_display") else 0
    )
    assert machine.reg_read(UC_ARM_REG_R0) == 0 and bytes(machine.mem_read(RESULT, 8)) == words(
        0, code
    )
    assert machine.reg_read(UC_ARM_REG_SP) == STACK + stack_bytes
    assert [machine.reg_read(r) for r in SAVED] == preserved
    assert not (machine.reg_read(UC_ARM_REG_CPSR) & 0x20)
    assert (
        index == len(keys)
        and not borrowed
        and redraws == (scenario != "no_surface")
        and not allocations
    )
    stack = bytes(machine.mem_read(STACK, stack_bytes))
    first = next(i for i, v in enumerate(stack) if v != 0xA5)
    return {
        "scenario": scenario,
        "base": base,
        "status": "PASS",
        "axf_sha256": app.sha256,
        "fixed_bytes": extent + stack_bytes,
        "image_bytes": app.metadata["image_bytes"],
        "bss_bytes": app.metadata["bss_bytes"],
        "stack_budget": stack_bytes,
        "maximum_stack_written": stack_bytes - first,
        "peak_heap_bytes": peak,
        "managed_redraws": redraws,
        "frame_requests": requests,
        "frames": frames,
        "oracle_compared_canvas_pixels": len(frames) * WIDTH * HEIGHT,
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "display_claim": "Fixture raster/request only; no LCD mode or DMA completion claim",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--axf", type=Path, required=True)
    parser.add_argument("--elf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    records = []
    for scenario in (
        "controls",
        "clipped_edges",
        "abi17",
        "display_unavailable",
        "display_error",
        "bad_display",
        "cancel",
        "no_surface",
    ):
        for base in (0x1000000, 0x1200000) if scenario == "controls" else (0x1000000,):
            record = check(args.axf, args.elf, args.out, scenario, base)
            records.append(record)
            print(
                json.dumps(
                    {
                        k: record[k]
                        for k in (
                            "scenario",
                            "base",
                            "status",
                            "fixed_bytes",
                            "maximum_stack_written",
                            "peak_heap_bytes",
                        )
                    }
                ),
                flush=True,
            )
    (args.out / "contract.json").write_text(
        json.dumps(
            {
                "schema": "aspex.packed-graphics-example.v1",
                "status": "PASS",
                "elf_sha256": hashlib.sha256(args.elf.read_bytes()).hexdigest(),
                "records": records,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
