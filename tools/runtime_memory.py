#!/usr/bin/env python3
"""Report exact AXRT/AXF allocations without claiming available malloc space."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from runtime.tools.axf import parse as parse_axf
from tools.axrt import parse

PAGE_BYTES = 4096
PHYSICAL_PAGES = 75
ORIGINAL_FLOOR_PAGES = 5


class Allocation(TypedDict):
    requested_bytes: int
    rounded_pages: int


class PhysicalPool(TypedDict):
    pages: int
    page_bytes: int
    bytes: int
    original_floor_pages: int


class ApplicationMemory(TypedDict):
    name: str
    sha256: str
    image_bytes: int
    bss_bytes: int
    declared_stack_bytes: int
    load: Allocation
    exceeds_optimistic_remainder_before_heap: bool


class MemoryReport(TypedDict):
    schema: str
    runtime_sha256: str
    format: int
    file_bytes: int
    physical_pool: PhysicalPool
    core_image_bytes: int
    core_bss_bytes: int
    core: Allocation
    temporary_shell: Allocation
    simultaneous_code_pages_in_shell: int
    code_pages_during_axf: int
    optimistic_pages_after_core_and_original_floor: int
    previous_whole_file_loader: Allocation | None
    applications: list[ApplicationMemory]
    excludes: list[str]
    interpretation: str


def allocation(byte_count: int) -> Allocation:
    return {
        "requested_bytes": byte_count,
        "rounded_pages": (byte_count + PAGE_BYTES - 1) // PAGE_BYTES,
    }


def report(blob: bytes | bytearray, applications: list[bytes] | None = None) -> MemoryReport:
    header = parse(blob)
    core = allocation(64 + header["image_bytes"] + header["bss_bytes"] + 7)
    old = allocation(
        max(header["file_bytes"], 64 + header["image_bytes"] + header["bss_bytes"]) + 7
    )
    shell_header = header.get("shell")
    shell = (
        allocation(shell_header["image_bytes"] + shell_header["bss_bytes"] + 7)
        if shell_header
        else allocation(0)
    )
    optimistic = max(0, PHYSICAL_PAGES - ORIGINAL_FLOOR_PAGES - core["rounded_pages"])
    apps: list[ApplicationMemory] = []
    for raw in applications or []:
        app = parse_axf(raw)
        requested = allocation(app.metadata["memory_bytes"] + 31)
        apps.append(
            {
                "name": app.metadata["name"],
                "sha256": app.sha256,
                "image_bytes": app.metadata["image_bytes"],
                "bss_bytes": app.metadata["bss_bytes"],
                "declared_stack_bytes": app.metadata["stack_bytes"],
                "load": requested,
                "exceeds_optimistic_remainder_before_heap": requested["rounded_pages"] > optimistic,
            }
        )
    return {
        "schema": "aspex.runtime.memory-budget.v1",
        "runtime_sha256": header["sha256"],
        "format": header["format"],
        "file_bytes": header["file_bytes"],
        "physical_pool": {
            "pages": PHYSICAL_PAGES,
            "page_bytes": PAGE_BYTES,
            "bytes": PHYSICAL_PAGES * PAGE_BYTES,
            "original_floor_pages": ORIGINAL_FLOOR_PAGES,
        },
        "core_image_bytes": header["image_bytes"],
        "core_bss_bytes": header["bss_bytes"],
        "core": core,
        "temporary_shell": shell,
        "simultaneous_code_pages_in_shell": core["rounded_pages"] + shell["rounded_pages"],
        "code_pages_during_axf": core["rounded_pages"],
        "optimistic_pages_after_core_and_original_floor": optimistic,
        "previous_whole_file_loader": old if header["format"] == 1 else None,
        "applications": apps,
        "excludes": [
            "other original OS owners",
            "filesystem and USB working allocations",
            "Shell heap and copied resume state",
            "application working heap",
            "original allocator metadata and fragmentation",
        ],
        "interpretation": "A static physical bound, not current free pages, malloc capacity or an admission guarantee.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("--app", type=Path, action="append", default=[])
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = report(args.runtime.read_bytes(), [path.read_bytes() for path in args.app])
    text = json.dumps(result, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
