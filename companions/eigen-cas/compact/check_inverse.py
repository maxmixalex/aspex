#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exact-rational inverse oracles and real engine phase failure transactions."""

from __future__ import annotations

import argparse
import ast
import itertools
import json
import math
import os
from fractions import Fraction
from pathlib import Path
from typing import Any

from check_engine import HERE, verify
from check_paged_math import compile_fixture, execute

SESSION = "a=quote(7)\nD=quote(11)\nQ=quote(13)\nlast=quote(1/3)\n"


def literal(matrix: list[list[float]]) -> str:
    def number(value: float) -> str:
        mantissa, marker, exponent = repr(value).partition("e")
        if "." not in mantissa:
            mantissa += ".0"
        return mantissa + marker + exponent

    return "(" + ",".join("(" + ",".join(number(v) for v in row) + ")" for row in matrix) + ")"


def binding(session: str, name: str) -> list[list[float]]:
    start = name + "=quote("
    line = next(row for row in session.splitlines() if row.startswith(start))
    value = ast.literal_eval(line[len(start) : -1])
    if not isinstance(value, tuple) or not value:
        raise ValueError("Missing ordinary numerical matrix in saved session")
    result: list[list[float]] = []
    for row in value:
        if not isinstance(row, tuple) or len(row) != len(value):
            raise ValueError("Inverse lost its square tensor shape")
        if any(type(item) not in (int, float) or not math.isfinite(item) for item in row):
            raise ValueError("Inverse published a nonfinite or nonnumeric value")
        result.append([float(item) for item in row])
    return result


def determinant(matrix: list[list[Fraction]]) -> Fraction:
    """Leibniz permutation sum; no floating pivot or elimination code."""
    total = Fraction(0)
    for permutation in itertools.permutations(range(len(matrix))):
        inversions = sum(
            permutation[i] > permutation[j]
            for i in range(len(matrix))
            for j in range(i + 1, len(matrix))
        )
        product = Fraction((-1) ** inversions)
        for i, j in enumerate(permutation):
            product *= matrix[i][j]
        total += product
    return total


def cofactor_inverse(matrix: list[list[float]]) -> list[list[Fraction]]:
    exact = [[Fraction(value) for value in row] for row in matrix]
    divisor = determinant(exact)
    if not divisor:
        raise ValueError("Oracle fixture is singular")
    n = len(exact)
    return [
        [
            (-1) ** (i + j)
            * determinant([[exact[r][c] for c in range(n) if c != i] for r in range(n) if r != j])
            / divisor
            for j in range(n)
        ]
        for i in range(n)
    ]


def norm(matrix: list[list[Fraction]]) -> Fraction:
    return max(sum(map(abs, row), Fraction(0)) for row in matrix)


def oracle(
    matrix: list[list[float]], actual: list[list[float]], expected: list[list[Fraction]]
) -> dict[str, float]:
    n = len(matrix)
    if len(actual) != n:
        raise ValueError("Inverse dimension changed")
    a = [[Fraction(value) for value in row] for row in matrix]
    x = [[Fraction(value) for value in row] for row in actual]
    tolerance = Fraction(512 * n, 1 << 52)
    residuals = []
    for first, second in ((a, x), (x, a)):
        residuals.append(
            norm(
                [
                    [
                        sum((first[i][k] * second[k][j] for k in range(n)), Fraction(0)) - (i == j)
                        for j in range(n)
                    ]
                    for i in range(n)
                ]
            )
        )
    error = norm([[x[i][j] - expected[i][j] for j in range(n)] for i in range(n)]) / norm(expected)
    if max(*residuals, error) > tolerance:
        raise ValueError(("Exact Fraction inverse oracle", residuals, error, tolerance))
    return {
        "left_residual": float(residuals[0]),
        "right_residual": float(residuals[1]),
        "relative_forward_error": float(error),
    }


def cases() -> list[tuple[str, list[list[float]], list[list[Fraction]]]]:
    matrices = [
        ("subnormal-pivot", [[1.0e-309, 1.0], [1.0, 0.0]]),
        ("small-pivot", [[1.0e-200, 1.0], [1.0, 0.0]]),
        ("swap", [[0.0, -3.0], [2.0, 7.0]]),
        ("general", [[1.0, 2.0], [3.0, 4.0]]),
        ("nonsymmetric", [[0.0, 2.0, -1.0], [3.0, 1.0, 2.0], [1.0, 0.0, 4.0]]),
        ("subnormal-output", [[1.0e308, 0.0], [0.0, -1.0e308]]),
        ("large-output", [[1.0e-308, 0.0], [0.0, -1.0e-308]]),
    ]
    for exponent in (-500, 500):
        scale = 2.0**exponent
        matrices.append((f"scaled-{exponent}", [[2.0 * scale, scale], [-scale, 3.0 * scale]]))
    result = [(name, matrix, cofactor_inverse(matrix)) for name, matrix in matrices]
    # Sherman-Morrison provides an independent formula for any tested order.
    # All entries are dyadic, so construction itself introduces no rounding.
    for n in (3, 4, 6, 8):
        u = [Fraction(1 + i % 2) for i in range(n)]
        v = [Fraction(1 + j % 3, 16) for j in range(n)]
        divisor = 1 + sum((u[i] * v[i] for i in range(n)), Fraction(0))
        matrix = [[float((i == j) + u[i] * v[j]) for j in range(n)] for i in range(n)]
        expected = [[Fraction(i == j) - u[i] * v[j] / divisor for j in range(n)] for i in range(n)]
        result.append((f"rank-one-{n}", matrix, expected))
    return result


def check(binary: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def run(expression: str, budget: int, **options: Any) -> dict[str, Any]:
        row = execute(binary, expression, session=SESSION, heap_budget=budget, **options)
        row["heap_budget"] = budget
        if row["entry_result"] or row["engine_peak"] > budget or row["retained"]:
            raise ValueError(("Inverse ownership/budget", row))
        if row["evaluation_status"] and row["session"] != SESSION:
            raise ValueError(("Failed inverse changed the saved session", row))
        rows.append(row)
        return row

    for budget in (32768, 49152):
        for operation in ("inv", "invg"):
            for name, matrix, expected in cases():
                row = run("m=" + literal(matrix) + "\nr=" + operation + "(m)\nr", budget)
                if row["evaluation_status"] or binding(row["session"], "m") != matrix:
                    raise ValueError(("Valid inverse/input immutability", name, row))
                row["case"] = name
                row["operation"] = operation
                row.update(oracle(matrix, binding(row["session"], "r"), expected))
        for expression, answer in (
            ("inv(((1,2),(3,4)))", "((-2,1),(3/2,-1/2))\n"),
            ("invg(((1,2),(3,4)))", "((-2,1),(3/2,-1/2))\n"),
            ("invg(((1/3,1/2),(1/5,1/7)))", "((-30/11,105/11),(42/11,-70/11))\n"),
            ("invg(((0,2),(3,4)))", "((-2/3,1/3),(1/2,0))\n"),
            ("invg(float(unit(12)))[1,1]", "1\n"),
            ("inv(((x,1),(1,0)))", "((0,1),(1,-x))\n"),
            ("inv(z)", "inv(z)\n"),
            ("inv(float(unit(12)))[1,1]", "1\n"),
        ):
            row = run(expression, budget)
            if row["evaluation_status"] or row["answer"] != answer:
                raise ValueError(("Unchanged exact/symbolic inverse", row))
        rejected = (
            "inv()",
            "inv(((1,2),(3,4)),9)",
            "inv(((1.0,2.0),(2.0,4.0)))",
            "inv(((0.0,0.0),(0.0,0.0)))",
            "inv(((1.0,1.0),(1.0,1.0000000000000002)))",
            "inv(((1.0e-309,0.0),(0.0,1.0e-309)))",
            "inv(((1.0e308,0.0),(0.0,1.0e-308)))",
            "inv(((1.0e308*1.0e308,0.0),(0.0,1.0)))",
            "inv(((exp(1000.0)-exp(1000.0),1.0),(0.0,1.0)))",
            "invg()",
            "invg(((1,2),(3,4)),9)",
            "invg(((x,1),(1,0)))",
            "invg(((sqrt(-1),1),(1,0)))",
            "invg(z)",
            "invg((1,2))",
            "invg(((1,2,3),(4,5,6)))",
            "invg(((1,2),(2,4)))",
            "invg(((1.0,2.0),(2.0,4.0)))",
            "invg(((1.0e308,0.0),(0.0,1.0e-308)))",
        )
        for expression in rejected:
            row = run("a=99\n" + expression, budget)
            if row["evaluation_status"] != 1:
                raise ValueError(("Inverse must fail explicitly", row))
        for after in (0, 1, 5, 10, 20):
            row = run("a=99\ninv(float(unit(12)))[1,1]", budget, fault="cancel-poll", after=after)
            if row["evaluation_status"] != 6:
                raise ValueError(("Inverse cancellation not observed", row))
            row = run("a=99\ninvg(float(unit(12)))[1,1]", budget, fault="cancel-poll", after=after)
            if row["evaluation_status"] != 6:
                raise ValueError(("Gaussian inverse cancellation not observed", row))
        previous_work = os.environ.get("ASPEX_TEST_WORK")
        try:
            os.environ["ASPEX_TEST_WORK"] = "2000"
            row = run("a=99\ninv(float(unit(12)))[1,1]", budget)
            if row["evaluation_status"] != 3:
                raise ValueError(("Inverse work limit not observed", row))
            row = run("a=99\ninvg(float(unit(12)))[1,1]", budget)
            if row["evaluation_status"] != 3:
                raise ValueError(("Gaussian inverse work limit not observed", row))
        finally:
            if previous_work is None:
                os.environ.pop("ASPEX_TEST_WORK", None)
            else:
                os.environ["ASPEX_TEST_WORK"] = previous_work
        previous = os.environ.get("ASPEX_TEST_FAIL_AFTER")
        try:
            for operation in ("inv", "invg"):
                expression = "a=99\n" + operation + "(((0.0,2.0,-1.0),(3.0,1.0,2.0),(1.0,0.0,4.0)))"
                for fail_after in range(256):
                    os.environ["ASPEX_TEST_FAIL_AFTER"] = str(fail_after)
                    row = run(expression, budget)
                    row["allocation_failure_after"] = fail_after
                    if row["evaluation_status"] == 0:
                        break
                    if row["evaluation_status"] != 2:
                        raise ValueError(("Inverse allocation failure contract", row))
                else:
                    raise ValueError(
                        "Inverse never succeeded after all bounded allocation failures"
                    )
        finally:
            if previous is None:
                os.environ.pop("ASPEX_TEST_FAIL_AFTER", None)
            else:
                os.environ["ASPEX_TEST_FAIL_AFTER"] = previous
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    receipt = json.loads((build / "build.json").read_text())
    for name in ("inverse.cpp", "prepare_inverse.py", "check_inverse.py", "paged_math_test.cpp"):
        verify(HERE, {name: receipt["companion_sources"]["compact/" + name]})
    port = build / "source/eigenmath-port"
    verify(port / "src", receipt["generated_engine_sources"])
    verify(port, receipt["generated_port_files"])
    if "compact_inverse.cpp" not in receipt["generated_engine_sources"]:
        raise ValueError("Matched build does not contain the inverse repair")
    output = args.output.resolve() if args.output else build / "inverse-host"
    binary = compile_fixture(port, output)
    rows = check(binary)
    (output / "report.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(json.dumps({"cases": len(rows), "max_peak": max(row["engine_peak"] for row in rows)}))


if __name__ == "__main__":
    main()
