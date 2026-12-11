#!/usr/bin/env python3
"""Compile the stock Runtime loader and check its file transactions on the host.

The host native-call stub aborts. These checks never execute an application;
the firmware integration runner supplies the original-OS execution evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=ROOT / "build/loader")
    p.add_argument("--apps", type=Path, default=ROOT / "dist/apps")
    p.add_argument("--toolchain-prefix", default=os.getenv("CROSS_COMPILE", "arm-none-eabi-"))
    p.add_argument("--compile-only", action="store_true")
    p.add_argument("--revision", type=int, choices=(19148, 17818), default=19148)
    args = p.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    compiler = shutil.which(args.toolchain_prefix + "gcc")
    if not compiler:
        p.error(
            "ARM toolchain unavailable; add its bin directory to PATH or set --toolchain-prefix"
        )
    commands: list[dict[str, object]] = []
    report: dict[str, object] = {
        "scope": "ARM object build and host file-transaction contracts",
        "arm_application_execution": False,
        "commands": commands,
        "firmware_revision": args.revision,
    }
    environment = dict(os.environ, LC_ALL="C", ASAN_OPTIONS="detect_leaks=0")

    def run(command: Sequence[str | Path], label: str) -> str:
        argv = list(map(str, command))
        done = subprocess.run(
            argv, cwd=ROOT, env=environment, capture_output=True, text=True, check=False
        )
        (out / (label + ".log")).write_text(done.stdout + done.stderr)
        commands.append({"argv": argv, "exit_code": done.returncode, "log": label + ".log"})
        (out / "build.json").write_text(json.dumps(report, indent=2) + "\n")
        if done.returncode:
            raise RuntimeError(label + ": " + done.stderr)
        return done.stdout

    includes = ["-Iruntime/include", "-Iservices/include"]
    target_flags = [f"-DASPEX_STOCK_REVISION={args.revision}"]
    flags = [
        "-mcpu=arm926ej-s",
        "-mthumb",
        "-mthumb-interwork",
        "-mfloat-abi=soft",
        "-Os",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-pic",
        "-fno-common",
        "-fno-stack-protector",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-fno-jump-tables",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-std=c11",
    ]
    report["compiler"] = run([compiler, "--version"], "compiler-version").splitlines()[0]
    for name in ("loader", "manager"):
        run(
            [
                compiler,
                *flags,
                *target_flags,
                *includes,
                "-c",
                "runtime/src/" + name + ".c",
                "-o",
                out / (name + ".o"),
            ],
            name,
        )
    run(
        [
            compiler,
            "-mcpu=arm926ej-s",
            "-mthumb-interwork",
            "-c",
            "runtime/src/call.S",
            "-o",
            out / "call.o",
        ],
        "native-call",
    )
    run([args.toolchain_prefix + "objdump", "-dr", out / "call.o"], "call-disassembly")
    if not args.compile_only:
        paths = [
            args.apps.resolve() / name
            for name in ("aspexnum-1.0.0.axf", "aspexnum-1.1.0.axf", "aspexgfx-1.0.0.axf")
        ]
        if any(not path.exists() for path in paths):
            p.error("build the three SDK examples first, or use --apps with their directory")
        run(
            [
                os.getenv("CC", "cc"),
                "-std=c11",
                "-O1",
                "-g",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-fsanitize=address,undefined",
                "-fno-omit-frame-pointer",
                *target_flags,
                *includes,
                "runtime/src/loader.c",
                "runtime/src/manager.c",
                "runtime/tests/test_loader.c",
                "-o",
                out / "test-loader",
            ],
            "host-compile",
        )
        report["host_contracts"] = json.loads(run([out / "test-loader", *paths], "host-contracts"))
    sources = sorted(
        path
        for directory in ("src", "include", "tests", "tools")
        for path in (ROOT / "runtime" / directory).glob("*")
        if path.is_file()
    )
    sources.append(Path(__file__).resolve())
    sources.append(ROOT / "services/include/aspex.h")
    report["source_sha256"] = {
        str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sources
    }
    report["object_sha256"] = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(out.glob("*.o"))
    }
    (out / "build.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {
                "output": str(out),
                "host_contracts": report.get("host_contracts"),
                "arm_application_execution": False,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
