#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile and bind read-only observation layouts to one exact matrix build."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
from pathlib import Path

from check_engine import HERE, PROJECT
from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

FIELDS = (
    "matrices",
    "logical_bytes",
    "ram_bytes",
    "page_reads",
    "page_writes",
    "io_errors",
    "cleanup_failures",
    "retained",
    "ram_matrices",
    "row_cached_matrices",
)
LAYOUT = {
    "store_bytes": "sizeof(struct axp_store)",
    "store_magic": "offsetof(struct axp_store,magic)",
    "store_file": "offsetof(struct axp_store,file)",
    "store_config": "offsetof(struct axp_store,config)",
    "store_stats": "offsetof(struct axp_store,stats)",
    "store_frames": "offsetof(struct axp_store,frames)",
    "store_cache": "offsetof(struct axp_store,cache)",
    "frame_bytes": "sizeof(struct frame)",
    "report_bytes": "sizeof(struct cas_paged_report)",
    **{"report_" + name: "offsetof(struct cas_paged_report," + name + ")" for name in FIELDS},
}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def profile(build: Path, out: Path) -> dict[str, object]:
    receipt = json.loads((build / "build.json").read_text())
    commands = json.loads((build / "commands.json").read_text())
    policy = receipt["profile"]["matrix_policy"]
    policy_id = ("auto", "paged", "legacy-paged").index(policy)
    compiler = next(c[0] for c in commands if c[0].endswith("-gcc"))
    matrix = next(c for c in commands if str(HERE / "paged_math.cpp") in c)
    if f"-DCAS_MATRIX_POLICY={policy_id}" not in matrix:
        raise ValueError("Matrix compiler policy differs from build receipt")
    for path, expected in (
        (HERE / "paged_math.cpp", receipt["companion_sources"]["compact/paged_math.cpp"]),
        (HERE / "paged_math.h", receipt["companion_sources"]["compact/paged_math.h"]),
        (PROJECT / "sdk/src/paged.c", receipt["sdk_sources"]["sdk/src/paged.c"]),
        (build / "resources/engine.axrt", receipt["modules"]["engine"]["sha256"]),
        (build / "engine/engine.elf", receipt["modules"]["engine"]["elf_sha256"]),
    ):
        if sha(path) != expected:
            raise ValueError("Observation input differs from production receipt: " + str(path))
    out.mkdir(parents=True, exist_ok=False)
    source = out / "layout.c"
    source.write_text(
        '#include <stddef.h>\n#include "'
        + str(PROJECT / "sdk/src/paged.c")
        + '"\n#include "paged_math.h"\nconst unsigned offsets[]={'
        + ",".join(LAYOUT.values())
        + "};\n"
    )
    obj = out / "layout.o"
    command = [
        compiler,
        "-mcpu=arm926ej-s",
        "-marm",
        "-std=c11",
        "-c",
        str(source),
        "-I" + str(PROJECT / "sdk/include"),
        "-I" + str(PROJECT / "services/include"),
        "-I" + str(HERE),
        "-o",
        str(obj),
    ]
    subprocess.run(command, check=True, capture_output=True)
    with obj.open("rb") as stream:
        elf = ELFFile(stream)
        layout_symbols = elf.get_section_by_name(".symtab")
        if not isinstance(layout_symbols, SymbolTableSection):
            raise TypeError("Compiled matrix layout has no exact symbol table")
        offsets = layout_symbols.get_symbol_by_name("offsets")
        if not offsets or len(offsets) != 1:
            raise ValueError("Compiled matrix layout offsets are absent or ambiguous")
        symbol = offsets[0]
        data = elf.get_section(symbol["st_shndx"]).data()[
            symbol["st_value"] : symbol["st_value"] + symbol["st_size"]
        ]
        layout = dict(zip(LAYOUT, struct.unpack("<" + "I" * len(LAYOUT), data), strict=True))
    symbols = {}
    names = {
        "read": "_ZL7read_atPvijS_j",
        "write": "_ZL8write_atPvijPKvj",
        "store": "_ZL5store",
        "report": "_ZL6report",
    }
    with (build / "engine/engine.elf").open("rb") as stream:
        table = ELFFile(stream).get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("Production engine ELF has no exact symbol table")
        for key, prefix in names.items():
            matches = [
                s
                for s in table.iter_symbols()
                if s.name == prefix or s.name.startswith(prefix + ".")
            ]
            if len(matches) != 1:
                raise ValueError(
                    ("Ambiguous/absent exact engine symbol", key, [s.name for s in matches])
                )
            symbol = matches[0]
            symbols[key] = {
                "name": symbol.name,
                "offset": int(symbol["st_value"]),
                "bytes": int(symbol["st_size"]),
                "type": symbol["st_info"]["type"],
            }
        for key, prefix in (
            ("ram", "_ZL3ram"),
            ("pivot_row", "_ZL9pivot_row"),
            ("read_cell", "_ZL9read_cellj"),
        ):
            matches = [
                s
                for s in table.iter_symbols()
                if s.name == prefix or s.name.startswith(prefix + ".")
            ]
            if len(matches) > 1 or (policy == "auto" and len(matches) != 1):
                raise ValueError(("Ambiguous/absent RAM observation symbol", key))
            if matches:
                symbol = matches[0]
                symbols[key] = {
                    "name": symbol.name,
                    "offset": int(symbol["st_value"]),
                    "bytes": int(symbol["st_size"]),
                    "type": symbol["st_info"]["type"],
                }
    if layout["report_bytes"] != 40 or symbols["report"]["bytes"] != 40:
        raise ValueError("Unexpected numeric report extent")
    report = {
        "schema": "aspex.private.numeric-paged-math.v2",
        "status": "PASS",
        "matrix_policy": policy,
        "layout": layout,
        "report_fields": FIELDS,
        "symbols": symbols,
        "engine_sha256": receipt["modules"]["engine"]["sha256"],
        "engine_elf_sha256": receipt["modules"]["engine"]["elf_sha256"],
        "engine_allocation_bytes": receipt["modules"]["engine"]["allocation_bytes"],
        "source_sha256": receipt["sdk_sources"]["sdk/src/paged.c"],
        "matrix_source_sha256": receipt["companion_sources"]["compact/paged_math.cpp"],
        "layout_source_sha256": sha(source),
        "object_sha256": sha(obj),
        "compile_command": command,
        "build_receipt_sha256": sha(build / "build.json"),
        "profile_generator_sha256": sha(Path(__file__)),
        "reference_expression": "det(float(2*unit(24)))",
        "reference_answer": "16777216",
        "reference_logical_bytes": 4608,
        "reference_policy_expectations": {
            "auto": {"ram_matrices": 1, "ram_bytes": 4608, "page_reads": 0, "page_writes": 0},
            "paged": {
                "row_cached_matrices": 1,
                "ram_bytes": 1448,
                "page_reads": 111,
                "page_writes": 9,
            },
            "legacy-paged": {
                "ram_matrices": 0,
                "row_cached_matrices": 0,
                "ram_bytes": 1256,
                "page_reads": 270,
                "page_writes": 154,
            },
        },
        "owner_contract": "pager owner = aligned metadata + 1024-byte cache + optional 8*n pivot row; "
        "RAM owner = 8*n*n. Check actual API allocation and thread/call generation.",
        "original_os_execution": False,
        "physical_hardware_execution": False,
    }
    (out / "paged-math-layout.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = profile(args.build.resolve(), args.out.resolve())
    print(
        json.dumps(
            {
                key: report[key]
                for key in (
                    "status",
                    "matrix_policy",
                    "engine_sha256",
                    "engine_allocation_bytes",
                    "original_os_execution",
                )
            }
        )
    )


if __name__ == "__main__":
    main()
