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
from runtime.tools.axf import pack_elf
from runtime.tools.icons import icon_source
from sdk import newlib_workers_profile
from sdk.build_libraries import build as build_libraries
from sdk.build_libraries import requested as requested_libraries
from sdk.build_libraries import source_files as library_sources
from sdk.cpp_profile import CXX_SUFFIXES
from sdk.cpp_profile import audit as audit_cpp
from sdk.cpp_profile import load as load_cpp
from sdk.cpp_profile import requested as requested_cpp
from tools.json_data import bool_value, list_value, load_object, object_value, str_value

ROOT = Path(__file__).resolve().parents[1]


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=ROOT / "build/apps")
    p.add_argument("--dist", type=Path, default=ROOT / "dist/apps")
    p.add_argument(
        "--include-test-fixtures",
        action="store_true",
        help="also build legacy numeric/ownership fixtures used by loader tests",
    )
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
    p.add_argument(
        "--cpp-dir",
        type=Path,
        default=ROOT / ".cache/cpp-sysroot",
        help="private pinned C++ headers/default nano multilib (opt-in C++ profile only)",
    )
    p.add_argument("--newlib-threads-dir", type=Path, help="verified optional dynamic-newlib build")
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
    app_rows = [
        object_value(entry, "application manifest")
        for entry in list_value(manifest["apps"], "apps")
    ]
    selected_libraries = sorted(
        {
            name
            for row in app_rows
            if not bool_value(row.get("test_only", False), "test_only")
            or args.include_test_fixtures
            for name in requested_libraries(row.get("sdk_libraries", []))
        }
    )
    for row in app_rows:
        if bool_value(row.get("test_only", False), "test_only") and not args.include_test_fixtures:
            continue
        names = requested_libraries(row.get("sdk_libraries", []))
        if set(names) & {"softgfx", "mathui", "paged"} and not bool_value(
            row.get("standard_c", False), "standard_c"
        ):
            raise ValueError("softgfx, mathui and paged require the standard_c newlib profile")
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
        ROOT / "tools/arm_image.py",
    }
    source_paths.update(
        path for path in (ROOT / "sdk/include").iterdir() if path.suffix in {".h", ".hpp"}
    )
    source_paths.add(ROOT / "sdk/build_libraries.py")
    source_paths.add(ROOT / "sdk/cpp_profile.py")
    source_paths.update(ROOT / name for name in library_sources(selected_libraries))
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
        optional_archives: dict[str, object] = {}
        if selected_libraries:
            library_report = build_libraries(
                out / "sdk-libraries",
                selected_libraries,
                prefix=compiler.removesuffix("gcc"),
                newlib_include=newlib_include,
            )
            optional_archives = object_value(library_report["libraries"])
            commands.extend(
                [str_value(part) for part in list_value(command)]
                for command in list_value(library_report["commands"])
            )
        for row in app_rows:
            test_only = bool_value(row.get("test_only", False), "test_only")
            if test_only and not args.include_test_fixtures:
                continue
            name = str_value(row["artifact"], "artifact")
            # Manifest paths are relative to the manifest, so users may build
            # applications from another directory with the same SDK.
            sources = [
                (manifest_path.parent / str_value(item, "source")).resolve()
                for item in list_value(row.get("sources", [row.get("source")]), "sources")
            ]
            standard_c = bool_value(row.get("standard_c", False), "standard_c")
            cxx_enabled = requested_cpp(row.get("cxx_profile"), sources, standard_c)
            cxx_profile = None
            worker_memory = newlib_workers_profile.requested(
                row, standard_c=standard_c, cxx=cxx_enabled
            )
            worker_profile = (
                newlib_workers_profile.load(args.newlib_threads_dir, Path(compiler), worker_memory)
                if worker_memory is not None
                else None
            )
            sdk_names = requested_libraries(row.get("sdk_libraries", []))
            archive_records = optional_archives
            archive_directory = out / "sdk-libraries"
            if worker_profile and sdk_names:
                # A library containing a libc macro must select the same
                # dynamic context as the application. Never reuse the default
                # foreground archive for an opt-in worker build.
                archive_directory = out / (name + "-sdk-libraries")
                worker_libraries = build_libraries(
                    archive_directory,
                    sdk_names,
                    prefix=compiler.removesuffix("gcc"),
                    newlib_include=worker_profile.include,
                    context_flags=worker_profile.flags,
                )
                archive_records = object_value(worker_libraries["libraries"])
                commands.extend(
                    [str_value(part) for part in list_value(command)]
                    for command in list_value(worker_libraries["commands"])
                )
            sdk_archives = [
                archive_directory / str_value(object_value(archive_records[name])["archive"])
                for name in sdk_names
            ]
            extra_flags, libraries = [], []
            linker_script = ROOT / "apps/app.ld"
            if standard_c:
                library = worker_profile.library if worker_profile else newlib_dir / "libc.a"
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
                selected_include = worker_profile.include if worker_profile else newlib_include
                if selected_include.is_dir():
                    extra_flags += ["-isystem", str(selected_include)]
                linker_script = ROOT / "sdk/app.ld"
                source_paths.add(linker_script)
                sources.append(ROOT / "sdk/src/newlib_port.c")
                source_paths.add(ROOT / "sdk/include/aspex_sdk.h")
                libraries = [
                    "-L" + str(library.parent),
                    "-Wl,--start-group",
                    "-lc",
                    *(["-lm"] if worker_profile else []),
                    "-lgcc",
                    "-Wl,--end-group",
                ]
                if worker_profile:
                    extra_flags += worker_profile.flags
                    sources += [ROOT / source for source in newlib_workers_profile.SOURCES]
                    source_paths.update(ROOT / source for source in newlib_workers_profile.INPUTS)
                if cxx_enabled:
                    cxx_profile = load_cpp(args.cpp_dir, Path(compiler), library, run)
                    sources.append(ROOT / "sdk/src/cpp_port.cpp")
                    source_paths.update(
                        {
                            ROOT / "sdk/cpp_profile.py",
                            ROOT / "toolchain/cpp-packages.json",
                            ROOT / "sdk/include/aspex_cpp.hpp",
                        }
                    )
                    libraries[2:2] = list(map(str, cxx_profile.archives))
            source_paths.update(sources)
            # Quoted local includes are part of the application source identity,
            # including diagnostics and C++ application-owned headers.
            for source in sources:
                source_paths.update(
                    path
                    for path in source.parent.iterdir()
                    if path.is_file() and path.suffix in {".h", ".hpp"}
                )
            objects = [
                out / (name + ("" if i == 0 else "-" + str(i)) + ".o") for i in range(len(sources))
            ]
            elf = out / (name + ".elf")
            for source, obj in zip(sources, objects, strict=True):
                if source.suffix in CXX_SUFFIXES:
                    if cxx_profile is None:
                        raise ValueError("Internal missing C++ profile")
                    cxx_flags = [
                        flag for flag in flags if flag not in ("-std=c11", "-ffreestanding")
                    ]
                    run(
                        [
                            cxx_profile.compiler,
                            *cxx_flags,
                            *cxx_profile.flags,
                            *extra_flags,
                            "-c",
                            source,
                            "-o",
                            obj,
                        ]
                    )
                else:
                    run([compiler, *flags, *extra_flags, "-c", source, "-o", obj])
                if cxx_enabled:
                    audit_cpp(obj, linked=False)
                if worker_profile:
                    newlib_workers_profile.audit(obj, linked=False)
            run(
                [
                    compiler,
                    "-mcpu=arm926ej-s",
                    "-marm",
                    "-mfloat-abi=soft",
                    "-nostdlib",
                    "-Wl,--emit-relocs,--build-id=none,--no-undefined,--fatal-warnings,-z,max-page-size=4",
                    *(["-Wl,--gc-sections,--target1-abs"] if standard_c or sdk_names else []),
                    "-Wl,-T," + str(linker_script),
                    "-Wl,-Map," + str(out / (name + ".map")),
                    *objects,
                    *sdk_archives,
                    *libraries,
                    "-o",
                    elf,
                ]
            )
            cxx_audit = audit_cpp(elf, linked=True) if cxx_enabled else None
            worker_audit = (
                newlib_workers_profile.audit(elf, linked=True) if worker_profile else None
            )
            package_manifest = {"abi": manifest["abi"], "min_core": manifest["min_core"], **row}
            if "icon" in row:
                source_icon = icon_source(row["icon"], manifest_path.parent)
                if source_icon is not None:
                    source_paths.add(source_icon)
            record = pack_elf(
                elf,
                dist / (name + ".axf"),
                package_manifest,
                base_dir=manifest_path.parent,
                # Upstream ARM strlen.S uses its Thumb-1 size path under -Os.
                # This explicit profile uses the existing bounded ARMv5TEJ
                # mixed-image validator, including linker veneer relocations.
                instruction_set="arm-thumb-v5tej" if worker_profile else "arm",
            )
            record.update(
                artifact=name,
                test_only=test_only,
                sources=[os.path.relpath(source, manifest_path.parent) for source in sources],
                source_sha256={os.path.relpath(source, ROOT): digest(source) for source in sources},
                object_sha256={obj.name: digest(obj) for obj in objects},
                core_link_inputs=[],
                standard_c=standard_c,
                sdk_libraries={name: archive_records[name] for name in sdk_names},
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
            if cxx_profile is not None:
                record["cxx_profile"] = {**cxx_profile.evidence, "linked_audit": cxx_audit}
            if worker_profile is not None:
                record["newlib_profile"] = {**worker_profile.evidence, "linked_audit": worker_audit}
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
