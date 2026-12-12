#!/usr/bin/env python3
"""Build a freestanding executable phase and trusted supervisor identity header."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sdk.build_libraries import FLAGS
from tools.axrt import FIRMWARE_REVISIONS, pack


def build(
    output: Path,
    name: str,
    sources: list[Path],
    *,
    version: int,
    prefix: str = "arm-none-eabi-",
    includes: list[Path] | None = None,
    revision: int = 19148,
) -> dict[str, object]:
    """Link ARM code with no unresolved imports; the application defines its ABI."""
    if revision not in FIRMWARE_REVISIONS:
        raise ValueError("unsupported phase firmware revision")
    if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or not 0 < version <= 0xFFFFFFFF:
        raise ValueError(
            "phase name must be a lowercase C identifier; version must be a positive u32"
        )
    sources = [source.resolve(strict=True) for source in sources]
    if (
        not sources
        or len(set(sources)) != len(sources)
        or any(source.suffix != ".c" for source in sources)
    ):
        raise ValueError("select distinct C sources; this builder supplies the ARM entry profile")
    compiler = shutil.which(prefix + "gcc")
    if not compiler:
        raise ValueError("ARM GCC is required")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    includes = [path.resolve(strict=True) for path in includes or []]
    tracked = {
        *sources,
        Path(__file__),
        ROOT / "sdk/overlay.ld",
        ROOT / "tools/axrt.py",
        ROOT / "tools/arm_image.py",
        ROOT / "sdk/build_libraries.py",
    }
    for directory in {
        *includes,
        *(source.parent for source in sources),
        ROOT / "sdk/include",
        ROOT / "services/include",
    }:
        tracked.update(directory.glob("*.h"))
    hashes = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(tracked)}
    commands: list[list[str]] = []
    environment = dict(os.environ, LC_ALL="C", SOURCE_DATE_EPOCH="1796428800")
    report: dict[str, object] = {
        "schema": "aspex.sdk.overlay-build.v1",
        "status": "building",
        "name": name,
        "firmware_revision": revision,
        "commands": commands,
        "source_sha256": hashes,
        "original_os_execution": False,
        "physical_device_acceptance": False,
    }
    receipt = output / (name + "-build.json")

    def save() -> None:
        receipt.write_text(json.dumps(report, indent=2) + "\n")

    save()
    try:
        with (output / (name + "-build.log")).open("w") as log:

            def run(command: list[str | Path]) -> str:
                argv = [str(value) for value in command]
                commands.append(argv)
                log.write(repr(argv) + "\n")
                log.flush()
                result = subprocess.run(
                    argv, cwd=ROOT, env=environment, capture_output=True, text=True, check=False
                )
                log.write(result.stdout + result.stderr)
                log.flush()
                if result.returncode:
                    raise RuntimeError(result.stdout + result.stderr)
                return result.stdout

            # A phase containing only string constants would otherwise inherit
            # SHF_MERGE/SHF_STRINGS on .rodata. Keep the strict AXRT section
            # contract, rather than weakening its image validation.
            flags = [
                *FLAGS,
                f"-DASPEX_STOCK_REVISION={revision}",
                "-fno-merge-constants",
                *["-I" + str(path) for path in includes],
            ]
            objects = []
            for index, source in enumerate(sources):
                obj = output / f"{name}-{index}.o"
                run([compiler, *flags, "-c", source, "-o", obj])
                objects.append(obj)
            elf, resource = output / (name + ".elf"), output / (name + ".axrt")
            run(
                [
                    compiler,
                    *flags,
                    "-nostdlib",
                    "-Wl,--emit-relocs,--build-id=none,--no-undefined,--gc-sections",
                    "-Wl,--target1-abs,-z,max-page-size=4",
                    "-Wl,-T,sdk/overlay.ld",
                    "-Wl,-Map," + str(output / (name + ".map")),
                    *objects,
                    "-lgcc",
                    "-o",
                    elf,
                ]
            )
            metadata = pack(elf, resource, version, revision=revision)
            header = output / (name + "_identity.h")
            macro = "ASPEX_PHASE_" + name.upper() + "_IDENTITY_H"
            header.write_text(
                "/* Generated from the trusted build; never from a runtime input file. */\n"
                f'#ifndef {macro}\n#define {macro}\n#include "ax_overlay.h"\n'
                f"static const struct ax_overlay_identity {name}_identity = "
                f"{{{metadata['module_version']}u, {metadata['file_bytes']}u, {metadata['crc32']}u}};\n"
                "#endif\n"
            )
            if any(
                hashlib.sha256(path.read_bytes()).hexdigest() != hashes[str(path)]
                for path in tracked
            ):
                raise RuntimeError("phase sources changed during the build")
            report.update(
                status="built",
                phase=metadata,
                compiler=run([compiler, "--version"]).splitlines()[0],
                compiler_sha256=hashlib.sha256(Path(compiler).read_bytes()).hexdigest(),
                elf_sha256=hashlib.sha256(elf.read_bytes()).hexdigest(),
                identity_header=header.name,
                identity_header_sha256=hashlib.sha256(header.read_bytes()).hexdigest(),
                allocation_bytes=metadata["image_bytes"] + metadata["bss_bytes"] + 7,
            )
        save()
        return report
    except Exception as error:
        report.update(status="failed", error=str(error))
        save()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--version", type=lambda value: int(value, 0), required=True)
    parser.add_argument("--revision", type=int, choices=FIRMWARE_REVISIONS, default=19148)
    parser.add_argument("--include", type=Path, action="append")
    parser.add_argument("--toolchain-prefix", default=os.getenv("CROSS_COMPILE", "arm-none-eabi-"))
    args = parser.parse_args()
    report = build(
        args.out,
        args.name,
        args.source,
        version=args.version,
        prefix=args.toolchain_prefix,
        includes=args.include,
        revision=args.revision,
    )
    print(json.dumps({key: report[key] for key in ("status", "phase", "allocation_bytes")}))


if __name__ == "__main__":
    main()
