#!/usr/bin/env python3
"""Build and execute host arenas plus the exact ARM dynamic-newlib task contract."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sdk.newlib_workers_profile import INPUTS, load, sha


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--newlib-threads-dir", type=Path, required=True)
    parser.add_argument(
        "--toolchain-prefix", default=os.environ.get("CROSS_COMPILE", "arm-none-eabi-")
    )
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    compiler = shutil.which(args.toolchain_prefix + "gcc")
    if compiler is None:
        raise ValueError("Install the pinned ARM toolchain first")
    profile = load(
        args.newlib_threads_dir,
        Path(compiler),
        {
            "foreground_bytes": 8192,
            "worker_bytes": 4096,
            "workers": 2,
        },
    )
    environment = dict(os.environ, LC_ALL="C", ASAN_OPTIONS="detect_leaks=0")
    commands: list[dict[str, object]] = []

    def run(command: Sequence[str | Path], label: str) -> None:
        argv = list(map(str, command))
        result = subprocess.run(
            argv, cwd=ROOT, env=environment, capture_output=True, text=True, check=False
        )
        (out / (label + ".log")).write_text(result.stdout + result.stderr)
        commands.append({"argv": argv, "exit_code": result.returncode, "log": label + ".log"})
        if result.returncode:
            raise RuntimeError(label + ": " + result.stdout + result.stderr)

    run(
        [
            os.environ.get("CC", "cc"),
            "-std=c11",
            "-g",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fsanitize=address,undefined",
            "-Iservices/include",
            "-Isdk/src",
            "sdk/tests/c_worker_arena_test.c",
            "sdk/src/c_worker_arena.c",
            "-o",
            out / "arena-test",
        ],
        "compile-arena",
    )
    run([out / "arena-test"], "arena-test")
    flags = [
        "-mcpu=arm926ej-s",
        "-marm",
        "-mfloat-abi=soft",
        "-Os",
        "-g0",
        "-std=c11",
        "-ffreestanding",
        "-fno-builtin",
        "-ffunction-sections",
        "-fdata-sections",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-fstack-usage",
        "-fno-stack-protector",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-DASPEX_EXPERIMENTAL_THREADS=1",
        *profile.flags,
        "-isystem",
        str(profile.include),
        "-Iservices/include",
        "-Isdk/include",
    ]
    sources = (
        "sdk/src/newlib_threads.c",
        "sdk/src/c_worker_arena.c",
        "sdk/src/newlib_port.c",
        "services/src/resources.c",
        "services/src/threads.c",
        "sdk/tests/newlib_workers_target.c",
    )
    objects = []
    for source in sources:
        obj = out / (Path(source).stem + ".o")
        run([compiler, *flags, "-c", source, "-o", obj], "compile-" + obj.stem)
        objects.append(obj)
    elf = out / "target.elf"
    run(
        [
            compiler,
            "-mcpu=arm926ej-s",
            "-marm",
            "-mfloat-abi=soft",
            "-nostdlib",
            "-Wl,-T,sdk/app.ld,--gc-sections,--target1-abs,--undefined=newlib_workers_test_entry",
            *objects,
            "-L" + str(profile.library.parent),
            "-Wl,--start-group",
            "-lc",
            "-lm",
            "-lgcc",
            "-Wl,--end-group",
            "-Wl,-Map," + str(out / "target.map"),
            "-o",
            elf,
        ],
        "link-target",
    )
    run(
        [
            sys.executable,
            "sdk/tests/check_newlib_workers.py",
            "--elf",
            elf,
            "--out",
            out / "target-check.json",
        ],
        "target-check",
    )
    evidence_sources = {
        *INPUTS,
        *sources,
        "sdk/check_workers.py",
        "sdk/app.ld",
        "sdk/tests/check_newlib_workers.py",
        "sdk/tests/c_worker_arena_test.c",
        "services/include/threads.h",
        "services/include/stock_services.h",
        "services/include/aspex.h",
        "sdk/include/aspex_sdk.h",
    }
    report = {
        "schema": "aspex.sdk.worker-checks.v1",
        "result": "PASS",
        "compiler_sha256": sha(Path(compiler)),
        "profile": profile.evidence,
        "source_sha256": {name: sha(ROOT / name) for name in sorted(evidence_sources)},
        "commands": commands,
        "target_report_sha256": sha(out / "target-check.json"),
        "host_arena_asan_ubsan": True,
        "arm_newlib_execution": True,
        "original_os_execution": False,
        "physical_device_acceptance": False,
    }
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"result": "PASS", "report": str(out / "report.json")}))


if __name__ == "__main__":
    main()
