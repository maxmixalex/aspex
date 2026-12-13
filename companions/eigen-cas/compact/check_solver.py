#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exact constructed systems and independent analytic roots against the real engine."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from fractions import Fraction
from pathlib import Path

from check_engine import HERE, identity_map, verify
from check_paged_math import compile_fixture, execute


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    receipt = json.loads((build / "build.json").read_text())
    port = build / "source/eigenmath-port"
    verify(port / "src", identity_map(receipt["generated_engine_sources"]))
    verify(port, identity_map(receipt["generated_port_files"]))
    verify(HERE, {"solver.cpp": receipt["companion_sources"]["compact/solver.cpp"]})
    binary = compile_fixture(port, build / "solver-host-contract")
    records = []

    def check(expression: str, expected: str, status: int = 0) -> None:
        row = execute(binary, expression, enabled=1)
        if row["evaluation_status"] != status or row["answer"].strip() != expected:
            raise ValueError((expression, expected, row))
        records.append(row)

    rng = random.Random(0x5017E)
    # Strictly diagonally dominant rational matrices are nonsingular. RHS is
    # independently multiplied from a prescribed rational solution; no oracle
    # shares the evaluator's differentiation or elimination implementation.
    for count in (2, 3, 4):
        variables = ("x", "y", "z", "t")[:count]
        for sample in range(12):
            solution = [Fraction(rng.randrange(-9, 10), rng.randrange(1, 5)) for _ in variables]
            matrix = [[rng.randrange(-3, 4) for _ in variables] for _ in variables]
            for i in range(count):
                matrix[i][i] = sum(abs(x) for x in matrix[i]) + 1
            # A row permutation forces non-leading row selection too.
            if sample % 2:
                matrix[0], matrix[-1] = matrix[-1], matrix[0]
            equations = []
            for matrix_row in matrix:
                right_hand_side = sum(
                    (a * b for a, b in zip(matrix_row, solution, strict=True)), Fraction()
                )
                left_hand_side = "+".join(
                    f"({a})*{x}" for a, x in zip(matrix_row, variables, strict=True)
                )
                equations.append(
                    f"{left_hand_side}=({right_hand_side})"
                    if sample % 2
                    else f"{left_hand_side}-({right_hand_side})"
                )
            expression = "solve((" + ",".join(equations) + "),(" + ",".join(variables) + "))"
            check(expression, "(" + ",".join(map(str, solution)) + ")")
    for left_root, right_root in ((-7, 3), (0, 9), (-2, -1), (3, 3)):
        expected = str(left_root) if left_root == right_root else f"({left_root},{right_root})"
        check(f"solve((x-({left_root}))*(x-({right_root})),x)", expected)
    for expression, expected in (
        ("solve((x+y-3,2*x-y,3*x-3),(x,y))", "(1,2)"),
        ("solve((y-2,x+y-3),(x,y))", "(1,2)"),
        ("solve((x+y-3,2*x-y),(y,x))", "(2,1)"),
        ("solve((x=1,2*x=2),x)", "1"),
        ("x=7\ny=11\nsolve((x+y=3,2*x-y=0),(x,y))\nx+y", "(1,2)\n18"),
        ("x(t)=t+1\nsolve(x^2-1,x)\nx(3)", "(-1,1)\n4"),
        ("nsolve(x=2,x,0,4)", "2"),
        ("nsolve(x,x,0,4)", "0"),
        ("x=9\nnsolve(x-2,x,0,4)\nx", "2\n9"),
    ):
        check(expression, expected)
    numeric = (
        ("nsolve(x^2-2,x,0,2)", math.sqrt(2)),
        ("nsolve(x^3-7,x,0,3)", 7 ** (1 / 3)),
        ("nsolve(exp(x)-5,x,0,3)", math.log(5)),
        ("nsolve(log(x)-2,x,1,10)", math.exp(2)),
        ("nsolve(sin(x),x,3,4)", math.pi),
        ("nsolve(cos(x)-x,x,0,1)", 0.7390851332151607),
        ("nsolve(1.0e-100*(x^2-2),x,0,2)", math.sqrt(2)),
    )
    for expression, numeric_expected in numeric:
        row = execute(binary, expression, enabled=1)
        if row["evaluation_status"] or not math.isclose(
            float(row["answer"]), numeric_expected, rel_tol=5e-10
        ):
            raise ValueError((expression, numeric_expected, row))
        records.append(row)
    for expression, error in (
        ("solve((x+y-3,2*x+2*y-7),(x,y))", "solve: inconsistent system"),
        ("solve((x+y-3,2*x+2*y-6),(x,y))", "solve: underdetermined system"),
        ("solve((x*y-3,x+y-6),(x,y))", "solve: nonlinear system is not supported"),
        ("solve((x+y-3,x-y),(x,x))", "solve: duplicate variable"),
        ("solve(x,x+1)", "solve: unknown must be an explicit variable"),
        ("solve(0,x)", "solve: infinitely many solutions"),
        ("solve(2,x)", "solve: no solution"),
        ("solve(sin(x),x)", "solve: expected a polynomial; use nsolve with a bracket"),
        (
            "solve((x-1)*(x^3-x-1),x)",
            "solve: polynomial not fully factorable; use nroots or nsolve",
        ),
        ("solve((b*x+y-1,x-y),(x,y))", "solve: expected a finite real value"),
        ("nsolve(x^2+1,x,-2,2)", "nsolve: endpoint values must have opposite signs"),
        ("nsolve(x-1,x,2,1)", "nsolve: lower bound must be less than upper bound"),
        ("nsolve(sgn(x-1/3),x,0,1)", "nsolve: bracket did not converge to a finite root"),
    ):
        check(expression, error, 1)
    # Failure must preserve the phase's preexisting a=7 and all real owners;
    # execute's C fixture asserts both, then successfully evaluates a+1 again.
    for expression in ("solve((x+y-3,2*x-y),(x,y))", "nsolve(cos(x)-x,x,0,1)"):
        row = execute(binary, expression, "cancel-poll", 0, enabled=1)
        if row["evaluation_status"] != 6 or row["retained"]:
            raise ValueError(("cancellation", row))
        records.append(row)
    report = {
        "status": "PASS",
        "case_count": len(records),
        "oracle": "prescribed Fraction solutions / independent matrix-vector products and analytic roots",
        "host_sanitizers": ["address", "undefined"],
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "build_receipt_sha256": hashlib.sha256((build / "build.json").read_bytes()).hexdigest(),
        "cases": records,
    }
    (build / "solver-host-contract.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}))


if __name__ == "__main__":
    main()
