#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare the three frozen matrix policies with independent determinant oracles."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
from fractions import Fraction
from pathlib import Path

from check_engine import HERE, identity_map, verify
from check_paged_math import compile_fixture, execute

HOST_HEAP = 131072


def exact_determinant(matrix: list[list[Fraction]]) -> Fraction:
    """Independent exact arithmetic; no production floating pivot decisions."""
    work = [row.copy() for row in matrix]
    determinant = Fraction(1)
    for column in range(len(work)):
        pivot = next((row for row in range(column, len(work)) if work[row][column]), None)
        if pivot is None:
            return Fraction(0)
        if pivot != column:
            work[column], work[pivot] = work[pivot], work[column]
            determinant = -determinant
        value = work[column][column]
        determinant *= value
        for row in range(column + 1, len(work)):
            factor = work[row][column] / value
            for index in range(column + 1, len(work)):
                work[row][index] -= factor * work[column][index]
            work[row][column] = Fraction(0)
    return determinant


def accuracy_cases() -> list[tuple[str, list[list[Fraction]]]]:
    def identity(diagonal: int = 1) -> list[list[Fraction]]:
        return [
            [Fraction(diagonal if row == column else 0) for column in range(24)]
            for row in range(24)
        ]

    swapped = identity(2)
    swapped[0][0], swapped[0][1], swapped[1][0] = Fraction(0), Fraction(3), Fraction(2)
    singular = identity()
    singular[-1][-1] = Fraction(0)
    fractional = identity()
    fractional[0][1], fractional[1][0] = Fraction(1, 2), Fraction(1, 4)
    dense = [[Fraction(2 if row == column else 1) for column in range(24)] for row in range(24)]
    vector = "(" + ",".join("1" for _ in range(24)) + ")"
    return [
        ("m=float(2*unit(24))\nm[1,1]=0.0\nm[1,2]=3.0\nm[2,1]=2.0\ndet(m)", swapped),
        ("m=float(unit(24))\nm[24,24]=0.0\ndet(m)", singular),
        ("m=float(unit(24))\nm[1,2]=0.5\nm[2,1]=0.25\ndet(m)", fractional),
        (f"det(float(unit(24)+outer({vector},{vector})))", dense),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "builds", nargs=3, type=Path, help="auto paged legacy-paged builds, in order"
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    records = []
    build_records = []
    for policy, path in enumerate(args.builds):
        build = path.resolve()
        receipt = json.loads((build / "build.json").read_text())
        name = ("auto", "paged", "legacy-paged")[policy]
        if receipt["profile"]["matrix_policy"] != name:
            raise ValueError("Comparison builds are out of order")
        port = build / "source/eigenmath-port"
        verify(port / "src", identity_map(receipt["generated_engine_sources"]))
        verify(HERE, {"paged_math.cpp": receipt["companion_sources"]["compact/paged_math.cpp"]})
        binary = compile_fixture(port, build / "matrix-policy-host", policy)
        build_records.append(
            {
                "policy": name,
                "build_receipt_sha256": hashlib.sha256(
                    (build / "build.json").read_bytes()
                ).hexdigest(),
                "host_binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
                "host_commands_sha256": hashlib.sha256(
                    (binary.parent / "commands.json").read_bytes()
                ).hexdigest(),
                "engine_sha256": receipt["modules"]["engine"]["sha256"],
            }
        )
        for expression, expected in (
            ("det(float(2*unit(24)))", "16777216"),
            ("m=float(2*unit(12))\nm[1,1]=0.0\nm[1,2]=3.0\nm[2,1]=2.0\ndet(m)", "-6144"),
            ("m=float(unit(12))\nm[12,12]=0.0\ndet(m)", "0"),
        ):
            row = execute(binary, expression, enabled=1, session="", heap_budget=HOST_HEAP)
            if row["evaluation_status"] or row["answer"].strip() != expected or row["retained"]:
                raise ValueError((name, expression, row))
            if "unit(24)" in expression:
                expected_io = ((0, 0), (111, 9), (270, 154))[policy]
                if (row["page_reads"], row["page_writes"]) != expected_io:
                    raise ValueError(("Policy I/O differed from original sequence", name, row))
            records.append(dict(row, policy=name))
        for expression, matrix in accuracy_cases():
            expected_fraction = exact_determinant(matrix)
            row = execute(binary, expression, enabled=1, session="", heap_budget=HOST_HEAP)
            if row["entry_result"] or row["evaluation_status"] or row["retained"]:
                raise ValueError(("24x24 exact-oracle ownership", name, row))
            observed = float(row["answer"].strip())
            expected_value = float(expected_fraction)
            error = abs(observed - expected_value)
            if not math.isfinite(observed) or error > 2e-12 * max(1.0, abs(expected_value)):
                raise ValueError(("24x24 exact determinant oracle", name, row, expected_fraction))
            data = struct.pack("<576d", *(float(value) for line in matrix for value in line))
            records.append(
                dict(
                    row,
                    policy=name,
                    exact_determinant=str(expected_fraction),
                    absolute_error=error,
                    scaled_error=error / max(1.0, abs(expected_value)),
                    input_binary64_sha256=hashlib.sha256(data).hexdigest(),
                )
            )
        if policy:
            for fault in ("read", "write", "cancel", "close-always", "release-always"):
                row = execute(
                    binary,
                    "det(float(2*unit(24)))",
                    fault,
                    enabled=1,
                    session="",
                    heap_budget=HOST_HEAP,
                )
                if row["evaluation_status"] != (6 if fault == "cancel" else 1):
                    raise ValueError(("Policy fault boundary", name, fault, row))
                records.append(dict(row, policy=name))
    report = {
        "status": "PASS",
        "case_count": len(records),
        "cases": records,
        "builds": build_records,
        "host_sanitizers": ["address", "undefined"],
        "host_heap_bytes": HOST_HEAP,
        "host_heap_scope": "Same 64-bit sanitizer quota for all policies; not a production ARM quota.",
        "original_os_execution": False,
        "physical_hardware_execution": False,
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}))


if __name__ == "__main__":
    main()
