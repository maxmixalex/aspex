#!/usr/bin/env python3
"""Build the permanent Rev19148 bootstrap; external Runtime is not linked."""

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

ROOT = Path(__file__).resolve().parents[1]


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=False)
    sources = [
        "integration/entry.S",
        "bootstrap/src/call.S",
        "bootstrap/src/gateway.c",
        "bootstrap/src/runtime.c",
        "integration/stock_memory.c",
        "integration/stock_storage.c",
        "integration/stock_value.c",
        "integration/support.c",
        "catalog/src/shim_class.c",
        "catalog/src/shim_ui.c",
        "catalog/src/shim_transfer.c",
        "catalog/src/shim_transfer.S",
    ]
    tracked = [
        *sources,
        "bootstrap/include/aspex_boot.h",
        "bootstrap/src/internal.h",
        "bootstrap/build.py",
        "integration/layout.ld",
        "integration/stock_memory.h",
        "integration/stock_storage.h",
        "integration/stock_value.h",
        "services/include/aspex.h",
        "services/include/stock19148_profile.h",
        "catalog/include/ax_catalog.h",
        "catalog/tools/build_hooks.py",
    ]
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
    ]
    includes = [
        "bootstrap/include",
        "bootstrap/src",
        "catalog/include",
        "services/include",
        "integration",
    ]
    objects = []
    for i, source in enumerate(sources):
        obj = out / (str(i) + "-" + Path(source).stem + ".o")
        objects.append(str(obj))
        run(
            [
                "arm-none-eabi-gcc",
                *flags,
                *(["-std=c11"] if source.endswith(".c") else []),
                *["-I" + x for x in includes],
                "-c",
                source,
                "-o",
                str(obj),
            ]
        )
    elf, binary = out / "addon.elf", out / "addon.bin"
    run(
        [
            "arm-none-eabi-gcc",
            *flags,
            "-nostdlib",
            "-Wl,--build-id=none",
            "-Wl,-T,integration/layout.ld",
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
        assert image.header["e_entry"] == 0x6B85B0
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
        "stock_patches": catalog_build_hooks(symbols),
        "binary_bytes": binary.stat().st_size,
        "binary_sha256": digest(binary),
        "elf_sha256": digest(elf),
        "applications_linked": [],
        "runtime_linked": False,
        "abi": {"major": 1, "minor": 2, "bytes": 32},
        "minimum_runtime": 0x20200,
        "mutable_storage": "caller stack and original owned heap",
        "original_firmware_sha256": "1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5",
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
    build(p.parse_args().out.resolve())
