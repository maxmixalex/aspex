#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build the independent CAS phase modules from pinned corresponding source."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PROJECT = Path(
    os.environ.get(
        "ASPEX_SOURCE",
        ROOT / "aspex-sdk-snapshot" if (ROOT / "aspex-sdk-snapshot").is_dir() else ROOT.parents[1],
    )
).resolve()
sys.path.insert(0, str(PROJECT))
from prepare import transform

from tools.axrt import FIRMWARE_REVISIONS, RuntimeMetadata, pack
from tools.json_data import int_value, list_value, load_object, object_value, str_value


class ModuleMetadata(RuntimeMetadata):
    allocation_bytes: int
    elf_sha256: str


def copy_upstream(source: Path, destination: Path) -> dict[str, str]:
    """Copy exactly the verified lock inputs, never an unlisted local source."""
    index = load_object(ROOT / "SOURCE.json")
    identities: dict[str, str] = {}
    for item in list_value(index["files"]):
        record = object_value(item)
        relative = str_value(record["path"])
        if Path(relative).is_absolute() or ".." in Path(relative).parts:
            raise ValueError(f"Invalid pinned source path: {relative}")
        expected = str_value(record["sha256"])
        data = (source / relative).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Pinned source missing or changed: {relative}")
        path = destination / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        identities[relative] = expected
    return identities


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output", type=Path, default=PROJECT / "build/cas-compact")
parser.add_argument("--upstream", type=Path, default=ROOT / "eigenmath-upstream")
parser.add_argument("--jobs", type=int, choices=range(1, 5), default=4)
parser.add_argument("--revision", type=int, choices=FIRMWARE_REVISIONS, default=19148)
parser.add_argument(
    "--matrix-policy",
    choices=("auto", "paged", "legacy-paged"),
    default="auto",
    help="Reproducible matrix comparison build; production default is auto",
)
args = parser.parse_args()
OUT = args.output.resolve()
OUT.mkdir(parents=True, exist_ok=False)
SOURCE = OUT / "source"
SOURCE.mkdir(exist_ok=True)
for name in ("prepare_port.py", "prepare_upstream.py", "SOURCE.json"):
    shutil.copyfile(ROOT / name, SOURCE / name)
upstream_identities = copy_upstream(args.upstream, SOURCE / "eigenmath-upstream")
# The pinned newlib archive groups J/Y functions in the same objects. Rebuild
# only their required closure and the numerical leaves' sqrt closure with
# function sections, so unused routines do not occupy original-OS RAM pages.
# Keep the upstream algorithms, wrappers, errno and floating-point semantics.
NEWLIB = ROOT / "newlib-math"
newlib_index = load_object(NEWLIB / "SOURCE.json")
newlib_files = object_value(newlib_index["files"])
newlib_source_paths = [NEWLIB / "SOURCE.json"]
for relative, value in newlib_files.items():
    if Path(relative).is_absolute() or ".." in Path(relative).parts:
        raise ValueError(f"Invalid pinned newlib path: {relative}")
    path = NEWLIB / relative
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != str_value(object_value(value)["sha256"]):
        raise ValueError(f"Pinned newlib source changed: {relative}")
    target = SOURCE / "newlib-math" / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    newlib_source_paths.append(path)
shutil.copytree(
    ROOT / "eigenmath-port",
    SOURCE / "eigenmath-port",
    dirs_exist_ok=True,
    ignore=shutil.ignore_patterns("src", "build*", "__pycache__"),
)
commands: list[list[str]] = []


def run(command: list[object]) -> str:
    arguments = list(map(str, command))
    commands.append(arguments)
    result = subprocess.run(
        arguments, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False
    )
    if result.returncode:
        raise RuntimeError(" ".join(arguments) + "\n" + result.stdout)
    return result.stdout


run([sys.executable, SOURCE / "prepare_port.py"])
profile = transform(SOURCE)
profile["matrix_policy"] = args.matrix_policy
PORT = SOURCE / "eigenmath-port"
SYSROOT = Path(os.environ.get("ARM_SYSROOT", PROJECT / "toolchain/sysroot/usr")).resolve()
PREFIX = str(SYSROOT / "bin/arm-none-eabi-")
FLAGS = [
    "-mcpu=arm926ej-s",
    "-mthumb",
    "-mfloat-abi=soft",
    "-Oz",
    f"-flto={args.jobs}",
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
    "-DCAS_COMPONENT",
    f"-DASPEX_STOCK_REVISION={args.revision}",
    "-DCAS_MATRIX_POLICY=" + str(("auto", "paged", "legacy-paged").index(args.matrix_policy)),
    "-isystem",
    str(SYSROOT / "include/newlib"),
    *[
        "-I" + str(p)
        for p in (
            HERE,
            PORT / "include",
            PORT / "src",
            PORT,
            PROJECT / "sdk/include",
            PROJECT / "services/include",
        )
    ],
]


def compile_source(source: Path, directory: Path, extra: tuple[str, ...] = ()) -> Path:
    directory.mkdir(exist_ok=True)
    obj = directory / (source.stem + ".o")
    cpp = source.suffix == ".cpp"
    options = (
        ["-std=c++11", "-fno-exceptions", "-fno-rtti", "-Wno-write-strings", "-D_DEFAULT_SOURCE"]
        if cpp
        else ["-std=c11"]
    )
    run([PREFIX + ("g++" if cpp else "gcc"), *FLAGS, *options, *extra, "-c", source, "-o", obj])
    return obj


def link_module(
    name: str,
    objects: list[Path],
    declaration: str,
    expression: str,
    extra_link: tuple[str, ...] = (),
) -> ModuleMetadata:
    directory = OUT / name
    directory.mkdir(exist_ok=True)
    wrapper = directory / "entry.c"
    wrapper.write_text(
        declaration
        + '\n__attribute__((section(".text.ax_runtime_dispatch")))\n'
        + expression
        + "\n"
    )
    entry = compile_source(wrapper, directory, ("-marm", "-fno-lto"))
    elf = directory / (name + ".elf")
    run(
        [
            PREFIX + "gcc",
            *FLAGS[:5],
            "-nostdlib",
            "-Wl,--emit-relocs,--build-id=none,--no-undefined,--gc-sections,--target1-abs,-z,max-page-size=4",
            *extra_link,
            "-Wl,-T," + str(PROJECT / "sdk/overlay.ld"),
            "-Wl,-Map," + str(directory / (name + ".map")),
            entry,
            *objects,
            "-L" + str(SYSROOT / "lib/arm-none-eabi/newlib/thumb/nofp"),
            "-Wl,--start-group",
            "-lm",
            "-lc",
            "-lgcc",
            "-Wl,--end-group",
            "-o",
            elf,
        ]
    )
    # A section containing only newlib's diagnostic string otherwise inherits
    # SHF_MERGE|SHF_STRINGS. Normalize flags without changing its content.
    run(
        [
            PREFIX + "objcopy",
            "--set-section-flags",
            ".rodata=alloc,load,readonly,data,contents",
            elf,
        ]
    )
    resource = OUT / "resources" / (name + ".axrt")
    packed = pack(elf, resource, 0x30101, instruction_set="arm-thumb-v5tej", revision=args.revision)
    metadata: ModuleMetadata = {
        **packed,
        "allocation_bytes": packed["image_bytes"] + packed["bss_bytes"] + 7,
        "elf_sha256": hashlib.sha256(elf.read_bytes()).hexdigest(),
    }
    print(name, metadata["image_bytes"], metadata["bss_bytes"], flush=True)
    return metadata


engine_sources = [
    *sorted((PORT / "src").glob("*.cpp")),
    PORT / "port.cpp",
    HERE / "engine.c",
    HERE / "math_bridge.cpp",
    HERE / "runtime.c",
    HERE / "format.c",
    HERE / "paged_math.cpp",
    PROJECT / "sdk/src/paged.c",
]
with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
    objects = list(pool.map(lambda p: compile_source(p, OUT / "engine"), engine_sources))
modules = {
    "engine": link_module(
        "engine",
        objects,
        '#include "phase.h"\nextern int32_t cas_engine_entry(const struct ax_api*,const struct cas_host*,struct cas_evaluation*);',
        "int32_t ax_runtime_dispatch(const struct ax_api* a,const struct cas_host* h,struct cas_evaluation* e) { return cas_engine_entry(a,h,e); }",
    )
}

math_names = (
    "acos",
    "asin",
    "atan",
    "cos",
    "cosh",
    "sin",
    "sinh",
    "tan",
    "tanh",
    "exp",
    "log",
    "pow",
    "sqrt",
    "ceil",
    "floor",
    "fabs",
    "fmod",
    "atan2",
    "erf",
    "erfc",
    "jn",
    "yn",
    "tgamma",
)
newlib_options = (
    "-std=gnu11",
    "-D_DEFAULT_SOURCE",
    "-I" + str(SOURCE / "newlib-math/common"),
)
with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
    newlib_objects = list(
        pool.map(
            lambda p: compile_source(p, OUT / "newlib-math", newlib_options),
            sorted((SOURCE / "newlib-math/math").glob("*.c")),
        )
    )
bessel_objects = [p for p in newlib_objects if p.stem != "w_sqrt"]
sqrt_objects = [p for p in newlib_objects if p.stem in ("e_sqrt", "w_sqrt", "s_fabs")]
# The Jn/Yn body stays pinned newlib code. Only its scalar dependencies are
# renamed to value-cache wrappers. A parent returns before another leaf loads.
bessel_calls = {
    "__ieee754_j0": "j0",
    "__ieee754_j1": "j1",
    "__ieee754_y0": "y0",
    "__ieee754_y1": "y1",
    "__ieee754_log": "log",
    "__ieee754_sqrt": "sqrt",
    "sin": "sin",
    "cos": "cos",
}
bessel_kernel = compile_source(
    SOURCE / "newlib-math/math/e_jn.c",
    OUT / "bessel-kernel",
    (*newlib_options, *(f"-D{name}=cas_bessel_{target}" for name, target in bessel_calls.items())),
)
bessel_base_kernels = {
    name: compile_source(
        SOURCE / "newlib-math/math" / ("e_" + name + ".c"),
        OUT / "bessel-base-kernels",
        (
            *newlib_options,
            *(
                f"-D{name}=cas_bessel_{target}"
                for name, target in bessel_calls.items()
                if target in ("log", "sin", "cos", "sqrt")
            ),
        ),
    )
    for name in ("j0", "j1")
}
bessel_bases = ("j0", "j1", "y0", "y1")
for name in (*math_names, *bessel_bases):
    directory = OUT / ("math-" + name)
    if name == "tgamma":
        # Preserve pinned tgamma/lgamma objects; only exp/log cross unload.
        obj = compile_source(
            HERE / "bessel_module.c",
            directory,
            (
                "-D_DEFAULT_SOURCE",
                "-DCAS_BESSEL_KIND=CAS_BESSEL_TGAMMA",
                "-DCAS_BESSEL_BASE_FUNCTION=tgamma",
            ),
        )
        modules["math-" + name] = link_module(
            "math-" + name,
            [obj],
            '#include "bessel.h"',
            "int32_t ax_runtime_dispatch(struct cas_bessel_request* r) { return cas_bessel_entry(r); }",
            (
                (
                    "-Wl,--wrap=__ieee754_log,--wrap=__ieee754_exp,"
                    "--defsym=__wrap___ieee754_log=cas_bessel_log,"
                    "--defsym=__wrap___ieee754_exp=cas_bessel_exp"
                ),
            ),
        )
    elif name in ("jn", "yn", *bessel_bases):
        base = name in bessel_bases
        kind = "CAS_BESSEL_" + ("BASE_" if base else "") + name.upper()
        options: tuple[str, ...] = ("-D_DEFAULT_SOURCE", "-DCAS_BESSEL_KIND=" + kind)
        if base:
            options += ("-DCAS_BESSEL_BASE_FUNCTION=__ieee754_" + name,)
        else:
            options += ("-DCAS_BESSEL_IS_YN=" + str(int(name == "yn")),)
        obj = compile_source(HERE / "bessel_module.c", directory, options)
        kernel = bessel_base_kernels["j" + name[-1]] if base else bessel_kernel
        dependencies = ("s_fabs",) if base else ("w_jn", "s_fabs")
        modules["math-" + name] = link_module(
            "math-" + name,
            [obj, kernel, *(p for p in bessel_objects if p.stem in dependencies)],
            '#include "bessel.h"',
            "int32_t ax_runtime_dispatch(struct cas_bessel_request* r) { return cas_bessel_entry(r); }",
        )
    else:
        options = (
            ("-DCAS_MATH_FUNCTION=" + name,)
            + (("-DCAS_MATH_BINARY",) if name in ("pow", "fmod", "atan2") else ())
            + (("-DCAS_MATH_FINITE_INPUT",) if name in ("erf", "erfc", "tgamma") else ())
        )
        obj = compile_source(HERE / "math_module.c", directory, options)
        modules["math-" + name] = link_module(
            "math-" + name,
            [obj]
            + (
                [
                    p
                    for p in newlib_objects
                    if p.stem in ("e_rem_pio2", "k_rem_pio2", "s_floor", "s_scalbn")
                ]
                if name == "tan"
                else []
            ),
            "#include <stdint.h>\nextern int32_t cas_math_entry(double,double,double*);",
            "int32_t ax_runtime_dispatch(double a,double b,double* r) { return cas_math_entry(a,b,r); }",
        )
    if (
        name in ("jn", "yn", "tgamma", "tan", *bessel_bases)
        and modules["math-" + name]["allocation_bytes"] + 16 > 2 * 4096
    ):
        raise ValueError("Staged numeric leaf exceeds two original allocator pages: " + name)

# An independent GPL numerical leaf with a complete sqrt/newlib closure.
eigensym_object = compile_source(HERE / "eigensym.c", OUT / "eigensym")
eigensym_entry = compile_source(
    HERE / "eigensym_module.c", OUT / "eigensym", ("-DCAS_ES_NO_ENTRY",)
)
modules["eigensym"] = link_module(
    "eigensym",
    [eigensym_object, eigensym_entry, *sqrt_objects],
    '#include "eigensym_api.h"',
    "int32_t ax_runtime_dispatch(struct cas_eigensym_request* r) { return cas_eigensym_entry(r); }",
)

# Numeric nroots state is resident only during this synchronous leaf call.
nroots_object = compile_source(HERE / "nroots.c", OUT / "nroots")
modules["nroots"] = link_module(
    "nroots",
    [nroots_object, *sqrt_objects],
    '#include "nroots_api.h"',
    "int32_t ax_runtime_dispatch(struct cas_nroots_request* r) { return cas_nroots_entry(r); }",
)

# Session and draft code is needed only before editing and after a save request.
persistence_sources = [
    HERE / "persistence.c",
    HERE / "session.c",
    HERE / "runtime.c",
    HERE / "format.c",
    PORT / "history.c",
]
persistence_objects = [compile_source(p, OUT / "persistence") for p in persistence_sources]
modules["persistence"] = link_module(
    "persistence",
    persistence_objects,
    '#include "persistence.h"',
    "int32_t ax_runtime_dispatch(const struct ax_api* a,struct cas_view* v,char* d,struct cas_persistence* s) { return cas_persistence_entry(a,v,d,s); }",
)

ui = HERE / "ui.c"
if ui.exists():
    sources = [
        ui,
        HERE / "objects.c",
        HERE / "notebook.c",
        HERE / "format.c",
        PORT / "history.c",
        *[
            PROJECT / "sdk/src" / name
            for name in (
                "ax_softgfx.c",
                "ax_font.c",
                "ax_mathui.c",
                "ax_mathdoc.c",
                "ax_mathedit.c",
                "ax_mathlayout.c",
                "ax_ui.c",
                "ax_object_reader.c",
                "paged.c",
                "paged_api.c",
            )
        ],
    ]
    objects = [compile_source(p, OUT / "ui") for p in sources]
    modules["ui"] = link_module(
        "ui",
        objects,
        '#include "phase.h"',
        "int32_t ax_runtime_dispatch(const struct ax_api* a,struct cas_view* v,char* s,const char* p) { return cas_ui_entry_preview(a,v,s,p); }",
    )

shutil.copyfile(SOURCE / "integral-rules.bin", OUT / "resources/integral-rules.bin")


def asset(name: str) -> str:
    module = modules[name]
    return (
        '{"/Resources/CAS/'
        + name
        + '.axrt", {'
        + ",".join(
            str(value) + "u"
            for value in (module["module_version"], module["file_bytes"], module["crc32"])
        )
        + "}}"
    )


decoded_rules: object = json.loads((SOURCE / "integral-rules.json").read_text())
rules = [object_value(row) for row in list_value(decoded_rules)]
rule_data = (SOURCE / "integral-rules.bin").read_bytes()
# The pinned 9593-byte rule resource needs only 16-bit offsets and lengths.
# Preserve larger generated resources by widening automatically; CRCs stay 32-bit.
rule_extent_type = (
    "uint16_t"
    if all(0 <= int_value(row[key]) <= 65535 for row in rules for key in ("offset", "bytes"))
    else "uint32_t"
)
header = [
    '#include "ax_overlay.h"',
    "struct cas_asset { const char* path; struct ax_overlay_identity identity; };",
    "static const struct cas_asset cas_engine_asset = " + asset("engine") + ";",
    "static const struct cas_asset cas_eigensym_asset = " + asset("eigensym") + ";",
    "static const struct cas_asset cas_nroots_asset = " + asset("nroots") + ";",
    "static const struct cas_asset cas_persistence_asset = " + asset("persistence") + ";",
    "static const struct cas_asset cas_math_assets[] = {"
    + ",".join(asset("math-" + n) for n in math_names)
    + "};",
    "static const struct cas_asset cas_bessel_assets[] = {"
    + ",".join(asset("math-" + n) for n in (*bessel_bases, "log", "sin", "cos", "sqrt", "exp"))
    + "};",
    f"#define CAS_RULE_COUNT {len(rules)}u",
    f"#define CAS_RULE_BYTES {len(rule_data)}",
    '#define CAS_RULE_PATH "/Resources/CAS/integral-rules.bin"',
    "struct cas_rule_identity { " + rule_extent_type + " offset,bytes; uint32_t crc32; };",
    "static const struct cas_rule_identity cas_rules[] = {"
    + ",".join(
        "{" + ",".join(str(int_value(row[key])) + "u" for key in ("offset", "bytes", "crc32")) + "}"
        for row in rules
    )
    + "};",
]
application: dict[str, object] | None
if "ui" in modules:
    header += ["static const struct cas_asset cas_ui_asset = " + asset("ui") + ";"]
(OUT / "assets.h").write_text("\n".join(header) + "\n")
FLAGS += ["-I" + str(OUT)]
contract = HERE / "phase_contract.c"
if contract.exists():
    resources = sorted((OUT / "resources").iterdir())
    assembly = []
    header = [
        "#include <stdint.h>",
        "struct fixture_resource { const char* path; const unsigned char* data; uint32_t bytes; };",
    ]
    rows = []
    for index, resource in enumerate(resources):
        label = "fixture_resource_" + str(index)
        assembly += [
            '.section .rodata.fixture_resources,"a",%progbits',
            ".balign 4",
            ".global " + label,
            label + ":",
            '.incbin "' + str(resource) + '"',
        ]
        header += ["extern const unsigned char " + label + "[];"]
        rows += [
            '{"/Resources/CAS/'
            + resource.name
            + '",'
            + label
            + ","
            + str(resource.stat().st_size)
            + "u}"
        ]
    header += [
        "#define FIXTURE_RESOURCE_COUNT " + str(len(resources)),
        "static const struct fixture_resource fixture_resources[] = {" + ",".join(rows) + "};",
    ]
    (OUT / "fixture_resources.h").write_text("\n".join(header) + "\n")
    asm = OUT / "fixture_resources.S"
    asm.write_text("\n".join(assembly) + "\n")
    resource_object = OUT / "fixture_resources.o"
    run([PREFIX + "gcc", *FLAGS[:3], "-c", asm, "-o", resource_object])
    sources = [contract, HERE / "supervisor.c", PROJECT / "sdk/src/ax_overlay.c"]
    objects = [
        compile_source(p, OUT / "contract", ("-DCAS_CONTRACT", "-marm", "-fno-lto"))
        for p in sources
    ]
    elf = OUT / "contract/phase-contract.elf"
    fixture_linker = OUT / "contract/fixture.ld"
    fixture_linker.write_text(
        (PROJECT / "sdk/app.ld").read_text().replace(". = 0;", ". = 0x10000;")
    )
    run(
        [
            PREFIX + "gcc",
            *FLAGS[:5],
            "-nostdlib",
            "-Wl,--build-id=none,--no-undefined,--gc-sections,--entry=cas_contract_entry",
            "-Wl,-T," + str(fixture_linker),
            *objects,
            resource_object,
            "-L" + str(SYSROOT / "lib/arm-none-eabi/newlib/thumb/nofp"),
            "-Wl,--start-group",
            "-lc",
            "-lgcc",
            "-Wl,--end-group",
            "-o",
            elf,
        ]
    )
if "ui" in modules:
    sources = [
        HERE / "supervisor.c",
        HERE / "checkpoint.c",
        HERE / "runtime.c",
        PROJECT / "sdk/src/ax_overlay.c",
    ]
    objects = [
        compile_source(
            p,
            OUT / "app",
            ("-UCAS_COMPONENT", "-marm", "-fno-lto") if p.name == "runtime.c" else (),
        )
        for p in sources
    ]
    elf = OUT / "app/eigen-cas.elf"
    run(
        [
            PREFIX + "gcc",
            *FLAGS[:5],
            "-nostdlib",
            "-Wl,--emit-relocs,--build-id=none,--no-undefined,--gc-sections,--target1-abs,-z,max-page-size=4",
            "-Wl,-T," + str(PROJECT / "sdk/app.ld"),
            "-Wl,-Map," + str(OUT / "app/eigen-cas.map"),
            *objects,
            "-L" + str(SYSROOT / "lib/arm-none-eabi/newlib/thumb/nofp"),
            "-Wl,--start-group",
            "-lc",
            "-lgcc",
            "-Wl,--end-group",
            "-o",
            elf,
        ]
    )
    from runtime.tools.axf import pack_elf

    manifest = {
        "name": "EIGEN_CAS",
        "display_name": "Eigen CAS",
        "description": "Independent GPL compact CAS with phase resources.",
        "app_id": 0x43415331,
        "app_version": 0x30101,
        "abi": 0x10008,
        "min_core": 0x10008,
        "platform": 0x36435841,
        "capabilities": 2 | 32 | 256 | 512 | 1024 | 2048 | 4096 | 16384 | 32768 | 131072,
        "stack_bytes": 16384,
        "heap_bytes": 0,
        "entry_kind": "gui",
        "standard_c": False,
    }
    application = pack_elf(elf, OUT / "eigen-cas.axf", manifest, instruction_set="arm-thumb-v5tej")
    if int_value(application["memory_bytes"]) + 15 + 16 > 8 * 4096:
        raise ValueError("CAS supervisor exceeds eight original allocator pages")
else:
    application = None
report: dict[str, object] = {
    "profile": profile,
    "firmware_revision": args.revision,
    "modules": modules,
    "application": application,
    "original_os_execution": False,
    "physical_hardware_execution": False,
    "compiler": run([PREFIX + "gcc", "--version"]).splitlines()[0],
    "jobs": args.jobs,
    "upstream_sources": upstream_identities,
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


source_paths = [
    *newlib_source_paths,
    *HERE.glob("*.c"),
    *HERE.glob("*.h"),
    *HERE.glob("*.cpp"),
    *HERE.glob("*.inc"),
    *HERE.glob("*.py"),
    HERE / "product-acceptance.json",
    ROOT / "prepare_port.py",
    ROOT / "prepare_upstream.py",
    ROOT / "SOURCE.json",
    *[
        p
        for p in (ROOT / "eigenmath-port").rglob("*")
        if p.is_file()
        and (p.parent == ROOT / "eigenmath-port" or p.parent.name == "include")
        and p.suffix in (".c", ".cpp", ".h")
    ],
]
sdk_paths = [
    PROJECT / "LICENSE",
    PROJECT / "services/include/aspex.h",
    *[
        PROJECT / p
        for p in (
            "sdk/app.ld",
            "sdk/overlay.ld",
            "sdk/src/ax_overlay.c",
            "sdk/src/paged.c",
            "sdk/src/paged_api.c",
            "sdk/src/ax_softgfx.c",
            "sdk/src/ax_font.c",
            "sdk/src/ax_mathui.c",
            "sdk/src/ax_mathdoc.c",
            "sdk/src/ax_mathedit.c",
            "sdk/src/ax_mathlayout.c",
            "sdk/src/ax_ui.c",
            "sdk/src/ax_object_reader.c",
            "tools/arm_image.py",
            "tools/axrt.py",
            "tools/json_data.py",
            "runtime/tools/axf.py",
            "runtime/tools/icons.py",
        )
    ],
    *sorted((PROJECT / "sdk/include").glob("*.h")),
]
report["companion_sources"] = {
    str(p.relative_to(ROOT)): digest(p) for p in sorted(set(source_paths))
}
report["sdk_sources"] = {str(p.relative_to(PROJECT)): digest(p) for p in sorted(set(sdk_paths))}
report["generated_engine_sources"] = {
    p.name: digest(p) for p in sorted((PORT / "src").iterdir()) if p.is_file()
}
report["generated_port_files"] = {
    name: digest(PORT / name) for name in ("port.cpp", "include/eigen_cas.h")
}
report["runtime_libraries"] = {
    str(p): digest(p)
    for p in [
        SYSROOT / "lib/arm-none-eabi/newlib/thumb/nofp/libc.a",
        SYSROOT / "lib/arm-none-eabi/newlib/thumb/nofp/libm.a",
        Path(run([PREFIX + "gcc", *FLAGS[:3], "-print-libgcc-file-name"]).strip()),
    ]
}
report["resources"] = {p.name: digest(p) for p in sorted((OUT / "resources").iterdir())}
report["contract_elf_sha256"] = digest(OUT / "contract/phase-contract.elf")
(OUT / "build.json").write_text(json.dumps(report, indent=2) + "\n")
(OUT / "commands.json").write_text(json.dumps(sorted(commands), indent=2) + "\n")
print(json.dumps(report))
