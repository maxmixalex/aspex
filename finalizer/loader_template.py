"""Build once, then fill only immutable finalizer transaction data without a compiler.

The output remains a model-only image until the existing independent evidence
and device-admission gates accept it. A template or a successful reconstruction
never grants a write, changes a backup record, or creates a review.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from finalizer.admission import (
    MAX_PACKAGE,
    RESIDENT_FORMAT,
    original_layout,
    parse,
    resident_layout,
)
from finalizer.build_finalizer import (
    SOURCES,
    loader_flags,
    validate_component_scope,
    validate_immutable_component,
)
from finalizer.build_transaction_core import ROOT
from firmware.layout import image_layout
from migration.removal_protocol import Binding
from tools.axrt import parse as parse_axrt

SCHEMA = "aspex.finalizer.loader-template.v1"
DIMENSIONS = "ax_finalizer_dimensions"
PACKAGE = "ax_finalizer_package"


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def image_program_identity(raw: bytes, record: dict[str, Any]) -> str:
    """Bind all SB bytes except the two checked immutable transaction fields.

    SB integrity is checked first. Its encrypted SHA-1 trailer necessarily
    changes with the package; the trailer's remaining 12 original bytes are
    included separately, so normalizing its digest cannot hide another edit.
    """
    from firmware.sb_gate import GateReport, aes, inspect

    if not 0 < len(raw) <= 16 * 1024 * 1024:
        raise ValueError("Invalid finalizer image extent")
    gate: GateReport = {}
    sections = inspect(raw, gate)
    layout = image_layout(record["firmware_revision"])
    header = next(item for item in gate["sections"] if item["name"] == "hvmi")
    begin = header["file_offset"] + layout.addon_address - layout.hvmi_base
    size = record["binary_bytes"]
    if not 0 < size <= len(sections["hvmi"]) - layout.addon_address + layout.hvmi_base:
        raise ValueError("Finalizer template extent differs from the actual SB")
    normalized = bytearray(raw)
    for name, count in ((DIMENSIONS, 8), (PACKAGE, MAX_PACKAGE)):
        offset = record["symbols"][name] - layout.addon_address
        if not 0 <= offset <= size - count:
            raise ValueError("Finalizer template data is outside its immutable addon")
        normalized[begin + offset : begin + offset + count] = bytes(count)
    keys, key_offset = struct.unpack_from("<HH", raw, 40)
    if keys != 1:
        raise ValueError("Unexpected finalizer SB key count")
    key = aes(raw[key_offset * 16 + 16 : key_offset * 16 + 32], bytes(16), raw[:16])
    trailer = aes(raw[-32:], key, raw[:16])
    normalized[-32:] = bytes(32)
    return sha(bytes(normalized) + trailer[20:])


def verify_instantiated_addon(
    addon: bytes, package_bytes: bytes, record: dict[str, Any]
) -> dict[str, Any]:
    """Check program equality against a separately selected template receipt.

    This verifies bytes only. The caller must independently select/review the
    receipt; a self-declared hash inside an installation package is no grant.
    """
    admission = parse(package_bytes)
    layout = original_layout(admission)
    if (
        record.get("schema") != SCHEMA
        or record.get("firmware_revision") != admission.code["firmware_revision"]
        or record.get("component") != admission.code
        or record.get("package_capacity") != MAX_PACKAGE
        or record.get("resident_package_format") != RESIDENT_FORMAT
        or record.get("deployable_sb") is not False
        or record.get("physical_device_admission") is not False
    ):
        raise ValueError("Selected loader template does not match this executable")
    symbols = record["symbols"]
    dimension = int(symbols[DIMENSIONS]) - layout.addon_address
    package = int(symbols[PACKAGE]) - layout.addon_address
    if (
        symbols["ax_fence_entry"] != layout.addon_address
        or not 0 <= dimension <= len(addon) - 8
        or not 0 <= package <= len(addon) - MAX_PACKAGE
        or dimension & 7
        or package & 7
        or not (dimension + 8 <= package or package + MAX_PACKAGE <= dimension)
        or len(addon) > layout.maximum_page_end - layout.addon_address
    ):
        raise ValueError("Selected template data bounds differ")
    offset = struct.unpack_from("<I", package_bytes, 640 + 8 * 5)[0]
    if (
        addon[dimension : dimension + 8] != struct.pack("<2I", len(package_bytes), offset)
        or addon[package : package + len(package_bytes)] != package_bytes
        or any(addon[package + len(package_bytes) : package + MAX_PACKAGE])
    ):
        raise ValueError("Actual immutable transaction data or unused tail differs")
    count = struct.unpack_from("<I", admission.segments[Binding.PLAN], 16)[0]
    if not 1 <= count <= record["native_member_capacity"] <= 256:
        raise ValueError("Actual transaction exceeds the selected component capacity")
    masked = bytearray(addon)
    masked[dimension : dimension + 8] = bytes(8)
    masked[package : package + MAX_PACKAGE] = bytes(MAX_PACKAGE)
    if sha(bytes(masked)) != record["binary_sha256"]:
        raise ValueError("Actual immutable program differs from the selected template")
    return {
        "admission_sha256": admission.sha256,
        "component_sha256": admission.code["sha256"],
        "template_binary_sha256": record["binary_sha256"],
        "addon_sha256": sha(addon),
        "member_count": count,
        "immutable_program_unchanged": True,
    }


def _component(directory: Path, revision: int) -> tuple[dict[str, Any], bytes, bytes]:
    raw = (directory / "build.json").read_bytes()
    receipt = json.loads(raw)
    validate_component_scope(receipt, revision, revision == 17818)
    code = (directory / "purge-core.axrt").read_bytes()
    metadata = parse_axrt(code)
    if (
        receipt.get("status") != "built-native-finalizer-component"
        or receipt.get("entry_target") != "ax_finalizer_entry"
        or receipt.get("stock_purge_adapter_linked") is not True
        or receipt.get("stock_power_live_linked") is not True
        or receipt.get("native_terminal_output") is not True
        or receipt.get("deployable_sb") is not False
        or metadata != receipt.get("axrt")
        or metadata["entry_offset"] != 0
        or metadata["firmware_revision"] != revision
        or sha((directory / "purge-core.elf").read_bytes()) != receipt.get("elf_sha256")
        or not receipt.get("sources")
    ):
        raise ValueError("Expected the complete exact resident finalizer component")
    validate_immutable_component(directory, receipt, metadata)
    for name, digest in receipt["sources"].items():
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
            raise ValueError("Invalid component source path")
        frozen = (directory / "source-snapshot" / path).read_bytes()
        if sha(frozen) != digest or (ROOT / path).read_bytes() != frozen:
            raise ValueError("Finalizer component source changed: " + name)
    return receipt, raw, code


def _sections(elf: bytes, addon: bytes, revision: int) -> tuple[dict[str, int], dict[str, int]]:
    layout = image_layout(revision)
    linked = ELFFile(io.BytesIO(elf))
    table = linked.get_section_by_name(".symtab")
    if not isinstance(table, SymbolTableSection):
        raise TypeError("Immutable template needs its original symbol table")
    symbols = {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}
    if (
        linked.header["e_machine"] != "EM_ARM"
        or linked.header["e_entry"] != layout.addon_address
        or symbols.get("ax_fence_entry") != layout.addon_address
        or not 0 < len(addon) <= layout.maximum_page_end - layout.addon_address
    ):
        raise ValueError("Immutable template architecture, entry or extent differs")
    spans: dict[str, int] = {}
    for section in linked.iter_sections():
        flags, size = int(section["sh_flags"]), int(section["sh_size"])
        if not flags & 2 or not size:
            continue
        start = int(section["sh_addr"])
        offset = start - layout.addon_address
        if (
            flags & 1
            or section["sh_type"] == "SHT_NOBITS"
            or not 0 <= offset < offset + size <= len(addon)
            or addon[offset : offset + size] != section.data()
        ):
            raise ValueError("Mutable or different immutable template section")
        for name, count in ((DIMENSIONS, 8), (PACKAGE, MAX_PACKAGE)):
            address = symbols.get(name, -1)
            if start <= address and address + count <= start + size:
                if flags & 4 or name in spans or address & 7:
                    raise ValueError("Template data is executable, duplicated or unaligned")
                spans[name] = int(section["sh_offset"]) + address - start
    if set(spans) != {DIMENSIONS, PACKAGE}:
        raise ValueError("Template data symbols are outside immutable sections")
    dimension = symbols[DIMENSIONS]
    package = symbols[PACKAGE]
    if not (dimension + 8 <= package or package + MAX_PACKAGE <= dimension):
        raise ValueError("Template data ranges overlap")
    return symbols, spans


def build(component: Path, output: Path, compiler: str, *, revision: int) -> dict[str, Any]:
    """Maintainer build of one component-specific, firmware-free immutable loader."""
    receipt, component_raw, _ = _component(component, revision)
    metadata = receipt["axrt"]
    compiler = str(Path(shutil.which(compiler) or compiler).resolve(strict=True))
    prefix = compiler.removesuffix("gcc")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    header = output / "finalizer_package.h"
    header.write_text(
        f"#define AX_FINALIZER_IMAGE_BYTES {metadata['image_bytes']}u\n"
        f"#define AX_FINALIZER_BSS_BYTES {metadata['bss_bytes']}u\n"
        f"#define AX_FINALIZER_RELOCATIONS {metadata['reloc_count']}u\n"
        "#define AX_FINALIZER_INITIALIZED_DATA_BYTES 0u\n"
        "extern const uint32_t ax_finalizer_dimensions[2];\n"
        "#define AX_FINALIZER_PACKAGE_BYTES ax_finalizer_dimensions[0]\n"
        "#define AX_FINALIZER_CODE_OFFSET ax_finalizer_dimensions[1]\n"
    )
    embedded = output / "embedded.S"
    embedded.write_text(
        '.section .rodata.ax_finalizer_dimensions,"a",%progbits\n.balign 8\n'
        f".global {DIMENSIONS}\n{DIMENSIONS}:\n.long 0, 0\n"
        '.section .rodata.ax_finalizer_package,"a",%progbits\n.balign 8\n'
        f".global {PACKAGE}\n{PACKAGE}:\n.space {MAX_PACKAGE}, 0\n"
        '.section .note.GNU-stack,"",%progbits\n'
    )
    elf, binary = output / "addon.elf", output / "addon.bin"
    entry = image_layout(revision).addon_address
    commands = [
        [
            compiler,
            *loader_flags(output, revision, model_only_finalizer=revision == 17818),
            "-DASPEX_FINALIZER_PARAMETERIZED_LOADER=1",
            *SOURCES[:2],
            str(embedded),
            "-nostdlib",
            "-Wl,--fatal-warnings,--build-id=none,--no-undefined,--gc-sections",
            f"-Wl,--defsym,AX_JOURNAL_ENTRY={entry}",
            "-Wl,-T,finalizer/journal_layout.ld",
            "-o",
            str(elf),
        ],
        [prefix + "objcopy", "-O", "binary", str(elf), str(binary)],
    ]
    logs = []
    for command in commands:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False)
        logs.append(result.stdout + result.stderr)
        (output / "build.log").write_text("\n".join(logs))
        if result.returncode:
            raise RuntimeError("Finalizer template build failed: " + result.stderr)
    addon, elf_raw = binary.read_bytes(), elf.read_bytes()
    symbols, _ = _sections(elf_raw, addon, revision)
    names = tuple(
        name.replace("stock19148_profile.h", f"stock{revision}_profile.h").replace(
            "profiles/rev19148.json", f"profiles/rev{revision}.json"
        )
        for name in (*SOURCES, "finalizer/loader_template.py")
    )
    sources = {}
    for name in names:
        source = (ROOT / name).read_bytes()
        sources[name] = sha(source)
        target = output / "source-snapshot" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source)
    record = {
        "schema": SCHEMA,
        "firmware_revision": revision,
        "component_receipt_sha256": sha(component_raw),
        "component": metadata,
        "native_member_capacity": receipt["native_member_capacity"],
        "package_capacity": MAX_PACKAGE,
        "resident_package_format": RESIDENT_FORMAT,
        "binary_sha256": sha(addon),
        "binary_bytes": len(addon),
        "elf_sha256": sha(elf_raw),
        "sources": sources,
        "symbols": symbols,
        "commands": commands,
        "deployable_sb": False,
        "physical_device_admission": False,
    }
    (output / "template.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def instantiate(
    template: Path, component: Path, package_bytes: bytes
) -> tuple[bytes, bytes, dict[str, Any]]:
    """Fill exact verified data; unchanged code and all unused capacity are checked."""
    admission = parse(package_bytes)
    layout = original_layout(admission)
    revision = admission.code["firmware_revision"]
    receipt, component_raw, code = _component(component, revision)
    template_raw = (template / "template.json").read_bytes()
    record = json.loads(template_raw)
    addon = (template / "addon.bin").read_bytes()
    elf = (template / "addon.elf").read_bytes()
    if (
        record.get("schema") != SCHEMA
        or record.get("firmware_revision") != revision
        or record.get("resident_package_format") != RESIDENT_FORMAT
        or record.get("component_receipt_sha256") != sha(component_raw)
        or record.get("component") != admission.code
        or record.get("package_capacity") != MAX_PACKAGE
        or record.get("binary_sha256") != sha(addon)
        or record.get("elf_sha256") != sha(elf)
        or record.get("deployable_sb") is not False
        or record.get("physical_device_admission") is not False
        or code != admission.segments[Binding.FINALIZER_IMAGE]
        or record.get("native_member_capacity") != receipt["native_member_capacity"]
    ):
        raise ValueError("Template, component and transaction identities differ")
    count = struct.unpack_from("<I", admission.segments[Binding.PLAN], 16)[0]
    if not 1 <= count <= receipt["native_member_capacity"] <= 256:
        raise ValueError("Transaction exceeds the verified component member capacity")
    sources = record.get("sources", {})
    if "finalizer/loader_template.py" not in sources:
        raise ValueError("Template reconstruction source is not bound")
    for name, digest in sources.items():
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
            raise ValueError("Invalid template source path")
        frozen = (template / "source-snapshot" / path).read_bytes()
        if sha(frozen) != digest or (ROOT / path).read_bytes() != frozen:
            raise ValueError("Template source differs: " + name)
    symbols, elf_offsets = _sections(elf, addon, revision)
    if symbols != record["symbols"]:
        raise ValueError("Template symbol identities differ")
    offset = struct.unpack_from("<I", package_bytes, 640 + 8 * 5)[0]
    values = {
        DIMENSIONS: struct.pack("<2I", len(package_bytes), offset),
        PACKAGE: package_bytes + bytes(MAX_PACKAGE - len(package_bytes)),
    }
    result, linked = bytearray(addon), bytearray(elf)
    ranges = []
    elf_ranges = []
    for name, data in values.items():
        at = symbols[name] - layout.addon_address
        file_at = elf_offsets[name]
        if any(addon[at : at + len(data)]) or any(elf[file_at : file_at + len(data)]):
            raise ValueError("Distribution template contains prior transaction data")
        result[at : at + len(data)] = data
        linked[file_at : file_at + len(data)] = data
        ranges.append((at, at + len(data)))
        elf_ranges.append((file_at, file_at + len(data)))
    for before, after, permitted in ((addon, result, ranges), (elf, linked, elf_ranges)):
        if len(before) != len(after) or any(
            a != b and not any(start <= i < end for start, end in permitted)
            for i, (a, b) in enumerate(zip(before, after, strict=True))
        ):
            raise ValueError("Finalizer instantiation changed immutable program bytes")
    _sections(bytes(linked), bytes(result), revision)
    verify_instantiated_addon(bytes(result), package_bytes, record)
    return (
        bytes(result),
        bytes(linked),
        {
            **record,
            "template_sha256": sha(template_raw),
            "admission_sha256": admission.sha256,
            "member_count": count,
            "admission_bytes": len(package_bytes),
            "binary_sha256": sha(bytes(result)),
            "elf_sha256": sha(bytes(linked)),
            "immutable_program_unchanged": True,
        },
    )


def build_image(
    original: Path, component: Path, template: Path, admission: Path, output: Path
) -> dict[str, Any]:
    """Reconstruct an exact model candidate with no compiler or subprocess call."""
    from finalizer.immutable_image import assemble

    package = admission.read_bytes()
    parsed = parse(package)
    resident = resident_layout(parsed, len(package))
    addon, elf, instantiated = instantiate(template, component, package)
    revision = parsed.code["firmware_revision"]
    candidate, packed = assemble(original.read_bytes(), addon, revision=revision)
    component_raw = (component / "build.json").read_bytes()
    raw_template = (template / "template.json").read_bytes()
    record = json.loads(raw_template)
    report = {
        "schema": "aspex.finalizer.native-model-image.v2",
        "firmware_revision": revision,
        "status": "built-and-verified",
        "stage": "terminal-controls" if parsed.control_proof else "resource-purge-and-seal",
        "model_only": True,
        "normal_restore_reachable": False,
        "deployable_sb": True,
        "admission_sha256": parsed.sha256,
        "admission_bytes": len(package),
        "resident_package_format": RESIDENT_FORMAT,
        "stored_admission_bytes": resident.stored_bytes,
        "native_member_capacity": instantiated["native_member_capacity"],
        "member_count": instantiated["member_count"],
        "resident_bytes": resident.resident_bytes,
        "component_directory": str(component.resolve()),
        "component_receipt_sha256": sha(component_raw),
        "component": parsed.code,
        "sources": record["sources"],
        "symbols": record["symbols"],
        "elf_sha256": sha(elf),
        "commands": record["commands"],
        "template_instantiation": {
            "template_receipt_sha256": sha(raw_template),
            "template_binary_sha256": record["binary_sha256"],
            "template_elf_sha256": record["elf_sha256"],
            "immutable_program_unchanged": True,
            "compiler_executed": False,
            "image_program_sha256": image_program_identity(candidate, record),
        },
        **packed,
    }
    if revision == 17818:
        report.update(native_admission="finalizer-model-only", physical_device_admission=False)
    output.mkdir(parents=True, exist_ok=False)
    target = output / f"aspex-finalizer-model-only-rev{revision}.sb"
    for name in record["sources"]:
        frozen = (template / "source-snapshot" / name).read_bytes()
        destination = output / "source-snapshot" / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(frozen)
    (output / "admission.bin").write_bytes(package)
    (output / "addon.bin").write_bytes(addon)
    (output / "addon.elf").write_bytes(elf)
    (output / "template.json").write_bytes(raw_template)
    target.write_bytes(candidate)
    report["candidate_path"] = str(target.resolve())
    (output / "candidate.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
