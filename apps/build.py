#!/usr/bin/env python3
"""Build independent Aspex ARM applications. No firmware/Core is linked here."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from catalog.tools.hpapp import package as app_distribution
from runtime.tools.axf import pack_elf, parse
from runtime.tools.icons import icon_source
from tools.json_data import bool_value, list_value, load_object, object_value, str_value

ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=ROOT / "build/apps")
    p.add_argument("--dist", type=Path, default=ROOT / "dist/apps")
    p.add_argument("--manifest", type=Path, default=ROOT / "apps/manifest.json")
    p.add_argument("--toolchain-prefix", default=os.getenv("CROSS_COMPILE", "arm-none-eabi-"))
    p.add_argument(
        "--newlib-dir", type=Path, help="directory containing target libc.a (for standard_c apps)"
    )
    p.add_argument(
        "--newlib-include",
        type=Path,
        help="target newlib headers, if the compiler does not find them",
    )
    args = p.parse_args()
    out, dist = args.out.resolve(), args.dist.resolve()
    out.mkdir(parents=True, exist_ok=True)
    dist.mkdir(parents=True, exist_ok=True)
    compiler = shutil.which(args.toolchain_prefix + "gcc")
    if not compiler:
        p.error(
            "ARM toolchain unavailable; add its bin directory to PATH or set --toolchain-prefix"
        )
    compiler_root = Path(compiler).resolve().parents[1]
    newlib_dir = args.newlib_dir or compiler_root / "lib/arm-none-eabi/newlib"
    newlib_include = args.newlib_include or compiler_root / "include/newlib"
    manifest_path = args.manifest.resolve()
    manifest = load_object(manifest_path)
    commands: list[list[str]] = []
    records: list[dict[str, object]] = []
    source_paths = {
        Path(__file__).resolve(),
        manifest_path,
        ROOT / "apps/app.ld",
        ROOT / "apps/src/common.h",
        ROOT / "services/include/aspex.h",
        ROOT / "runtime/tools/axf.py",
        ROOT / "runtime/tools/icons.py",
        ROOT / "catalog/tools/hpapp.py",
        ROOT / "aspex_manager/app_transfer.py",
        ROOT / "aspex_manager/protocol.py",
        ROOT / "tools/arm_image.py",
    }
    source_paths.update((ROOT / "sdk/include").glob("*.h"))
    flags = [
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
        "-fno-ident",
        "-fstack-usage",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-Iservices/include",
        "-Iapps/src",
        "-Isdk/include",
    ]
    environment = dict(
        os.environ, LC_ALL="C", SOURCE_DATE_EPOCH="1796428800", PYTHONDONTWRITEBYTECODE="1"
    )
    with (out / "compile.log").open("w") as log:

        def run(command: Sequence[str | Path]) -> str:
            argv = list(map(str, command))
            commands.append(argv)
            log.write("$ " + shlex.join(argv) + "\n")
            done = subprocess.run(
                argv,
                cwd=ROOT,
                env=environment,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )
            log.write(done.stdout)
            log.flush()
            if done.returncode:
                raise RuntimeError(
                    str(done.returncode) + ": " + shlex.join(argv) + "\n" + done.stdout
                )
            return done.stdout

        version = run([compiler, "--version"]).splitlines()[0]
        for entry in list_value(manifest["apps"], "apps"):
            row = object_value(entry, "application manifest")
            name = str_value(row["artifact"], "artifact")
            # Manifest paths are relative to the manifest, so users may build
            # applications from another directory with the same SDK.
            sources = [
                (manifest_path.parent / str_value(item, "source")).resolve()
                for item in list_value(row.get("sources", [row.get("source")]), "sources")
            ]
            standard_c = bool_value(row.get("standard_c", False), "standard_c")
            extra_flags, libraries = [], []
            linker_script = ROOT / "apps/app.ld"
            if standard_c:
                library = newlib_dir / "libc.a"
                if not library.is_file():
                    located = Path(
                        run(
                            [
                                compiler,
                                "-mcpu=arm926ej-s",
                                "-marm",
                                "-mfloat-abi=soft",
                                "-print-file-name=libc.a",
                            ]
                        ).strip()
                    )
                    if located.is_file():
                        library = located
                    else:
                        raise ValueError(
                            "Target newlib libc.a unavailable; run toolchain/install.py or pass --newlib-dir"
                        )
                if newlib_include.is_dir():
                    extra_flags += ["-isystem", str(newlib_include)]
                linker_script = ROOT / "sdk/app.ld"
                source_paths.add(linker_script)
                sources.append(ROOT / "sdk/src/newlib_port.c")
                source_paths.add(ROOT / "sdk/include/aspex_sdk.h")
                libraries = [
                    "-L" + str(library.parent),
                    "-Wl,--start-group",
                    "-lc",
                    "-lgcc",
                    "-Wl,--end-group",
                ]
            source_paths.update(sources)
            objects = [
                out / (name + ("" if i == 0 else "-" + str(i)) + ".o") for i in range(len(sources))
            ]
            elf = out / (name + ".elf")
            for source, obj in zip(sources, objects, strict=True):
                run([compiler, *flags, *extra_flags, "-c", source, "-o", obj])
            run(
                [
                    compiler,
                    "-mcpu=arm926ej-s",
                    "-marm",
                    "-mfloat-abi=soft",
                    "-nostdlib",
                    "-Wl,--emit-relocs,--build-id=none,--no-undefined,--fatal-warnings,-z,max-page-size=4",
                    *(["-Wl,--gc-sections,--target1-abs"] if standard_c else []),
                    "-Wl,-T," + str(linker_script),
                    "-Wl,-Map," + str(out / (name + ".map")),
                    *objects,
                    *libraries,
                    "-o",
                    elf,
                ]
            )
            package_manifest = {"abi": manifest["abi"], "min_core": manifest["min_core"], **row}
            if "icon" in row:
                source_icon = icon_source(row["icon"], manifest_path.parent)
                if source_icon is not None:
                    source_paths.add(source_icon)
            record = pack_elf(
                elf, dist / (name + ".axf"), package_manifest, base_dir=manifest_path.parent
            )
            axf = (dist / (name + ".axf")).read_bytes()
            application = parse(axf)
            if application.metadata["entry_kind"] == 1:
                distribution = app_distribution(axf)
                complete = dist / (name + ".axapp")
                complete.write_bytes(distribution.item.message)
                record["distribution"] = {
                    "file": complete.name,
                    "format": "original-f7-app",
                    "sha256": digest(complete),
                    "file_bytes": complete.stat().st_size,
                    "workspace_name": distribution.item.name,
                }
            record.update(
                artifact=name,
                sources=[os.path.relpath(source, manifest_path.parent) for source in sources],
                source_sha256={os.path.relpath(source, ROOT): digest(source) for source in sources},
                object_sha256={obj.name: digest(obj) for obj in objects},
                core_link_inputs=[],
                standard_c=standard_c,
            )
            if standard_c:
                record["newlib_archive_sha256"] = digest(library)
                record["newlib_archive"] = library.name
                gcc_library = Path(
                    run(
                        [
                            compiler,
                            "-mcpu=arm926ej-s",
                            "-marm",
                            "-mfloat-abi=soft",
                            "-print-libgcc-file-name",
                        ]
                    ).strip()
                )
                record["libgcc_archive_sha256"] = digest(gcc_library)
                selected: dict[str, set[str]] = {}
                map_head = (
                    (out / (name + ".map")).read_text().split("Discarded input sections", 1)[0]
                )
                for archive, member in re.findall(r"([^\s()]+\.a)\(([^)]+)\)", map_head):
                    selected.setdefault(Path(archive).name, set()).add(member)
                record["selected_archive_members"] = {
                    key: sorted(values) for key, values in selected.items()
                }
            records.append(record)
            for tool, suffix, options in (
                ("readelf", ".readelf.txt", ["-h", "-A", "-S", "-r", "-s"]),
                ("objdump", ".disasm.txt", ["-d", "-r"]),
                ("size", ".size.txt", ["-A"]),
            ):
                (out / (name + suffix)).write_text(
                    run([args.toolchain_prefix + tool, *options, elf])
                )
    report = {
        "scope": "independent ARM applications for modified Rev19148 stock OS",
        "arm_execution_in_this_build": False,
        "compiler": version,
        "compiler_sha256": digest(Path(compiler)),
        "core_link_inputs": [],
        "source_sha256": {
            os.path.relpath(path, ROOT): digest(path) for path in sorted(source_paths)
        },
        "commands": commands,
        "applications": records,
    }
    (out / "build-report.json").write_text(json.dumps(report, indent=2) + "\n")
    (dist / "manifest.json").write_text(json.dumps(records, indent=2) + "\n")
    print(
        json.dumps(
            {
                "built": [record["artifact"] for record in records],
                "report": str(out / "build-report.json"),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
