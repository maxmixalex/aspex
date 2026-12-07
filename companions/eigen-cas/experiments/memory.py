#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Measure isolated CAS reductions without changing or accepting the reference AXF."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
from itertools import pairwise
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(command: list[str], root: Path, env: dict[str, str], log: str) -> int:
    with (root / log).open("w") as stream:
        result = subprocess.run(
            command, cwd=root, env=env, stdout=stream, stderr=stream, check=False
        )
    return result.returncode


def primes(path: Path) -> list[int]:
    data = path.read_text().split("{", 1)[1].split("}", 1)[0]
    values = list(map(int, re.findall(r"\d+", data)))
    if len(values) != 10000 or values[:3] != [2, 3, 5] or values[-1] != 104729:
        raise ValueError("Unexpected pinned prime table")
    return values


def compress_primes(path: Path, values: list[int]) -> None:
    gaps = [values[0], *(b - a for a, b in pairwise(values))]
    if max(gaps) > 255:
        raise ValueError("Prime delta exceeds one byte")
    anchors = values[::64]
    path.write_text(
        "/* Experimental lossless representation of the pinned GPL prime table. */\n"
        "static const unsigned char prime_gaps[10000] = {"
        + ",".join(map(str, gaps))
        + "};\nstatic const unsigned int prime_anchors[157] = {"
        + ",".join(map(str, anchors))
        + "};\nint get_prime_number(int i) {\n"
        "  unsigned n = prime_anchors[(unsigned)i / 64u];\n"
        "  for (unsigned j = ((unsigned)i / 64u) * 64u + 1u; j <= (unsigned)i; ++j)\n"
        "    n += prime_gaps[j];\n  return (int)n;\n}\n"
    )


def measure(path: Path) -> dict[str, object]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        sections = {}
        for name in (".text", ".rodata", ".data", ".bss"):
            section = elf.get_section_by_name(name)
            assert section is not None
            sections[name] = int(section["sh_size"])
        symbols = elf.get_section_by_name(".symtab")
        assert isinstance(symbols, SymbolTableSection)
        ranked = sorted(
            (
                (int(item["st_size"]), item.name)
                for item in symbols.iter_symbols()
                if item["st_info"]["type"] == "STT_OBJECT" and item["st_size"]
            ),
            reverse=True,
        )[:20]
        largest = [{"name": name, "bytes": size} for size, name in ranked]
        entry = int(elf["e_entry"])
    memory = sum(sections.values()) + 16384
    return {
        "elf_sha256": digest(path),
        "sections": sections,
        "entry_address": entry,
        "image_bss_stack_bytes": memory,
        "loader_request_bytes": memory + 31,
        "loader_pages_4k": (memory + 31 + 4095) // 4096,
        "stack_bytes": 16384,
        "largest_static_objects": largest,
    }


def check_primes(path: Path, values: list[int], root: Path) -> int:
    sys.path.insert(0, str(root))
    from arm_fixture import create_machine
    from unicorn import UC_ARCH_ARM, UC_MODE_ARM
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP

    machine = create_machine(UC_ARCH_ARM, UC_MODE_ARM)
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        segments = [s for s in elf.iter_segments() if s["p_type"] == "PT_LOAD"]
        extent = max(int(s["p_vaddr"]) + int(s["p_memsz"]) for s in segments)
        machine.mem_map(0, (extent + 4095) & ~4095)
        for segment in segments:
            machine.mem_write(int(segment["p_vaddr"]), bytes(segment.data()))
        table = elf.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        address = next(
            int(item["st_value"])
            for item in table.iter_symbols()
            if item.name == "_Z16get_prime_numberi"
        )
    stack, stop = 0x3000000, 0x4000000
    machine.mem_map(stack, 16384)
    machine.mem_map(stop, 4096)
    for index, expected in enumerate(values):
        machine.reg_write(UC_ARM_REG_R0, index)
        machine.reg_write(UC_ARM_REG_SP, stack + 16384)
        machine.reg_write(UC_ARM_REG_LR, stop)
        machine.emu_start(address, stop, count=4096)
        if machine.reg_read(UC_ARM_REG_PC) != stop or machine.reg_read(UC_ARM_REG_R0) != expected:
            raise ValueError(f"Prime table mismatch at index {index}")
    return len(values)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--sysroot", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--variant", choices=("prime-gap-arm", "thumb", "prime-gap-thumb"), required=True
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    with tarfile.open(args.source) as archive:
        archive.extractall(args.out, filter="data")
    root = args.out.resolve() / "eigen-cas-source"
    env = dict(os.environ, ARM_SYSROOT=str(args.sysroot.resolve()))
    env.pop("ASPEX_SOURCE", None)
    if run([sys.executable, "prepare_port.py"], root, env, "prepare.log"):
        raise RuntimeError("Source regeneration failed; see prepare.log")
    mathui = root / "aspex-sdk-snapshot/sdk/src/ax_mathui.c"
    source = mathui.read_text()
    source = source.replace(
        "direction < AXM_LEFT || direction > AXM_DOWN", "(unsigned)direction > AXM_DOWN"
    )
    mathui.write_text(source)
    table = root / "eigenmath-port/src/primetab.cpp"
    values = primes(table)
    if "prime-gap" in args.variant:
        compress_primes(table, values)
    if "thumb" in args.variant:
        build = root / "build_arm.py"
        source = build.read_text().replace('    "-marm",', '    "-mthumb",', 1)
        source = source.replace(
            "    args = [\n        PREFIX",
            '    if source.name in ("newlib_port.c", "target_contract.c"):\n'
            '        options += ["-marm"]\n    args = [\n        PREFIX',
            1,
        )
        build.write_text(source)
    built = run([sys.executable, "build_arm.py"], root, env, "build.log")
    elf = root / "eigenmath-port/build-arm/eigen-cas.elf"
    report = measure(elf)
    report.update(
        {
            "schema": "aspex.cas.memory-experiment.v1",
            "variant": args.variant,
            "reference_source_sha256": digest(args.source),
            "measurement_script_sha256": digest(Path(__file__)),
            "build_exit_code": built,
            "modified_source_sha256": {
                str(path.relative_to(root)): digest(path)
                for path in (root / "build_arm.py", table, mathui)
            },
            "original_os_execution": False,
            "physical_device_acceptance": False,
            "production_profile_changed": False,
        }
    )
    if "thumb" in args.variant:
        if built == 0 or "Thumb mapping symbol" not in (root / "build.log").read_text():
            raise ValueError("Expected the current ARM-only AXF validator to reject Thumb")
        report["packaging"] = "Rejected by existing ARM-only AXF validation; ELF experiment only"
    elif built:
        raise RuntimeError("ARM experiment build failed; see build.log")
    else:
        report["packaging"] = "ARM AXF accepted by format checks; no stock allocator acceptance"
        report["axf_sha256"] = digest(elf.with_name("eigen-cas-3.1.0-preview.axf"))
    report["prime_indices_compared"] = check_primes(elf, values, root)
    contract = run([sys.executable, "check_arm.py"], root, env, "engine-check.log")
    report["engine_contract_exit_code"] = contract
    if contract:
        raise RuntimeError("Engine experiment failed; see engine-check.log")
    report["engine_contract"] = json.loads((root / "arm-cas-contract.json").read_text())
    if "thumb" not in args.variant:
        ui = run([sys.executable, "check_axf_app.py"], root, env, "ui-check.log")
        report["ui_contract_exit_code"] = ui
        if ui:
            raise RuntimeError("GUI experiment failed; see ui-check.log")
        report["ui_contract"] = json.loads((root / "cas-axf-ui-contract.json").read_text())
    (args.out / "result.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {
                key: value
                for key, value in report.items()
                if key not in ("engine_contract", "ui_contract")
            }
        )
    )


if __name__ == "__main__":
    main()
