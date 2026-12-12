"""Validate a zero-linked ARMv5 image for Aspex application/runtime containers.

The function accepts only resolved internal references. Absolute firmware
addresses encoded as C constants are unchanged because they have no relocation.
A runtime module and an application use this same ELF validation contract.
"""

from __future__ import annotations

import struct
from bisect import bisect_right
from pathlib import Path
from typing import TYPE_CHECKING, NotRequired, TypedDict

if TYPE_CHECKING:
    from elftools.elf.sections import SymbolTableSection

WORD = struct.Struct("<I")


class ArmImage(TypedDict):
    payload: bytes
    bss: int
    text: int
    rodata: int
    data: int
    entry: int
    relocations: tuple[int, ...]
    relocation_kinds: dict[str, int]
    elf_bytes: int
    instruction_set: NotRequired[str]
    veneer_relocations: NotRequired[tuple[int, ...]]


class ArmImageError(ValueError):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ArmImageError(message)


class _MixedArmV5:
    """Explicit ARMv5TEJ profile; only the two audited GNU ld veneers are recognized."""

    def __init__(
        self, payload: bytearray, text_bytes: int, text_index: int, symbols: SymbolTableSection
    ):
        self.payload = payload
        self.text_bytes = text_bytes
        mappings: dict[int, str] = {}
        self.functions: set[int] = set()
        functions = []
        for symbol in symbols.iter_symbols():
            name = symbol.name
            value = int(symbol["st_value"])
            if name.startswith("$") and (len(name) == 2 or (len(name) > 2 and name[2] == ".")):
                require(name[:2] in ("$a", "$t", "$d"), "unknown mapping mode")
                require(
                    symbol["st_info"]["type"] == "STT_NOTYPE"
                    and symbol["st_info"]["bind"] == "STB_LOCAL"
                    and symbol["st_size"] == 0,
                    "mapping symbol metadata",
                )
                mode = name[1]
                if symbol["st_shndx"] != text_index:
                    require(mode == "d", "code mapping outside text")
                    continue
                require(0 <= value < text_bytes, "mapping outside text")
                require(
                    value not in mappings or mappings[value] == mode, "conflicting code mappings"
                )
                mappings[value] = mode
            if symbol["st_info"]["type"] == "STT_FUNC":
                require(symbol["st_shndx"] == text_index, "function outside text")
                start = value & ~1
                require(
                    start < text_bytes and start + int(symbol["st_size"]) <= text_bytes,
                    "function range",
                )
                self.functions.add(value)
                functions.append(symbol)
        require(mappings.get(0) == "a", "mixed image must begin with ARM mapping")
        self.starts = sorted(mappings)
        self.modes = [mappings[start] for start in self.starts]
        for symbol in functions:
            value = int(symbol["st_value"])
            require(value & 1 != 0 or value % 4 == 0, "ARM function alignment")
            self.span(value & ~1, 2 if value & 1 else 4, "t" if value & 1 else "a")
        self.veneers: dict[int, int] = {}
        self.literals: set[int] = set()
        for symbol in functions:
            value = int(symbol["st_value"])
            start = value & ~1
            if symbol.name.endswith("_from_arm"):
                require(symbol.name.startswith("__"), "unknown veneer symbol")
                require(
                    value % 4 == 0 and symbol["st_size"] == 12, "unknown ARM-to-Thumb veneer extent"
                )
                self.span(start, 8, "a")
                self.span(start + 8, 4, "d")
                first, second, target = struct.unpack_from("<III", payload, start)
                require(
                    (first, second) == (0xE59FC000, 0xE12FFF1C),
                    "unknown ARM-to-Thumb veneer instructions",
                )
                require(target & 1 != 0 and target in self.functions, "ARM-to-Thumb veneer target")
                self.literals.add(start + 8)
                self.veneers[value] = target
            elif symbol.name.endswith("_from_thumb"):
                require(symbol.name.startswith("__"), "unknown veneer symbol")
                require(
                    value & 1 != 0 and start % 4 == 0 and symbol["st_size"] == 8,
                    "unknown Thumb-to-ARM veneer extent",
                )
                self.span(start, 4, "t")
                self.span(start + 4, 4, "a")
                first, second, branch = struct.unpack_from("<HHI", payload, start)
                require(
                    (first, second) == (0x4778, 0xE7FD) and branch >> 24 == 0xEA,
                    "unknown Thumb-to-ARM veneer instructions",
                )
                target = self.arm_target(start + 4, branch, allow_blx=False)
                require(not target & 1 and target in self.functions, "Thumb-to-ARM veneer target")
                self.veneers[value] = target

    def span(self, start: int, count: int, mode: str) -> None:
        require(
            start >= 0 and count > 0 and start + count <= self.text_bytes,
            "instruction/mapping range",
        )
        index = bisect_right(self.starts, start) - 1
        require(index >= 0 and self.modes[index] == mode, "instruction/function mapping mismatch")
        end = self.starts[index + 1] if index + 1 < len(self.starts) else self.text_bytes
        require(start + count <= end, "instruction crosses mapping boundary")

    def arm_target(self, offset: int, word: int, *, allow_blx: bool) -> int:
        blx = word & 0xFE000000 == 0xFA000000
        require(
            (allow_blx and blx) or (word & 0x0E000000 == 0x0A000000 and word >> 28 != 15),
            "non-ARM branch relocation",
        )
        displacement = (word & 0xFFFFFF) << 2
        if displacement & 0x02000000:
            displacement -= 0x04000000
        if blx:
            displacement += (word >> 23) & 2
        target = offset + 8 + displacement
        require(target % (2 if blx else 4) == 0, "branch target alignment")
        self.span(target, 2 if blx else 4, "t" if blx else "a")
        return target | int(blx)

    def call(self, kind: int, offset: int, symbol_type: str, requested: int) -> None:
        require(
            symbol_type == "STT_FUNC" and requested in self.functions,
            "mixed call must name an internal function",
        )
        if kind == 10:
            self.span(offset, 4, "t")
            first, second = struct.unpack_from("<HH", self.payload, offset)
            require(
                first & 0xF800 == 0xF000 and second & 0xF800 in (0xE800, 0xF800),
                "unsupported Thumb call instruction",
            )
            blx = second & 0xF800 == 0xE800
            require(not blx or second & 1 == 0, "Thumb BLX alignment bit")
            displacement = ((first & 0x7FF) << 12) | ((second & 0x7FF) << 1)
            if displacement & 0x400000:
                displacement -= 0x800000
            target = ((offset + 4) & ~3 if blx else offset + 4) + displacement
            self.span(target, 4 if blx else 2, "a" if blx else "t")
            actual = target | int(not blx)
        else:
            self.span(offset, 4, "a")
            actual = self.arm_target(
                offset, WORD.unpack_from(self.payload, offset)[0], allow_blx=kind == 28
            )
        require(
            actual == requested or self.veneers.get(actual) == requested,
            "unknown branch target or interworking veneer",
        )

    def data(self, offset: int) -> None:
        if offset < self.text_bytes:
            self.span(offset, 4, "d")


def read_arm_image(
    source: Path, entry_symbol: str = "axf_app_entry", *, instruction_set: str = "arm"
) -> ArmImage:
    """Read ARM by default; the explicit mixed profile never changes container ABI."""
    require(instruction_set in ("arm", "arm-thumb-v5tej"), "unknown instruction-set profile")
    source = Path(source)
    # Keep pyelftools a build-only dependency; format parsing uses stdlib only.
    from elftools.elf.elffile import ELFFile
    from elftools.elf.relocation import RelocationSection
    from elftools.elf.sections import ARMAttributesSection, Section, SymbolTableSection

    with source.open("rb") as stream:
        elf = ELFFile(stream)
        require(
            elf.elfclass == 32
            and elf.little_endian
            and elf["e_machine"] == "EM_ARM"
            and elf["e_type"] == "ET_EXEC",
            "ELF32 LE ARM executable required",
        )
        require(
            elf["e_flags"] & 0xFF000000 == 0x05000000 and not elf["e_flags"] & 0x400,
            "ARM EABI5 soft-float required",
        )
        attrs = elf.get_section_by_name(".ARM.attributes")
        arches = []
        thumb_levels = []
        if isinstance(attrs, ARMAttributesSection):
            for sub in attrs.iter_subsections():
                for subsub in sub.iter_subsubsections():
                    attributes = list(subsub.iter_attributes())
                    arches += [a.value for a in attributes if a.tag == "TAG_CPU_ARCH"]
                    thumb_levels += [a.value for a in attributes if a.tag == "TAG_THUMB_ISA_USE"]
        require(arches == [5], "explicit ARMv5TEJ attributes required")
        if instruction_set == "arm-thumb-v5tej":
            require(thumb_levels == [1], "explicit Thumb-1 attributes required")
        allowed = {
            ".text": ("SHT_PROGBITS", 6),
            ".rodata": ("SHT_PROGBITS", 2),
            ".data": ("SHT_PROGBITS", 3),
            ".bss": ("SHT_NOBITS", 3),
        }
        sections: dict[str, Section] = {}
        allocated: dict[int, Section] = {}
        for index, section in enumerate(elf.iter_sections()):
            if section["sh_flags"] & 2:
                require(section.name in allowed, f"unsupported allocated section {section.name}")
                require(section.name not in sections, "duplicate allocated section")
                require(
                    (section["sh_type"], section["sh_flags"]) == allowed[section.name],
                    f"section type/flags {section.name}",
                )
                require(
                    section["sh_size"] % 4 == 0 and section["sh_addralign"] <= 8,
                    "section size/alignment",
                )
                sections[section.name] = section
                allocated[index] = section
        payload = bytearray()
        sizes: dict[str, int] = {}
        cursor = 0
        for name in allowed:
            image_section = sections.get(name)
            size = int(image_section["sh_size"]) if image_section else 0
            sizes[name] = size
            if image_section:
                require(
                    image_section["sh_addr"] == cursor, "contiguous zero-linked sections required"
                )
                if name != ".bss":
                    payload.extend(image_section.data())
            cursor += size
        require(sizes[".text"] >= 4 and cursor <= 0xFFFFFFE0, "ELF image limits")
        symbols = elf.get_section_by_name(".symtab")
        if not isinstance(symbols, SymbolTableSection):
            raise ArmImageError("symbol metadata required")
        mixed = (
            _MixedArmV5(
                payload,
                sizes[".text"],
                next(i for i, section in allocated.items() if section.name == ".text"),
                symbols,
            )
            if instruction_set == "arm-thumb-v5tej"
            else None
        )
        entry_symbols = []
        for symbol in symbols.iter_symbols():
            require(
                not (symbol.name and symbol["st_shndx"] == "SHN_UNDEF"),
                f"undefined symbol {symbol.name}",
            )
            if mixed is None:
                require(
                    not (symbol.name == "$t" or symbol.name.startswith("$t.")),
                    "Thumb mapping symbol",
                )
            if mixed is None and symbol["st_info"]["type"] == "STT_FUNC":
                require(symbol["st_value"] % 4 == 0, "ARM-only function alignment")
            if symbol.name == entry_symbol:
                entry_symbols.append(symbol)
        require(
            len(entry_symbols) == 1
            and entry_symbols[0]["st_info"]["type"] == "STT_FUNC"
            and entry_symbols[0]["st_value"] == elf["e_entry"],
            "entry symbol",
        )
        entry = int(elf["e_entry"])
        require(entry % 4 == 0 and entry + 4 <= sizes[".text"], "ARM entry within text")
        if mixed is not None:
            mixed.span(entry, 4, "a")
        relocs: list[int] = []
        all_sites: set[int] = set()
        kinds: dict[str, int] = {}
        found = False
        for section in elf.iter_sections():
            if not isinstance(section, RelocationSection):
                continue
            target = elf.get_section(section["sh_info"])
            if not target["sh_flags"] & 2:
                continue
            require(not section.is_RELA(), "RELA unsupported")
            require(target.name != ".bss", "relocation site in BSS")
            found = True
            symtab = elf.get_section(section["sh_link"])
            if not isinstance(symtab, SymbolTableSection):
                raise ArmImageError("relocation symbol table required")
            for rel in section.iter_relocations():
                kind, off, symidx = rel["r_info_type"], rel["r_offset"], rel["r_info_sym"]
                require(
                    kind in (1, 2, 3, 28, 29, 38, 40) or (mixed is not None and kind == 10),
                    f"unsupported ARM relocation {kind}",
                )
                require(
                    off not in all_sites
                    and off % (2 if kind == 10 else 4) == 0
                    and target["sh_addr"] <= off
                    and off + 4 <= target["sh_addr"] + target["sh_size"]
                    and off + 4 <= len(payload),
                    "ELF relocation site",
                )
                all_sites.add(off)
                kinds[str(kind)] = kinds.get(str(kind), 0) + 1
                sym = symtab.get_symbol(symidx)
                if kind != 40:
                    require(
                        symidx != 0 and sym["st_shndx"] in allocated,
                        f"external/absolute relocation symbol {sym.name}",
                    )
                    require(sym["st_value"] < cursor, "relocation symbol range")
                word = WORD.unpack_from(payload, off)[0]
                if mixed is not None and kind in (1, 10, 28, 29):
                    mixed.call(kind, off, str(sym["st_info"]["type"]), int(sym["st_value"]))
                elif kind in (2, 38):
                    if mixed is not None:
                        mixed.data(off)
                    if kind == 38:
                        # TARGET1 has target-defined semantics. The SDK links
                        # --target1-abs; verify these init/fini entries are the
                        # exact absolute internal symbol, never a REL32 word.
                        require(
                            word == sym["st_value"], "TARGET1 is not a resolved absolute symbol"
                        )
                    require(word < cursor, "ABS32 target outside image/BSS")
                    relocs.append(off)
                elif kind == 3:
                    if mixed is not None:
                        mixed.data(off)
                    require((word + off) & 0xFFFFFFFF < cursor, "REL32 target outside image/BSS")
                elif kind in (1, 28, 29):
                    require(
                        word & 0x0E000000 == 0x0A000000 and word >> 28 != 15,
                        "non-ARM branch relocation",
                    )
                    displacement = (word & 0xFFFFFF) << 2
                    if displacement & 0x02000000:
                        displacement -= 0x04000000
                    branch_target = off + 8 + displacement
                    require(
                        branch_target % 4 == 0 and 0 <= branch_target < sizes[".text"],
                        "branch target outside ARM text",
                    )
                else:
                    if mixed is not None:
                        mixed.span(off, 4, "a")
                    require(word & 0x0FFFFFF0 == 0x012FFF10, "V4BX instruction")
        require(found, "missing relocation metadata; link --emit-relocs")
        if mixed is not None:
            for literal in sorted(mixed.literals):
                require(
                    literal not in all_sites or literal in relocs,
                    "veneer literal has incompatible relocation",
                )
                if literal not in all_sites:
                    relocs.append(literal)
    result: ArmImage = {
        "payload": bytes(payload),
        "bss": sizes[".bss"],
        "text": sizes[".text"],
        "rodata": sizes[".rodata"],
        "data": sizes[".data"],
        "entry": entry,
        "relocations": tuple(sorted(relocs)),
        "relocation_kinds": kinds,
        "elf_bytes": source.stat().st_size,
    }
    if mixed is not None:
        result["instruction_set"] = instruction_set
        result["veneer_relocations"] = tuple(sorted(mixed.literals))
    return result
