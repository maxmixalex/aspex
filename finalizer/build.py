#!/usr/bin/env python3
"""Build only the immutable pre-deserialization diagnostic fence.

This target has no Runtime, application manager, journal or file apply path.
It deliberately cannot restore the original OS or complete an uninstall.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from finalizer.profile import (
    ENTRY,
    ENTRY_BEFORE,
    ENTRY_HOOK_VA,
    EXTERNAL_CALLS,
    FIXED_DATA,
    MAX_PAGE_END,
    ORIGINAL_SHA,
    STAGE,
    UPDATE_STAGE,
)

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "finalizer/src/entry.S",
    "finalizer/src/fence.c",
    "finalizer/src/probe.c",
    "finalizer/src/file_probe.c",
    "finalizer/src/content.c",
    "finalizer/src/stock19148.c",
)
DEPENDENCIES = (
    *SOURCES,
    "finalizer/include/ax_fence.h",
    "finalizer/src/glyphs.h",
    "finalizer/layout.ld",
    "finalizer/build.py",
    "finalizer/profile.py",
)
FLAGS = (
    "-mcpu=arm926ej-s",
    "-mthumb",
    "-mthumb-interwork",
    "-mfloat-abi=soft",
    "-Os",
    "-g0",
    "-ffreestanding",
    "-fno-builtin",
    "-fno-pic",
    "-fno-pie",
    "-fno-ident",
    "-fno-common",
    "-fno-stack-protector",
    "-fno-jump-tables",
    "-fno-unwind-tables",
    "-fno-asynchronous-unwind-tables",
    "-ffunction-sections",
    "-fdata-sections",
    "-fstack-usage",
    "-Wa,--noexecstack",
    "-Wall",
    "-Wextra",
    "-Werror",
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compile_command(
    output: Path, compiler: str = "arm-none-eabi-gcc", *, open_existing_update: bool = False
) -> list[str]:
    return [
        compiler,
        *FLAGS,
        *(["-DASPEX_FENCE_OPEN_EXISTING_UPDATE=1"] if open_existing_update else []),
        "-Ifinalizer/include",
        *SOURCES,
        "-nostdlib",
        "-Wl,--fatal-warnings,--build-id=none,--no-undefined,--gc-sections",
        "-Wl,-T,finalizer/layout.ld",
        "-Wl,-Map," + str(output.with_suffix(".map")),
        "-o",
        str(output),
    ]


def build(
    output: Path, compiler: str = "arm-none-eabi-gcc", *, open_existing_update: bool = False
) -> dict[str, object]:
    if not __debug__:
        raise RuntimeError("Run without Python -O: image consistency assertions are required")
    resolved = shutil.which(compiler)
    if resolved is None:
        raise ValueError("ARM GCC is required; select the pinned toolchain with --cc")
    compiler = str(Path(resolved).resolve())
    prefix = compiler.removesuffix("gcc")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report: dict[str, object] = {
        "schema": "aspex.finalizer.diagnostic-build.v1",
        "stage": UPDATE_STAGE if open_existing_update else STAGE,
        "file_open_mode": "r+" if open_existing_update else "r",
        "explicit_file_write_linked": False,
        "original_open_close_may_change_media": open_existing_update,
        "status": "started",
        "executed": False,
        "physical_device_acceptance_verified": False,
    }

    def save() -> None:
        (output / "build.json").write_text(json.dumps(report, indent=2) + "\n")

    save()
    commands: list[list[str]] = []
    try:
        sources = {name: digest(ROOT / name) for name in DEPENDENCIES}
        for name in DEPENDENCIES:
            target = output / "source-snapshot" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / name).read_bytes())
        with (output / "build.log").open("w") as log:

            def run(command: list[str]) -> str:
                commands.append(command)
                log.write("$ " + repr(command) + "\n")
                log.flush()
                result = subprocess.run(
                    command,
                    cwd=ROOT,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
                log.write(result.stdout)
                log.flush()
                if result.returncode:
                    raise RuntimeError(f"Build command exited {result.returncode}: {result.stdout}")
                return result.stdout

            elf_path = output / "fence.elf"
            binary_path = output / "fence.bin"
            run(compile_command(elf_path, compiler, open_existing_update=open_existing_update))
            run([prefix + "objcopy", "-O", "binary", str(elf_path), str(binary_path)])
            symbols_text = run([prefix + "nm", "-n", str(elf_path)])
            (output / "symbols.txt").write_text(symbols_text)
            binary = binary_path.read_bytes()
            allocated: list[dict[str, object]] = []
            with elf_path.open("rb") as stream:
                elf = ELFFile(stream)
                assert elf.elfclass == 32 and elf.little_endian
                assert elf.header["e_machine"] == "EM_ARM" and elf.header["e_entry"] == ENTRY
                symbols: dict[str, int] = {}
                for section in elf.iter_sections():
                    if isinstance(section, SymbolTableSection):
                        for symbol in section.iter_symbols():
                            if symbol.name:
                                assert symbol["st_shndx"] != "SHN_UNDEF", symbol.name
                                symbols[symbol.name] = int(symbol["st_value"])
                    if section["sh_flags"] & 2 and section["sh_size"]:
                        assert not section["sh_flags"] & 1, section.name
                        assert section["sh_type"] != "SHT_NOBITS", section.name
                        begin, size = int(section["sh_addr"]), int(section["sh_size"])
                        assert ENTRY <= begin < begin + size <= ENTRY + len(binary) <= MAX_PAGE_END
                        assert binary[begin - ENTRY : begin - ENTRY + size] == section.data()
                        allocated.append({"name": section.name, "address": begin, "bytes": size})
                    assert (
                        section["sh_type"] not in ("SHT_REL", "SHT_RELA") or not section["sh_size"]
                    )
            assert symbols["ax_fence_entry"] == ENTRY
            assert ENTRY <= symbols["ax_fence_park"] < ENTRY + len(binary)
            assert sources == {name: digest(ROOT / name) for name in DEPENDENCIES}
            stack_usage = {path.name: path.read_text() for path in sorted(output.glob("*.su"))}
            report.update(
                status="built-and-verified",
                sources=sources,
                source_allowlist=list(DEPENDENCIES),
                compiler=run([compiler, "--version"]).splitlines()[0],
                compiler_sha256=digest(Path(compiler)),
                commands=commands,
                binary_bytes=len(binary),
                binary_sha256=digest(binary_path),
                elf_sha256=digest(elf_path),
                symbols=symbols,
                entry_points={name: symbols[name] for name in ("ax_fence_entry", "ax_fence_park")},
                stock_patch={
                    "virtual_address": ENTRY_HOOK_VA,
                    "before_hex": ENTRY_BEFORE.hex(),
                    "after_hex": (bytes.fromhex("004b1847") + struct.pack("<I", ENTRY)).hex(),
                    "role": "pre-deserialization diagnostic fence",
                },
                original_firmware_sha256=ORIGINAL_SHA,
                external_calls=EXTERNAL_CALLS,
                fixed_data=FIXED_DATA,
                allocated_elf_sections=allocated,
                stack_usage=stack_usage,
                runtime_linked=False,
                applications_linked=[],
                journal_linked=False,
                storage_apply_linked=False,
                normal_restore_reachable=False,
                owned_arena_bytes=20480,
                owned_stack_bytes=16384,
                arena_prefix_bytes=4096,
                allocation_policy="status allocator, guard, raw release; no public counter increment",
                release_requires="No uncertain directory or file owner and intact low-stack canary; switch to recorded entry stack first",
                incoming_stack_range=[0x1000, 0x80000],
                inventory_capture=(
                    "Two raw root inventories with strict ASCII SFN open("
                    + ("r+" if open_existing_update else "r")
                    + (
                        ") and close only; no explicit read/write call"
                        if open_existing_update
                        else "), bounded reads, independent EOF and close; no explicit write call"
                    )
                ),
                content_buffer_bytes=0 if open_existing_update else 3072,
                content_file_limit_bytes=64 * 1024 * 1024,
                content_passes=0 if open_existing_update else 2,
                limits=[
                    "Offline build only; original OS startup and physical hardware are not verified.",
                    "Incoming primary stack is used only for allocation and final raw release; owned stack is 16 KiB.",
                    "Compiler frame sizes exclude original callbacks and interrupt stack usage.",
                    "A failed keyboard queue parks permanently; external reset/recovery is required.",
                    "Original display setup may wait indefinitely on damaged hardware.",
                    "Content capture needs independent raw-handle, returned-byte, EOF and two-pass stability observations.",
                    "Two stable passes do not prove global writer exclusion or authorize conversion.",
                    "No journal, guest backup transport, deletion, uninstall apply or original restore path.",
                ],
            )
        save()
        return report
    except Exception as error:
        report.update(status="failed", failure=repr(error), commands=commands)
        save()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cc", default=os.environ.get("CROSS_COMPILE", "arm-none-eabi-") + "gcc")
    parser.add_argument("--open-existing-update", action="store_true")
    args = parser.parse_args()
    report = build(args.output, args.cc, open_existing_update=args.open_existing_update)
    print(json.dumps({key: report[key] for key in ("stage", "binary_bytes", "binary_sha256")}))


if __name__ == "__main__":
    main()
