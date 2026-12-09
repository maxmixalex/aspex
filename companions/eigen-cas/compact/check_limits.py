#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent local-coefficient oracles for proved exact symbolic limits."""

from __future__ import annotations

import argparse
import hashlib
import json
from fractions import Fraction
from math import comb
from pathlib import Path
from typing import Any

from check_engine import HERE, identity_map, verify
from check_paged_math import compile_fixture, execute


def polynomial(point: Fraction, order: int, coefficient: Fraction) -> str:
    # Expand coefficient*(x-point)^order*(1+(x-point)^2) using only Python
    # Fraction/binomial arithmetic. The known leading local coefficient is
    # independent of the evaluator's differentiation and simplification.
    terms: dict[int, Fraction] = {}
    for degree in (order, order + 2):
        for exponent in range(degree + 1):
            terms[exponent] = terms.get(exponent, Fraction()) + (
                coefficient * comb(degree, exponent) * (-point) ** (degree - exponent)
            )
    return "+".join(f"({value})*x^{power}" for power, value in terms.items() if value)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    receipt = json.loads((build / "build.json").read_text())
    port = build / "source/eigenmath-port"
    verify(port / "src", identity_map(receipt["generated_engine_sources"]))
    verify(port, identity_map(receipt["generated_port_files"]))
    verify(HERE, {"limit.cpp": receipt["companion_sources"]["compact/limit.cpp"]})
    binary = compile_fixture(port, build / "limits-host")
    records = []

    def check(expression: str, answer: str, status: int = 0, **options: Any) -> dict[str, Any]:
        row = execute(binary, expression, enabled=1, **options)
        if row["evaluation_status"] != status or row["answer"].strip() != answer:
            raise ValueError((expression, status, answer, row))
        if status and "session" in options and row["session"] != options["session"]:
            raise ValueError("Failed limit phase changed serialized bindings or Ans")
        records.append(row)
        return row

    for point in (Fraction(0), Fraction(-1), Fraction(1, 2)):
        for numerator, denominator in ((0, 0), (1, 1), (2, 1), (0, 1), (0, 2), (1, 3)):
            p = polynomial(point, numerator, Fraction(-2, 3))
            q = polynomial(point, denominator, Fraction(5, 7))
            for direction in (-1, 0, 1):
                expression = f"limit(({p})/({q}),x,{point},{direction})"
                difference = denominator - numerator
                if difference <= 0:
                    expected = "0" if difference < 0 else str(Fraction(-14, 15))
                    check(expression, expected)
                elif difference % 2 and not direction:
                    check(expression, "limit: left and right limits differ", 1)
                else:
                    sign = -1 if difference % 2 == 0 or direction > 0 else 1
                    check(expression, "infty" if sign > 0 else "minfty")
    for expression, answer in (
        ("limit(sin(x)/x,x,0)", "1"),
        ("limit((1-cos(x))/x^2,x,0)", "1/2"),
        ("limit((exp(x)-1-x)/x^2,x,0)", "1/2"),
        ("limit((sin(x)-x)/x^3,x,0)", "-1/6"),
        ("limit((log(1+x))/x,x,0)", "1"),
        ("limit((sqrt(1+x)-1)/x,x,0)", "1/2"),
        ("limit(sin(x),x,1)", "sin(1)"),
        ("limit(sin(x)/(x-pi),x,pi)", "-1"),
        ("limit(b*x/x,x,0)", "b"),
        ("limit(x^0,x,0)", "1"),
        ("limit((sin(x)-x+x^3/6)/x^5,x,0)", "1/120"),
        ("limit((3*x^2+2)/(x^2-1),x,infty)", "3"),
        ("limit((3*x^2+2)/(x^2-1),x,minfty)", "3"),
        ("limit(x,x,infty)", "infty"),
        ("limit(x,x,-infty)", "minfty"),
        ("limit(-x^2,x,minfty)", "minfty"),
        ("limit(1/x,x,minfty)", "0"),
        ("limit(7,x,infty)", "7"),
        ("x=7\nlimit(sin(x)/x,x,0)\nx", "1\n7"),
        ("x(t)=t+2\nlimit(sin(x)/x,x,0)\nx(3)", "1\n5"),
        ("infty+1", "infty"),
        ("-minfty", "infty"),
        ("1/infty", "0"),
    ):
        check(expression, answer)
    for expression, answer in (
        ("limit(x/b,x,0)", "limit: coefficient zero/nonzero is not proved"),
        ("limit(b/x,x,0,1)", "limit: coefficient zero/nonzero is not proved"),
        ("limit((b*x)/(b*x),x,0)", "limit: coefficient zero/nonzero is not proved"),
        ("limit((b*x)/(b*x),x,infty)", "limit: coefficient zero/nonzero is not proved"),
        ("limit(0^0,x,0)", "limit: original denominator has no proved punctured domain"),
        ("limit(sin(1/x),x,0)", "limit: denominator neighborhood is not proved"),
        ("limit(sqrt(x),x,0,1)", "limit: positive real branch is not proved"),
        ("limit(sqrt(x^2),x,-1)", "limit: positive real branch is not proved"),
        ("limit(log(x^2),x,-1)", "limit: positive real branch is not proved"),
        ("limit(abs(x)/x,x,0,1)", "limit: unsupported nonanalytic or piecewise expression"),
        ("limit(test(x<0,-1,1),x,0)", "limit: unsupported nonanalytic or piecewise expression"),
        ("limit(1.0*x,x,0)", "limit: exact inputs required; use rational fractions"),
        ("limit(x,x,b)", "limit: finite real approach point is not proved"),
        ("limit(x,x,x)", "limit: approach point depends on the variable"),
        ("limit(x,x,sin(0,1))", "limit: unsupported function arity"),
        ("limit(x,x,0,sin(0,1))", "limit: unsupported function arity"),
        ("limit(sin(x),x,infty)", "limit: infinity currently requires a rational function"),
        (
            "limit(sqrt(1-x)/sqrt(1-x),x,infty)",
            "limit: infinity currently requires a rational function",
        ),
        ("limit(x,x,0,2)", "limit: direction must be -1, 0 or 1"),
        ("limit(x,x,infty,1)", "limit: direction at infinity is implicit"),
        ("limit(sin(x)/x^33,x,0)", "limit: Taylor order budget exhausted; result undetermined"),
        ("limit(x,x,do(b=2,0))", "limit: unsupported nonanalytic or piecewise expression"),
        ("infty=2", "infty and minfty are reserved constants"),
        ("minfty(t)=t", "infty and minfty are reserved constants"),
        ("infty-infty", "indeterminate infinity sum"),
        ("0*infty", "indeterminate zero times infinity"),
        ("infty^0", "unsupported or indeterminate infinite power"),
    ):
        check(expression, answer, 1)
    for budget in (32768, 49152):
        check("limit((sqrt(1+x)-1)/x,x,0)", "1/2", heap_budget=budget)
        check("limit(sin(x)/x,x,0)", "cancelled", 6, fault="cancel-poll", heap_budget=budget)
        previous = "x=quote(7)\nlast=quote(11)\n"
        check(
            "x=99\nlimit(b/x,x,0,1)",
            "limit: coefficient zero/nonzero is not proved",
            1,
            heap_budget=budget,
            session=previous,
        )
        check(
            "limit((sin(x)-x+x^3/6)/x^5,x,0)",
            "cancelled",
            6,
            fault="cancel-poll",
            after=16,
            heap_budget=budget,
            session=previous,
        )
        # Failures may longjmp past limit's temporary-binding restore. Each
        # phase owns a fresh engine; only a complete successful export commits.
        # Verify the actual saved function arglist/body by replaying the next
        # phase, not merely by inspecting a matching error message.
        function = check("x(t)=t+2\n11", "11", heap_budget=budget)["session"]
        for expression, status, answer, fault, after in (
            ("limit(b/x,x,0,1)", 1, "limit: coefficient zero/nonzero is not proved", "none", 0),
            ("limit((sin(x)-x+x^3/6)/x^5,x,0)", 6, "cancelled", "cancel-poll", 16),
            ("limit(2^200000*x,x,0)", 2, "memory budget exhausted", "none", 0),
        ):
            failed = check(
                expression,
                answer,
                status,
                heap_budget=budget,
                session=function,
                fault=fault,
                after=after,
            )
            check("x(3)+last", "16", heap_budget=budget, session=failed["session"])
        failed_scalar = check(
            "limit(b/x,x,0,1)",
            "limit: coefficient zero/nonzero is not proved",
            1,
            heap_budget=budget,
            session=previous,
        )
        check("x+last", "18", heap_budget=budget, session=failed_scalar["session"])
    report = {
        "status": "PASS",
        "case_count": len(records),
        "oracle": "independent Fraction/binomial expansions of prescribed local leading coefficients; exact elementary Taylor identities",
        "host_sanitizers": ["address", "undefined"],
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "build_receipt_sha256": hashlib.sha256((build / "build.json").read_bytes()).hexdigest(),
        "cases": records,
    }
    (build / "limits-host-contract.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}))


if __name__ == "__main__":
    main()
