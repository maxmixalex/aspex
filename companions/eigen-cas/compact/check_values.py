#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise ordered lists, retained tensor dimensions and lossless value replay."""

from __future__ import annotations

import argparse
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
    inputs = [
        "values_contract.cpp",
        "values.cpp",
        "values_codec.cpp",
        "values.h",
        "prepare_values.py",
        "format.c",
    ]
    numeric = []
    if "compact/eigensym.c" in receipt["companion_sources"]:
        inputs += ["eigensym.c", "eigensym_host.cpp", "eigensym_api.h"]
        numeric = [
            HERE / "eigensym.c",
            HERE / "eigensym_host.cpp",
            HERE / "nroots.c",
            HERE / "nroots_host.cpp",
        ]
    verify(HERE, {name: receipt["companion_sources"]["compact/" + name] for name in inputs})
    output = build / "values-host"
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
        HERE / "format.c",
        *numeric,
        HERE / "values_contract.cpp",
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
    # A single compiler also keeps this optional contract usable on small hosts.
    for compile_command in commands:
        run(compile_command)
    binary = output / "values"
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
        "semantic_types": ["ordered list", "tensor rank and axis lengths", "value-only replay"],
        "build_receipt_sha256": hashlib.sha256((build / "build.json").read_bytes()).hexdigest(),
        "contract_sha256": hashlib.sha256((HERE / "values_contract.cpp").read_bytes()).hexdigest(),
        "result": json.loads(result.stdout),
    }
    (build / "values-host-contract.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
