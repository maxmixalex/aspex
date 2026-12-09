#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare restored recurrences with independent exact finite-sum formulas."""

from __future__ import annotations

import argparse
import hashlib
import json
from fractions import Fraction
from math import comb, factorial
from pathlib import Path

from check_engine import HERE, PROJECT, identity_map, verify
from check_paged_math import compile_fixture, execute


def hermite(n: int, x: Fraction) -> Fraction:
    return sum(
        (
            Fraction((-1) ** j * factorial(n), factorial(j) * factorial(n - 2 * j))
            * (2 * x) ** (n - 2 * j)
            for j in range(n // 2 + 1)
        ),
        Fraction(),
    )


def laguerre(n: int, x: Fraction, alpha: int) -> Fraction:
    return sum(
        (Fraction((-1) ** j * comb(n + alpha, n - j), factorial(j)) * x**j for j in range(n + 1)),
        Fraction(),
    )


def legendre(n: int, x: Fraction, order: int = 0) -> Fraction:
    # Only even associated orders are selected, keeping the oracle rational.
    return (1 - x * x) ** (order // 2) * sum(
        (
            Fraction(
                (-1) ** j * factorial(2 * n - 2 * j),
                2**n * factorial(j) * factorial(n - j) * factorial(n - 2 * j - order),
            )
            * x ** (n - 2 * j - order)
            for j in range((n - order) // 2 + 1)
        ),
        Fraction(),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    receipt = json.loads((build / "build.json").read_text())
    port = build / "source/eigenmath-port"
    verify(port / "src", identity_map(receipt["generated_engine_sources"]))
    verify(port, identity_map(receipt["generated_port_files"]))
    names = ("paged_math.cpp", "paged_math.h", "paged_math_test.cpp", "engine.c", "format.c")
    verify(HERE, {name: receipt["companion_sources"]["compact/" + name] for name in names})
    verify(PROJECT, {"sdk/src/paged.c": receipt["sdk_sources"]["sdk/src/paged.c"]})
    binary = compile_fixture(port, build / "polynomial-host")
    cases: list[tuple[str, Fraction]] = []
    for x in (Fraction(-2), Fraction(-1, 3), Fraction(0), Fraction(2, 3)):
        for n in (0, 1, 2, 4, 7, 10):
            cases.append((f"hermite({x},{n})", hermite(n, x)))
            cases.append((f"laguerre({x},{n})", laguerre(n, x, 0)))
            cases.append((f"laguerre({x},{n},2)", laguerre(n, x, 2)))
            cases.append((f"legendre({x},{n})", legendre(n, x)))
        for n in (2, 3, 5, 7):
            cases.append((f"legendre({x},{n},2)", legendre(n, x, 2)))
    records = []
    for expression, expected in cases:
        row = execute(binary, expression, enabled=1)
        if row["evaluation_status"] or row["answer"].strip() != str(expected):
            raise ValueError((expression, str(expected), row))
        records.append({"expression": expression, "answer": str(expected)})
    report = {
        "status": "PASS",
        "case_count": len(records),
        "oracle": "Python Fraction finite coefficient sums, independent of engine recurrences",
        "host_sanitizers": ["address", "undefined"],
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "build_receipt_sha256": hashlib.sha256((build / "build.json").read_bytes()).hexdigest(),
        "cases": records,
    }
    (build / "polynomial-host-contract.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key != "cases"}))


if __name__ == "__main__":
    main()
