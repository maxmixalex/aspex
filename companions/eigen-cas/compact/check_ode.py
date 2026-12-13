#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent exact exponential-polynomial ODE oracle and failure contracts."""

from __future__ import annotations

import argparse
import ast
import itertools
import json
import os
import re
from fractions import Fraction
from pathlib import Path
from typing import Any

from check_engine import HERE, verify
from check_paged_math import compile_fixture, execute

Poly = tuple[Fraction, ...]
Expr = dict[tuple[int, Poly], Poly]
ZERO: Poly = ()
ONE: Poly = (Fraction(1),)
X: Poly = (Fraction(0), Fraction(1))
SESSION = "a=quote(7)\nx=quote(11)\ny(t)=quote(t+2)\nD=quote(13)\nlast=quote(1/3)\n"


def rebound_constant_cases() -> list[str]:
    """Raw domains must survive mutable constant names and arbitrary aliases."""
    cases = []
    for name in ("pi", "e"):
        for binding in ("0", "-1", "x", "x^2-1", "K"):
            for alias in (False, True):
                setup = f"{name}=quote({binding})\n"
                coefficient = name
                if alias:
                    setup += f"b=quote({name})\n"
                    coefficient = "b"
                cases.append(
                    setup + f"dsolve(d(y(x),x)-exp(log({coefficient})-log({coefficient})),y(x),x,K)"
                )
        cases.append(f"b=quote({name})\n{name}=quote(b)\ndsolve(d(y(x),x)-{name},y(x),x,K)")
    cases.append("b=quote(K)\nc=quote(b)\ndsolve(d(y(x),x)-c,y(x),x,K)")
    cases.extend(
        (
            "pi=2\ndsolve(d(y(x),x)-exp(-x^2),y(x),x,K)",
            "pi=2\nb=quote(pi)\ndsolve(d(y(x),x)-exp(log(b)-log(b)),y(x),x,K)",
            "pi(t)=t\ndsolve(d(y(x),x)-1,y(x),x,K)",
        )
    )
    for coefficient, aliases in (
        ("y", ""),
        ("b", "b=quote(y)\n"),
        ("c", "b=quote(y)\nc=quote(b)\n"),
        ("b", "b=quote(y(x))\n"),
    ):
        cases.append("y(t)=7\n" + aliases + f"dsolve(d(y(x),x)-exp({coefficient}),y(x),x,K)")
    return cases


def rebound_positive_cases() -> list[str]:
    return [
        f"{name}=2\nb=quote({name})\ndsolve(d(y(x),x)-exp(log(b)-log(b)),y(x),x,K)"
        for name in ("e",)
    ]


def poly(values: list[Fraction] | tuple[Fraction, ...]) -> Poly:
    a = list(values)
    while a and not a[-1]:
        a.pop()
    return tuple(a)


def padd(a: Poly, b: Poly) -> Poly:
    return poly([x + y for x, y in itertools.zip_longest(a, b, fillvalue=Fraction(0))])


def pmul(a: Poly, b: Poly) -> Poly:
    c = [Fraction(0)] * max(0, len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            c[i + j] += x * y
    return poly(c)


def scale(a: Poly, f: Fraction) -> Poly:
    return poly([x * f for x in a])


def deriv(a: Poly) -> Poly:
    return poly([i * a[i] for i in range(1, len(a))])


def atom(a: Poly) -> Expr:
    return {(0, ZERO): a} if a else {}


def add(a: Expr, b: Expr) -> Expr:
    c = dict(a)
    for k, v in b.items():
        c[k] = padd(c.get(k, ZERO), v)
        if not c[k]:
            del c[k]
    return c


def mul(a: Expr, b: Expr) -> Expr:
    c: Expr = {}
    for (ka, ea), pa in a.items():
        for (kb, eb), pb in b.items():
            c = add(c, {(ka + kb, padd(ea, eb)): pmul(pa, pb)})
    return c


def differentiate(a: Expr) -> Expr:
    return {k: v for k, p in a.items() if (v := padd(deriv(p), pmul(p, deriv(k[1]))))}


def parse(source: str) -> Expr:
    tokens = re.findall(r"[A-Za-z]+|\d+|[^\s]", source)
    expanded: list[str] = []
    for i, token in enumerate(tokens):
        if i:
            previous = tokens[i - 1]
            if (
                (previous == ")" or previous.isalnum())
                and (token == "(" or token.isalnum())
                and not (previous == "exp" and token == "(")
            ):
                expanded.append("*")
        expanded.append("**" if token == "^" else token)

    def visit(n: ast.AST) -> Expr:
        if isinstance(n, ast.Constant) and type(n.value) is int:
            return atom((Fraction(n.value),)) if n.value else {}
        if isinstance(n, ast.Name):
            if n.id == "x":
                return atom(X)
            if n.id == "K":
                return {(1, ZERO): ONE}
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            return mul(atom((Fraction(-1 if isinstance(n.op, ast.USub) else 1),)), visit(n.operand))
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and n.func.id == "exp"
            and len(n.args) == 1
        ):
            value = visit(n.args[0])
            if set(value) <= {(0, ZERO)}:
                return {(0, value.get((0, ZERO), ZERO)): ONE}
        if isinstance(n, ast.BinOp):
            a, b = visit(n.left), visit(n.right)
            if isinstance(n.op, ast.Add):
                return add(a, b)
            if isinstance(n.op, ast.Sub):
                return add(a, mul(atom((Fraction(-1),)), b))
            if isinstance(n.op, ast.Mult):
                return mul(a, b)
            if isinstance(n.op, ast.Div) and len(b) == 1:
                (degree, exponent), coefficient = next(iter(b.items()))
                if not degree and len(coefficient) == 1 and coefficient[0]:
                    return mul(a, {(0, scale(exponent, Fraction(-1))): (1 / coefficient[0],)})
            if isinstance(n.op, ast.Pow) and set(b) == {(0, ZERO)}:
                coefficient = b[(0, ZERO)]
                if (
                    len(coefficient) == 1
                    and coefficient[0].denominator == 1
                    and 0 <= coefficient[0] <= 12
                ):
                    result = atom(ONE)
                    for _ in range(int(coefficient[0])):
                        result = mul(result, a)
                    return result
        raise ValueError(("Outside independent exact oracle grammar", source, ast.dump(n)))

    return visit(ast.parse("".join(expanded), mode="eval").body)


def literal(p: Poly) -> str:
    return "+".join(f"({v})*x^{i}" for i, v in enumerate(p) if v) or "0"


def families() -> list[tuple[str, Fraction, Poly, Expr]]:
    cases: list[tuple[str, Fraction, Poly, Expr]] = []
    for q in (Fraction(1), Fraction(2), Fraction(-3, 2)):
        for p in (ZERO, (Fraction(1),), (Fraction(-1, 2),)):
            for h in ((Fraction(0), Fraction(1, 2)), (Fraction(0), Fraction(-2), Fraction(1))):
                forcing = padd(scale(deriv(h), q), pmul(p, h))
                expression = (
                    f"r=dsolve(({q})*d(y(x),x)+({literal(p)})*y(x)-({literal(forcing)}),y(x),x,K)"
                )
                cases.append((expression, q, p, atom(forcing)))
    for q, p, constant_part in (
        (Fraction(1), (Fraction(0), Fraction(2)), Fraction(2, 3)),
        (Fraction(2), (Fraction(0), Fraction(-3)), Fraction(2, 3)),
    ):
        forcing = scale(p, constant_part)
        cases.append(
            (
                f"r=dsolve(({q})*d(y(x),x)+({literal(p)})*y(x)-({literal(forcing)}),y(x),x,K)",
                q,
                p,
                atom(forcing),
            )
        )
    for q, coefficient, rate, h in (
        (Fraction(2), Fraction(3), Fraction(1), (Fraction(1), Fraction(2))),
        (Fraction(1), Fraction(-2), Fraction(2), (Fraction(0), Fraction(2))),
        (Fraction(-3), Fraction(2), Fraction(1, 2), (Fraction(1), Fraction(2))),
    ):
        forcing = padd(scale(deriv(h), q), scale(h, q * rate + coefficient))
        e = f"r=dsolve(({q})*d(y(x),x)+({coefficient})*y(x)-({literal(forcing)})*exp(({rate})*x),y(x),x,K)"
        cases.append((e, q, (coefficient,), {(0, (Fraction(0), rate)): forcing}))
    return cases


def oracle(row: dict[str, Any], q: Fraction, p: Poly, forcing: Expr) -> None:
    line = next(line for line in row["session"].splitlines() if line.startswith("r=quote("))
    result = parse(line[len("r=quote(") : -1])
    residual = add(
        add(mul(atom((q,)), differentiate(result)), mul(atom(p), result)),
        mul(atom((Fraction(-1),)), forcing),
    )
    if residual:
        raise ValueError(("Nonzero independently differentiated residual", row, residual))
    exponent = poly([Fraction(0), *[-v / q / (i + 1) for i, v in enumerate(p)]])
    constant_terms = {k: v for k, v in result.items() if k[0]}
    if constant_terms != {(1, exponent): ONE}:
        raise ValueError(("Incomplete or incorrect arbitrary-constant family", row, constant_terms))
    row.update(
        exact_residual="0", free_constant_degree=1, homogeneous_exponent=[str(v) for v in exponent]
    )


def check(binary: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def run(expression: str, budget: int, **kw: Any) -> dict[str, Any]:
        row = execute(binary, expression, session=SESSION, heap_budget=budget, **kw)
        row["budget"] = budget
        if row["entry_result"] or row["retained"] or row["engine_peak"] > budget:
            raise ValueError(("ODE ownership", row))
        if row["evaluation_status"] and row["session"] != SESSION:
            raise ValueError(("ODE failure changed saved session", row))
        rows.append(row)
        return row

    for budget in (32768, 49152):
        for expression, q, p, forcing in families():
            row = run(expression, budget)
            if row["evaluation_status"]:
                raise ValueError(("Linear family rejected", row))
            oracle(row, q, p, forcing)
            replay = execute(binary, "(x,y(3),a,D)", session=row["session"], heap_budget=budget)
            if replay["evaluation_status"] or replay["answer"] != "(11,3 + 2,7,13)\n":
                raise ValueError(("Existing bindings not preserved", replay))
            rows.append(replay)
        for expression, answer in (
            ("dsolve(derivative(y(x),x,1)-1,y(x),x,K)", "x + K\n"),
            ("dsolve(d(y(x),x)+y(x)^1,y(x),x)", "C exp(-x)\n"),
            ("dsolve(d(y(x),x)-sqrt(0),y(x),x)", "C\n"),
            ("dsolve(d(y(x),x)-exp(-x^2),y(x),x,K)", "K + 1/2 pi^(1/2) erf(x)\n"),
            ("dsolve(d(y(x),x)+2*x/(1+x^2)*y(x),y(x),x,K)", "K / (x^2 + 1)\n"),
            ("dsolve(d(y(x),x)+y(x)/(1+x^2),y(x),x,K)", "K exp(-arctan(x))\n"),
            ("dsolve(d(y(x),x)-1,y(x),x)", "x + C\n"),
            ("dsolve(d(y(x),x)=3*x^2,y(x),x)", "x^3 + C\n"),
            ("dsolve(d(y(x),x)-cos(x),y(x),x)", "C + sin(x)\n"),
            ("dsolve(d(y(x),x)-exp(x),y(x),x)", "C + exp(x)\n"),
            ("dsolve(d(y(x),x)+sin(x)*y(x),y(x),x)", "C exp(cos(x))\n"),
            ("C=5\ndsolve(d(y(x),x)-1,y(x),x,K)", "x + K\n"),
        ):
            row = run(expression, budget)
            if row["evaluation_status"] or row["answer"] != answer:
                raise ValueError(("Exact elementary ODE", row, answer))
        for expression in rebound_positive_cases():
            row = run(expression, budget)
            if row["evaluation_status"] or row["answer"] != "x + K\n":
                raise ValueError(("Positive rebound constant", row))
            name = expression.split("=", 1)[0]
            replay = run(expression + f"\n({name},b,x,y(3))", budget)
            if replay["evaluation_status"] or replay["answer"] != "x + K\n(2,2,11,3 + 2)\n":
                raise ValueError(("Rebound constant bindings not preserved", replay))
        rejected = (
            "dsolve()",
            "dsolve(d(y(x),x),y(x),x,K,2)",
            "dsolve(d(y(x),x),y,x)",
            "dsolve(d(y(x),x),y(x),x+1)",
            "dsolve(d(y(x),x),y(x),x,x)",
            "dsolve(d(y(x),x),y(x),x,y)",
            "C=5\ndsolve(d(y(x),x)-1,y(x),x)",
            "dsolve(d(y(x),x)-K,y(x),x,K)",
            "dsolve(d(y(x),x)+y(x)^2,y(x),x)",
            "dsolve(sin(d(y(x),x)),y(x),x)",
            "dsolve(d(y(x),x)*y(x),y(x),x)",
            "dsolve(d(y(x),x)/y(x),y(x),x)",
            "dsolve(d(y(x),x,2)-1,y(x),x)",
            "dsolve(d(d(y(x),x),x)-1,y(x),x)",
            "dsolve(x*d(y(x),x)-1,y(x),x)",
            "dsolve(0*d(y(x),x)+y(x),y(x),x)",
            "dsolve(1.0*d(y(x),x)-1,y(x),x)",
            "dsolve(d(y(x),x)-sqrt(-1),y(x),x)",
            "dsolve(d(y(x),x)-1/x,y(x),x)",
            "dsolve(d(y(x),x)-1/x^2,y(x),x)",
            "dsolve(d(y(x),x)-1/(x^2-1),y(x),x)",
            "dsolve(d(y(x),x)-log(x),y(x),x)",
            "dsolve(d(y(x),x)-sqrt(x^2),y(x),x)",
            "dsolve(d(y(x),x)-tan(x),y(x),x)",
            "dsolve(d(y(x),x)-do(a=9,x),y(x),x)",
            "d(t)=t+1\ndsolve(d(y(x),x)-1,y(x),x)",
            "b=quote(c)\nc=quote(b)\ndsolve(d(y(x),x)-b,y(x),x)",
            "dsolve(d(y(x),x)+y(x)-sin(x),y(x),x)",
        )
        for expression in (*rejected, *rebound_constant_cases()):
            row = run("a=99\n" + expression, budget)
            if row["evaluation_status"] != 1:
                raise ValueError(("Unproved ODE must fail", row))
        target = "a=99\nr=dsolve(2*d(y(x),x)+3*y(x)-exp(x),y(x),x,K)"
        for after in (0, 1, 5, 10, 20):
            row = run(target, budget, fault="cancel-poll", after=after)
            if row["evaluation_status"] != 6:
                raise ValueError(("ODE cancellation", row))
        old = os.environ.get("ASPEX_TEST_WORK")
        try:
            os.environ["ASPEX_TEST_WORK"] = "1000"
            row = run(target, budget)
            if row["evaluation_status"] != 3:
                raise ValueError(("ODE work limit", row))
        finally:
            if old is None:
                os.environ.pop("ASPEX_TEST_WORK", None)
            else:
                os.environ["ASPEX_TEST_WORK"] = old
        old = os.environ.get("ASPEX_TEST_FAIL_AFTER")
        try:
            for after in range(512):
                os.environ["ASPEX_TEST_FAIL_AFTER"] = str(after)
                row = run(target, budget)
                row["allocation_failure_after"] = after
                if row["evaluation_status"] == 0:
                    break
                if row["evaluation_status"] != 2:
                    raise ValueError(("ODE allocation failure", row))
            else:
                raise ValueError("ODE failed at every allocation index")
        finally:
            if old is None:
                os.environ.pop("ASPEX_TEST_FAIL_AFTER", None)
            else:
                os.environ["ASPEX_TEST_FAIL_AFTER"] = old
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--binary", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    receipt = json.loads((build / "build.json").read_text())
    for name in ("ode.cpp", "prepare_ode.py"):
        verify(HERE, {name: receipt["companion_sources"]["compact/" + name]})
    port = build / "source/eigenmath-port"
    verify(port / "src", receipt["generated_engine_sources"])
    os.environ["ASPEX_TEST_RULES"] = str(build / "resources/integral-rules.bin")
    binary = args.binary.resolve() if args.binary else compile_fixture(port, build / "ode-host")
    rows = check(binary)
    (build / "ode-report.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(
        json.dumps(
            {"status": "PASS", "cases": len(rows), "max_peak": max(r["engine_peak"] for r in rows)}
        )
    )


if __name__ == "__main__":
    main()
