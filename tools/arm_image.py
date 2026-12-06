"""Validate a zero-linked ARMv5 image for Aspex application/runtime containers.

The function accepts only resolved internal references. Absolute firmware
addresses encoded as C constants are unchanged because they have no relocation.
A runtime module and an application use this same ELF validation contract.
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import TypedDict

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


class ArmImageError(ValueError):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ArmImageError(message)


def read_arm_image(source: Path, entry_symbol: str = "axf_app_entry") -> ArmImage:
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
        if isinstance(attrs, ARMAttributesSection):
            for sub in attrs.iter_subsections():
                for subsub in sub.iter_subsubsections():
                    arches += [a.value for a in subsub.iter_attributes() if a.tag == "TAG_CPU_ARCH"]
        require(arches == [5], "explicit ARMv5TEJ attributes required")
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
        entry_symbols = []
        for symbol in symbols.iter_symbols():
            require(
                not (symbol.name and symbol["st_shndx"] == "SHN_UNDEF"),
                f"undefined symbol {symbol.name}",
            )
            require(
                not (symbol.name == "$t" or symbol.name.startswith("$t.")), "Thumb mapping symbol"
            )
            if symbol["st_info"]["type"] == "STT_FUNC":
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
                require(kind in (1, 2, 3, 28, 29, 38, 40), f"unsupported ARM relocation {kind}")
                require(
                    off not in all_sites
                    and off % 4 == 0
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
                if kind in (2, 38):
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
                    require(word & 0x0FFFFFF0 == 0x012FFF10, "V4BX instruction")
        require(found, "missing relocation metadata; link --emit-relocs")
    return {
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
