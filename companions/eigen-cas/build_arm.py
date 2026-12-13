#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compile the GPL CAS separately using actual ARM GCC/newlib, not core code."""

import concurrent.futures
import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = Path(
    os.environ.get(
        "ASPEX_SOURCE",
        str(
            ROOT / "aspex-sdk-snapshot"
            if (ROOT / "aspex-sdk-snapshot").is_dir()
            else ROOT.parents[1]
        ),
    )
).resolve()
PORT = ROOT / "eigenmath-port"
SYSROOT = Path(os.environ.get("ARM_SYSROOT", str(PROJECT / "toolchain/sysroot/usr"))).resolve()
PREFIX = str(SYSROOT / "bin/arm-none-eabi-")
OUT = PORT / "build-arm"
OUT.mkdir(exist_ok=True)


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


sdk_sources = [
    "LICENSE",
    "services/include/aspex.h",
    "sdk/include/aspex_sdk.h",
    "sdk/include/aspex_services.h",
    "sdk/include/aspex_display.h",
    "sdk/include/aspex_text.h",
    "sdk/include/ax_softgfx.h",
    "sdk/include/ax_mathui.h",
    "sdk/include/ax_mathdoc.h",
    "sdk/app.ld",
    "sdk/src/newlib_port.c",
    "sdk/src/ax_softgfx.c",
    "sdk/src/ax_font.c",
    "sdk/src/ax_mathui.c",
    "sdk/src/ax_mathdoc.c",
    "runtime/tools/axf.py",
    "runtime/tools/icons.py",
    "tools/arm_image.py",
    "tools/json_data.py",
]
sdk_snapshot = {name: digest(PROJECT / name) for name in sdk_sources if (PROJECT / name).is_file()}
flags = [
    "-mcpu=arm926ej-s",
    "-marm",
    "-mfloat-abi=soft",
    "-Os",
    "-fno-strict-aliasing",
    "-ffunction-sections",
    "-fdata-sections",
    "-fno-unwind-tables",
    "-fno-asynchronous-unwind-tables",
    "-fno-stack-protector",
    "-fno-pic",
    "-fno-pie",
    "-fstack-usage",
    "-ffreestanding",
    "-fno-builtin",
    "-DLINUX",
    "-isystem",
    str(SYSROOT / "include/newlib"),
    "-I" + str(PORT / "include"),
    "-I" + str(PORT / "src"),
    "-I" + str(PROJECT / "sdk/include"),
    "-I" + str(PROJECT / "services/include"),
]
sources = [
    *sorted((PORT / "src").glob("*.cpp")),
    PORT / "port.cpp",
    PORT / "target_contract.c",
    PROJECT / "sdk/src/newlib_port.c",
]
source_inputs = [ROOT / "prepare_port.py", ROOT / "SOURCE.json", ROOT / "build_arm.py"]
source_inputs += [
    p
    for p in PORT.rglob("*")
    if p.is_file()
    and (p.parent == PORT or p.parent.name in ("src", "include"))
    and (p.suffix in (".c", ".cpp", ".h") or p.name == "Makefile")
]
companion_sources = {
    str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in source_inputs
}
commands = []


def run(args: Sequence[object]) -> str:
    result = subprocess.run(
        list(map(str, args)),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stdout)
    return result.stdout


def compile_source(source: Path) -> tuple[Path, str]:
    obj = OUT / (source.stem + ".o")
    cpp = source.suffix == ".cpp"
    options = (
        [
            "-std=c++11",
            "-fno-exceptions",
            "-fno-rtti",
            "-Wno-write-strings",
            "-D_DEFAULT_SOURCE",
        ]
        if cpp
        else ["-std=c11"]
    )
    args = [
        PREFIX + ("g++" if cpp else "gcc"),
        *flags,
        *options,
        "-c",
        source,
        "-o",
        obj,
    ]
    commands.append(list(map(str, args)))
    return obj, run(args)


with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    compiled = list(pool.map(compile_source, sources))
elf = OUT / "cas-contract.elf"
args = [
    PREFIX + "gcc",
    *flags[:3],
    "-nostdlib",
    "-Wl,--emit-relocs,--build-id=none,--no-undefined,--gc-sections,--target1-abs,--undefined=cas_contract_entry",
    "-Wl,-T," + str(PROJECT / "sdk/app.ld"),
    "-Wl,-Map," + str(OUT / "cas-contract.map"),
    *[obj for obj, _ in compiled],
    "-L" + str(SYSROOT / "lib/arm-none-eabi/newlib"),
    "-Wl,--start-group",
    "-lm",
    "-lc",
    "-lgcc",
    "-Wl,--end-group",
    "-o",
    elf,
]
commands.append(list(map(str, args)))
link_output = run(args)
print(run([PREFIX + "size", elf]))
print("ELF SHA256", hashlib.sha256(elf.read_bytes()).hexdigest())

flags += ["-I" + str(PROJECT / "sdk/include")]
extra = [
    PORT / "app.c",
    PORT / "session.c",
    PORT / "history.c",
    PROJECT / "sdk/src/ax_softgfx.c",
    PROJECT / "sdk/src/ax_font.c",
    PROJECT / "sdk/src/ax_mathui.c",
    PROJECT / "sdk/src/ax_mathdoc.c",
]
extra_compiled = [compile_source(p) for p in extra]
archive = OUT / "libax_softgfx.a"
archive_args = [PREFIX + "ar", "rcsD", archive, OUT / "ax_softgfx.o", OUT / "ax_font.o"]
commands.append(list(map(str, archive_args)))
run(archive_args)
math_archive = OUT / "libax_mathui.a"
math_archive_args = [PREFIX + "ar", "rcsD", math_archive, OUT / "ax_mathui.o", OUT / "ax_mathdoc.o"]
commands.append(list(map(str, math_archive_args)))
run(math_archive_args)
app_elf = OUT / "eigen-cas.elf"
app_objects = [obj for obj, _ in compiled if obj.name != "target_contract.o"] + [
    OUT / "app.o",
    OUT / "session.o",
    OUT / "history.o",
]
app_args = [
    PREFIX + "gcc",
    *flags[:3],
    "-nostdlib",
    "-Wl,--emit-relocs,--build-id=none,--no-undefined,--gc-sections,--target1-abs,-z,max-page-size=4",
    "-Wl,-T," + str(PROJECT / "sdk/app.ld"),
    "-Wl,-Map," + str(OUT / "eigen-cas.map"),
    *app_objects,
    archive,
    math_archive,
    "-L" + str(SYSROOT / "lib/arm-none-eabi/newlib"),
    "-Wl,--start-group",
    "-lm",
    "-lc",
    "-lgcc",
    "-Wl,--end-group",
    "-o",
    app_elf,
]
commands.append(list(map(str, app_args)))
app_link_output = run(app_args)
(OUT / "commands.json").write_text(json.dumps(commands, indent=2) + "\n")
(OUT / "compile.log").write_text(
    "".join(log for _, log in compiled + extra_compiled) + link_output + app_link_output
)
manifest = {
    "artifact": "eigen-cas-3.1.0-preview",
    "name": "EIGEN_CAS",
    "display_name": "Eigen CAS preview",
    "description": "Independent GPL Eigenmath companion. Exact algebra, polynomial roots, natural input and saved sessions. General solve is unavailable.",
    "app_id": 0x43415331,
    "app_version": 0x30100,
    "abi": 0x10007,
    "min_core": 0x10007,
    "platform": 0x36435841,
    "capabilities": 7970,
    "stack_bytes": 16384,
    "heap_bytes": 0,
    "entry_kind": "gui",
    "standard_c": True,
    "license": "GPL-2.0-or-later",
    "sources": [
        str(p.relative_to(PORT))
        for p in sources
        if p.is_relative_to(PORT) and p.name != "target_contract.c"
    ]
    + ["app.c", "session.c", "history.c"],
    "optional_static_libraries": ["libax_softgfx.a", "libax_mathui.a"],
}
(PORT / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
sys.path.insert(0, str(PROJECT))
from runtime.tools.axf import pack_elf

record = pack_elf(app_elf, OUT / "eigen-cas-3.1.0-preview.axf", manifest, base_dir=PORT)
record.update(
    license="GPL-2.0-or-later",
    upstream_commit="8be989f00f2f6f37989bb7fd2e75a83f882fdc49",
    engine_heap_budget=262144,
    core_link_inputs=[],
    cxx_exceptions=False,
    cxx_rtti=False,
    original_os_execution=False,
    physical_hardware_execution=False,
)


libgcc = Path(run([PREFIX + "gcc", *flags[:3], "-print-libgcc-file-name"]).strip())
record["compiler_version"] = run([PREFIX + "gcc", "--version"]).splitlines()[0]
record["runtime_libraries"] = {
    str(p): digest(p)
    for p in [
        SYSROOT / "lib/arm-none-eabi/newlib/libc.a",
        SYSROOT / "lib/arm-none-eabi/newlib/libm.a",
        libgcc,
    ]
}
record["sdk_snapshot"] = sdk_snapshot
if sdk_snapshot != {name: digest(PROJECT / name) for name in sdk_snapshot}:
    raise ValueError("SDK source changed during build")
record["companion_sources"] = companion_sources
if companion_sources != {str(p.relative_to(ROOT)): digest(p) for p in source_inputs}:
    raise ValueError("Companion source changed during build")
record["optional_archives"] = {
    p.name: {"bytes": p.stat().st_size, "sha256": digest(p)} for p in [archive, math_archive]
}
(ROOT / "cas-axf-build.json").write_text(json.dumps(record, indent=2) + "\n")
print(run([PREFIX + "size", app_elf]))
print(json.dumps({k: v for k, v in record.items() if k != "relocations"}))
