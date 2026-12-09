#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise read-only saved-answer display under real allocation/cancellation faults."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import subprocess
from pathlib import Path

from check_engine import HERE, PROJECT, identity_map, run, verify


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    port = build / "source/eigenmath-port"
    receipt = json.loads((build / "build.json").read_text())
    verify(port / "src", identity_map(receipt["generated_engine_sources"]))
    verify(port, identity_map(receipt["generated_port_files"]))
    verify(
        HERE,
        {
            name: receipt["companion_sources"]["compact/" + name]
            for name in ("display_contract.cpp", "format.c")
        },
    )
    output = build / "display-host"
    output.mkdir(exist_ok=False)
    flags = [
        "-O1",
        "-g",
        "-fno-strict-aliasing",
        "-ffunction-sections",
        "-fdata-sections",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-DLINUX",
        *[
            "-I" + str(p)
            for p in (
                HERE,
                port / "include",
                port / "src",
                PROJECT / "sdk/include",
                PROJECT / "services/include",
            )
        ],
    ]
    sources = [
        *sorted((port / "src").glob("*.cpp")),
        port / "port.cpp",
        HERE / "eigensym.c",
        HERE / "eigensym_host.cpp",
        HERE / "format.c",
        HERE / "display_contract.cpp",
    ]
    commands, objects = [], []
    for index, source in enumerate(sources):
        cpp = source.suffix == ".cpp"
        obj = output / (str(index) + ".o")
        commands.append(
            [
                os.environ.get("CXX" if cpp else "CC", "g++" if cpp else "cc"),
                *flags,
                *(
                    ["-std=c++11", "-fno-exceptions", "-fno-rtti", "-Wno-write-strings"]
                    if cpp
                    else ["-std=c11"]
                ),
                "-c",
                str(source),
                "-o",
                str(obj),
            ]
        )
        objects.append(str(obj))
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=int(os.environ.get("ASPEX_COMPACT_JOBS", "4"))
    ) as workers:
        list(workers.map(run, commands))
    binary = output / "display"
    command = [
        os.environ.get("CXX", "g++"),
        *flags,
        *objects,
        "-Wl,--gc-sections",
        "-lm",
        "-o",
        str(binary),
    ]
    (output / "commands.json").write_text(json.dumps([*commands, command], indent=2) + "\n")
    run(command)
    result = subprocess.run(
        [str(binary)],
        text=True,
        capture_output=True,
        check=False,
        env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="halt_on_error=1"),
    )
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    report = {
        "status": "PASS",
        "host_sanitizers": ["address", "undefined"],
        "allocator_owner_check": "live bytes unchanged after every display; zero after reset",
        "heap_budgets": [32768, 49152],
        "original_os_execution": False,
        "production_display_linked": False,
        "build_receipt_sha256": hashlib.sha256((build / "build.json").read_bytes()).hexdigest(),
        "contract_sha256": hashlib.sha256((HERE / "display_contract.cpp").read_bytes()).hexdigest(),
        "result": json.loads(result.stdout),
    }
    (build / "display-host-contract.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
