#!/usr/bin/env python3
"""Execute the exact combined paged/overlay ARM application with synthetic public services."""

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
from runtime.tools.axf import parse as parse_app
from tools.axrt import parse as parse_phase

STACK, DATA, TRAPS, HEAP = 0x3000000, 0x4000000, 0x5000000, 0x6000000
RETURN, PATHS, PUBLICATION, INPUT, TEMP = (
    TRAPS + 0xFFC,
    DATA + 256,
    DATA + 512,
    DATA + 768,
    DATA + 1024,
)
STORE, PHASE = HEAP + 8, HEAP + 16385
SCENARIOS = (
    "sample",
    "signed_limits",
    "one_negative",
    "invalid_input",
    "cancel_import",
    "cancel_analyze",
    "corrupt_analyze",
    "no_transient",
    "no_executable",
    "write_error",
    "read_error",
    "phase_free_retry",
    "store_close_retry",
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
        self,
        kind: int,
        callback: Callable[[Machine, int, int, object], None],
        *,
        begin: int,
        end: int,
    ) -> int: ...


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(value & 0xFFFFFFFF for value in values))


def expected(source: bytes) -> tuple[list[int], list[str]]:
    # Independent host reference reads the actual staged CSV, not guest fields.
    text = source.decode("ascii").strip()
    assert re.fullmatch(r"[+\-0-9, \t\r\n]+", text)
    values = [int(token) for token in re.split(r"[,\s]+", text) if token]
    assert values and len(values) <= 65535 and all(-32768 <= value <= 32767 for value in values)
    total = sum(values)
    above = sum(value * len(values) > total for value in values)
    result = [len(values), min(values), max(values), total, above]
    labels = ["Count", "Minimum", "Maximum", "Sum", "Above mean"]
    return result, [f"{label}: {value}" for label, value in zip(labels, result, strict=True)]


def check(output: Path, scenario: str, base: int) -> dict[str, object]:
    app = parse_app((output / "dist/paged-analysis-0.1.0.axf").read_bytes())
    phases = {
        name: (output / "dist/Resources/PagedAnalysis" / (name + ".axrt")).read_bytes()
        for name in ("import", "analyze")
    }
    metadata = {name: parse_phase(blob) for name, blob in phases.items()}
    revision = metadata["import"]["firmware_revision"]
    assert all(item["firmware_revision"] == revision for item in metadata.values())
    with (output / "supervisor/paged-analysis-0.1.0.elf").open("rb") as stream:
        table = ELFFile(stream).get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        symbols = {symbol.name: base + int(symbol["st_value"]) for symbol in table.iter_symbols()}
        sizes = {symbol.name: int(symbol["st_size"]) for symbol in table.iter_symbols()}
    # Private example layout on the actual ARM build, separate from public API.
    assert sizes["analysis"] == 296
    owner, data = symbols["analysis"], symbols["analysis"] + 32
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
        (HEAP, 65536),
    ):
        machine.mem_map(address, count)
    payload = bytearray(app.payload)
    for offset in app.relocations:
        struct.pack_into("<I", payload, offset, struct.unpack_from("<I", payload, offset)[0] + base)
    machine.mem_write(base, bytes(payload))
    machine.mem_write(STACK, b"\xa5" * stack_bytes)
    api = bytearray(136)
    api[:20] = words(0x31505841, 1 | (8 << 16), len(api), revision, 182050)
    for offset in (36, 76, 80, 84, 88, 92, 116, 120, 132):
        struct.pack_into("<I", api, offset, TRAPS + offset)
    struct.pack_into("<I", api, 68, DATA)
    struct.pack_into("<I", api, 124, PATHS)
    machine.mem_write(DATA, bytes(api))
    machine.mem_write(PATHS, words(36, TRAPS + 0x200))
    machine.mem_write(PUBLICATION, words(12, 1, TRAPS + 0x204))
    machine.mem_write(TEMP, words(8, TRAPS + 0x208))
    machine.mem_write(INPUT, b"/Documents/paged-input.csv\0")
    source = (output / "dist/Documents/paged-input.csv").read_bytes()
    if scenario == "signed_limits":
        source = b"-32768,+32767,0,-1,+1\r\n"
    elif scenario == "one_negative":
        source = b"-9\n"
    elif scenario == "large":
        source = (",".join(str((i * 257) % 65536 - 32768) for i in range(65535)) + "\n").encode()
    elif scenario == "invalid_input":
        source = b"32768\n"
    if scenario == "corrupt_analyze":
        corrupted = bytearray(phases["analyze"])
        corrupted[68] ^= 0x80
        phases["analyze"] = bytes(corrupted)
    files = {"/Documents/paged-input.csv": source} | {
        "/Resources/PagedAnalysis/" + name + ".axrt": blob for name, blob in phases.items()
    }
    handles: dict[int, tuple[str, int]] = {}
    allocations: dict[int, int] = {}
    next_handle, transient = 1, 0
    backing = bytearray()
    current, published = "", False
    entered: list[str] = []
    phase_polls: dict[str, int] = {}
    phase_chunks: dict[str, int] = {}
    bytes_since_poll: dict[str, int] = {}
    maximum_poll_bytes: dict[str, int] = {}
    cancelled_phase = ""
    input_read_calls = input_bytes_since_poll = max_input_request = 0
    phase_releases = close_attempts = peak = transferred_read = transferred_write = 0
    input_hash = hashlib.sha256(source).hexdigest()

    def u32(address: int) -> int:
        return int(struct.unpack("<I", machine.mem_read(address, 4))[0])

    def work(count: int) -> None:
        assert current in phase_polls, "first bounded chunk must follow a keyboard poll"
        assert not cancelled_phase, "a cancelled phase must not process another chunk"
        phase_chunks[current] = phase_chunks.get(current, 0) + 1
        consumed = bytes_since_poll.get(current, 0) + count
        bytes_since_poll[current] = consumed
        maximum_poll_bytes[current] = max(maximum_poll_bytes.get(current, 0), consumed)
        assert consumed <= (1024 if current == "import" else 4096)

    def analysis_read(uc: Machine, address: int, size: int, user: object) -> None:
        del address, size, user
        assert current == "analyze"
        work(uc.reg_read(UC_ARM_REG_R3))

    def entered_phase(uc: Machine, address: int, size: int, user: object) -> None:
        del size, user
        assert address == PHASE + 7 + metadata[current]["entry_offset"]
        assert published and PHASE in allocations and STORE in allocations
        assert u32(owner + 24) == 1
        assert not any(path.endswith(".axrt") for path, _ in handles.values())
        if current == "analyze":
            assert all(path == "temporary" for path, _ in handles.values())
            assert phase_releases == 1
        entered.append(current)

    def hook(uc: Machine, address: int, size: int, user: object) -> None:
        nonlocal next_handle, transient, current, published, phase_releases
        nonlocal close_attempts, peak, transferred_read, transferred_write
        nonlocal input_read_calls, input_bytes_since_poll, max_input_request
        nonlocal cancelled_phase
        del size, user
        a, b, c, d = (
            uc.reg_read(reg) for reg in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
        )
        offset, result = address - TRAPS, 0
        if offset == 36:
            assert a == 0 and current in ("import", "analyze")
            phase_polls[current] = phase_polls.get(current, 0) + 1
            bytes_since_poll[current] = 0
            if current == "import":
                assert input_bytes_since_poll <= 1024
                input_bytes_since_poll = 0
            cancel = (
                scenario == "cancel_import" and current == "import" and phase_polls[current] == 40
            ) or (
                scenario == "cancel_analyze" and current == "analyze" and phase_polls[current] == 3
            )
            result = 5 if cancel else 0xFFFFFFFF
            if cancel:
                cancelled_phase = current
        else:
            assert a == DATA
            if offset == 0x200:
                path = bytes(uc.mem_read(b, 128)).split(b"\0", 1)[0].decode("ascii")
                assert path in files and c == 1
                result, next_handle = next_handle, next_handle + 1
                handles[result] = (path, 0)
                if path.endswith(".axrt"):
                    current = Path(path).stem
            elif offset == 0x208:
                assert not transient
                transient, next_handle = next_handle, next_handle + 1
                handles[transient] = ("temporary", 0)
                result = transient
            elif offset == 116:
                assert b == transient and d == 0 and c <= 131072
                handles[b] = ("temporary", c)
                result = c
            elif offset in (76, 80):
                path, position = handles[b]
                assert not cancelled_phase, "cancellation must stop phase I/O before cleanup"
                if path.endswith(".csv"):
                    # Count requested input bytes, including short reads and EOF:
                    # this proves the limit for full-size real-service transfers too.
                    work(d)
                blob = backing if path == "temporary" else files[path]
                if offset == 80:
                    assert path == "temporary" and 0 < d <= 512 and position <= len(backing)
                    if scenario == "write_error" and transferred_write >= 73:
                        result = -7
                    else:
                        result = min(d, 73)
                        if position + result > len(backing):
                            backing.extend(bytes(position + result - len(backing)))
                        backing[position : position + result] = uc.mem_read(c, result)
                        transferred_write += result
                elif path == "temporary" and scenario == "read_error":
                    result = -7
                else:
                    assert position <= len(blob)
                    limit = d if scenario == "buffered_input" else 37
                    result = min(d, len(blob) - position, limit if path.endswith(".csv") else 73)
                    if path.endswith(".csv"):
                        input_read_calls += 1
                        max_input_request = max(max_input_request, d)
                        input_bytes_since_poll += result
                        assert d <= 1024 and input_bytes_since_poll <= 1024
                    if result:
                        uc.mem_write(c, bytes(blob[position : position + result]))
                    if path == "temporary":
                        transferred_read += result
                if result > 0:
                    handles[b] = (path, position + result)
            elif offset == 120:
                path = handles[b][0]
                result = len(backing) if path == "temporary" else len(files[path])
            elif offset == 84:
                if b == transient:
                    close_attempts += 1
                    if scenario == "store_close_retry" and close_attempts == 1:
                        result = -7
                    else:
                        del handles[b]
                        transient = 0
                else:
                    del handles[b]
            elif offset == 88:
                address_for_allocation = PHASE if STORE in allocations else STORE
                assert address_for_allocation not in allocations
                if address_for_allocation == STORE:
                    assert b <= 4096
                else:
                    assert (
                        b == metadata[current]["image_bytes"] + metadata[current]["bss_bytes"] + 7
                    )
                    published = False
                allocations[address_for_allocation] = b
                peak = max(peak, sum(allocations.values()))
                uc.mem_write(address_for_allocation, b"\xa5" * b)
                result = address_for_allocation
            elif offset == 92:
                assert b in allocations
                if b == PHASE:
                    phase_releases += 1
                    assert not u32(owner + 8) and not u32(owner + 24)
                    assert bytes(uc.mem_read(b, allocations[b])) == bytes(allocations[b])
                    if scenario == "phase_free_retry" and phase_releases == 1:
                        result = -7
                    else:
                        del allocations[b]
                        published = False
                else:
                    assert not transient and PHASE not in allocations
                    del allocations[b]
            elif offset == 132:
                assert b in (3, 8) and c == 1 and u32(d) == 28
                if (b == 3 and scenario == "no_transient") or (
                    b == 8 and scenario == "no_executable"
                ):
                    result = -6
                else:
                    uc.mem_write(
                        d,
                        words(
                            28, b, 1, 0, 8 if b == 3 else 12, TEMP if b == 3 else PUBLICATION, DATA
                        ),
                    )
            elif offset == 0x204:
                assert b == PHASE + 7 and c == metadata[current]["image_bytes"]
                assert not any(path.endswith(".axrt") for path, _ in handles.values())
                assert bytes(uc.mem_read(b + c, metadata[current]["bss_bytes"])) == bytes(
                    metadata[current]["bss_bytes"]
                )
                published = True
            else:
                raise AssertionError(f"unexpected public API offset {offset}")
        uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    machine.hook_add(UC_HOOK_CODE, hook, begin=TRAPS, end=RETURN - 1)
    machine.hook_add(
        UC_HOOK_CODE, analysis_read, begin=symbols["read_records"], end=symbols["read_records"]
    )
    assert {item["entry_offset"] for item in metadata.values()} == {0}
    machine.hook_add(UC_HOOK_CODE, entered_phase, begin=PHASE + 7, end=PHASE + 7)

    def invoke(name: str, *args: int) -> int:
        machine.reg_write(UC_ARM_REG_CPSR, 0xD3)
        initial_sp = STACK + stack_bytes - 16
        machine.reg_write(UC_ARM_REG_SP, initial_sp)
        machine.reg_write(UC_ARM_REG_LR, RETURN)
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2), args, strict=False):
            machine.reg_write(reg, value)
        machine.emu_start(symbols[name], RETURN, count=100_000_000)
        assert machine.reg_read(UC_ARM_REG_PC) == RETURN, "bounded execution must return"
        assert machine.reg_read(UC_ARM_REG_SP) == initial_sp
        assert bytes(machine.mem_read(STACK, 256)) == b"\xa5" * 256
        raw = machine.reg_read(UC_ARM_REG_R0)
        return raw - 0x100000000 if raw & 0x80000000 else raw

    result = invoke("paged_analysis_run", DATA, INPUT, owner)
    expected_status = {
        "invalid_input": -13,
        "cancel_import": -8,
        "cancel_analyze": -8,
        "corrupt_analyze": -5,
        "no_transient": -6,
        "no_executable": -6,
        "write_error": -7,
        "read_error": -7,
        "phase_free_retry": -7,
    }.get(scenario, 0)
    assert result == expected_status, (scenario, result, expected_status)
    for phase, chunks in phase_chunks.items():
        polls = phase_polls[phase]
        chunks_per_poll = 1 if phase == "import" else 8
        assert polls == (chunks + chunks_per_poll - 1) // chunks_per_poll + (
            phase == cancelled_phase
        )
    assert all(path == "temporary" for path, _ in handles.values())
    stats = struct.unpack("<19I", machine.mem_read(owner + 220, 76))
    lines = [
        bytes(machine.mem_read(data + 28 + i * 32, 32)).split(b"\0", 1)[0].decode("ascii")
        for i in range(5)
    ]
    if result == 0:
        reference, expected_lines = expected(source)
        actual = struct.unpack("<IIIiiiI", machine.mem_read(data, 28))
        assert actual[:2] == (188, 1)
        assert list(actual[2:]) == reference
        assert lines == expected_lines and entered == ["import", "analyze"]
        assert stats[1] == 131072 and stats[2] <= 4096 and stats[3] == 1024
        assert stats[11] > 0
        if scenario in ("sample", "large", "store_close_retry"):
            assert stats[12] > 0 and transferred_read > 0 and transferred_write > 1024
    if scenario == "buffered_input":
        assert max_input_request == 1024
        assert input_read_calls == (len(source) + 1023) // 1024 + 1
        assert phase_polls["import"] == input_read_calls
    if scenario == "phase_free_retry":
        assert entered == ["import"] and PHASE in allocations and not u32(owner + 8)
    if u32(owner + 28) or u32(owner):
        assert invoke("paged_analysis_run", DATA, INPUT, owner) == -11
    cleanup = invoke("paged_analysis_end", DATA, owner)
    if scenario == "store_close_retry":
        assert cleanup == -7 and u32(owner + 28) == STORE and transient
        assert invoke("paged_analysis_run", DATA, INPUT, owner) == -11
        cleanup = invoke("paged_analysis_end", DATA, owner)
    assert cleanup == 0 and not allocations and not handles and not transient
    assert bytes(machine.mem_read(owner, 32)) == bytes(32)
    assert invoke("paged_analysis_end", DATA, owner) == 0
    return {
        "scenario": scenario,
        "firmware_revision": revision,
        "base": base,
        "status": result,
        "entered": entered,
        "input_bytes": len(source),
        "input_sha256": input_hash,
        "input_read_calls": input_read_calls,
        "max_input_request_bytes": max_input_request,
        "phase_key_polls": phase_polls,
        "lines": lines,
        "library_ram_bytes": stats[2],
        "cache_bytes": stats[3],
        "peak_dynamic_allocation_bytes": peak,
        "supervisor_memory_bytes": app.metadata["memory_bytes"],
        "backing_read_bytes": transferred_read,
        "backing_write_bytes": transferred_write,
        "phase_release_attempts": phase_releases,
        "phase_keyboard_polls": phase_polls,
        "phase_work_chunks": phase_chunks,
        "maximum_work_bytes_between_polls": maximum_poll_bytes,
        "cancelled_phase": cancelled_phase or None,
        "store_close_attempts": close_attempts,
        "retained_allocations": 0,
        "retained_handles": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    args = parser.parse_args()
    cases = [
        check(args.build, scenario, base)
        for base in (0x1000000, 0x1800000)
        for scenario in SCENARIOS
    ]
    cases.append(check(args.build, "large", 0x1000000))
    cases.append(check(args.build, "buffered_input", 0x1000000))
    report = {
        "schema": "aspex.sdk.paged-analysis-arm.v1",
        "status": "passed",
        "cases": cases,
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "artifact_sha256": {
            str(path.relative_to(args.build)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in args.build.glob("dist/**/*")
            if path.is_file()
        },
    }
    (args.build / "arm-contract.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"status": "passed", "cases": len(cases), "largest_values": 65535}))


if __name__ == "__main__":
    main()
