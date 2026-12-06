#!/usr/bin/env python3
"""Run small host ownership/adapter checks; never execute target ARM code."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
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
            "external/fatfs/ff.c",
            "external/fatfs/ffunicode.c",
            out / "port.o",
            "-o",
            out / "storage-port-test",
        ],
        "compile-storage-port",
    )
    run([out / "storage-port-test"], "storage-port-test")
    sources = [
        ROOT / name
        for name in [
            "sdk/check.py",
            "sdk/src/newlib_port.c",
            "sdk/tests/port_test.c",
            "sdk/tests/storage_port_test.c",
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
        "schema": "aspex.sdk.host-checks.v1",
        "result": "pass",
        "target_newlib_execution": False,
        "arm_execution": False,
        "commands": commands,
        "source_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources
        },
    }
    (out / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {"result": "pass", "report": str(out / "verification.json"), "arm_execution": False},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
