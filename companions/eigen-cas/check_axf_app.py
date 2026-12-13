#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the packaged relocated AXF/UI through bounded public-API test doubles."""

import argparse
import hashlib
import json
import os
import re
import struct
import sys
from collections import deque
from pathlib import Path
from typing import Any

from arm_fixture import ArmMachine, create_machine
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

ROOT = Path(__file__).resolve().parent
PROJECT = Path(
    os.environ.get(
        "ASPEX_SOURCE",
        str(
            ROOT / "aspex-sdk-snapshot"
            if (ROOT / "aspex-sdk-snapshot").is_dir()
            else ROOT.parents[1]
        ),
    )
).resolve()
sys.path.insert(0, str(PROJECT))
from runtime.tools.axf import parse

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument(
    "--axf", type=Path, default=ROOT / "eigenmath-port/build-arm/eigen-cas-3.1.0-preview.axf"
)
parser.add_argument("--elf", type=Path, default=ROOT / "eigenmath-port/build-arm/eigen-cas.elf")
parser.add_argument("--base", type=lambda value: int(value, 0), default=0x1000000)
parser.add_argument("--out", type=Path, default=ROOT)
parser.add_argument("--instruction-budget", type=int, default=300000000)
arguments = parser.parse_args()
assert 0 < arguments.instruction_budget <= 2000000000
arguments.out.mkdir(parents=True, exist_ok=True)
path = arguments.axf
app = parse(path.read_bytes())
with arguments.elf.open("rb") as f:
    table = ELFFile(f).get_section_by_name(".symtab")
    assert isinstance(table, SymbolTableSection)
    all_symbols = list(table.iter_symbols())
    symbols = {s.name: int(s["st_value"]) for s in all_symbols}
    symbols["app_expression"] = next(
        int(s["st_value"])
        for s in all_symbols
        if s.name == "expression" and s["st_info"]["type"] == "STT_OBJECT"
    )
alphabet = "0123456789+-*/^(),.=<>![] xyzabcdefghijklmnopqrstuvwABCDEFGHIJKLMNOPQRSTUVWXYZ"


def enter(text: str, selected: int = 0) -> tuple[list[int], int]:
    out = [46]
    for ch in text:
        target = alphabet.index(ch)
        down = (target - selected) % len(alphabet)
        up = (selected - target) % len(alphabet)
        out += [15] * down if down <= up else [9] * up
        out += [1]
        selected = target
    return out, selected


files: dict[str, bytearray] = {}


def execute(
    keys: list[int],
    label: str,
    interrupt_key: int | None = None,
    fail_expression: str | None = None,
    api_minor: int = 8,
    display_available: bool = True,
) -> dict[str, Any]:
    machine = create_machine(UC_ARCH_ARM, UC_MODE_ARM)
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    base = arguments.base
    heap = 0x2000000
    stack = 0x3000000
    data = 0x4000000
    stubs = 0x5000000
    stop = 0x6000000
    mapped = (app.metadata["image_bytes"] + app.metadata["bss_bytes"] + 4095) & ~4095
    assert base > 0 and base % 4096 == 0 and base + mapped <= heap
    machine.mem_map(base, mapped)
    payload = bytearray(app.payload)
    for off in app.relocations:
        struct.pack_into("<I", payload, off, struct.unpack_from("<I", payload, off)[0] + base)
    machine.mem_write(base, bytes(payload))
    machine.mem_map(heap, 1024 * 1024)
    stack_bytes = app.metadata["stack_bytes"]
    machine.mem_map(stack, (stack_bytes + 4095) & ~4095)
    machine.mem_write(stack, b"\xa5" * stack_bytes)
    machine.mem_map(data, 4096)
    machine.mem_map(stubs, 4096)
    machine.mem_map(stop, 4096)
    queue = deque(keys)
    free = [(heap, 1024 * 1024)]
    owned = {}
    borrowed = False
    fail_pending = False
    last_requested_lines = 0
    handles: dict[int, tuple[str, int]] = {}
    handle_count = 0
    metrics: dict[str, Any] = {
        "allocations": 0,
        "peak": 0,
        "live": 0,
        "lines": 0,
        "redraw": 0,
        "keys": 0,
        "injected_interrupts": 0,
        "injected_allocation_failures": 0,
        "raster_frames_observed": 0,
        "surfaces_borrowed": 0,
        "display_requests": 0,
        "api_minor": api_minor,
        "display_available": display_available,
        "evaluations": [],
        "cpu_model": "ARM926",
        "relocated_base": base,
        "stack_reserved_bytes": stack_bytes,
        "fixture_allocator_arena_bytes": 1024 * 1024,
    }
    screen = bytearray(256 * 127)
    snapshots = []
    regs = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]

    def value(addr: int) -> int:
        return int(struct.unpack("<I", machine.mem_read(addr, 4))[0])

    def cstring(addr: int) -> str:
        out = bytearray()
        while len(out) < 8192:
            byte = machine.mem_read(addr + len(out), 1)[0]
            if not byte:
                return bytes(out).decode("utf-8")
            out.append(byte)
        raise AssertionError("unterminated string")

    def alloc(n: int) -> int:
        nonlocal fail_pending
        if fail_pending:
            fail_pending = False
            metrics["injected_allocation_failures"] += 1
            return 0
        n = (n + 15) & ~15
        for i, (at, count) in enumerate(free):
            if count < n:
                continue
            del free[i]
            if count > n:
                free.insert(i, (at + n, count - n))
            owned[at] = n
            metrics["live"] += n
            metrics["peak"] = max(metrics["peak"], metrics["live"])
            metrics["allocations"] += 1
            return at
        return 0

    def release(p: int) -> None:
        n = owned.pop(p)
        metrics["live"] -= n
        free.append((p, n))
        free.sort()
        i = 0
        while i + 1 < len(free):
            if sum(free[i]) == free[i + 1][0]:
                free[i] = (free[i][0], free[i][1] + free[i + 1][1])
                free.pop(i + 1)
            else:
                i += 1

    names = {
        36: "key",
        60: "line",
        76: "read",
        80: "write",
        84: "close",
        88: "allocate",
        92: "release",
        96: "surface",
        100: "redraw",
        104: "open",
        108: "resize",
    }
    if api_minor >= 8:
        names[132] = "query"
    api = bytearray(136 if api_minor >= 8 else 132)
    struct.pack_into(
        "<IHHIII",
        api,
        0,
        0x36585041,
        1,
        api_minor,
        len(api),
        19148,
        7970 | (131072 if api_minor >= 8 else 0),
    )
    # AX_API_MAGIC is checked against the shared header below.
    magic_match = re.search(
        r"#define AX_API_MAGIC (0x[0-9A-Fa-f]+)",
        (PROJECT / "services/include/aspex.h").read_text(),
    )
    assert magic_match is not None
    struct.pack_into("<I", api, 0, int(magic_match.group(1), 16))
    struct.pack_into("<I", api, 68, data + 0x300)
    dispatch = {}
    for i, (offset, name) in enumerate(names.items()):
        addr = stubs + i * 4
        dispatch[addr] = name
        struct.pack_into("<I", api, offset, addr)
        machine.mem_write(addr, b"\x1e\xff\x2f\xe1")
    display_stub = stubs + len(names) * 4
    dispatch[display_stub] = "present"
    machine.mem_write(display_stub, b"\x1e\xff\x2f\xe1")
    machine.mem_write(data + 0x500, struct.pack("<II", 8, display_stub))
    machine.mem_write(data, bytes(api))
    display_compiled = (
        "#define AX_API_V1_8_BYTES" in (PROJECT / "services/include/aspex.h").read_text()
    )
    expects_request = display_compiled and api_minor >= 8 and display_available

    def call(m: ArmMachine, address: int, size: int, unused: object) -> None:
        nonlocal handle_count, borrowed, last_requested_lines
        name = dispatch[address]
        a = [m.reg_read(r) for r in regs]
        result = 0
        if name == "key":
            if a[0] == 0:
                result = 0xFFFFFFFF
                if interrupt_key is not None and not metrics["injected_interrupts"]:
                    result = interrupt_key
                    metrics["injected_interrupts"] += 1
            else:
                assert borrowed, "UI lost its managed surface before exit"
                if expects_request:
                    assert (
                        last_requested_lines == metrics["lines"] and metrics["display_requests"]
                    ), "Input wait before current raster present request"
                metrics["raster_frames_observed"] += 1
                if not queue:
                    raise AssertionError("UI consumed more keys than supplied")
                result = queue.popleft()
                metrics["keys"] += 1
                answer = cstring(base + symbols["answer"])
                metrics["evaluations"].append(answer)
                if answer in ("1/2\n", "8\n", "((1,2),(3,4))\n"):
                    snapshots.append(bytes(screen))
        elif name == "query":
            assert a[0] == data + 0x300 and a[1:3] == [5, 1]
            assert value(a[3]) == 28
            if display_available:
                m.mem_write(a[3], struct.pack("<7I", 28, 5, 1, 3, 8, data + 0x500, data + 0x300))
            else:
                result = -6
        elif name == "present":
            assert a[0] == data + 0x300 and borrowed
            metrics["display_requests"] += 1
            last_requested_lines = metrics["lines"]
        elif name == "line":
            assert borrowed, "draw after managed_redraw consumed the surface borrow"
            x0, y0, x1 = a[1:]
            sp = m.reg_read(UC_ARM_REG_SP)
            y1 = value(sp)
            shade = value(sp + 4)
            assert 0 <= x0 <= x1 < 256 and y0 == y1 and y0 < 127 and shade in (0, 7)
            screen[y0 * 256 + x0 : y0 * 256 + x1 + 1] = bytes([255 - shade * 255 // 7]) * (
                x1 - x0 + 1
            )
            metrics["lines"] += 1
        elif name == "surface":
            borrowed = True
            metrics["surfaces_borrowed"] += 1
            result = data + 0x400
        elif name == "redraw":
            metrics["redraw"] += 1
            if borrowed:
                borrowed = False
        elif name == "allocate":
            result = alloc(a[1])
        elif name == "release":
            release(a[1])
        elif name == "resize":
            result = alloc(a[2])
            old = a[1]
            if result and old:
                m.mem_write(result, bytes(m.mem_read(old, min(owned[old], a[2]))))
                release(old)
        elif name == "open":
            filename = cstring(a[1])
            mode = a[2]
            if mode == 1 and filename not in files:
                result = -14
            else:
                if mode in (2, 4):
                    files[filename] = bytearray()
                handle_count += 1
                handles[handle_count] = (filename, 0)
                result = handle_count
        elif name == "read":
            filename, pos = handles[a[1]]
            chunk = bytes(files[filename][pos : pos + a[3]])
            m.mem_write(a[2], bytes(chunk))
            handles[a[1]] = (filename, pos + len(chunk))
            result = len(chunk)
        elif name == "write":
            filename, pos = handles[a[1]]
            chunk = bytes(m.mem_read(a[2], a[3]))
            files[filename][pos : pos + len(chunk)] = chunk
            handles[a[1]] = (filename, pos + len(chunk))
            result = len(chunk)
        elif name == "close":
            handles.pop(a[1])
        m.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        m.reg_write(UC_ARM_REG_PC, m.reg_read(UC_ARM_REG_LR))

    machine.hook_add(UC_HOOK_CODE, call, begin=stubs, end=stubs + (len(names) + 1) * 4 - 1)

    def inject_oom(m: ArmMachine, address: int, size: int, unused: object) -> None:
        nonlocal fail_pending
        if (
            fail_expression
            and not metrics["injected_allocation_failures"]
            and cstring(m.reg_read(UC_ARM_REG_R0)) == fail_expression
        ):
            fail_pending = True

    if fail_expression:
        machine.hook_add(
            UC_HOOK_CODE,
            inject_oom,
            begin=base + (symbols["eigen_eval"] & ~1),
            end=base + (symbols["eigen_eval"] & ~1),
        )
    sp = stack + stack_bytes - 16
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, sp)
    machine.reg_write(UC_ARM_REG_LR, stop)
    machine.reg_write(UC_ARM_REG_R0, data)
    machine.reg_write(UC_ARM_REG_R1, data + 0x200)
    machine.reg_write(UC_ARM_REG_R2, data + 0x220)
    machine.emu_start(base + app.metadata["entry_offset"], stop, count=arguments.instruction_budget)
    assert machine.reg_read(UC_ARM_REG_PC) == stop and machine.reg_read(UC_ARM_REG_R0) == 0, {
        "pc": hex(machine.reg_read(UC_ARM_REG_PC)),
        "r0": machine.reg_read(UC_ARM_REG_R0),
        "keys": metrics["keys"],
        "remaining": len(queue),
        "live": metrics["live"],
        "files": list(files),
    }
    assert (
        value(data + 0x224) == 0
        and metrics["redraw"] == 1
        and not borrowed
        and not handles
        and not queue
    )
    assert bool(metrics["display_requests"]) == expects_request
    metrics["engine_live_after_return"] = value(base + symbols["_ZL5stats"])
    metrics["history_count"] = value(base + symbols["command_history"] + 8 * 257)
    metrics["final_expression"] = cstring(base + symbols["app_expression"])
    metrics["final_answer"] = cstring(base + symbols["answer"])
    assert metrics["engine_live_after_return"] == 0
    metrics["scope_cleanup_bytes"] = metrics["live"]
    for p in list(owned):
        release(p)
    assert metrics["live"] == 0
    memory = bytes(machine.mem_read(stack, stack_bytes))
    first = next(i for i, b in enumerate(memory) if b != 0xA5)
    metrics["stack_written_bytes"] = stack_bytes - 16 - first
    metrics["evaluations"] = list(dict.fromkeys(metrics["evaluations"]))
    if snapshots:
        (arguments.out / (label + ".pgm")).write_bytes(b"P5\n256 127\n255\n" + snapshots[-1])
    return metrics


keys = [0]
k, s = enter("a=7")
keys += [*k, 0]
k, s = enter("a+1", s)
keys += [*k, 0]
k, s = enter("1/0", s)
keys += [*k, 0]
k, s = enter("a+1", s)
keys += [*k, 0, 4, 5]
first = execute(keys, "cas-axf-ui")
assert "1/2\n" in first["evaluations"] and "8\n" in first["evaluations"]
assert any("Previous variables restored" in text for text in first["evaluations"])
saved = {k: bytes(v) for k, v in files.items()}
assert len(saved) == 2
k, s = enter("a+1")
second = execute([*k, 0, 5], "cas-axf-restored")
assert "8\n" in second["evaluations"]
natural_fraction = execute(
    [46, 15, 1, 3, 3, 3, 1, 3, 3, 3, 3, 15, 15, 1, 0, 5], "cas-axf-natural-fraction"
)
assert "1/2\n" in natural_fraction["evaluations"]
natural_matrix = execute(
    [46, 15, 1, 3, 3, 3, 15, 15, 15, 1, 3, 3, 3, 3, 15, 15, 1, 10, 15, 1, 10, 15, 1, 0, 5],
    "cas-axf-natural-matrix",
)
assert "((1,2),(3,4))\n" in natural_matrix["evaluations"]
k, s = enter("expand((x+1)^9)")
cancel_on = execute([*k, 0, 5], "cas-axf-cancel-on", interrupt_key=46)
assert cancel_on["injected_interrupts"] == 1
assert "cancelled\nPrevious variables restored" in cancel_on["final_answer"]
k, s = enter("expand((x+1)^9)")
cancel_exit = execute([*k, 0], "cas-axf-cancel-exit", interrupt_key=5)
assert cancel_exit["injected_interrupts"] == 1
assert "cancelled\nPrevious variables restored" in cancel_exit["final_answer"]
# Source-exact result reuse (select numerator of the real 1/2 result).
reuse = execute([0, 3, 3, 15, 1, 0, 5], "cas-axf-result-reuse")
assert reuse["final_expression"] == "1" and reuse["final_answer"] == "1\n"
# History is restored from the same CRC-protected generation as definitions.
history = execute([3, 3, 3, 3, 1, 0, 5], "cas-axf-history")
assert history["history_count"] > 0 and history["final_answer"] == "1\n"
# Create 2x3, descend to first cell and replace its exact source span with 5.
matrix_edit = execute(
    [3, 3, 3, 3, 3, 3, 10, 1, 15, 15, 1, 15, 15, 15, 15, 15, 1, 0, 5], "cas-axf-matrix-edit"
)
assert matrix_edit["final_expression"] == "((5,0,0),(0,0,0))"
assert matrix_edit["final_answer"] == "((5,0,0),(0,0,0))\n"
k, s = enter("expand((x+1)^9)")
oom = execute([*k, 0, 5], "cas-axf-oom", fail_expression="expand((x+1)^9)")
assert oom["injected_allocation_failures"] == 1
assert "allocator exhausted\nPrevious variables restored" in oom["final_answer"]
legacy = execute([0, 5], "cas-axf-abi17", api_minor=7)
unavailable = execute([0, 5], "cas-axf-display-unavailable", display_available=False)
assert legacy["final_answer"] == "1/2\n" and unavailable["final_answer"] == "1/2\n"
report = {
    "status": "passed",
    "axf_sha256": app.sha256,
    "relocated_base": arguments.base,
    "cpu_model": "ARM926",
    "instruction_budget_per_invocation": arguments.instruction_budget,
    "elf_sha256": hashlib.sha256(arguments.elf.read_bytes()).hexdigest(),
    "fixture_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    "sdk_api_header_sha256": hashlib.sha256(
        (PROJECT / "services/include/aspex.h").read_bytes()
    ).hexdigest(),
    "actual_packaged_axf": True,
    "original_os_execution": False,
    "physical_hardware_execution": False,
    "first_invocation": first,
    "restored_invocation": second,
    "natural_fraction": natural_fraction,
    "natural_matrix": natural_matrix,
    "cancel_on": cancel_on,
    "cancel_exit": cancel_exit,
    "result_reuse": reuse,
    "history_restore": history,
    "matrix_edit": matrix_edit,
    "allocation_failure": oom,
    "abi17_periodic_refresh": legacy,
    "display_unavailable_periodic_refresh": unavailable,
    "display_request_semantics": "AX_OK fixture request return only; LCD/DMA completion unverified",
    "managed_surface_lifecycle_checked": True,
    "frame_presentation_verified": False,
    "redraw_semantics": "Original UI restoration on exit only; not a framebuffer flush",
    "checkpoint_files": {
        k: {"bytes": len(v), "sha256": hashlib.sha256(v).hexdigest()} for k, v in files.items()
    },
}
(arguments.out / "cas-axf-ui-contract.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report))
