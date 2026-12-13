#!/usr/bin/env python3
"""Run host ownership checks and bounded target-newlib stdio contracts."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from storage.fetch_fatfs import fetch as fetch_fatfs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/sdk-checks")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    flags = [
        "-std=c11",
        "-D_DEFAULT_SOURCE",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-g",
        "-fno-builtin",
        "-fsanitize=address,undefined",
    ]
    includes = ["-Isdk/include", "-Iservices/include"]
    cc = os.environ.get("CC", "cc")
    commands: list[dict[str, object]] = []
    env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0")

    def run(command: Sequence[str | Path], label: str) -> None:
        argv = list(map(str, command))
        p = subprocess.run(argv, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
        (out / (label + ".log")).write_text(p.stdout + p.stderr)
        commands.append({"argv": argv, "exit_code": p.returncode, "log": label + ".log"})
        if p.returncode:
            raise RuntimeError(label + ": " + p.stdout + p.stderr)

    names = [
        "malloc",
        "calloc",
        "realloc",
        "free",
        "aligned_alloc",
        "memalign",
        "posix_memalign",
        "main",
        "exit",
        "_exit",
        "_init",
        "_fini",
        "mkdir",
        "rename",
    ]
    rename = ["-D" + name + "=axc_" + name for name in names]
    run(
        [
            cc,
            *flags,
            *includes,
            "-Isdk/tests/include",
            *rename,
            "-c",
            "sdk/src/newlib_port.c",
            "-o",
            out / "port.o",
        ],
        "compile-port",
    )
    run(
        [
            cc,
            *flags,
            *includes,
            "sdk/tests/port_test.c",
            "services/src/resources.c",
            out / "port.o",
            "-o",
            out / "port-test",
        ],
        "link-port",
    )
    run([out / "port-test"], "port-test")
    run(
        [
            cc,
            *flags,
            *includes,
            "services/tests/resources_test.c",
            "services/src/resources.c",
            "-o",
            out / "resources-test",
        ],
        "compile-resources",
    )
    run([out / "resources-test"], "resources-test")
    fetch_fatfs(ROOT / "external/fatfs")
    run(
        [
            cc,
            *flags,
            *includes,
            "-Istorage/include",
            "-Istorage",
            "-Iexternal/fatfs",
            "sdk/tests/storage_port_test.c",
            "services/src/resources.c",
            "services/src/exchange.c",
            "storage/src/exchange.c",
            "storage/src/inspect.c",
            "external/fatfs/ff.c",
            "external/fatfs/ffunicode.c",
            out / "port.o",
            "-o",
            out / "storage-port-test",
        ],
        "compile-storage-port",
    )
    run([out / "storage-port-test"], "storage-port-test")
    compiler = shutil.which(os.environ.get("CROSS_COMPILE", "arm-none-eabi-") + "gcc")
    if compiler is None:
        raise FileNotFoundError("Install the pinned ARM GCC/newlib for target stdio checks")
    arm_root = Path(compiler).resolve().parents[1]
    arm_flags = [
        "-mcpu=arm926ej-s",
        "-marm",
        "-mfloat-abi=soft",
        "-Os",
        "-g0",
        "-std=c11",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-stack-protector",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wall",
        "-Wextra",
        "-Werror",
        *includes,
        "-isystem",
        str(arm_root / "include/newlib"),
    ]
    target_objects = []
    for source in ("sdk/tests/newlib_modes.c", "sdk/src/newlib_port.c"):
        obj = out / ("target-" + Path(source).stem + ".o")
        run([compiler, *arm_flags, "-c", source, "-o", obj], "compile-" + obj.stem)
        target_objects.append(obj)
    run(
        [
            compiler,
            "-mcpu=arm926ej-s",
            "-marm",
            "-mfloat-abi=soft",
            *target_objects,
            "-nostdlib",
            "-Wl,-T,sdk/app.ld,--gc-sections,--target1-abs,--undefined=newlib_modes_entry",
            "-L" + str(arm_root / "lib/arm-none-eabi/newlib"),
            "-Wl,--start-group",
            "-lc",
            "-lgcc",
            "-Wl,--end-group",
            "-o",
            out / "newlib-modes.elf",
        ],
        "link-newlib-modes",
    )
    run(
        [
            sys.executable,
            "sdk/tests/check_newlib_modes.py",
            "--elf",
            out / "newlib-modes.elf",
            "--out",
            out / "newlib-modes.json",
        ],
        "newlib-modes",
    )
    sources = [
        ROOT / name
        for name in [
            "sdk/check.py",
            "sdk/src/newlib_port.c",
            "sdk/tests/port_test.c",
            "sdk/tests/storage_port_test.c",
            "sdk/tests/newlib_modes.c",
            "sdk/tests/check_newlib_modes.py",
            "sdk/app.ld",
            "apps/src/standard_c.c",
            "apps/generate_resources.py",
            "sdk/tests/include/reent.h",
            "sdk/include/aspex_sdk.h",
            "services/include/aspex.h",
            "services/include/stock_services.h",
            "services/src/resources.c",
            "services/src/exchange.c",
            "storage/src/exchange.c",
            "storage/include/ax_exchange.h",
            "storage/ffconf.h",
            "storage/fatfs.lock.json",
            "services/tests/resources_test.c",
        ]
    ]
    report = {
        "schema": "aspex.sdk.contract-checks.v2",
        "result": "pass",
        "host_contracts": {"result": "pass", "arm_execution": False},
        "target_newlib_execution": True,
        "arm_execution": True,
        "original_os_execution": False,
        "target_stdio_contract": json.loads((out / "newlib-modes.json").read_text()),
        "commands": commands,
        "source_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources
        },
    }
    (out / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {"result": "pass", "report": str(out / "verification.json"), "arm_execution": True},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
