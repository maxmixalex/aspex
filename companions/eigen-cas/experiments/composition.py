#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Inspect linked CAS allocation and conservative direct-call overlay boundaries."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from array import array
from collections import Counter, defaultdict
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection
from elftools.elf.sections import SymbolTableSection


def grouped(graph: dict[str, set[str]], weights: Counter[str]) -> list[dict[str, object]]:
    index = 0
    stack: list[str] = []
    active: set[str] = set()
    indices: dict[str, int] = {}
    low: dict[str, int] = {}
    components = []

    def visit(node: str) -> None:
        nonlocal index
        indices[node] = low[node] = index
        index += 1
        stack.append(node)
        active.add(node)
        for child in graph.get(node, set()):
            if child not in indices:
                visit(child)
                low[node] = min(low[node], low[child])
            elif child in active:
                low[node] = min(low[node], indices[child])
        if low[node] == indices[node]:
            members = []
            while True:
                child = stack.pop()
                active.remove(child)
                members.append(child)
                if child == node:
                    break
            components.append(sorted(members))

    for node in sorted(set(graph) | {child for children in graph.values() for child in children}):
        if node not in indices:
            visit(node)
    components.sort(key=lambda members: sum(weights[name] for name in members), reverse=True)
    return [
        {"members": members, "text_bytes": sum(weights[name] for name in members)}
        for members in components[:8]
    ]


def inspect(path: Path) -> dict[str, object]:
    names = (
        "MIT adapter",
        "GPL engine/port",
        "UI/session",
        "MIT graphics/math",
        "newlib libm",
        "newlib libc",
        "libgcc",
    )
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        sections = {}
        for name in ("text", "rodata", "data", "bss"):
            section = elf.get_section_by_name("." + name)
            assert section is not None
            sections[name] = (int(section["sh_addr"]), int(section["sh_size"]))
        extent = sum(size for _, size in sections.values())
        owners = array("I", [0]) * extent
        text_owner: list[str | None] = [None] * sections["text"][1]
        object_bytes: Counter[str] = Counter()
        kind = ""
        mapping = path.with_suffix(".map").read_text().split("Linker script and memory map", 1)[1]
        for line in mapping.splitlines():
            match = re.match(r"^ (\.[A-Za-z0-9_.]+)(?:\s|$)", line)
            if match:
                key = match[1].split(".")[1]
                kind = key if key in sections else ""
            match = re.search(r"0x([0-9a-f]+)\s+0x([0-9a-f]+)\s+(\S+\.o\)?)$", line)
            if not match or not kind:
                continue
            at, size, source = int(match[1], 16), int(match[2], 16), match[3]
            start, count = sections[kind]
            if not size or at < start or at + size > start + count:
                continue
            if "/libm.a(" in source:
                group = 4
            elif "/libc.a(" in source:
                group = 5
            elif "/libgcc.a(" in source:
                group = 6
            elif "/libax_" in source:
                group = 3
            elif Path(source).name in ("app.o", "session.o", "history.o"):
                group = 2
            elif Path(source).name == "newlib_port.o":
                group = 0
            else:
                group = 1
            owner = Path(source).name
            for i in range(at, at + size):
                owners[i] |= 1 << group
                if kind == "text":
                    if text_owner[i] is None:
                        object_bytes[owner] += 1
                    text_owner[i] = owner
        composition: dict[str, Counter[str]] = defaultdict(Counter)
        for kind, (start, size) in sections.items():
            for mask, count in Counter(owners[start : start + size]).items():
                name = "padding/linker-generated" if not mask else "shared merged input"
                if mask and mask & (mask - 1) == 0:
                    name = names[mask.bit_length() - 1]
                composition[name][kind] += count
        table = elf.get_section_by_name(".symtab")
        assert isinstance(table, SymbolTableSection)
        function_addresses = {
            int(symbol["st_value"]): symbol.name
            for symbol in table.iter_symbols()
            if symbol["st_info"]["type"] == "STT_FUNC"
        }
        function_owner: list[str | None] = [None] * sections["text"][1]
        function_bytes: Counter[str] = Counter()
        for symbol in table.iter_symbols():
            start = int(symbol["st_value"]) & ~1
            size = int(symbol["st_size"])
            if (
                symbol["st_info"]["type"] != "STT_FUNC"
                or not size
                or start + size > len(function_owner)
            ):
                continue
            name = symbol.name + "@" + hex(start)
            for i in range(start, start + size):
                previous = function_owner[i]
                if previous is not None:
                    function_bytes[previous] -= 1
                function_owner[i] = name
                function_bytes[name] += 1
        function_graph: dict[str, set[str]] = defaultdict(set)
        graph: dict[str, set[str]] = defaultdict(set)
        address_references = 0
        edges = 0
        for section in elf.iter_sections():
            if not isinstance(section, RelocationSection):
                continue
            target = elf.get_section(section["sh_info"])
            if not target["sh_flags"] & 2:
                continue
            symbols = elf.get_section(section["sh_link"])
            assert isinstance(symbols, SymbolTableSection)
            for relocation in section.iter_relocations():
                reloc_kind, at = int(relocation["r_info_type"]), int(relocation["r_offset"])
                symbol = symbols.get_symbol(relocation["r_info_sym"])
                address = int(symbol["st_value"])
                if reloc_kind in (2, 38) and address in function_addresses:
                    address_references += 1
                address &= ~1
                if (
                    reloc_kind not in (1, 10, 28, 29)
                    or at >= len(text_owner)
                    or address >= len(text_owner)
                ):
                    continue
                source, destination = text_owner[at], text_owner[address]
                if source is not None and destination is not None:
                    graph[source].add(destination)
                    edges += 1
                origin, called = function_owner[at], function_owner[address]
                if origin is not None and called is not None:
                    function_graph[origin].add(called)
    return {
        "elf_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "section_bytes": {name: size for name, (_, size) in sections.items()},
        "composition_bytes": {name: dict(counts) for name, counts in composition.items()},
        "counted_allocated_bytes": sum(sum(counts.values()) for counts in composition.values()),
        "direct_call_relocations": edges,
        "function_address_references": address_references,
        "largest_object_call_components": grouped(graph, object_bytes),
        "largest_function_call_components": grouped(function_graph, function_bytes),
        "scope": "Conservative object-level direct calls; indirect calls and data lifetime require separate analysis",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = inspect(args.elf)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
