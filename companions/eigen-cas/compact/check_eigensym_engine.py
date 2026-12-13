#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Full compact Eigen result/oracle and allocation/cancel session transactions."""

from __future__ import annotations

import argparse
import ast
import json
import os
from pathlib import Path
from typing import Any

from check_eigensym import cases, certificates
from check_engine import HERE, verify
from check_paged_math import compile_fixture, execute

SESSION = "D=quote(7)\nQ=quote(9)\na=quote(11)\nlast=quote(1/3)\n"


def literal(matrix: list[list[float]]) -> str:
    def number(value: float) -> str:
        mantissa, marker, exponent = repr(value).partition("e")
        if "." not in mantissa:
            mantissa += ".0"
        return mantissa + marker + exponent

    return "(" + ",".join("(" + ",".join(number(v) for v in row) + ")" for row in matrix) + ")"


def binding(session: str, name: str) -> Any:
    start = name + "=quote("
    line = next(row for row in session.splitlines() if row.startswith(start))
    return ast.literal_eval(line[len(start) : -1])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    receipt = json.loads((build / "build.json").read_text())
    names = (
        "eigensym.c",
        "eigensym_host.cpp",
        "eigensym_adapter.cpp",
        "paged_math_test.cpp",
        "check_paged_math.py",
        "check_eigensym_engine.py",
    )
    verify(HERE, {name: receipt["companion_sources"]["compact/" + name] for name in names})
    port = build / "source/eigenmath-port"
    verify(port / "src", receipt["generated_engine_sources"])
    verify(port, receipt["generated_port_files"])
    output = build / "eigensym-host"
    binary = compile_fixture(port, output)
    rows = []
    for case in cases():
        if case["status"] or len(case["matrix"]) not in (2, 3, 4, 5, 6, 7):
            continue
        if case["name"] in ("subnormal-diagonal", "huge", "tiny-normal"):
            continue  # These binary64 extremes are covered by the direct leaf contract.
        row = execute(
            binary, "eigen(" + literal(case["matrix"]) + ")", session=SESSION, heap_budget=131072
        )
        if row["evaluation_status"] or row["answer"]:
            raise ValueError((case["name"], row))
        d, q = binding(row["session"], "D"), binding(row["session"], "Q")
        n = len(d)
        values = [d[i][i] for i in range(n)]
        residual, orthogonal = certificates(
            case["matrix"], [float(x) for x in values], [float(x) for line in q for x in line]
        )
        if residual > 64 * n * 2**-52 or orthogonal > 64 * n * 2**-52:
            raise ValueError(
                ("Full exported D/Q fails independent oracle", case["name"], residual, orthogonal)
            )
        replay = execute(binary, "last", session=row["session"], heap_budget=131072)
        if replay["answer"] != "1/3\n" or replay["evaluation_status"]:
            raise ValueError("eigen's nil result overwrote Ans")
        rows.append(dict(row, oracle=case["name"], residual=residual, orthogonality=orthogonal))
    for expression, message in (
        ("eigenval(((1,2),(3,4)))", "eigen: matrix is not symmetric"),
        ("eigenval(((1,x),(x,2)))", "eigen: matrix is not real numerical"),
        ("eigenval((1,2))", "eigen: argument is not a square matrix"),
        ("eigenval(((1,0),(0,2)),x)", "eigen: expected one matrix"),
        (
            "eigenval(((1.0e308,1.0e308),(1.0e308,1.0e308)))",
            "eigen: result is outside finite precision range",
        ),
    ):
        row = execute(binary, expression, session=SESSION, heap_budget=131072)
        if row["evaluation_status"] != 1 or row["session"] != SESSION or row["answer"] != message:
            raise ValueError(("Failed input changed transaction", row))
        rows.append(row)
    row = execute(
        binary,
        "eigenval(unit(12))",
        fault="cancel-poll",
        after=4,
        session=SESSION,
        heap_budget=131072,
    )
    if row["evaluation_status"] != 6 or row["session"] != SESSION:
        raise ValueError(("Cancellation changed transaction", row))
    rows.append(row)
    allocations = []
    try:
        for cut in range(1000):
            os.environ["ASPEX_TEST_FAIL_AFTER"] = str(cut)
            row = execute(binary, "eigen(((2,1),(1,2)))", session=SESSION, heap_budget=131072)
            allocations.append(
                {"cut": cut, "status": row["evaluation_status"], "peak": row["engine_peak"]}
            )
            if row["evaluation_status"] == 0:
                break
            if row["evaluation_status"] != 2 or row["session"] != SESSION:
                raise ValueError(("Allocation failure did not preserve D/Q/Ans", cut, row))
        else:
            raise ValueError("Allocation sweep never reached success")
    finally:
        os.environ.pop("ASPEX_TEST_FAIL_AFTER", None)
    result = {
        "schema": "aspex.eigensym-engine.v1",
        "cases": rows,
        "allocation_boundaries": allocations,
        "note": "64-bit host ASan/UBSan uses 128 KiB; exact ARM32/48 quotas are tested separately by check_eigensym_phase.py",
    }
    (output / "report.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"engine_oracles": len(rows), "allocation_boundaries": len(allocations)}))


if __name__ == "__main__":
    main()
