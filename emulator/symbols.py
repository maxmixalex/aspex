"""Resolve local observation points without conflating translation units."""

from __future__ import annotations

from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection


def local_function(path: Path, owner: str, prefix: str) -> tuple[str, int, int]:
    """Return one local function from one exact ELF STT_FILE owner.

    The pinned compiler emits local symbols after their source file symbol.
    Repeated basenames, ambiguous compiler clones and missing ownership fail
    closed. The caller must independently bind this ELF to its loaded image.
    """
    matches: list[tuple[str, int, int]] = []
    owners = 0
    source = ""
    with path.open("rb") as stream:
        table = ELFFile(stream).get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("ELF has no source-owned symbol table")
        for symbol in table.iter_symbols():
            if symbol["st_info"]["type"] == "STT_FILE":
                source = str(symbol.name)
                owners += source == owner
            elif (
                source == owner
                and symbol["st_info"]["type"] == "STT_FUNC"
                and symbol["st_info"]["bind"] == "STB_LOCAL"
                and (symbol.name == prefix or str(symbol.name).startswith(prefix + "."))
                and isinstance(symbol["st_shndx"], int)
                and int(symbol["st_size"]) > 0
            ):
                matches.append((str(symbol.name), int(symbol["st_value"]), int(symbol["st_size"])))
    if owners != 1 or len(matches) != 1:
        raise ValueError(f"Ambiguous or missing local function {owner}:{prefix}")
    return matches[0]
