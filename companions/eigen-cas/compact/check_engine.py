#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the compact generated engine's full sanitized host/fault contract."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import cast

HERE = Path(__file__).resolve().parent
PROJECT = Path(
    os.environ.get(
        "ASPEX_SOURCE",
        HERE.parent / "aspex-sdk-snapshot"
        if (HERE.parent / "aspex-sdk-snapshot").is_dir()
        else HERE.parents[2],
    )
).resolve()


def identity_map(value: object) -> dict[str, str]:
    if not isinstance(value, dict):
        raise TypeError("Missing build identity map")
    result = {}
    for name, item in cast(dict[str, object], value).items():
        if not isinstance(item, str):
            raise TypeError("Invalid build identity")
        result[name] = item
    return result


def verify(root: Path, expected: dict[str, str]) -> None:
    for name, value in expected.items():
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("Source escapes its declared root")
        if hashlib.sha256(path.read_bytes()).hexdigest() != value:
            raise ValueError("Source differs from the matched build: " + name)


def run(command: list[str]) -> str:
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode:
        raise RuntimeError(" ".join(command) + "\n" + result.stdout + result.stderr)
    return result.stdout


def check(build: Path) -> dict[str, object]:
    port = build / "source/eigenmath-port"
    decoded_receipt: object = json.loads((build / "build.json").read_text())
    if not isinstance(decoded_receipt, dict):
        raise TypeError("Missing matched build receipt")
    receipt = cast(dict[str, object], decoded_receipt)
    engine_sources = identity_map(receipt.get("generated_engine_sources"))
    verify(port / "src", engine_sources)
    if {p.name for p in (port / "src").iterdir() if p.is_file()} != set(engine_sources):
        raise ValueError("Generated engine has an unlisted source")
    verify(port, identity_map(receipt.get("generated_port_files")))
    sdk_sources = identity_map(receipt.get("sdk_sources"))
    verify(PROJECT, {"sdk/src/paged.c": sdk_sources["sdk/src/paged.c"]})
    companion_sources = identity_map(receipt.get("companion_sources"))
    verify(
        HERE.parent,
        {
            name: companion_sources[name]
            for name in (
                "eigenmath-port/contract.cpp",
                "compact/format.c",
                "compact/format.h",
                "compact/check_engine.py",
                "compact/paged_math.cpp",
                "compact/paged_math.h",
            )
        },
    )
    resources = identity_map(receipt.get("resources"))
    verify(build / "source", {"integral-rules.bin": resources["integral-rules.bin"]})
    with tempfile.TemporaryDirectory(prefix="aspex-compact-engine-") as temporary:
        output = Path(temporary)
        # The exact generated integration rules are read through the same
        # bounded copy interface. Host libm supplies numeric operations here;
        # the separate ARM phase checker exercises actual math AXRT modules.
        rules = (build / "source/integral-rules.bin").read_bytes()
        offsets: list[tuple[int, int]] = []
        at = 0
        for row in rules.split(b"\0")[:-1]:
            offsets.append((at, len(row) + 1))
            at += len(row) + 1
        if at != len(rules) or len(offsets) != 161 or max(n for _, n in offsets) > 256:
            raise ValueError("Generated compact rules do not match the bounded profile")
        bridge = output / "rules.cpp"
        # Host-only rule providers exercise capability boundaries without
        # changing the production resource or exporting a test API in ARM.
        rule_cases = (
            ("f(eigenval(a*x),0)", "f(x,x^2/2)"),
            ("f(sin(eigenvec(a*x)),0)", "f(x,x^2/2)"),
            ("f(x,0,eigenval(a))", "f(x,x^2/2)"),
            ("f(x,0,1+eigenval(a))", "f(x,x^2/2)"),
            ("f(sin(x),eigenval(x))", "f(x,x^2/2)"),
            ("f(x,invg(x))", "f(x,x^2/2)"),
            ("f(x,0,0)", "f(x,x^2/2)"),
            ("f(x,x^2/2,1)",),
            ("f(x,0,1/0)", "f(x,x^2/2)"),
        )
        bridge.write_text(
            "#include <cstring>\nstatic const unsigned char data[]={"
            + ",".join(map(str, rules))
            + "};\nstatic const unsigned bounds[][2]={"
            + ",".join("{" + str(at) + "," + str(size) + "}" for at, size in offsets)
            + "};\nstatic const char* const cases[][3]={"
            + ",".join("{" + ",".join(json.dumps(s) for s in case) + ",0}" for case in rule_cases)
            + "};\nstatic unsigned selected;\n"
            + "void eigen_contract_rules(unsigned n) { selected=n; }\n"
            + "int eigen_read_rule(unsigned i,char* out,unsigned cap) {"
            + "if(selected) {if(i>=3 || !cases[selected-1][i])return 0;"
            + "unsigned n=std::strlen(cases[selected-1][i])+1;if(n>cap)return -1;"
            + "std::memcpy(out,cases[selected-1][i],n);return 1;}"
            + "if(i>=161)return 0; if(bounds[i][1]>cap)return -1;"
            + "std::memcpy(out,data+bounds[i][0],bounds[i][1]);return 1;}\n"
        )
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
            "-DEIGEN_COMPACT_PROFILE",
            "-I" + str(HERE),
            "-I" + str(port / "include"),
            "-I" + str(port / "src"),
            "-I" + str(PROJECT / "sdk/include"),
            "-I" + str(PROJECT / "services/include"),
        ]
        sources = [
            *sorted((port / "src").glob("*.cpp")),
            port / "port.cpp",
            HERE.parent / "eigenmath-port/contract.cpp",
            HERE / "eigensym.c",
            HERE / "eigensym_host.cpp",
            HERE / "nroots.c",
            HERE / "nroots_host.cpp",
            HERE / "format.c",
            HERE / "paged_math.cpp",
            PROJECT / "sdk/src/paged.c",
            bridge,
        ]
        commands = []
        objects = []
        for index, source in enumerate(sources):
            obj = output / (str(index) + ".o")
            cpp = source.suffix == ".cpp"
            options = (
                ["-std=c++11", "-fno-exceptions", "-fno-rtti", "-Wno-write-strings"]
                if cpp
                else ["-std=c11"]
            )
            commands.append(
                [
                    os.environ.get("CXX" if cpp else "CC", "g++" if cpp else "cc"),
                    *flags,
                    *options,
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
        binary = output / "contract"
        run(
            [
                os.environ.get("CXX", "g++"),
                *flags,
                *objects,
                "-Wl,--gc-sections",
                "-lm",
                "-o",
                str(binary),
            ]
        )
        result = subprocess.run(
            [str(binary)],
            text=True,
            capture_output=True,
            check=False,
            env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="halt_on_error=1"),
        )
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        decoded: object = json.loads(result.stdout)
        return {
            "status": "PASS",
            "host_sanitizers": ["address", "undefined"],
            "contract": decoded,
            "target_execution": False,
            "original_os_execution": False,
            "host_heap_budget_bytes": 512 * 1024,
            "numeric_backend": "host libm",
            "generated_alloc_sha256": hashlib.sha256(
                (port / "src/alloc.cpp").read_bytes()
            ).hexdigest(),
            "generated_port_sha256": hashlib.sha256((port / "port.cpp").read_bytes()).hexdigest(),
            "rules_sha256": hashlib.sha256(rules).hexdigest(),
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    result = check(args.build.resolve())
    (args.build / "engine-host-contract.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
