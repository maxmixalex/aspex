#!/usr/bin/env python3
"""Build the permanent Bootstrap and optional immutable recovery AXRT."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from catalog.tools.build_hooks import catalog_build_hooks
from firmware.compatibility import load_profile, profile_path
from firmware.layout import image_layout

ROOT = Path(__file__).resolve().parents[1]


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build(
    out: Path,
    recovery_runtime: Path | None = None,
    *,
    experimental_home_input: bool = False,
    revision: int = 19148,
) -> None:
    binding = image_layout(revision)
    profile = load_profile(revision)
    out.mkdir(parents=True, exist_ok=False)
    sources = [
        "integration/entry.S",
        "bootstrap/src/call.S",
        "bootstrap/src/gateway.c",
        "bootstrap/src/runtime.c",
        "bootstrap/src/recovery.c",
        "bootstrap/src/maintenance.c",
        "bootstrap/src/sha256.c",
        "bootstrap/src/startup.S",
        "catalog/src/platform_entry.c",
        "catalog/src/shortcut.c",
        "integration/stock_memory.c",
        "integration/stock_storage.c",
        "integration/stock_value.c",
        "integration/support.c",
        "catalog/src/shim_class.c",
        "catalog/src/shim_ui.c",
        "catalog/src/shim_transfer.S",
    ]
    if experimental_home_input:
        sources += ["bootstrap/src/home_input.c", "bootstrap/src/home_input19148.c"]
    tracked = [
        *sources,
        "bootstrap/include/aspex_boot.h",
        "bootstrap/include/ax_sha256.h",
        "bootstrap/src/internal.h",
        "bootstrap/build.py",
        "integration/layout.ld",
        "integration/stock_memory.h",
        "integration/stock_storage.h",
        "integration/stock_value.h",
        "services/include/aspex.h",
        "services/include/stock19148_profile.h",
        "services/include/stock_profile.h",
        "firmware/layout.py",
        "firmware/compatibility.py",
        f"firmware/profiles/rev{revision}.json",
        "catalog/include/ax_catalog.h",
        "catalog/tools/build_hooks.py",
        "sdk/include/aspex_text.h",
    ]
    if revision == 17818:
        tracked.append("services/include/stock17818_profile.h")
    if experimental_home_input:
        tracked.append("bootstrap/src/home_input.h")
    for rel in tracked:
        dest = out / "source-snapshot" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest)
    commands: list[list[str]] = []

    def run(args: list[str]) -> str:
        commands.append(args)
        p = subprocess.run(
            args, cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False
        )
        with (out / "build.log").open("a") as f:
            f.write("$ " + " ".join(args) + "\n" + p.stdout)
        if p.returncode:
            raise RuntimeError(p.stdout)
        return p.stdout

    flags = [
        "-mcpu=arm926ej-s",
        "-mthumb",
        "-mthumb-interwork",
        "-mfloat-abi=soft",
        "-Os",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-pic",
        "-fno-stack-protector",
        "-fno-common",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-fno-jump-tables",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wall",
        "-Wextra",
        "-Werror",
        f"-DASPEX_STOCK_REVISION={revision}",
        "-include",
        "stock_profile.h",
    ]
    if experimental_home_input:
        flags.append("-DASPEX_EXPERIMENTAL_HOME_INPUT=1")
    includes = [
        "bootstrap/include",
        "bootstrap/src",
        "catalog/include",
        "services/include",
        "integration",
        "sdk/include",
    ]
    objects = []
    for i, source in enumerate(sources):
        obj = out / (str(i) + "-" + Path(source).stem + ".o")
        objects.append(str(obj))
        run(
            [
                "arm-none-eabi-gcc",
                *flags,
                *(
                    ["-marm", "-fno-optimize-sibling-calls"]
                    if source == "bootstrap/src/home_input19148.c"
                    else []
                ),
                *(["-std=c11"] if source.endswith(".c") else []),
                *["-I" + x for x in includes],
                "-c",
                source,
                "-o",
                str(obj),
            ]
        )
    recovery_bytes = b""
    if recovery_runtime is not None:
        from tools.axrt import parse

        recovery_bytes = recovery_runtime.read_bytes()
        recovery_header = parse(recovery_bytes)
        if int(recovery_header["module_version"]) < 0x30000:
            raise ValueError("Recovery Runtime must support the 3.0 environment")
    recovery_copy = out / "recovery-runtime.axrt"
    recovery_copy.write_bytes(recovery_bytes)
    assembly = out / "recovery-runtime.S"
    assembly.write_text(
        '.section .rodata.ax_boot_recovery,"a",%progbits\n.balign 4\n'
        ".global ax_boot_recovery_start, ax_boot_recovery_end\nax_boot_recovery_start:\n"
        + (".incbin " + json.dumps(str(recovery_copy)) + "\n" if recovery_bytes else "")
        + 'ax_boot_recovery_end:\n.section .note.GNU-stack,"",%progbits\n'
    )
    recovery_object = out / "recovery-runtime.o"
    run(
        [
            "arm-none-eabi-gcc",
            *flags,
            "-Iservices/include",
            "-c",
            str(assembly),
            "-o",
            str(recovery_object),
        ]
    )
    objects.append(str(recovery_object))
    elf, binary = out / "addon.elf", out / "addon.bin"
    run(
        [
            "arm-none-eabi-gcc",
            *flags,
            "-nostdlib",
            "-Wl,--build-id=none",
            "-Wl,-T,integration/layout.ld",
            f"-Wl,--defsym,ASPEX_ADDON_ADDRESS={binding.addon_address:#x}",
            "-Wl,-Map," + str(out / "addon.map"),
            *objects,
            "-o",
            str(elf),
        ]
    )
    run(["arm-none-eabi-objcopy", "-O", "binary", str(elf), str(binary)])
    nm = run(["arm-none-eabi-nm", "-n", str(elf)])
    (out / "symbols.txt").write_text(nm)
    symbols = {}
    for line in nm.splitlines():
        fields = line.split()
        if len(fields) == 3:
            symbols[fields[2]] = int(fields[0], 16)
    with elf.open("rb") as f:
        image = ELFFile(f)
        assert image.header["e_entry"] == binding.addon_address
        for section in image.iter_sections():
            assert not (section["sh_flags"] & 2 and section["sh_flags"] & 1 and section["sh_size"])
            assert section["sh_type"] not in ("SHT_REL", "SHT_RELA") or not section["sh_size"]
    receipt = {
        "schema": "aspex.bootstrap.build.v1",
        "sources": {p: digest(ROOT / p) for p in tracked},
        "commands": commands,
        "symbols": symbols,
        "entry_points": {
            p: symbols[p]
            for p in ("aspex_identifier_entry", "aspex_rebind_entry", "aspex_command_entry")
        },
        "stock_patches": catalog_build_hooks(symbols, revision=revision),
        "binary_bytes": binary.stat().st_size,
        "binary_sha256": digest(binary),
        "elf_sha256": digest(elf),
        "applications_linked": [],
        "runtime_linked": False,
        "recovery_runtime": {
            "bytes": len(recovery_bytes),
            "sha256": hashlib.sha256(recovery_bytes).hexdigest(),
            "immutable": True,
        },
        "abi": {
            "major": 1,
            "minor": 6 if experimental_home_input else 5,
            "bytes": 48 if experimental_home_input else 44,
        },
        "experimental_home_input": experimental_home_input,
        "minimum_runtime": 0x30000,
        "mutable_storage": "caller stack and original owned heap",
        "original_firmware_sha256": profile["original_sb_sha256"],
        "stock_revision": revision,
        "compatibility_profile_sha256": digest(profile_path(revision)),
    }
    (out / "build.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(
        json.dumps(
            {
                k: receipt[k]
                for k in ("binary_bytes", "binary_sha256", "elf_sha256", "runtime_linked")
            }
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--recovery-runtime", type=Path)
    p.add_argument("--experimental-home-input", action="store_true")
    p.add_argument("--revision", type=int, choices=(19148, 17818), default=19148)
    args = p.parse_args()
    build(
        args.out.resolve(),
        args.recovery_runtime,
        experimental_home_input=args.experimental_home_input,
        revision=args.revision,
    )
