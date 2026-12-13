#!/usr/bin/env python3
"""Build the independently replaceable Runtime, without original firmware."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import struct
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from storage.fetch_fatfs import fetch as fetch_fatfs
from tools.axrt import pack, parse
from tools.versions import project_versions

ROOT = Path(__file__).resolve().parents[1]

SOURCES = [
    "integration/module.c",
    "integration/runtime_session.c",
    "integration/legacy.c",
    "integration/stock_value.c",
    "integration/io.c",
    "integration/stock_memory.c",
    "integration/stock_hardware.c",
    "integration/stock_storage.c",
    "integration/support.c",
    "runtime/src/loader.c",
    "runtime/src/manager.c",
    "runtime/src/call.S",
    "runtime/src/shell.c",
    "runtime/src/shell_settings.c",
    "runtime/src/shell_locale.c",
    "runtime/src/shell_strings_en.c",
    "runtime/src/shell_strings_zh_cn.c",
    "migration/src/environment.c",
    "migration/src/native.c",
    "services/src/stock19148.c",
    "services/src/threads.c",
    "services/src/threads19148.c",
    "services/src/objects.c",
    "services/src/objects19148.c",
    "services/src/hardware.c",
    "services/src/system_services.c",
    "services/src/text_scope.c",
    "services/src/text.c",
    "services/src/text19148.c",
    "services/src/text19148_call.c",
    "services/src/graphics.c",
    "services/src/graphics19148.c",
    "services/src/graphics_scope.c",
    "sdk/src/unicode.c",
    "services/src/resources.c",
    "services/src/exchange.c",
    "services/src/platform.c",
    "services/src/maintenance.c",
    "services/src/archive.c",
    "services/src/archive_v2.c",
    "services/src/archive_tree.c",
    "migration/src/archive_tree.c",
    "migration/src/archive_v2.c",
    "migration/src/archive_binding.c",
    "bootstrap/src/sha256.c",
    "services/src/usb_transfer.c",
    "storage/src/exchange.c",
    "storage/src/inspect.c",
    "storage/src/msc_tree.c",
    "storage/src/stock19148.c",
    "storage/src/stock_space19148.c",
    "storage/src/usb_msc19148.c",
    "storage/src/msc_entry.S",
    "external/fatfs/ff.c",
    "external/fatfs/ffunicode.c",
]
SHELL_SOURCES = {
    "runtime/src/shell.c",
    "runtime/src/shell_settings.c",
    "runtime/src/shell_locale.c",
    "runtime/src/shell_strings_en.c",
    "runtime/src/shell_strings_zh_cn.c",
}
MIGRATION_SHELL_SOURCES = {
    "migration/src/environment.c",
    "migration/src/native.c",
    "integration/migration_imports.c",
}
MAINTENANCE_SOURCES = {
    "services/src/archive.c",
    "services/src/archive_v2.c",
    "services/src/archive_tree.c",
    "migration/src/archive_tree.c",
    "migration/src/archive_v2.c",
    "migration/src/archive_binding.c",
    "storage/src/usb_msc19148.c",
    "storage/src/msc_entry.S",
    "integration/maintenance_entry.c",
}

# Keep the current original-OS adapters and AXRT entry in ARM state. In the
# optional mixed profile, also disable sibling calls in these C units so a
# final firmware call is not a BX that inherits an upstream Thumb LR. This
# compile policy is checked against emitted call sites; it is not OS acceptance.
ARM_BOUNDARIES = {
    "integration/module.c",
    "integration/legacy.c",
    "integration/stock_memory.c",
    "integration/stock_storage.c",
    "services/src/stock19148.c",
    "services/src/threads19148.c",
    "services/src/objects19148.c",
    "services/src/text19148_call.c",
    # graphics19148 is a bounds-checked packed-memory transfer, with no
    # original-OS function call. It can share the portable Thumb/LTO policy.
    "storage/src/stock_space19148.c",
    "storage/src/usb_msc19148.c",
    "integration/shell_entry.c",
    "integration/maintenance_entry.c",
}
# migration/src/native.c only calls the public backend and ax_native_stock_ops
# adapters. Their original-OS calls stay in opaque ARM units (legacy.c and
# stock19148.c), so the portable inventory/retirement logic can use Thumb/LTO.
# Session orchestration, loader I/O, value decoding and storage transactions
# likewise call those opaque adapters. Only module.c owns the ARM AXRT entry
# and original value destructor; stock_space19148.c owns the original FS lock.


def source_compiler_flags(
    source: str, instruction_set: str, flags: Sequence[str], *, lto: bool = False
) -> list[str]:
    if instruction_set not in ("arm", "arm-thumb-v5tej"):
        raise ValueError("unsupported Runtime instruction-set profile")
    mixed = instruction_set == "arm-thumb-v5tej"
    thumb = mixed and source.endswith(".c") and source not in ARM_BOUNDARIES
    result = ["-mthumb" if thumb and flag == "-marm" else flag for flag in flags]
    if mixed and source.endswith(".c") and source in ARM_BOUNDARIES:
        result.append("-fno-optimize-sibling-calls")
    if lto and (source in ARM_BOUNDARIES or source in SHELL_SOURCES or not source.endswith(".c")):
        # Original-OS call and return adapters remain opaque machine-code
        # objects. LTO must not inline or fold them into Thumb callers. The
        # separately unloaded Shell keeps exact source-owned observation
        # points; current LTO made it larger, so gains are pursued in Core.
        result.append("-fno-lto")
    return result


def maintenance_resource_source(package: Path, version: int, revision: int = 19148) -> str:
    """Wrap one independently linked AXRT as opaque Shell rodata, never code."""
    metadata = parse(package.read_bytes())
    if (
        metadata["format"] != 1
        or metadata["module_version"] != version
        or metadata["firmware_revision"] != revision
    ):
        raise ValueError("maintenance resource identity")
    return f""".syntax unified
.arm
.section .text.ax_runtime_dispatch,"ax",%progbits
.balign 8
.global ax_runtime_dispatch
.type ax_runtime_dispatch,%function
ax_runtime_dispatch:
  b ax_shell_dispatch
.size ax_runtime_dispatch, .-ax_runtime_dispatch
  .word 0x31524d41, 32, 2, {version}
  .word ax_maintenance_package - ax_runtime_dispatch, {metadata["file_bytes"]}, {metadata["crc32"]}, 0
.section .ax_resources,"a",%progbits
.balign 8
.global ax_maintenance_package
.type ax_maintenance_package,%object
ax_maintenance_package:
  .incbin {json.dumps(str(package))}
.size ax_maintenance_package, .-ax_maintenance_package
.section .note.GNU-stack,"",%progbits
"""


def verify_shell_resource(elf: Path, shell: bytes, package: bytes) -> dict[str, int]:
    """Prove that dropping this exact linked tail changes only ABS32 BSS values."""
    from elftools.elf.elffile import ELFFile
    from elftools.elf.relocation import RelocationSection
    from elftools.elf.sections import SymbolTableSection

    metadata, resource = parse(shell), parse(package)
    branch, magic, size, abi, version, prefix, count, crc, reserved = struct.unpack_from(
        "<9I", shell, 64
    )
    image, bss = metadata["image_bytes"], metadata["bss_bytes"]
    if (
        metadata["entry_offset"]
        or branch & 0xFF000000 != 0xEA000000
        or (magic, size, abi, version, count, crc, reserved)
        != (0x31524D41, 32, 2, resource["module_version"], len(package), resource["crc32"], 0)
        or version != metadata["module_version"]
        or resource["firmware_revision"] != metadata["firmware_revision"]
        or prefix < 40
        or prefix % 8
        or prefix + count > image
        or image - prefix - count >= 8
        or shell[64 + prefix : 64 + prefix + count] != package
        or any(shell[64 + prefix + count : 64 + image])
    ):
        raise ValueError("private Shell resource directory/tail mismatch")
    displacement = (branch & 0xFFFFFF) * 4
    if displacement & 0x2000000:
        displacement -= 0x4000000
    if not 36 <= 8 + displacement <= prefix - 4:
        raise ValueError("Shell branch enters the resource or directory")
    for site in struct.unpack_from(f"<{metadata['reloc_count']}I", shell, 64 + image):
        target = struct.unpack_from("<I", shell, 64 + site)[0] & ~1
        if not 36 <= site <= prefix - 4 or prefix <= target < image:
            raise ValueError("Shell relocation reaches the resource or directory")
    with elf.open("rb") as source:
        linked = ELFFile(source)
        readonly = linked.get_section_by_name(".rodata")
        if readonly is None or int(readonly["sh_flags"]) & 1:
            raise ValueError("Shell resource must belong to immutable rodata")
        relative_directory = 0
        for section in linked.iter_sections():
            if not isinstance(section, RelocationSection):
                continue
            owner = linked.get_section(section["sh_info"])
            if not int(owner["sh_flags"]) & 2:
                continue
            symbols = linked.get_section(section["sh_link"])
            if not isinstance(symbols, SymbolTableSection):
                raise TypeError("Shell relocation symbol table missing")
            for relocation in section.iter_relocations():
                kind, site = int(relocation["r_info_type"]), int(relocation["r_offset"])
                symbol = symbols.get_symbol(relocation["r_info_sym"])
                target = int(symbol["st_value"]) & ~1
                if (
                    kind == 3
                    and site == 20
                    and symbol.name == "ax_maintenance_package"
                    and target == prefix
                ):
                    relative_directory += 1
                    continue  # Link-resolved integer offset; never an AXRT relocation/pointer.
                if site >= prefix or (prefix <= target < image) or (kind == 3 and target >= image):
                    raise ValueError("ELF relocation is incompatible with an omitted resource tail")
        if relative_directory != 1:
            raise ValueError("Shell directory lacks its unique link-resolved offset")
    return {
        "directory_abi": abi,
        "prefix_bytes": prefix,
        "resource_tail_offset": prefix,
        "resource_file_bytes": count,
        "omitted_tail_bytes": image - prefix,
        "original_bss_offset": image,
        "bss_bytes": bss,
        "resident_bss_offset": prefix,
        "resident_allocation_bytes": prefix + bss + 7,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/runtime")
    parser.add_argument("--dist", type=Path, default=ROOT / "dist/runtime")
    parser.add_argument("--revision", type=int, choices=(19148, 17818), default=19148)
    parser.add_argument("--model-only-native", action="store_true")
    parser.add_argument(
        "--version", type=lambda x: int(x, 0), default=project_versions(ROOT).runtime_module
    )
    parser.add_argument("--toolchain-prefix", default=os.getenv("CROSS_COMPILE", "arm-none-eabi-"))
    parser.add_argument(
        "--optimize-size",
        choices=("s", "z"),
        default="s",
        help="GCC size policy; z is an opt-in measured candidate, not OS acceptance",
    )
    parser.add_argument(
        "--lto",
        action="store_true",
        help="opt-in LTO for portable Core C units; original-OS adapters and Shell stay opaque",
    )
    parser.add_argument(
        "--experimental-hardware",
        action="store_true",
        help="enable read-only hardware observations; exact profile acceptance required",
    )
    parser.add_argument(
        "--experimental-home-input",
        action="store_true",
        help="opt-in exit-only original Home input; requires Bootstrap 1.6",
    )
    parser.add_argument(
        "--experimental-objects",
        action="store_true",
        help="enable development read-only original objects; acceptance required",
    )
    parser.add_argument(
        "--experimental-threads",
        action="store_true",
        help="enable development original-OS computation tasks; acceptance required",
    )
    parser.add_argument(
        "--experimental-services",
        action="store_true",
        help="enable development text/graphics services; original-OS acceptance required",
    )
    parser.add_argument(
        "--instruction-set",
        choices=("arm", "arm-thumb-v5tej"),
        default="arm",
        help="experimental mixed-code size profile; original-OS acceptance required",
    )
    parser.add_argument(
        "--split-shell",
        action="store_true",
        help="build an AXRT v2 Core/Shell pair; requires Bootstrap ABI 1.5",
    )
    parser.add_argument(
        "--split-maintenance",
        action="store_true",
        help="opt-in private USB/archive module stored inside the v2 Shell resource; "
        "requires --split-shell and original-OS phase acceptance",
    )
    parser.add_argument(
        "--experimental-memory-reserve",
        action="store_true",
        help="experimentally reject new allocations below seven original not-locked pages; "
        "not a general original-service memory guarantee",
    )
    args = parser.parse_args()
    if args.model_only_native and args.revision != 17818:
        parser.error("--model-only-native is confined to Rev17818")
    if args.split_maintenance and not args.split_shell:
        parser.error("--split-maintenance requires --split-shell")
    sources = [*SOURCES]
    if args.experimental_home_input:
        sources += ["runtime/src/home_input.c"]
    if args.split_shell:
        sources += [
            "runtime/src/module.c",
            "integration/shell_entry.c",
            "integration/migration_host.c",
            "integration/migration_imports.c",
        ]
    if args.split_maintenance:
        sources += [
            "runtime/src/module_resource.c",
            "integration/maintenance.c",
            "integration/maintenance_host.c",
            "integration/maintenance_entry.c",
        ]
    out, dist = args.out.resolve(), args.dist.resolve()
    out.mkdir(parents=True, exist_ok=True)
    dist.mkdir(parents=True, exist_ok=True)
    cc = shutil.which(args.toolchain_prefix + "gcc")
    if not cc:
        parser.error("ARM compiler missing; set CROSS_COMPILE or --toolchain-prefix")
    fetch_fatfs(ROOT / "external/fatfs")
    compiler_root = Path(cc).resolve().parents[1]
    newlib_include = compiler_root / "include/newlib"
    newlib_directory = compiler_root / "lib/arm-none-eabi/newlib"
    if args.instruction_set == "arm-thumb-v5tej":
        # The pinned Thumb multilib reduces bounded string/byte helpers while
        # retaining its tuned ARM strcmp. Firmware adapters remain opaque ARM
        # objects. Keep the ARM libgcc link selection: its measured image is
        # smaller than selecting the Thumb link-driver multilib wholesale.
        newlib_directory /= "thumb/nofp"
    newlib_library = newlib_directory / "libc.a"
    if not (newlib_include / "string.h").is_file() or not newlib_library.is_file():
        parser.error("Pinned newlib headers/library missing; run toolchain/install.py")
    flags = [
        "-mcpu=arm926ej-s",
        "-marm",
        "-mfloat-abi=soft",
        "-O" + args.optimize_size,
        "-g0",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-common",
        "-fno-pic",
        "-fno-pie",
        "-fno-ident",
        "-fno-stack-protector",
        "-fno-jump-tables",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-DASPEX_CATALOG=1",
        f"-DASPEX_STOCK_REVISION={args.revision}",
        "-include",
        str(ROOT / "services/include/stock_profile.h"),
        "-isystem",
        str(newlib_include),
    ]
    if args.model_only_native:
        flags += ["-DASPEX_STOCK_MODEL_NATIVE=1", "-DASPEX_STOCK_MODEL_ROLE=2"]
    if args.lto:
        flags.append("-flto")
    includes = [
        "integration",
        "runtime/include",
        "runtime/src",
        "services/include",
        "catalog/include",
        "bootstrap/include",
        "storage/include",
        "sdk/include",
        "migration/include",
        "storage",
        "external/fatfs",
    ]
    if args.experimental_services:
        flags.append("-DASPEX_EXPERIMENTAL_SERVICES=1")
    if args.experimental_threads:
        flags.append("-DASPEX_EXPERIMENTAL_THREADS=1")
    if args.experimental_objects:
        flags.append("-DASPEX_EXPERIMENTAL_OBJECTS=1")
    if args.experimental_hardware:
        flags.append("-DASPEX_EXPERIMENTAL_HARDWARE=1")
    if args.experimental_home_input:
        flags.append("-DASPEX_EXPERIMENTAL_HOME_INPUT=1")
    if args.experimental_memory_reserve:
        flags.append("-DASPEX_EXPERIMENTAL_MEMORY_RESERVE=1")
    if args.split_shell:
        flags.append("-DASPEX_SPLIT_SHELL=1")
    if args.split_maintenance:
        flags += ["-DASPEX_SPLIT_MAINTENANCE=1", f"-DASPEX_MAINTENANCE_VERSION={args.version}"]
    tracked = {
        *sources,
        f"firmware/profiles/rev{args.revision}.json",
        "integration/module.ld",
        "integration/build_runtime.py",
        "tools/axrt.py",
        "tools/arm_image.py",
        "tools/versions.py",
        "pyproject.toml",
        "storage/fatfs.lock.json",
        "storage/fetch_fatfs.py",
        "storage/src/msc_stack.h",
    }
    # Quoted includes also search each source's own directory, even when that
    # directory is absent from -I. Preserve those private headers for replay.
    for directory in {*includes, *(str(Path(source).parent) for source in sources)}:
        tracked.update(str(path.relative_to(ROOT)) for path in (ROOT / directory).glob("*.h"))
    source_hashes = {}
    for relative in sorted(tracked):
        data = (ROOT / relative).read_bytes()
        destination = out / "source-snapshot" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
        source_hashes[relative] = hashlib.sha256(data).hexdigest()
    commands: list[list[str]] = []
    with (out / "build.log").open("w") as log:

        def run(command: Sequence[str | Path]) -> str:
            argv = list(map(str, command))
            commands.append(argv)
            log.write("$ " + shlex.join(argv) + "\n")
            log.flush()
            result = subprocess.run(
                argv,
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                check=False,
            )
            log.write(result.stdout)
            log.flush()
            if result.returncode:
                raise RuntimeError(result.stdout)
            return result.stdout

        objects = {}
        for index, src in enumerate(sources):
            obj = out / f"{index}-{Path(src).stem}.o"
            # The default ARM profile retains its exact flags.
            source_flags = source_compiler_flags(src, args.instruction_set, flags, lto=args.lto)
            if args.split_shell and src in MIGRATION_SHELL_SOURCES:
                source_flags.append("-DASPEX_MIGRATION_MODULE=1")
            if args.split_maintenance and src in MAINTENANCE_SOURCES:
                source_flags.append("-DASPEX_MAINTENANCE_MODULE=1")
            run(
                [
                    cc,
                    *source_flags,
                    *(["-std=c11"] if src.endswith(".c") else []),
                    *["-I" + path for path in includes],
                    "-c",
                    src,
                    "-o",
                    obj,
                ]
            )
            objects[src] = obj
        elf = out / "aspex-runtime.elf"

        def link(image: Path, selected: Sequence[Path]) -> None:
            run(
                [
                    cc,
                    *flags,
                    "-nostdlib",
                    "-Wl,--emit-relocs,--build-id=none,--no-undefined,--gc-sections",
                    "-Wl,-T,integration/module.ld",
                    "-Wl,-Map," + str(image.with_suffix(".map")),
                    *selected,
                    "-L" + str(newlib_library.parent),
                    "-Wl,--start-group",
                    "-lc",
                    "-lgcc",
                    "-Wl,--end-group",
                    "-o",
                    image,
                ]
            )

        maintenance_report = None
        resource_object = None
        if args.split_maintenance:
            # Aggregate copies can become memcpy after LTO's symbol pass.
            # Keep this tiny compiler-support object visible to final codegen.
            maintenance_support = out / "maintenance-support.o"
            run(
                [
                    cc,
                    *source_compiler_flags("integration/support.c", args.instruction_set, flags),
                    "-fno-lto",
                    "-std=c11",
                    "-c",
                    "integration/support.c",
                    "-o",
                    maintenance_support,
                ]
            )
            transfer_object = out / "maintenance-usb-transfer.o"
            run(
                [
                    cc,
                    *source_compiler_flags(
                        "services/src/usb_transfer.c", args.instruction_set, flags, lto=args.lto
                    ),
                    "-DASPEX_MAINTENANCE_MODULE=1",
                    "-std=c11",
                    *["-I" + path for path in includes],
                    "-c",
                    "services/src/usb_transfer.c",
                    "-o",
                    transfer_object,
                ]
            )
            maintenance_elf = out / "aspex-maintenance.elf"
            link(
                maintenance_elf,
                [obj for source, obj in objects.items() if source in MAINTENANCE_SOURCES]
                + [transfer_object, maintenance_support],
            )
            maintenance_package = out / "aspex-maintenance.axrt"
            maintenance_report = pack(
                maintenance_elf,
                maintenance_package,
                args.version,
                instruction_set=args.instruction_set,
                revision=args.revision,
            )
            (out / "maintenance-symbols.txt").write_text(
                run([args.toolchain_prefix + "nm", "-n", maintenance_elf])
            )
            resource_source = out / "shell-resource.S"
            resource_source.write_text(
                maintenance_resource_source(maintenance_package, args.version, args.revision)
            )
            resource_object = out / "shell-resource.o"
            run(
                [
                    cc,
                    *source_compiler_flags(
                        "shell-resource.S", args.instruction_set, flags, lto=args.lto
                    ),
                    "-c",
                    resource_source,
                    "-o",
                    resource_object,
                ]
            )
        shell_data = None
        shell_resource = None
        if args.split_shell:
            shell_elf = out / "aspex-shell.elf"
            link(
                shell_elf,
                [
                    obj
                    for source, obj in objects.items()
                    if source in SHELL_SOURCES | MIGRATION_SHELL_SOURCES
                    or source in ("integration/support.c", "integration/shell_entry.c")
                ]
                + ([resource_object] if resource_object else []),
            )
            shell_package = out / "aspex-shell.axrt"
            pack(
                shell_elf,
                shell_package,
                args.version,
                instruction_set=args.instruction_set,
                revision=args.revision,
            )
            (out / "shell-symbols.txt").write_text(
                run([args.toolchain_prefix + "nm", "-n", shell_elf])
            )
            shell_data = shell_package.read_bytes()
            if args.split_maintenance:
                shell_resource = verify_shell_resource(
                    shell_elf, shell_data, (out / "aspex-maintenance.axrt").read_bytes()
                )
            link(
                elf,
                [
                    obj
                    for source, obj in objects.items()
                    if source not in SHELL_SOURCES | MIGRATION_SHELL_SOURCES
                    and source != "integration/shell_entry.c"
                    and not (args.split_maintenance and source in MAINTENANCE_SOURCES)
                ],
            )
        else:
            link(elf, list(objects.values()))
        (out / "symbols.txt").write_text(run([args.toolchain_prefix + "nm", "-n", elf]))
        report: dict[str, object] = dict(
            pack(
                elf,
                dist / "aspex-runtime.axrt",
                args.version,
                instruction_set=args.instruction_set,
                shell=shell_data,
                revision=args.revision,
            )
        )
        if any(
            hashlib.sha256((ROOT / path).read_bytes()).hexdigest() != expected
            for path, expected in source_hashes.items()
        ):
            raise RuntimeError(
                "Runtime source changed during compilation; rebuild from a stable checkout"
            )
        report.update(
            schema="aspex.runtime.module-build.v1",
            firmware_profile_sha256=source_hashes[f"firmware/profiles/rev{args.revision}.json"],
            compiler=run([cc, "--version"]).splitlines()[0],
            compiler_sha256=hashlib.sha256(Path(cc).read_bytes()).hexdigest(),
            newlib_archive_sha256=hashlib.sha256(newlib_library.read_bytes()).hexdigest(),
            newlib_instruction_set=(
                "thumb" if args.instruction_set == "arm-thumb-v5tej" else "arm"
            ),
            elf_sha256=hashlib.sha256(elf.read_bytes()).hexdigest(),
            applications_linked=[],
            commands=commands,
            sources=source_hashes,
            source_snapshot="source-snapshot",
            experimental_system_services=args.experimental_services,
            experimental_threads=args.experimental_threads,
            experimental_objects=args.experimental_objects,
            experimental_hardware=args.experimental_hardware,
            experimental_home_input=args.experimental_home_input,
            instruction_set=args.instruction_set,
            optimization="-O" + args.optimize_size,
            lto=args.lto,
            lto_excluded_sources=(
                sorted(ARM_BOUNDARIES | SHELL_SOURCES | {s for s in sources if s.endswith(".S")})
                if args.lto
                else []
            ),
            split_shell=args.split_shell,
            split_maintenance=args.split_maintenance,
            maintenance=maintenance_report,
            shell_resource=shell_resource,
            maintenance_elf_sha256=(
                hashlib.sha256((out / "aspex-maintenance.elf").read_bytes()).hexdigest()
                if args.split_maintenance
                else None
            ),
            migration_in_shell=args.split_shell,
            migration_host_abi=1 if args.split_shell else None,
            shell_elf_sha256=(
                hashlib.sha256((out / "aspex-shell.elf").read_bytes()).hexdigest()
                if args.split_shell
                else None
            ),
            arm_boundary_sources=sorted(ARM_BOUNDARIES),
            experimental_memory_reserve_pages=2 if args.experimental_memory_reserve else 0,
        )
        if args.model_only_native:
            report["native_admission"] = "ordinary-model-only"
            report["physical_device_admission"] = False
        (out / "build.json").write_text(json.dumps(report, indent=2) + "\n")
        print(
            json.dumps(
                {
                    key: report[key]
                    for key in ("module_version", "file_bytes", "sha256", "applications_linked")
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
