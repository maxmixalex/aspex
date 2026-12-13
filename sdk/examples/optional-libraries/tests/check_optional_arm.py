#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Execute the exact optional SDK AXF with bounded synthetic public services."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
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

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from runtime.tools.axf import parse
from tools.lcd_fixture import gray8_code, gray8_raster, logical_code

STACK, DATA, TRAPS, HEAP = 0x3000000, 0x4000000, 0x5000000, 0x6000000
RETURN = TRAPS + 0xFFC
CONTEXT, SURFACE, RESULT = DATA + 256, DATA + 512, DATA + 768
TEXT, GRAPHICS, DISPLAY = DATA + 1024, DATA + 1280, DATA + 1536
F1, F2, F3, F4, F5, F6, UP, RIGHT, LEFT, DOWN, ON = 0, 1, 2, 3, 4, 5, 9, 10, 14, 15, 46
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
NORMAL_KEYS = [
    F4,
    F5,
    DOWN,
    F3,
    F4,
    F1,
    F1,
    F1,
    RIGHT,
    RIGHT,
    F4,
    DOWN,
    F5,
    F4,
    F1,
    F1,
    F2,
    DOWN,
    DOWN,
    F3,
    F5,
    F4,
    F2,
    RIGHT,
    UP,
    RIGHT,
    DOWN,
    F3,
    RIGHT,
    RIGHT,
    F6,
]


class Machine(Protocol):
    """Typed boundary for the installed Unicorn API; also works in an extracted SDK."""

    def ctl_set_cpu_model(self, model: int) -> None: ...
    def mem_map(self, address: int, size: int) -> None: ...
    def mem_read(self, address: int, size: int) -> bytes: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def emu_start(self, begin: int, until: int, *, count: int) -> None: ...
    def hook_add(
        self,
        kind: int,
        callback: Callable[[Machine, int, int, object], None],
        *,
        begin: int = 1,
        end: int = 0,
    ) -> int: ...


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(value & 0xFFFFFFFF for value in values))


def glyphs() -> dict[str, tuple[int, ...]]:
    source = (ROOT / "sdk/include/aspex_text.h").read_text().split("if (!api", 1)[0]
    rows = [
        tuple(map(int, re.findall(r"\d+", group))) for group in re.findall(r"\{([\d, ]+)\}", source)
    ]
    return dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_/:?()>%", rows, strict=True))


def check(axf: Path, elf: Path, output: Path, scenario: str, base: int) -> dict[str, object]:
    app = parse(axf.read_bytes())
    with elf.open("rb") as stream:
        symbol_table = ELFFile(stream).get_section_by_name(".symtab")
        assert isinstance(symbol_table, SymbolTableSection)
        symbols = {
            symbol.name: base + int(symbol["st_value"]) for symbol in symbol_table.iter_symbols()
        }
        sizes = {symbol.name: int(symbol["st_size"]) for symbol in symbol_table.iter_symbols()}
    # One shared painter and no CAS adapter are part of this example's closure.
    assert "axd_render_ex" in symbols
    assert (
        not {"axm_layout", "axm_render", "axm_serialize", "axm_serialize_ex", "axme_init"}
        & symbols.keys()
    )
    node_bytes = sizes["nodes"] // 16
    assert node_bytes in (42, 44), "Respect target enum layout; do not assume host sizeof"
    create_machine = cast(Callable[[int, int], Machine], Uc)
    machine = create_machine(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    extent = app.metadata["image_bytes"] + app.metadata["bss_bytes"]
    stack_bytes = app.metadata["stack_bytes"]
    for address, count in (
        (base, (extent + 4095) & ~4095),
        (STACK, stack_bytes),
        (DATA, 4096),
        (TRAPS, 4096),
        (HEAP, 16384),
    ):
        machine.mem_map(address, count)
    payload = bytearray(app.payload)
    for offset in app.relocations:
        struct.pack_into("<I", payload, offset, struct.unpack_from("<I", payload, offset)[0] + base)
    machine.mem_write(base, bytes(payload))
    machine.mem_write(STACK, b"\xa5" * stack_bytes)
    minor = 7 if scenario == "abi17" else 8
    table = bytearray(132 if minor == 7 else 136)
    table[:20] = words(
        0x31505841, 1 | (minor << 16), len(table), 19148, 7970 | (131072 if minor == 8 else 0)
    )
    for offset in range(20, 124, 4):
        if offset != 68:
            struct.pack_into("<I", table, offset, TRAPS + offset)
    struct.pack_into("<I", table, 68, CONTEXT)
    if minor == 8:
        struct.pack_into("<I", table, 132, TRAPS + 132)
    machine.mem_write(DATA, bytes(table))
    machine.mem_write(
        TEXT, words(24, 1, TRAPS + 0x200, TRAPS + 0x204, TRAPS + 0x208, TRAPS + 0x20C)
    )
    machine.mem_write(GRAPHICS, words(16, 1, TRAPS + 0x210, TRAPS + 0x214))
    machine.mem_write(DISPLAY, words(8, TRAPS + 0x218))
    keys = list(NORMAL_KEYS) if scenario == "editing" else [F2, DOWN, DOWN, F3, F6]
    if scenario == "capacity":
        keys = [F4] * 34 + [F5, F6]
    if scenario == "cancel":
        keys = [ON]
    error = (
        2
        if scenario in ("short_text", "bad_flags")
        else 3
        if scenario in ("submit_error", "text_error")
        else 1
        if scenario == "no_surface"
        else 0
    )
    if error:
        keys = []
    frames: list[dict[str, object]] = []
    screen = bytearray(256 * 127)
    alphabet = glyphs()
    allocations: dict[int, int] = {}
    next_allocation, peak, allocation_calls = HEAP, 0, 0
    borrowed = False
    redraws = font_calls = batch_calls = requests = writes = submitted_writes = key_index = 0
    query_ids: list[int] = []

    def u32(address: int) -> int:
        return int(struct.unpack("<I", machine.mem_read(address, 4))[0])

    def string(address: int, limit: int) -> str:
        return bytes(machine.mem_read(address, limit)).split(b"\0", 1)[0].decode("ascii")

    def state() -> dict[str, object]:
        _, capacity, used, root, selected, cursor = struct.unpack(
            "<I4HB", machine.mem_read(symbols["tree"], 13)
        )
        node = symbols["nodes"] + selected * node_bytes
        mode = u32(symbols["document_mode"])
        selected_id = struct.unpack("<H", machine.mem_read(symbols["document_selection"], 2))[0]
        return {
            "mode": mode,
            "page": u32(symbols["page"]),
            "capacity": capacity,
            "used": used,
            "root": root,
            "selected": selected,
            "cursor": cursor,
            "leaf": string(node + node_bytes - 32, 32),
            "document_selection": selected_id,
            "source": string(symbols["selected_source"], 96),
            "message": string(u32(symbols["message"]), 96),
            "digit": u32(symbols["input_digit"]),
            "font_missing_count": u32(symbols["font_missing_count"]),
        }

    def pixel(x: int, y: int, shade: int) -> None:
        nonlocal writes
        assert borrowed and 0 <= x < 256 and 0 <= y < 127 and 0 <= shade <= 7
        # Model supported output shades, not a synthetic eight-level ramp.
        screen[y * 256 + x] = logical_code(shade)
        writes += 1

    def capture() -> None:
        value = state()
        value.update(
            raster_sha256=hashlib.sha256(screen).hexdigest(),
            display_requests=requests,
            font_calls=font_calls,
            batch_calls=batch_calls,
        )
        frames.append(value)
        raster = Image.frombytes("L", (256, 127), gray8_raster(screen))
        raster.save(output / f"{scenario}-{base:08x}-{len(frames):02}.png")

    def hook(uc: Machine, address: int, size: int, user: object) -> None:
        nonlocal borrowed, redraws, font_calls, batch_calls, requests, submitted_writes, key_index
        nonlocal next_allocation, peak, allocation_calls
        del size, user
        if not TRAPS <= address < RETURN:
            return
        offset = address - TRAPS
        a, b, c, d = (
            uc.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        )
        value = 0
        if offset == 36:
            assert a == 100 and key_index < len(keys)
            if minor == 8 and scenario != "display_unavailable":
                assert requests and submitted_writes == writes, (
                    "Frame must be requested before key wait"
                )
            capture()
            value = keys[key_index]
            key_index += 1
        elif offset == 60:
            assert a == SURFACE and borrowed
            y2, shade = struct.unpack("<II", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 8))
            assert c == y2 and b <= d < 256
            for x in range(b, d + 1):
                pixel(x, c, shade)
        elif offset == 64:
            raise AssertionError("Legacy redraw must not submit an application frame")
        elif offset == 56:
            assert a == SURFACE and borrowed
            pixel(b, c, d)
        elif offset == 96:
            assert a == CONTEXT
            borrowed = scenario != "no_surface"
            value = SURFACE if borrowed else 0
        elif offset == 100:
            assert a == CONTEXT and borrowed
            redraws += 1
            borrowed = False
        elif offset == 88:
            assert a == CONTEXT and 0 < b <= 16384
            allocation_calls += 1
            assert next_allocation + b <= HEAP + 16384
            value = next_allocation
            next_allocation += (b + 15) & ~15
            allocations[value] = b
            peak = max(peak, sum(allocations.values()))
        elif offset == 92:
            assert a == CONTEXT and b in allocations
            del allocations[b]
        elif offset == 132:
            assert a == CONTEXT and b in (1, 2, 4, 5) and c == 1 and u32(d) == 28
            query_ids.append(b)
            if b == 4:
                # This older provider has no invocation UI preference. Leave
                # the entire caller descriptor untouched on UNAVAILABLE.
                value = -6
            elif (b, scenario) in (
                (1, "font_unavailable"),
                (2, "graphics_unavailable"),
                (5, "display_unavailable"),
            ):
                value = -6
            else:
                table_address, length = {1: (TEXT, 24), 2: (GRAPHICS, 16), 5: (DISPLAY, 8)}[b]
                if b == 1 and scenario == "short_text":
                    length = 20
                flags = 7 if scenario == "bad_flags" else 3
                uc.mem_write(d, words(28, b, 1, flags, length, table_address, CONTEXT))
        elif offset == 0x200:
            assert a == CONTEXT and b == 1 and u32(c) == 16
            uc.mem_write(c, words(16, 1, 12, 10))
        elif offset == 0x210:
            assert a == CONTEXT and u32(b) == 44
            uc.mem_write(b, words(44, 1, 256, 127, 6, 1, 7, 3, 3, 3, 2))
        elif offset == 0x214:
            assert a == CONTEXT and borrowed
            request = struct.unpack("<14I", uc.mem_read(b, 56))
            assert request[0] == 56 and request[-1] == 0
            if scenario == "submit_error":
                value = -7
            else:
                _, pointer, count, stride, width, height, fmt, sx, sy, sw, sh, dx, dy, _ = request
                assert (sx, sy, sw, sh) == (0, 0, width, height)
                assert (count, stride, width, height, fmt, dx, dy) in (
                    (4064, 32, 256, 127, 2, 0, 0),
                    (512, 64, 64, 8, 1, 4, 32),
                )
                source = bytes(uc.mem_read(pointer, count))
                if fmt == 1:
                    assert source == bytes(x * 255 // 63 for _ in range(8) for x in range(64))
                for y in range(height):
                    for x in range(width):
                        shade = (
                            (7 if source[y * stride + x // 8] & (0x80 >> (x % 8)) else 0)
                            if fmt == 2
                            else gray8_code(source[y * stride + x])
                        )
                        pixel(dx + x, dy + y, shade)
                batch_calls += 1
        elif offset == 0x20C:
            assert a == CONTEXT and u32(b) == 12
            uc.mem_write(b, words(12) + b"en\0\0\0\0\0\0")
        elif offset in (0x204, 0x208):
            assert a == CONTEXT and borrowed
            text = bytes(uc.mem_read(b, c)).decode("utf-8")
            style = struct.unpack("<5I", uc.mem_read(d, 20))
            assert style[:2] == (20, 1) and style[2] <= 7 and style[3] == 1
            request, metrics = struct.unpack("<II", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 8))
            assert u32(metrics) == 56
            if offset == 0x204:
                assert style[4] == 0 and request
                uc.mem_write(
                    metrics,
                    words(
                        56,
                        len(text),
                        len(text),
                        0,
                        len(text) * 6,
                        0,
                        0,
                        len(text) * 6,
                        7,
                        len(text),
                        c,
                        len(text) * 6,
                        len(text) * 6,
                        0,
                    ),
                )
            elif scenario == "text_error":
                value = -7
            else:
                size, left, top, width, height = struct.unpack("<5I", uc.mem_read(request, 20))
                assert size == 20 and left + width <= 256 and top + height <= 127
                if not style[4]:
                    assert text == "Unicode: A中π" and (left, top, width, height) == (
                        4,
                        14,
                        248,
                        16,
                    )
                else:
                    assert style[4] == 1
                fit = min(len(text), width // 6)
                retained = text[:fit]
                if fit < len(text) and fit >= 3:
                    retained = retained[:-3] + "..."
                for index, char in enumerate(retained):
                    # Explicit synthetic service glyphs, never original font pixels.
                    bitmap = (
                        (31, 17, 31, 4, 31, 17, 31)
                        if char == "中"
                        else (31, 10, 10, 10, 10, 10, 19)
                        if char == "π"
                        else alphabet.get(char.upper(), (0,) * 7)
                    )
                    for y, row in enumerate(bitmap):
                        for column in range(5):
                            if row & (16 >> column) and y + 2 < height:
                                pixel(left + index * 6 + column, top + 2 + y, style[2])
                missing = int(scenario == "font_substitution")
                uc.mem_write(
                    metrics,
                    words(
                        56,
                        len(text),
                        len(text),
                        missing,
                        len(text) * 6,
                        0,
                        2,
                        len(text) * 6,
                        9,
                        fit,
                        len(text[:fit].encode("utf-8")),
                        fit * 6,
                        fit * 6,
                        3 if fit < len(text) else 0,
                    ),
                )
                font_calls += 1
        elif offset == 0x218:
            assert a == CONTEXT and borrowed
            requests += 1
            submitted_writes = writes
        else:
            raise AssertionError(f"Unexpected API call {offset:#x}")
        uc.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    machine.hook_add(UC_HOOK_CODE, hook, begin=TRAPS, end=RETURN - 1)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    initial_sp = STACK + stack_bytes
    machine.reg_write(UC_ARM_REG_SP, initial_sp)
    preserved = [0xA5300000 + index for index in range(len(SAVED))]
    for reg, value in zip(SAVED, preserved, strict=True):
        machine.reg_write(reg, value)
    for reg, value in (
        (UC_ARM_REG_R0, DATA),
        (UC_ARM_REG_R1, DATA + 2048),
        (UC_ARM_REG_R2, RESULT),
        (UC_ARM_REG_LR, RETURN),
    ):
        machine.reg_write(reg, value)
    machine.emu_start(base + app.metadata["entry_offset"], RETURN, count=200000000)
    assert machine.reg_read(UC_ARM_REG_PC) == RETURN, "Instruction budget exhausted"
    assert machine.reg_read(UC_ARM_REG_R0) == 0 and bytes(machine.mem_read(RESULT, 8)) == words(
        0, error
    )
    assert machine.reg_read(UC_ARM_REG_SP) == initial_sp
    assert [machine.reg_read(reg) for reg in SAVED] == preserved
    assert (
        key_index == len(keys)
        and redraws == (0 if scenario == "no_surface" else 1)
        and not borrowed
    )
    assert not allocations, "Example must not leave working allocations to scope cleanup"
    assert extent + stack_bytes + peak + 31 <= 50 * 1024
    (output / f"{scenario}-{base:08x}-states.json").write_text(json.dumps(frames, indent=2) + "\n")
    if scenario == "editing":
        assert frames[1]["leaf"] == "11" and frames[2]["leaf"] == "1"
        assert frames[5]["leaf"] == "2x+1"
        assert {frame["page"] for frame in frames} == set(range(6))
        assert frames[11]["leaf"] == "22" and frames[14]["leaf"] == "2"
        assert frames[19]["source"] == "1/2" and frames[19]["mode"] == 1
        assert frames[20]["leaf"] == "1/2" and frames[20]["mode"] == 0
        assert frames[-1]["leaf"] == "sqrt(3)" and frames[-1]["mode"] == 0
        assert frames[-1]["cursor"] == frames[-2]["cursor"] == frames[-3]["cursor"] == 7
    if scenario == "capacity":
        assert len(str(frames[-2]["leaf"])) == 31 and frames[-2]["message"]
        assert len(str(frames[-1]["leaf"])) == 30 and not frames[-1]["message"]
    if minor == 7:
        assert not query_ids and not font_calls and not batch_calls and not requests
    if scenario in ("editing", "short_text"):
        assert 4 in query_ids  # Valid native-font prefix reaches the optional preference probe.
    if scenario == "font_unavailable":
        assert 4 not in query_ids  # ASCII fallback never claims a native Chinese preference.
    if scenario == "font_substitution":
        assert all(frame["font_missing_count"] == 1 for frame in frames)
    memory = bytes(machine.mem_read(STACK, stack_bytes))
    first = next(index for index, value in enumerate(memory) if value != 0xA5)
    return {
        "scenario": scenario,
        "status": "passed",
        "base": base,
        "cpu_model": "ARM926",
        "axf_sha256": app.sha256,
        "elf_sha256": hashlib.sha256(elf.read_bytes()).hexdigest(),
        "image_bss_bytes": extent,
        "stack_bytes": stack_bytes,
        "loader_request_bytes": extent + stack_bytes + 31,
        "observed_stack_written_bytes": stack_bytes - first,
        "peak_heap_bytes": peak,
        "allocation_calls": allocation_calls,
        "retained_heap_bytes": sum(allocations.values()),
        "managed_redraws": redraws,
        "display_requests": requests,
        "font_draws": font_calls,
        "batch_submissions": batch_calls,
        "api_service_queries": query_ids,
        "exit_status": error,
        "frames": frames,
        "original_os_execution": False,
        "lcd_completion_verified": False,
        "physical_device_acceptance": False,
        "font_raster": "Synthetic fixture glyphs, not original fonts",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--axf", type=Path, required=True)
    parser.add_argument("--elf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    rows = [check(args.axf, args.elf, args.out, "editing", base) for base in (0x1000000, 0x1800000)]
    for scenario in (
        "capacity",
        "cancel",
        "abi17",
        "font_unavailable",
        "graphics_unavailable",
        "display_unavailable",
        "font_substitution",
        "short_text",
        "bad_flags",
        "submit_error",
        "text_error",
        "no_surface",
    ):
        rows.append(check(args.axf, args.elf, args.out, scenario, 0x1000000))
    report = {
        "status": "passed",
        "fixture_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "scenarios": rows,
        "original_os_execution": False,
        "physical_device_acceptance": False,
    }
    (args.out / "arm-contract.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {
                "status": "passed",
                "runs": len(rows),
                "peak_heap_bytes": max(cast(int, row["peak_heap_bytes"]) for row in rows),
                "max_stack_written_bytes": max(
                    cast(int, row["observed_stack_written_bytes"]) for row in rows
                ),
            }
        )
    )


if __name__ == "__main__":
    main()
