#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build and run the standalone natural-math SDK example; no CAS or original OS."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import cast

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection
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
    UC_CPU_ARM_926,
)
from unicorn.unicorn import Uc

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from runtime.tools.axf import parse
from sdk.build_libraries import FLAGS
from sdk.tests.check_mathedit_arm import SAVED, Machine
from tools.json_data import int_value, list_value, load_object, object_value, str_value

STACK, DATA, TRAPS, HEAP = 0x3000000, 0x4000000, 0x5000000, 0x6000000
RETURN, CONTEXT, SURFACE, RESULT = TRAPS + 0xFFC, DATA + 256, DATA + 512, DATA + 768
F1, F2, F3, F4, F5, F6, UP, RIGHT, LEFT, DOWN = 0, 1, 2, 3, 4, 5, 9, 10, 14, 15
KEYS = [F3, F4, F5, F4, F2, F4, RIGHT, LEFT, UP, DOWN] + [F1] * 13 + [F6]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(value & 0xFFFFFFFF for value in values))


def machine() -> Machine:
    # Unicorn's installed stubs omit several ARM control methods.
    create = cast(Callable[[int, int], Machine], Uc)
    result = create(UC_ARCH_ARM, UC_MODE_ARM)
    result.ctl_set_cpu_model(UC_CPU_ARM_926)
    return result


def start(uc: Machine, entry: int, stack: int) -> list[int]:
    uc.mem_map(STACK, stack)
    uc.mem_write(STACK, b"\xa5" * stack)
    uc.reg_write(UC_ARM_REG_CPSR, 0x10)
    uc.reg_write(UC_ARM_REG_SP, STACK + stack)
    uc.reg_write(UC_ARM_REG_LR, RETURN)
    saved = [0xA5300000 + i for i in range(len(SAVED))]
    for register, value in zip(SAVED, saved, strict=True):
        uc.reg_write(register, value)
    uc.emu_start(entry, RETURN, count=200000000)
    assert uc.reg_read(UC_ARM_REG_PC) == RETURN, "Bounded instruction budget exhausted"
    assert uc.reg_read(UC_ARM_REG_SP) == STACK + stack
    assert [uc.reg_read(reg) for reg in SAVED] == saved
    assert not uc.reg_read(UC_ARM_REG_CPSR) & 0x20
    return saved


def linkage(elf_path: Path) -> dict[str, object]:
    uc = machine()
    with elf_path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        low = min(int(s["p_vaddr"]) for s in segments) & ~4095
        high = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        uc.mem_map(low, ((high + 4095) & ~4095) - low)
        for segment in segments:
            uc.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
        table = elf.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {s.name: int(s["st_value"]) for s in table.iter_symbols()}
    assert {"axme_init", "axm_init", "axd_parse", "aspex_utf8_decode"} <= symbols.keys()
    assert not any(name.startswith(("eigen_", "_Z10axme_init")) for name in symbols)
    uc.mem_map(TRAPS, 4096)
    start(uc, symbols["axm_cpp_contract_entry"], 16384)
    assert uc.reg_read(UC_ARM_REG_R0) == 0, (
        "C++/C SDK linkage contract failed at C++ line",
        uc.reg_read(UC_ARM_REG_R0),
    )
    return {"status": "PASS", "elf_sha256": digest(elf_path), "c_archives_from_cpp": True}


def example(axf: Path, elf_path: Path, scenario: str, base: int) -> dict[str, object]:
    app = parse(axf.read_bytes())
    with elf_path.open("rb") as stream:
        table = ELFFile(stream).get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {s.name: base + int(s["st_value"]) for s in table.iter_symbols()}
    assert {
        "axme_init",
        "axme_render",
        "axm_layout_natural",
        "axm_render_natural",
    } <= symbols.keys()
    assert not any(name.startswith("eigen_") for name in symbols)
    uc = machine()
    extent = app.metadata["image_bytes"] + app.metadata["bss_bytes"]
    stack_bytes = app.metadata["stack_bytes"]
    for address, count in (
        (base, (extent + 4095) & ~4095),
        (DATA, 4096),
        (TRAPS, 4096),
        (HEAP, 32768),
    ):
        uc.mem_map(address, count)
    payload = bytearray(app.payload)
    for offset in app.relocations:
        struct.pack_into("<I", payload, offset, struct.unpack_from("<I", payload, offset)[0] + base)
    uc.mem_write(base, bytes(payload))
    minor = 7 if scenario == "abi17" else 8
    api = bytearray(132 if minor == 7 else 136)
    api[:20] = words(
        0x31505841, 1 | minor << 16, len(api), 19148, 7970 | (131072 if minor == 8 else 0)
    )
    for offset in range(20, 124, 4):
        if offset != 68:
            struct.pack_into("<I", api, offset, TRAPS + offset)
    struct.pack_into("<I", api, 68, CONTEXT)
    if minor == 8:
        struct.pack_into("<I", api, 132, TRAPS + 132)
    uc.mem_write(DATA, bytes(api))
    uc.mem_write(DATA + 1024, words(8, TRAPS + 0x200))
    keys = KEYS if scenario == "editing" else [F3, F6] if scenario == "edit_oom" else [F6]
    screen = bytearray(256 * 127)
    frames: list[dict[str, object]] = []
    loaded: list[str] = []
    allocations: dict[int, int] = {}
    free: list[tuple[int, int]] = [(HEAP, 32768)]
    editor = peak = calls = key_index = redraws = presents = node_bytes = 0
    viewport_checks = 0
    borrowed = failed = False
    injected_at = (
        int(scenario[-1])
        if scenario.startswith("init_oom_")
        else 4
        if scenario == "load_oom"
        else 0
    )

    def u32(address: int) -> int:
        return int(struct.unpack("<I", uc.mem_read(address, 4))[0])

    def pixel(x: int, y: int, shade: int) -> None:
        assert borrowed and 0 <= x < 256 and 0 <= y < 127 and 0 <= shade <= 7
        screen[y * 256 + x] = shade

    def capture() -> None:
        assert editor
        pointer, capacity, used, root = struct.unpack("<I3H", uc.mem_read(editor, 10))
        assert root < used <= capacity <= 256
        assert node_bytes in (42, 44)
        model = words(used, root) + bytes(uc.mem_read(pointer, node_bytes * used))
        packed = bytes(uc.mem_read(symbols["pixels"], 32 * 127))
        ink = 0
        for y in range(24, 96):
            for x in range(8, 248):
                expected = 7 if packed[y * 32 + x // 8] & (0x80 >> (x % 8)) else 0
                assert screen[y * 256 + x] == expected, "Published pane differs from owned raster"
                ink += bool(expected)
        assert ink
        frames.append(
            {
                "model_sha256": hashlib.sha256(model).hexdigest(),
                "pane_ink_pixels": ink,
                "raster_sha256": hashlib.sha256(screen).hexdigest(),
            }
        )

    def hook(machine: Machine, address: int, size: int, user: object) -> None:
        nonlocal \
            editor, \
            peak, \
            calls, \
            key_index, \
            redraws, \
            presents, \
            borrowed, \
            failed, \
            free, \
            node_bytes
        nonlocal viewport_checks
        del size, user
        if address == symbols["axme_render"]:
            editor = machine.reg_read(UC_ARM_REG_R0)
            # ARM's public tree occupies 16 bytes; each public box is eleven
            # int32_t fields. Confirm the allocation before reading root bounds.
            capacity, used, root = struct.unpack("<3H", machine.mem_read(editor + 4, 6))
            boxes = u32(editor + 16)
            assert root < used <= capacity and allocations.get(boxes) == capacity * 44
            width, ascent, descent = struct.unpack("<3i", machine.mem_read(boxes + root * 44, 12))
            x, baseline = (
                struct.unpack("<i", words(machine.reg_read(register)))[0]
                for register in (UC_ARM_REG_R1, UC_ARM_REG_R2)
            )
            if width <= 236:
                assert x >= 0 and x + width <= 240, "Fitting expression clipped horizontally"
            if ascent + descent <= 68:
                assert baseline - ascent >= 0 and baseline + descent <= 72, (
                    "Fitting expression clipped vertically",
                    ascent,
                    descent,
                    baseline,
                )
            viewport_checks += 1
            return
        if address == symbols["axme_load"]:
            pointer, length = machine.reg_read(UC_ARM_REG_R1), machine.reg_read(UC_ARM_REG_R2)
            loaded.append(bytes(machine.mem_read(pointer, length)).decode("ascii"))
            return
        if not TRAPS <= address < RETURN:
            return
        offset = address - TRAPS
        a, b, c, d = (
            machine.reg_read(r)
            for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        )
        value = 0
        if offset == 36:
            assert a == 100 and key_index < len(keys)
            assert minor == 7 or scenario == "display_unavailable" or presents == key_index + 1
            capture()
            value = keys[key_index]
            key_index += 1
        elif offset == 56:
            assert a == SURFACE
            pixel(b, c, d)
        elif offset == 60:
            assert a == SURFACE
            y2, shade = struct.unpack("<II", machine.mem_read(machine.reg_read(UC_ARM_REG_SP), 8))
            assert c == y2 and b <= d < 256
            for x in range(b, d + 1):
                pixel(x, c, shade)
        elif offset == 96:
            assert a == CONTEXT
            borrowed = scenario != "no_surface"
            value = SURFACE if borrowed else 0
        elif offset == 100:
            assert a == CONTEXT and borrowed
            borrowed = False
            redraws += 1
            value = -7 if scenario == "redraw_error" else 0
        elif offset == 88:
            assert a == CONTEXT and 0 < b <= 32768
            calls += 1
            if calls == 1:
                # First init allocation is exactly initial_nodes * sizeof(axm_node).
                # Read the production target request instead of assuming host enum ABI.
                assert b % 32 == 0
                node_bytes = b // 32
            deny = calls == injected_at or (
                scenario == "edit_oom" and key_index == 1 and not failed
            )
            if deny:
                failed = True
            else:
                rounded = (b + 7) & ~7
                for index, (at, available) in enumerate(free):
                    if available >= rounded:
                        value = at
                        free[index : index + 1] = (
                            [(at + rounded, available - rounded)] if available > rounded else []
                        )
                        allocations[at] = b
                        peak = max(peak, sum(allocations.values()))
                        break
                assert value, "Synthetic heap exhausted outside the deliberate failure"
        elif offset == 92:
            assert a == CONTEXT and b in allocations
            free.append((b, (allocations.pop(b) + 7) & ~7))
            free.sort()
            merged: list[tuple[int, int]] = []
            for at, count in free:
                if merged and sum(merged[-1]) == at:
                    before, length = merged.pop()
                    merged.append((before, length + count))
                else:
                    merged.append((at, count))
            free = merged
        elif offset == 132:
            assert a == CONTEXT and b in (1, 5) and c == 1 and u32(d) == 28
            if b == 1 or scenario == "display_unavailable":
                value = -6
            else:
                machine.mem_write(d, words(28, 5, 1, 3, 8, DATA + 1024, CONTEXT))
        elif offset == 0x200:
            assert a == CONTEXT and borrowed
            presents += 1
            value = -7 if scenario == "display_error" else 0
        else:
            raise AssertionError(f"Unexpected public API call {offset:#x}")
        machine.reg_write(UC_ARM_REG_R0, value & 0xFFFFFFFF)
        machine.reg_write(UC_ARM_REG_PC, machine.reg_read(UC_ARM_REG_LR))

    for begin, end in (
        (TRAPS, RETURN - 1),
        (symbols["axme_render"], symbols["axme_render"]),
        (symbols["axme_load"], symbols["axme_load"]),
    ):
        uc.hook_add(UC_HOOK_CODE, hook, begin=begin, end=end)
    for register, value in (
        (UC_ARM_REG_R0, DATA),
        (UC_ARM_REG_R1, DATA + 2048),
        (UC_ARM_REG_R2, RESULT),
    ):
        uc.reg_write(register, value)
    start(uc, base + app.metadata["entry_offset"], stack_bytes)
    expected = (
        1
        if scenario == "no_surface"
        else 3
        if scenario.startswith("init_oom_")
        else 4
        if scenario in ("load_oom", "display_error")
        else 5
        if scenario == "redraw_error"
        else 0
    )
    assert uc.reg_read(UC_ARM_REG_R0) == 0 and bytes(uc.mem_read(RESULT, 8)) == words(
        0, expected
    ), (
        scenario,
        uc.reg_read(UC_ARM_REG_R0),
        bytes(uc.mem_read(RESULT, 8)).hex(),
        expected,
        calls,
        len(frames),
        loaded,
    )
    assert not borrowed and redraws == int(scenario != "no_surface")
    assert not allocations and free == [(HEAP, 32768)]
    if injected_at or scenario == "edit_oom":
        assert failed
    if scenario in ("editing", "edit_oom", "abi17", "display_unavailable", "redraw_error"):
        assert key_index == len(keys)
    if scenario == "editing":
        assert len(loaded) == 14 and len(set(loaded)) == 13 and loaded[0] == loaded[-1]
        original = frames[0]["model_sha256"]
        assert all(frames[i]["model_sha256"] == original for i in (2, 4, 6, 23))
        assert frames[1]["model_sha256"] == frames[3]["model_sha256"] != original
        assert frames[5]["model_sha256"] != original
    if scenario == "edit_oom":
        assert frames[0]["model_sha256"] == frames[1]["model_sha256"]
    memory = bytes(uc.mem_read(STACK, stack_bytes))
    first = next(i for i, value in enumerate(memory) if value != 0xA5)
    return {
        "scenario": scenario,
        "base": base,
        "status": "PASS",
        "frames": frames,
        "loaded_sources": loaded,
        "keys_consumed": key_index,
        "peak_heap_bytes": peak,
        "allocation_calls": calls,
        "node_bytes": node_bytes,
        "viewport_checks": viewport_checks,
        "outstanding_allocations": 0,
        "managed_redraws": redraws,
        "image_bss_bytes": extent,
        "stack_bytes": stack_bytes,
        "maximum_stack_written_bytes": stack_bytes - first,
        "loader_and_peak_heap_bytes": extent + stack_bytes + peak + 31,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--toolchain-prefix", default=os.environ.get("CROSS_COMPILE", "arm-none-eabi-")
    )
    args = parser.parse_args()
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    located = shutil.which(args.toolchain_prefix + "gcc")
    if not located:
        raise RuntimeError("The pinned ARM GCC/newlib toolchain is required")
    compiler = Path(located).resolve()
    prefix = str(compiler).removesuffix("gcc")
    toolroot = compiler.parents[1]
    env = dict(os.environ, PYTHONPATH="", PYTHONDONTWRITEBYTECODE="1")
    commands: list[list[str]] = []

    def run(command: list[str]) -> None:
        commands.append(command)
        subprocess.run(command, cwd=ROOT, env=env, check=True)

    run(
        [
            sys.executable,
            "-I",
            str(ROOT / "apps/build.py"),
            "--manifest",
            str(ROOT / "sdk/examples/natural-math/manifest.json"),
            "--toolchain-prefix",
            prefix,
            "--cpp-dir",
            str(output / "absent-cpp-library"),
            "--out",
            str(output / "app"),
            "--dist",
            str(output / "dist"),
        ]
    )
    report = load_object(output / "app/build-report.json")
    application = object_value(list_value(report["applications"])[0])
    assert report["core_link_inputs"] == application["core_link_inputs"] == []
    sources = object_value(report["source_sha256"])
    for relative, expected in sources.items():
        source = (ROOT / relative).resolve()
        assert source.is_relative_to(ROOT) and not relative.startswith("companions/")
        assert digest(source) == str_value(expected), "SDK source differs from its build receipt"
    artifact = str_value(application["artifact"])
    assert int_value(application["stack_bytes"]) == 16384
    axf, elf = output / "dist" / (artifact + ".axf"), output / "app" / (artifact + ".elf")
    assert digest(axf) == application["sha256"] and digest(elf) == application["elf_sha256"]
    run(
        [
            sys.executable,
            "-I",
            str(ROOT / "sdk/build_libraries.py"),
            "--library",
            "mathui",
            "--library",
            "unicode",
            "--toolchain-prefix",
            prefix,
            "--out",
            str(output / "libraries"),
        ]
    )
    cpp_object = output / "math-linkage.o"
    cpp_flags = ["-std=c++17" if flag == "-std=c11" else flag for flag in FLAGS]
    run(
        [
            prefix + "g++",
            *cpp_flags,
            # Make the pinned bare-metal GCC enum ABI explicit for the matching
            # Clang analysis command as well as this C++/C layout contract.
            "-fshort-enums",
            "-fno-exceptions",
            "-fno-rtti",
            "-isystem",
            str(toolroot / "include/newlib"),
            "-c",
            str(ROOT / "sdk/tests/math_linkage.cpp"),
            "-o",
            str(cpp_object),
        ]
    )
    linked = output / "math-linkage.elf"
    run(
        [
            prefix + "gcc",
            "-mcpu=arm926ej-s",
            "-marm",
            "-mfloat-abi=soft",
            "-nostdlib",
            str(cpp_object),
            "-Wl,--gc-sections,-Ttext=0x1000000,-e,axm_cpp_contract_entry,--build-id=none",
            "-L" + str(toolroot / "lib/arm-none-eabi/newlib"),
            "-Wl,--start-group",
            str(output / "libraries/libaspex_mathui.a"),
            str(output / "libraries/libaspex_unicode.a"),
            "-lc",
            "-lgcc",
            "-Wl,--end-group",
            "-o",
            str(linked),
        ]
    )
    cpp = linkage(linked)
    scenarios = [example(axf, elf, "editing", base) for base in (0x1000000, 0x1200000)]
    for name in (
        "abi17",
        "no_surface",
        "init_oom_1",
        "init_oom_2",
        "init_oom_3",
        "load_oom",
        "edit_oom",
        "display_unavailable",
        "display_error",
        "redraw_error",
    ):
        scenarios.append(example(axf, elf, name, 0x1000000))
    summary = {
        "schema": "aspex.natural-math-sdk.v1",
        "status": "PASS",
        "source_root": str(ROOT),
        "commands": commands,
        "source_sha256": {
            **sources,
            **{
                relative: digest(ROOT / relative)
                for relative in (
                    "sdk/examples/natural-math/check_natural_arm.py",
                    "sdk/tests/check_mathedit_arm.py",
                    "sdk/tests/math_linkage.cpp",
                    "sdk/src/unicode.c",
                )
            },
        },
        "compiler_sha256": digest(compiler),
        "cpp_compiler_sha256": digest(Path(prefix + "g++")),
        "newlib_sha256": application["newlib_archive_sha256"],
        "libgcc_sha256": application["libgcc_archive_sha256"],
        "axf_sha256": digest(axf),
        "elf_sha256": digest(elf),
        "cpp_contract": cpp,
        "scenarios": scenarios,
        "cpu_model": "ARM926",
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "synthetic_public_api": True,
        "runtime_or_cas_linked": False,
    }
    (output / "contract.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(
        json.dumps(
            {"status": "PASS", "scenarios": len(scenarios), "report": str(output / "contract.json")}
        )
    )


if __name__ == "__main__":
    main()
