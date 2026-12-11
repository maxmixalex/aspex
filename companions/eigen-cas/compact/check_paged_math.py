#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare real numeric determinants and inject pager faults into the compact engine."""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import subprocess
from pathlib import Path
from typing import Any, cast

from check_engine import HERE, PROJECT, identity_map, verify

FIELDS = (
    "entry_result",
    "evaluation_status",
    "engine_peak",
    "matrices",
    "logical_bytes",
    "ram_bytes",
    "page_reads",
    "page_writes",
    "cleanup_failures",
    "retained",
    "reads",
    "writes",
    "seeks",
    "io_calls",
    "ram_matrices",
    "row_cached_matrices",
)
PRESSURE = "a=99\ndet(float(2*unit(12)))"
CASES = (
    ("det(float(2*unit(12)))", 4096.0, True),
    ("det(float(2*unit(16)))", 65536.0, True),
    ("m=float(2*unit(12))\nm[1,1]=0.0\nm[1,2]=3.0\nm[2,1]=2.0\ndet(m)", -6144.0, True),
    ("m=float(unit(12))\nm[1,2]=0.5\nm[2,1]=0.25\ndet(m)", 0.875, True),
    ("m=float(unit(12))\nm[12,12]=0.0\ndet(m)", 0.0, True),
    ("m=float(unit(12))\nm[1,1]=0.0\ndet(m)", 0.0, True),
    ("det(float(hilbert(12)))", None, True),
    ("z=det(float(hilbert(12)))\nz", None, True),
    ("m=float(unit(12))\nm[1,1]=-0.0\nm[1,2]=1.0\nm[2,1]=-1.0\nz=det(m)\nz", 1.0, True),
    ("det(2*unit(12))", 4096.0, False),
    ("m=float(unit(12))\nm[1,1]=1\ndet(m)", 1.0, False),
    ("det(float(2*unit(24)))", 16777216.0, True),
)


def compile_fixture(port: Path, output: Path, policy: int = 0) -> Path:
    if policy not in (0, 1, 2):
        raise ValueError("Unknown compiled matrix policy")
    output.mkdir(parents=True, exist_ok=False)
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
        f"-DCAS_MATRIX_POLICY={policy}",
        *[
            "-I" + str(path)
            for path in (
                HERE,
                port,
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
        HERE / "paged_math.cpp",
        HERE / "paged_math_test.cpp",
        HERE / "engine.c",
        HERE / "eigensym.c",
        HERE / "eigensym_host.cpp",
        HERE / "nroots.c",
        HERE / "nroots_host.cpp",
        HERE / "format.c",
        PROJECT / "sdk/src/paged.c",
    ]
    commands = []
    objects = []
    for index, source in enumerate(sources):
        cpp = source.suffix == ".cpp"
        obj = output / (str(index) + ".o")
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

    def run(command: list[str]) -> None:
        result = subprocess.run(command, text=True, capture_output=True, check=False)
        if result.returncode:
            raise RuntimeError(" ".join(command) + "\n" + result.stdout + result.stderr)

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=int(os.environ.get("ASPEX_COMPACT_JOBS", "4"))
    ) as workers:
        list(workers.map(run, commands))
    binary = output / "paged-math"
    command = [
        os.environ.get("CXX", "g++"),
        *flags,
        *objects,
        "-Wl,--gc-sections",
        "-Wl,--wrap=eigen_set_interrupt",
        "-Wl,--wrap=eigen_finish_answer",
        "-lm",
        "-o",
        str(binary),
    ]
    run(command)
    (output / "commands.json").write_text(json.dumps([*commands, command], indent=2) + "\n")
    return binary


def execute(
    binary: Path,
    expression: str,
    fault: str = "none",
    after: int = 0,
    enabled: int = 2,
    session: str | None = None,
    heap_budget: int | None = None,
    compact_session: bool = False,
) -> dict[str, Any]:
    environment = dict(os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="halt_on_error=1")
    if session is not None:
        environment["ASPEX_TEST_SESSION"] = session
    if heap_budget is not None:
        environment["ASPEX_TEST_HEAP"] = str(heap_budget)
    if compact_session:
        environment["ASPEX_TEST_COMPACT_SESSION"] = "1"
    result = subprocess.run(
        [str(binary), fault, str(after), str(int(enabled)), expression],
        text=True,
        capture_output=True,
        check=False,
        env=environment,
    )
    if result.returncode:
        raise RuntimeError(
            f"{fault=} {after=} {enabled=} {expression=}\n" + result.stdout + result.stderr
        )
    first, rest = result.stdout.split("\n", 1)
    answer, session = rest.split("\036", 1)
    values = [int(value) for value in first.split()]
    if len(values) != len(FIELDS):
        raise ValueError("Pager fixture report layout changed")
    return dict(
        zip(FIELDS, values, strict=True),
        answer=answer,
        session=session,
        expression=expression,
        fault=fault,
        after=after,
        enabled=enabled,
    )


def check_cases(binary: Path, output: Path) -> dict[str, Any]:
    records: list[dict[str, Any]] = []

    def record(row: dict[str, Any]) -> None:
        records.append(row)
        temporary = output.with_suffix(".tmp")
        temporary.write_text(json.dumps({"complete": False, "cases": records}, indent=2) + "\n")
        temporary.replace(output)

    # These are real engine transactions using exact-size borrowed buffers.
    # The fixture separately checks the returned owner and the unchanged old
    # session before committing/releasing a replacement.
    prior = "a=quote(7)\n"
    for expression, session in (
        ("a+1", prior),
        ("2+2" + " " * 4092, prior),
        ("a+1", prior + "#" + " " * (4095 - len(prior) - 1)),
    ):
        full = execute(binary, expression, enabled=1, session=session)
        compact = execute(binary, expression, enabled=1, session=session, compact_session=True)
        record(compact)
        if compact["evaluation_status"] or any(
            compact[key] != full[key] for key in ("answer", "session")
        ):
            raise ValueError("Compacted phase buffers changed complete source/session capacity")
    for fault, expression, expected_status in (("allocate", "a+1", 2), ("none", "a=99\n1/0", 1)):
        row = execute(binary, expression, fault, enabled=1, session=prior, compact_session=True)
        record(row)
        if (
            row["evaluation_status"] != expected_status
            or row["session"] != prior
            or row["retained"]
        ):
            raise ValueError("Failed compact session export changed its previous owner")

    # A converted tensor may share immutable positive-zero atoms. Updating one
    # cell must leave its neighbours and the original exact binding unchanged;
    # existing binary64 negative zero must retain its session bit pattern.
    for expression, answer, bindings in (
        (
            "a=(0,0,-0.0,0.0)\nb=float(a)\nb[1]=7\nb",
            "(7,0,-0,0)\n",
            ("a=quote((0,0,-0.0,0.0))", "b=quote((7,0.0,-0.0,0.0))"),
        ),
        (
            "a=((0,0),(0,0))\nb=float(a)\nb[1,1]=1\nb",
            "((1,0),(0,0))\n",
            ("a=quote(((0,0),(0,0)))", "b=quote(((1,0.0),(0.0,0.0)))"),
        ),
        (
            "float((0,-0.0,0,0.0))",
            "(0,-0,0,0)\n",
            ("last=quote((0.0,-0.0,0.0,0.0))",),
        ),
    ):
        row = execute(binary, expression, enabled=1)
        record(row)
        if (
            row["entry_result"]
            or row["evaluation_status"]
            or row["retained"]
            or row["answer"] != answer
            or not set(bindings) <= set(row["session"].splitlines())
        ):
            raise ValueError("Tensor zero sharing changed an independent value or binding")

    for expression, expected, paged in CASES:
        baseline = execute(binary, expression, enabled=False)
        record(baseline)
        candidate = execute(binary, expression)
        record(candidate)
        if candidate["evaluation_status"] != 0 or bool(candidate["matrices"]) != paged:
            raise ValueError("Numeric determinant did not take its declared route")
        if "unit(24)" in expression:
            if baseline["evaluation_status"] != 1 or "stack" not in baseline["answer"]:
                raise ValueError("Original large-matrix stack boundary changed")
        elif (
            baseline["evaluation_status"] != 0
            or baseline["answer"] != candidate["answer"]
            or baseline["session"] != candidate["session"]
        ):
            raise ValueError("Numeric result differs from the upstream operation order")
        if expected is not None and float(candidate["answer"]) != expected:
            raise ValueError("Determinant differs from its independent mathematical oracle")
        if paged and not (candidate["page_reads"] and candidate["page_writes"]):
            raise ValueError("Matrix never used its actual backing store")
        resident = execute(binary, expression, enabled=1)
        record(resident)
        if (
            resident["evaluation_status"] != 0
            or resident["answer"] != candidate["answer"]
            or resident["session"] != candidate["session"]
        ):
            raise ValueError("Resident and paged determinants differ")
        if paged and (resident["ram_matrices"] != 1 or resident["io_calls"]):
            raise ValueError("Available RAM was not used before backing I/O")
        if paged:
            scalar = execute(binary, expression, enabled=3)
            record(scalar)
            if (
                scalar["evaluation_status"]
                or scalar["answer"] != candidate["answer"]
                or scalar["session"] != candidate["session"]
                or scalar["row_cached_matrices"]
            ):
                raise ValueError("Row-cache refusal did not preserve the bounded scalar fallback")
        if not math.isfinite(float(candidate["answer"])):
            raise ValueError("Nonfinite determinant")
    baseline = execute(binary, PRESSURE)
    record(baseline)
    for operation in ("read", "write", "seek"):
        for point in range(baseline[operation + "s"]):
            row = execute(binary, PRESSURE, operation, point)
            record(row)
            if row["evaluation_status"] != 1 or row["retained"]:
                raise ValueError("I/O failure did not roll back and recover")
    for operation in ("allocate", "open", "space", "unknown-space", "host-owned", "dirty"):
        row = execute(binary, PRESSURE, operation)
        record(row)
        if row["evaluation_status"] != (2 if operation == "allocate" else 1) or row["retained"]:
            raise ValueError("Creation failure did not preserve the previous session")
    for operation in ("close", "release"):
        row = execute(binary, PRESSURE, operation)
        record(row)
        if row["evaluation_status"] != 0 or row["cleanup_failures"] != 1 or row["retained"]:
            raise ValueError("Retryable cleanup did not retire its real owner")
    for operation in ("close-always", "release-always"):
        row = execute(binary, PRESSURE, operation)
        record(row)
        if (
            row["entry_result"] == 0
            or row["evaluation_status"] != 1
            or row["retained"] != 1
            or row["cleanup_failures"] != 2
        ):
            raise ValueError("Permanent cleanup failure was allowed to reenter")
    for point in (0, baseline["io_calls"] // 2):
        row = execute(binary, PRESSURE, "cancel", point)
        record(row)
        if row["evaluation_status"] != 6 or row["retained"]:
            raise ValueError("In-flight matrix cancellation did not roll back")
    for operation in ("cancel-ram", "release", "release-always"):
        row = execute(binary, PRESSURE, operation, enabled=1)
        record(row)
        expected = 6 if operation == "cancel-ram" else 1 if operation == "release-always" else 0
        if row["evaluation_status"] != expected or row["retained"] != int(
            operation == "release-always"
        ):
            raise ValueError("RAM cancellation or cleanup ownership failed")
    for operation in ("no-service", "host-owned", "dirty", "unknown-space"):
        row = execute(binary, PRESSURE, operation, enabled=1)
        record(row)
        if row["evaluation_status"] or row["ram_matrices"] != 1 or row["io_calls"]:
            raise ValueError("Available RAM incorrectly depended on writable backing storage")
    diagonal = next(
        row
        for row in records
        if row["expression"] == "det(float(2*unit(24)))" and row["enabled"] == 2
    )
    if diagonal["page_reads"] >= 270 or diagonal["page_writes"] >= 154:
        raise ValueError("Paged diagonal I/O did not improve over the recorded algorithm")
    report = {
        "status": "PASS",
        "complete": True,
        "cases": records,
        "case_count": len(records),
        "host_sanitizers": ["address", "undefined"],
        "host_heap_budget_bytes": 512 * 1024,
        "original_os_execution": False,
        "physical_hardware_execution": False,
    }
    output.write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    receipt = cast(dict[str, Any], json.loads((build / "build.json").read_text()))
    port = build / "source/eigenmath-port"
    verify(port / "src", identity_map(receipt["generated_engine_sources"]))
    verify(port, identity_map(receipt["generated_port_files"]))
    names = (
        "paged_math.cpp",
        "paged_math.h",
        "paged_math_test.cpp",
        "engine.c",
        "check_paged_math.py",
    )
    verify(HERE, {name: receipt["companion_sources"]["compact/" + name] for name in names})
    verify(PROJECT, {"sdk/src/paged.c": receipt["sdk_sources"]["sdk/src/paged.c"]})
    binary = compile_fixture(port, build / "paged-math-host")
    report = check_cases(binary, build / "paged-math-host-contract.json")
    print(
        json.dumps(
            {
                "status": report["status"],
                "case_count": report["case_count"],
                "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            }
        )
    )


if __name__ == "__main__":
    main()
