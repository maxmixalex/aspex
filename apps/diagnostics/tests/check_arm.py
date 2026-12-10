"""Execute packaged diagnostics against explicit public ARM API fixtures."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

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

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from catalog.tests.check_alias_sync import SAVED, ArmMachine, create_arm_machine
from runtime.tools.axf import parse
from tools.lcd_fixture import gray8_code, gray8_raster, logical_code

CODE, STACK, DATA, TRAPS, HEAP = 0x1000000, 0x2000000, 0x3000000, 0x4000000, 0x5000000
RETURN = TRAPS + 0xFFC
CONTEXT, SURFACE, RESULT = DATA + 256, DATA + 512, DATA + 768
INFORMATION, GRAPHICS, TEXT, DISPLAY = DATA + 1536, DATA + 2048, DATA + 2304, DATA + 2560
HARDWARE = DATA + 2816
NONE, ON, F1, F3, F6 = 0xFFFFFFFF, 46, 0, 2, 5
ROWS = (
    4,
    8,
    17,
    19,
    20,
    27,
    28,
    31,
    34,
    36,
    39,
    43,
    47,
    48,
    50,
    51,
    55,
    59,
    61,
    62,
    65,
    69,
    71,
    74,
    78,
    82,
    83,
    85,
    90,
    96,
    97,
    99,
    107,
    119,
)


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(value & 0xFFFFFFFF for value in values))


def signed(value: int) -> int:
    return value if value < 0x80000000 else value - 0x100000000


def alphabet() -> dict[tuple[int, ...], str]:
    source = (ROOT / "sdk/include/aspex_text.h").read_text().split("if (!api", 1)[0]
    glyphs = [
        tuple(map(int, re.findall(r"\d+", group))) for group in re.findall(r"\{([\d, ]+)\}", source)
    ]
    values = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-_/:?()>%"
    assert len(values) == len(glyphs)
    return dict(zip(glyphs, values, strict=True))


def check(path: Path, output: Path, scenario: str, api_minor: int) -> dict[str, object]:
    output = output / path.stem
    output.mkdir(parents=True, exist_ok=True)
    app = parse(path.read_bytes())
    payload = bytearray(app.payload)
    for offset in app.relocations:
        value = struct.unpack_from("<I", payload, offset)[0]
        struct.pack_into("<I", payload, offset, value + CODE)
    extent = len(payload) + app.metadata["bss_bytes"]
    machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
    for address, size in (
        (CODE, (extent + 4095) & ~4095),
        (STACK, app.metadata["stack_bytes"]),
        (DATA, 4096),
        (TRAPS, 4096),
        (HEAP, 65536),
    ):
        machine.mem_map(address, size)
    machine.mem_write(CODE, bytes(payload))
    machine.mem_write(STACK, b"\xa5" * app.metadata["stack_bytes"])
    capabilities = 7970 | (131072 if api_minor >= 8 else 0)
    table = bytearray(136 if api_minor >= 8 else 132)
    table[:20] = words(0x31505841, 1 | (api_minor << 16), len(table), 19148, capabilities)
    for offset in range(20, 124, 4):
        if offset != 68:
            struct.pack_into("<I", table, offset, TRAPS + offset)
    struct.pack_into("<I", table, 68, CONTEXT)
    # Ordinary AXFs have no privileged storage management table.
    struct.pack_into("<I", table, 128, 0)
    if scenario == "short_query_prefix":
        struct.pack_into("<I", table, 8, 132)
    if api_minor >= 8:
        struct.pack_into("<I", table, 132, TRAPS + 132)
    machine.mem_write(DATA, bytes(table))
    machine.mem_write(INFORMATION, words(12, TRAPS + 0x200, TRAPS + 0x204))
    machine.mem_write(TEXT, words(20, 1, TRAPS + 0x210, TRAPS + 0x214, TRAPS + 0x218))
    machine.mem_write(GRAPHICS, words(16, 1, TRAPS + 0x208, TRAPS + 0x20C))
    machine.mem_write(DISPLAY, words(8, TRAPS + 0x21C))
    machine.mem_write(HARDWARE, words(16, 1, TRAPS + 0x220, TRAPS + 0x224))
    expects_request = api_minor >= 8 and scenario not in (
        "short_query_prefix",
        "display_unavailable",
    )
    is_system = path.name.startswith("system-information")
    keys = [F1, 1, F1, F1, F1, F6] if is_system else [F3, F1] * 7 + [F3, F6]
    if scenario == "cancel":
        keys = [F3, F6]
    if scenario == "allocation_failure":
        keys = [F1, F1, F1, F3, F6]
    canvas = bytearray(256 * 127)
    frames: list[dict[str, object]] = []
    menu_frames: list[dict[str, object]] = []
    key_index = 0
    allocations: dict[int, int] = {}
    next_allocation, peak_heap, allocation_calls = HEAP, 0, 0
    polls = times = hardware_times = redraws = graphics_calls = storage_calls = text_calls = 0
    display_requests = draws = requested_draws = 0
    borrowed = False
    calls: dict[int, int] = {}
    glyphs = alphabet()

    def pixel(x: int, y: int, shade: int) -> None:
        nonlocal draws
        assert borrowed, "Draw outside the managed surface lease"
        draws += 1
        assert 0 <= x < 256 and 0 <= y < 127 and 0 <= shade <= 7
        canvas[y * 256 + x] = logical_code(shade)

    def line_text(y: int) -> str:
        text = ""
        for x in range(5, 251, 6):
            glyph = tuple(
                sum((16 >> column) for column in range(5) if canvas[(y + row) * 256 + x + column])
                for row in range(7)
            )
            text += " " if not any(glyph) else glyphs.get(glyph, "~")
        return re.sub(r" +", " ", text.rstrip())

    def frame() -> None:
        index = len(frames)
        raster = Image.frombytes("L", (256, 127), gray8_raster(canvas))
        raster.save(output / f"{scenario}-{api_minor}-{index:02}.png")
        frames.append(
            {
                "sha256": hashlib.sha256(canvas).hexdigest(),
                "time_calls": times,
                "microsecond_calls": hardware_times,
                "lines": {str(y): line_text(y) for y in range(121)},
            }
        )

    def hook(uc: ArmMachine, address: int, size: int, user: object) -> None:
        nonlocal next_allocation, peak_heap, allocation_calls, polls, times, redraws
        nonlocal graphics_calls, storage_calls, text_calls, key_index
        nonlocal display_requests, requested_draws, borrowed
        nonlocal hardware_times
        del size, user
        if not TRAPS <= address < RETURN:
            return
        offset = address - TRAPS
        calls[offset] = calls.get(offset, 0) + 1
        a, b, c, d = (
            uc.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        )
        value = 0
        if offset == 32:
            if not times % 2:
                assert "RUNNING" in line_text(39), (
                    "Timing began before the RUNNING raster was drawn"
                )
                if expects_request:
                    assert display_requests and requested_draws == draws, (
                        "RUNNING raster not requested before timing"
                    )
                frame()
            value = 0xFFFFFFF0 if not times % 2 else 16
            times += 1
        elif offset == 36:
            if not a:
                polls += 1
                value = ON if scenario == "cancel" and polls == 4 else NONE
            else:
                assert a == 100 and key_index < len(keys)
                if expects_request:
                    assert display_requests and requested_draws == draws, (
                        "Current raster not requested before input wait"
                    )
                frame()
                menu_frames.append(frames[-1])
                value = keys[key_index]
                key_index += 1
        elif offset == 56:
            assert a == SURFACE
            pixel(signed(b), signed(c), d)
        elif offset == 60:
            assert a == SURFACE
            y2, shade = struct.unpack("<II", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 8))
            assert b <= d < 256 and c == y2 and shade <= 7
            for x in range(b, d + 1):
                pixel(x, c, shade)
        elif offset == 64:
            raise AssertionError(
                "Legacy redraw restores the original UI; never use it for app frames"
            )
        elif offset == 96:
            assert a == CONTEXT
            borrowed = True
            value = SURFACE
        elif offset == 100:
            assert a == CONTEXT
            redraws += 1
            borrowed = False
        elif offset == 88:
            assert a == CONTEXT and 0 < b <= 16384
            allocation_calls += 1
            if scenario == "allocation_failure" and allocation_calls == 7:
                value = 0
            else:
                assert next_allocation + b <= HEAP + 65536
                value = next_allocation
                next_allocation += (b + 15) & ~15
                allocations[value] = b
                peak_heap = max(peak_heap, sum(allocations.values()))
        elif offset == 92:
            assert a == CONTEXT and b in allocations
            del allocations[b]
            if not allocations:
                next_allocation = HEAP
        elif offset == 0x200:
            assert a == CONTEXT
            storage_calls += 1
            free = NONE if scenario == "unknown_free" else 32768
            uc.mem_write(b, words(65536, free, 0, 0))
            value = -7 if scenario == "storage_failure" else 0
        elif offset == 0x204:
            assert a == CONTEXT
            uc.mem_write(b, words(100000000, 64000000, 4096))
            value = -7 if scenario == "storage_failure" else 0
        elif offset == 132:
            assert a == CONTEXT and b in (1, 2, 4, 5, 7) and c == 1
            assert bytes(uc.mem_read(d, 4)) == words(28)
            if b == 7:
                if scenario == "hardware_unavailable":
                    value = -6
                else:
                    extent = 15 if scenario == "short_hardware" else 16
                    uc.mem_write(d, words(28, b, 1, 3, extent, HARDWARE, CONTEXT))
            elif b == 5:
                if scenario == "display_unavailable":
                    value = -6
                else:
                    uc.mem_write(d, words(28, b, 1, 3, 8, DISPLAY, CONTEXT))
            elif b == 4:
                if scenario == "service_unavailable":
                    value = -6
                else:
                    extent = 8 if scenario == "short_information" else 12
                    flags = 3 if scenario == "bad_information_flags" else 2
                    uc.mem_write(d, words(28, b, 1, flags, extent, INFORMATION, CONTEXT))
            elif b == 1:
                uc.mem_write(d, words(28, b, 1, 3, 20, TEXT, CONTEXT))
            else:
                uc.mem_write(d, words(28, b, 1, 3, 16, GRAPHICS, CONTEXT))
        elif offset == 0x21C:
            assert a == CONTEXT and borrowed
            display_requests += 1
            requested_draws = draws
        elif offset == 0x220:
            assert a == CONTEXT and bytes(uc.mem_read(b, 4)) == words(104)
            version = 0 if scenario == "bad_hardware_reply" else 1
            # Authored hardware service record; these numbers are not a model
            # register observation or physical measurement.
            uc.mem_write(
                b,
                words(
                    104,
                    version,
                    255,
                    0x66,
                    0x37B00000,
                    24000000,
                    24000000,
                    750000,
                    12000000,
                    1234567,
                    1000000,
                    13,
                    13265,
                    1,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                    0,
                ),
            )
        elif offset == 0x224:
            assert a == CONTEXT
            first = hardware_times % 2 == 0
            hardware_times += 1
            if scenario == "timer_start_failure":
                value = -6
            else:
                if first:
                    assert "RUNNING" in line_text(39)
                    if expects_request:
                        assert display_requests and requested_draws == draws
                    frame()
                if scenario == "timer_end_failure" and not first:
                    value = -6
                else:
                    uc.mem_write(b, words(0xFFFFFFE0 if first else 0x30))
        elif offset == 0x208:
            assert a == CONTEXT and bytes(uc.mem_read(b, 4)) == words(44)
            uc.mem_write(b, words(44, 1, 256, 127, 6, 1, 7, 3, 3, 3, 2))
        elif offset == 0x20C:
            assert a == CONTEXT
            values = struct.unpack("<14I", uc.mem_read(b, 56))
            assert values[:1] + values[2:] == (56, 1024, 64, 64, 16, 1, 0, 0, 64, 16, 96, 62, 0)
            source = bytes(uc.mem_read(values[1], 1024))
            assert source == bytes((i * 37 + 19) & 255 for i in range(1024))
            for y in range(16):
                for x in range(64):
                    pixel(96 + x, 62 + y, gray8_code(source[y * 64 + x]))
            graphics_calls += 1
        elif offset == 0x210:
            # Keep this execution fixture on the ordinary ASCII fallback;
            # the host control contract independently checks native fonts.
            assert a == CONTEXT and b == 1 and bytes(uc.mem_read(c, 4)) == words(16)
            value = -6
        elif offset == 0x218:
            assert a == CONTEXT and c == 8 and bytes(uc.mem_read(b, c)) == b"ASPEX 31"
            assert bytes(uc.mem_read(d, 20)) == words(20, 1, 7, 0, 0)
            rectangle, metrics = struct.unpack("<II", uc.mem_read(uc.reg_read(UC_ARM_REG_SP), 8))
            assert bytes(uc.mem_read(rectangle, 20)) == words(20, 96, 62, 160, 16)
            assert bytes(uc.mem_read(metrics, 4)) == words(56)
            uc.mem_write(metrics, words(56, 8, 8, 0, 48, 0, 0, 48, 7, 8, 8, 48, 48, 0))
            text_calls += 1
            for index, char in enumerate("ASPEX 31"):
                if char == " ":
                    continue
                glyph = next(bitmap for bitmap, letter in glyphs.items() if letter == char)
                for y, row in enumerate(glyph):
                    for x in range(5):
                        if row & (16 >> x):
                            pixel(96 + index * 6 + x, 62 + y, 7)
        else:
            raise AssertionError(f"Unexpected API call {offset}")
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
    machine.emu_start(CODE + app.metadata["entry_offset"], RETURN, count=100000000)
    assert machine.reg_read(UC_ARM_REG_PC) == RETURN, "Instruction budget exhausted"
    assert machine.reg_read(UC_ARM_REG_R0) == 0
    assert bytes(machine.mem_read(RESULT, 8)) == words(0, 0)
    assert machine.reg_read(UC_ARM_REG_SP) == initial_sp
    assert [machine.reg_read(register) for register in SAVED] == preserved
    assert len(menu_frames) == len(keys) and redraws == 1 and not borrowed
    assert bool(display_requests) == expects_request
    assert menu_frames[0]["time_calls"] == 0, "Work started without the F3 action"
    assert menu_frames[0]["microsecond_calls"] == 0, "Timer started without the F3 action"
    text_frames = [json.dumps(item["lines"]) for item in menu_frames]
    if is_system:
        assert "BATTERY --" in text_frames[-1]
        hardware_known = api_minor >= 8 and scenario not in (
            "short_query_prefix",
            "hardware_unavailable",
            "short_hardware",
            "bad_hardware_reply",
        )
        if hardware_known:
            assert "CPU (HZ) 24000000" in text_frames[-2]
            assert "HBUS (HZ) 24000000" in text_frames[-2]
            assert "XBUS (HZ) 12000000" in text_frames[-2]
            assert "TIMER (HZ) 1000000" in text_frames[-1]
            assert "RTC SECONDS 13" in text_frames[-1]
        else:
            assert "CPU (HZ) --" in text_frames[-2]
            assert "RTC SECONDS --" in text_frames[-1]
        if api_minor < 8 or scenario in ("service_unavailable", "short_query_prefix"):
            assert "CAPACITY --" in text_frames[1] and "FREE --" in text_frames[1]
            assert storage_calls == 0
        elif scenario in ("short_information", "bad_information_flags"):
            assert "CAPACITY --" in text_frames[1] and storage_calls == 0
        elif scenario == "storage_failure":
            assert "CAPACITY --" in text_frames[1] and "FREE --" in text_frames[1]
            assert "CAPACITY 0" not in text_frames[1]
        else:
            assert "CAPACITY 32 MIB" in text_frames[1] and "FREE 61 MIB" in text_frames[1]
            assert ("FREE --" if scenario == "unknown_free" else "FREE 16 MIB") in text_frames[1]
    elif scenario == "cancel":
        assert "STATUS CANCELLED" in text_frames[-1] and "ITERATIONS 768" in text_frames[-1]
    elif scenario == "allocation_failure":
        assert "STATUS STOPPED" in text_frames[-1] and "MEMORY BLOCKS 6" in text_frames[-1]
    else:
        for index, text in enumerate(text_frames[1::2]):
            if index in (5, 7) and api_minor < 8:
                assert "UNAVAILABLE" in text and "ELAPSED TICKS --" in text
            else:
                high_resolution = api_minor >= 8 and scenario not in (
                    "hardware_unavailable",
                    "short_hardware",
                    "short_query_prefix",
                    "timer_start_failure",
                )
                elapsed = (
                    "ELAPSED (US) --"
                    if high_resolution and scenario == "timer_end_failure"
                    else "ELAPSED (US) 80"
                    if high_resolution
                    else "ELAPSED TICKS 32"
                )
                assert "COMPLETE" in text and elapsed in text
            if index in (6, 7) and (index == 6 or api_minor >= 8):
                assert "CHARACTERS 256" in text
        assert graphics_calls == (8 if api_minor >= 8 else 0)
        assert text_calls == (32 if api_minor >= 8 else 0)
    assert not allocations, "Application left owned allocations after normal/OOM/cancel exit"
    stack = bytes(machine.mem_read(STACK, app.metadata["stack_bytes"]))
    first = next(i for i, byte in enumerate(stack) if byte != 0xA5)
    return {
        "scenario": scenario,
        "api_minor": api_minor,
        "status": "passed",
        "axf_sha256": app.sha256,
        "image_bss_bytes": extent,
        "stack_budget_bytes": app.metadata["stack_bytes"],
        "observed_stack_written_bytes": app.metadata["stack_bytes"] - first,
        "peak_scope_heap_bytes": peak_heap,
        "retained_before_scope_end": sum(allocations.values()),
        "managed_redraws": redraws,
        "raster_snapshots": len(frames),
        "running_raster_drawn_before_timing": True,
        "frame_presentation_verified": False,
        "display_requests": display_requests,
        "display_request_semantics": "Fixture request return only; LCD/DMA completion unverified",
        "storage_management_table_exposed": False,
        "font_draw_calls": text_calls,
        "batch_submissions": graphics_calls,
        "storage_status_calls": storage_calls,
        "raw_timer_calls": times,
        "hardware_microsecond_calls": hardware_times,
        "api_calls_by_offset": calls,
        "frames": frames,
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "graphics": "Public API fixture raster, not original LCD output",
        "timer": "Synthetic wrap fixture values; no hardware timing claim",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--api-minor", type=int, choices=(7, 8), default=7)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    records = []
    information_cases = (
        (
            "information",
            "unknown_free",
            "storage_failure",
            "service_unavailable",
            "short_query_prefix",
            "short_information",
            "bad_information_flags",
            "display_unavailable",
            "hardware_unavailable",
            "short_hardware",
            "bad_hardware_reply",
        )
        if args.api_minor >= 8
        else ("information",)
    )
    benchmark_cases: tuple[str, ...] = ("benchmarks", "cancel", "allocation_failure")
    if args.api_minor >= 8:
        benchmark_cases += (
            "hardware_unavailable",
            "short_hardware",
            "timer_start_failure",
            "timer_end_failure",
        )
    for name, cases in (
        ("system-information-0.1.0.axf", information_cases),
        ("bounded-benchmark-0.1.0.axf", benchmark_cases),
    ):
        for scenario in cases:
            record = check(args.dist / name, args.out, scenario, args.api_minor)
            records.append(record)
            print(
                json.dumps(
                    {
                        "scenario": scenario,
                        "status": "passed",
                        "peak_scope_heap_bytes": record["peak_scope_heap_bytes"],
                        "stack": record["observed_stack_written_bytes"],
                    }
                ),
                flush=True,
            )
    (args.out / "result.json").write_text(json.dumps(records, indent=2) + "\n")


if __name__ == "__main__":
    main()
