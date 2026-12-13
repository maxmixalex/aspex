"""Build the separate development SRAM reader without any HP firmware input."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from hardware.reader.image import END, STACK_BYTES, START, encode, validate

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SOURCES = tuple(
    HERE / name for name in ("startup.S", "main.c", "mmio.c", "gpmi.c", "usb.c", "protocol.c")
)
INPUTS = (*SOURCES, *(HERE / name for name in ("device.h", "usb.h", "protocol.h", "reader.ld")))


def compile_command(
    output: Path,
    compiler: str,
    generated: Path,
    windows_feature_v2: bool = False,
    boot_config_info: bool = False,
) -> list[str]:
    """One production command, reused by C analysis coverage."""
    return [
        compiler,
        "-mcpu=arm926ej-s",
        "-marm",
        "-mfloat-abi=soft",
        "-Os",
        "-g0",
        "-std=c11",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-common",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-fno-stack-protector",
        "-ffunction-sections",
        "-fdata-sections",
        "-fno-pic",
        "-fno-pie",
        "-Wa,--noexecstack",
        "-Wall",
        "-Wextra",
        "-Werror",
        *(["-DANR_WINDOWS_FEATURE_V2=1"] if windows_feature_v2 else []),
        *(["-DANR_BOOT_CONFIG_INFO=1"] if boot_config_info else []),
        "-I" + str(generated),
        *map(str, SOURCES),
        "-nostdlib",
        "-Wl,--build-id=none,--no-undefined,--fatal-warnings,--gc-sections,-z,max-page-size=4",
        "-Wl,-T," + str(HERE / "reader.ld"),
        "-Wl,-Map," + str(output.with_suffix(".map")),
        "-o",
        str(output),
    ]


def build(
    output: Path,
    compiler: str | None = None,
    windows_feature_v2: bool = False,
    boot_config_info: bool = False,
) -> dict[str, object]:
    if boot_config_info and not windows_feature_v2:
        raise ValueError("Fixed boot INFO requires the Windows feature-v2 profile")
    cc = compiler or shutil.which(os.environ.get("CROSS_COMPILE", "arm-none-eabi-") + "gcc")
    if not cc:
        raise FileNotFoundError("Select the pinned ARM GCC toolchain with --compiler")
    output.mkdir(parents=True, exist_ok=False)
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in INPUTS}
    identity = (
        {"sources": hashes, "profile": "windows-feature-v2"} if windows_feature_v2 else hashes
    )
    if boot_config_info:
        identity = {"sources": hashes, "profile": "windows-feature-v2-boot-info-only"}
    build_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).digest()[:16]
    (output / "reader_build_id.h").write_text(
        "#define ANR_BUILD_ID {" + ",".join(str(v) for v in build_id) + "}\n"
    )
    elf = output / "aspex-nand-reader.elf"
    args = compile_command(elf, cc, output, windows_feature_v2, boot_config_info)
    result = subprocess.run(args, cwd=ROOT, text=True, capture_output=True, check=False)
    (output / "compile.log").write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(result.stderr)
    with elf.open("rb") as stream:
        executable = ELFFile(stream)
        if executable["e_machine"] != "EM_ARM" or executable["e_entry"] != START:
            raise ValueError("Reader ELF does not have the reviewed ARM SRAM entry")
        symbols = executable.get_section_by_name(".symtab")
        if not isinstance(symbols, SymbolTableSection):
            raise TypeError("Reader symbol table is missing")
        addresses = {symbol.name: int(symbol["st_value"]) for symbol in symbols.iter_symbols()}
        for segment in executable.iter_segments():
            if segment["p_type"] == "PT_LOAD":
                lo, size = int(segment["p_paddr"]), int(segment["p_memsz"])
                if lo < START or size > END - lo:
                    raise ValueError("Reader ELF has a load outside its SRAM reservation")
        binary = bytearray(addresses["__image_end"] - START)
        for section in executable.iter_sections():
            if int(section["sh_flags"]) & 2 and section["sh_type"] != "SHT_NOBITS":
                offset, size = int(section["sh_addr"]) - START, int(section["sh_size"])
                if offset < 0 or size > len(binary) - offset:
                    raise ValueError("Reader initialized section escapes the LOAD image")
                binary[offset : offset + size] = section.data()
    payload = bytes(binary)
    image = encode(payload)
    record: dict[str, object] = {
        "schema": "aspex.sram-reader-build.v1",
        "status": "built-unvalidated-on-physical-hardware",
        "physical_device_acceptance": False,
        "rom_policy_acceptance": False,
        "protocol_version": 2 if windows_feature_v2 else 1,
        "transport_profile": "windows-feature-v2" if windows_feature_v2 else "libusb-feature-v1",
        "feature_command_bytes": 2145 if windows_feature_v2 else 33,
        "feature_response_bytes": 2145,
        "build_id": build_id.hex(),
        "info_bytes": 76 if boot_config_info else 64,
        "boot_config_info_only": boot_config_info,
        "fixed_read_registers": [0x8002C000, 0x8002C1B0, 0x8001C310] if boot_config_info else [],
        "source_sha256": hashes,
        "load_address": START,
        "entry": START,
        "sram_end": END,
        "bss_start": addresses["__bss_start"],
        "bss_end": addresses["__bss_end"],
        "stack_bottom": addresses["__stack_bottom"],
        "stack_bytes": STACK_BYTES,
        "binary_bytes": len(payload),
        "binary_sha256": hashlib.sha256(payload).hexdigest(),
        "image": "aspex-nand-reader.sb",
        "image_sha256": hashlib.sha256(image).hexdigest(),
        "elf_sha256": hashlib.sha256(elf.read_bytes()).hexdigest(),
        "commands": [args],
        "handoff_preconditions": ["MMU disabled", "data cache disabled", "entry in ARM state"],
        "nand_commands": ["RESET(ff)", "READ_ID(90)"]
        + ([] if boot_config_info else ["READ(00,30)"]),
    }
    validate(image, record)
    (output / "aspex-nand-reader.bin").write_bytes(payload)
    (output / "aspex-nand-reader.sb").write_bytes(image)
    (output / "build.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler")
    parser.add_argument("--windows-feature-v2", action="store_true")
    parser.add_argument("--boot-config-info", action="store_true")
    options = parser.parse_args()
    print(
        json.dumps(
            build(
                options.out, options.compiler, options.windows_feature_v2, options.boot_config_info
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
