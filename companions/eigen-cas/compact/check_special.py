#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent series/integral oracles for restored optional special functions."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from decimal import Decimal, getcontext
from fractions import Fraction
from pathlib import Path
from typing import Any

from check_engine import HERE, identity_map, verify
from check_paged_math import compile_fixture, execute

getcontext().prec = 110
D = Decimal
EPSILON = D("1e-100")


def atan_series(x: Decimal) -> Decimal:
    power, total = x, x
    for k in range(1, 2000):
        power *= -x * x
        term = power / (2 * k + 1)
        total += term
        if abs(term) < EPSILON:
            return total
    raise ValueError("arctangent oracle did not converge")


PI = 16 * atan_series(D(1) / 5) - 4 * atan_series(D(1) / 239)
ROOT_PI = PI.sqrt()


def erf_series(x: Decimal) -> Decimal:
    power, total = x, x
    for k in range(1, 2000):
        power *= -x * x / k
        term = power / (2 * k + 1)
        total += term
        if abs(term) < EPSILON:
            return 2 * total / ROOT_PI
    raise ValueError("erf oracle did not converge")


def jn_series(x: Decimal, order: int) -> Decimal:
    n = abs(order)
    term = (x / 2) ** n / math.factorial(n) if n else D(1)
    total = term
    for k in range(1, 2000):
        term *= -x * x / (4 * k * (n + k))
        total += term
        if abs(term) < EPSILON:
            return -total if order < 0 and n % 2 else total
    raise ValueError("Bessel J oracle did not converge")


def euler_constant() -> Decimal:
    n = D(4096)
    harmonic = sum((D(1) / k for k in range(1, 4097)), D(0))
    # Euler-Maclaurin through N^-10; the next correction is below 1e-44.
    return (
        harmonic
        - n.ln()
        - 1 / (2 * n)
        + 1 / (12 * n**2)
        - 1 / (120 * n**4)
        + 1 / (252 * n**6)
        - 1 / (240 * n**8)
        + 1 / (132 * n**10)
    )


EULER = euler_constant()


def yn_series(x: Decimal, order: int) -> Decimal:
    # DLMF 10.8.2: Y0 from a harmonic-number series. Differentiate for
    # Y1=-Y0', then use the integer-order three-term recurrence.
    if x <= 0:
        raise ValueError("real Y oracle requires positive argument")
    term, harmonic, series, derivative = D(1), D(0), D(0), D(0)
    for k in range(1, 2000):
        term *= -x * x / (4 * k * k)
        harmonic += D(1) / k
        series -= harmonic * term
        derivative -= 2 * k * harmonic * term / x
        if abs(harmonic * term) < EPSILON:
            break
    else:
        raise ValueError("Bessel Y oracle did not converge")
    logarithm = (x / 2).ln() + EULER
    previous = 2 / PI * (logarithm * jn_series(x, 0) + series)
    current = 2 / PI * (logarithm * jn_series(x, 1) - jn_series(x, 0) / x - derivative)
    n = abs(order)
    if n:
        for k in range(1, n):
            previous, current = current, 2 * k / x * current - previous
        result = current
    else:
        result = previous
    return -result if order < 0 and n % 2 else result


def gamma_integral(z: Fraction) -> float:
    factor = Fraction(1)
    while z <= 0:
        factor *= z
        z += 1
    if z.denominator == 1:
        return math.factorial(z.numerator - 1) / float(factor)
    p, q = z.numerator, z.denominator

    # t=u^q removes the fractional endpoint singularity in Euler's integral.
    # Cases have q>=2,p<=13: the tail beyond u=8 is below display precision.
    def simpson(intervals: int) -> float:
        width = 8.0 / intervals
        values = []
        for k in range(intervals + 1):
            u = k * width
            value = q * u ** (p - 1) * math.exp(-(u**q))
            values.append(value * (1 if k in (0, intervals) else 4 if k % 2 else 2))
        return width * math.fsum(values) / 3 / float(factor)

    coarse, fine = simpson(4096), simpson(8192)
    if not math.isclose(coarse, fine, rel_tol=2e-12, abs_tol=2e-13):
        raise ValueError(("Gamma integral oracle did not converge", z, coarse, fine))
    return fine


def literal(value: Decimal) -> str:
    text = format(value, "f")
    return text if "." in text else text + ".0"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    build = args.build.resolve()
    receipt = json.loads((build / "build.json").read_text())
    port = build / "source/eigenmath-port"
    verify(port / "src", identity_map(receipt["generated_engine_sources"]))
    verify(port, identity_map(receipt["generated_port_files"]))
    verify(
        HERE,
        {
            name: receipt["companion_sources"]["compact/" + name]
            for name in ("gamma.cpp", "display.cpp", "math_ops.h")
        },
    )
    binary = compile_fixture(port, build / "special-host")
    records: list[dict[str, Any]] = []

    def exact(expression: str, answer: str, status: int = 0, **options: Any) -> None:
        row = execute(binary, expression, enabled=1, **options)
        if row["evaluation_status"] != status or row["answer"].strip() != answer:
            raise ValueError((expression, status, answer, row))
        records.append(row)

    def numeric(expression: str, expected: Decimal | float, **options: Any) -> None:
        row = execute(binary, expression, enabled=1, **options)
        if row["evaluation_status"] or not math.isclose(
            float(row["answer"]), float(expected), rel_tol=2e-9, abs_tol=0
        ):
            raise ValueError((expression, str(expected), row))
        records.append(dict(row, oracle=str(expected)))

    for value in map(
        D,
        (
            "-8",
            "-3",
            "-1",
            "-0.125",
            "-0.000000000001",
            "0",
            "0.000000000001",
            "0.125",
            "1",
            "3",
            "8",
        ),
    ):
        expected_erf = erf_series(value)
        numeric(f"erf({literal(value)})", expected_erf)
        numeric(f"erfc({literal(value)})", 1 - expected_erf)
    for order in (-3, -1, 0, 1, 2, 5):
        for value in map(D, ("-8", "-1", "0", "0.125", "1", "2.5", "8")):
            numeric(f"besselj({literal(value)},{order})", jn_series(value, order))
        for value in map(D, ("0.125", "1", "2.5", "8")):
            numeric(f"bessely({literal(value)},{order})", yn_series(value, order))
    for z in map(
        Fraction, ("-7/4", "-1/3", "1/4", "1/3", "3/4", "5/4", "7/3", "13/4", "1", "2", "8")
    ):
        numeric(f"Gamma(float({z}))", gamma_integral(z))
    for n in range(1, 16):
        exact(f"Gamma({n})", str(math.factorial(n - 1)))
    for numerator in range(-9, 12, 2):
        z, factor = Fraction(numerator, 2), Fraction(1)
        while z > Fraction(1, 2):
            z -= 1
            factor *= z
        while z < Fraction(1, 2):
            factor /= z
            z += 1
        exact(f"Gamma({numerator}/2)/sqrt(pi)-({factor})", "0")
    for expression in (
        "erf(0)",
        "erfc(0)-1",
        "erf(-x)+erf(x)",
        "Gamma(1+x+y)-(x+y)*Gamma(x+y)",
        "Gamma(x+y-1)-Gamma(x+y)/(x+y-1)",
        "Gamma(-x)*x*Gamma(x)*sin(pi*x)+pi",
        "besselj(x,1/2)-sqrt(2/(pi*x))*sin(x)",
        "besselj(x,-1/2)-sqrt(2/(pi*x))*cos(x)",
        "besselj(x,3/2)-sqrt(2/(pi*x))*(sin(x)/x-cos(x))",
        "besselj(x,-3/2)+sqrt(2/(pi*x))*(cos(x)/x+sin(x))",
        "d(erf(x^2),x)-4*x*exp(-x^4)/sqrt(pi)",
        "d(erfc(x^2),x)+4*x*exp(-x^4)/sqrt(pi)",
        "d(besselj(x^2,0),x)+2*x*besselj(x^2,1)",
        "d(bessely(x^2,0),x)+2*x*bessely(x^2,1)",
        "d(besselj(x,2),x)-besselj(x,1)+2*besselj(x,2)/x",
        "d(bessely(x,2),x)-bessely(x,1)+2*bessely(x,2)/x",
    ):
        exact(expression, "0")
    for name in ("besselj", "bessely"):
        exact(f"d({name}(1,x),x)", f"d({name}(1,x),x)")
    exact("bessely(x,-1/2)", "bessely(x,-1/2)")
    for expression, message in (
        ("Gamma(0)", "Gamma pole"),
        ("Gamma(-3)", "Gamma pole"),
        ("Gamma(-3.0)", "Gamma pole"),
        ("Gamma(172.0)", "Gamma pole or nonfinite result"),
        # Literal overflow belongs to parsing. Arithmetic overflow from finite
        # literals must still reach each function's own nonfinite-input guard.
        ("1.0e309", "floating literal out of range"),
        ("Gamma(1.0e309)", "floating literal out of range"),
        ("Gamma(1.0e308*10.0)", "Gamma numeric argument must be finite"),
        ("erf(1.0e308*10.0)", "erf: numeric argument must be finite"),
        ("erfc(1.0e308*10.0)", "erfc: numeric argument must be finite"),
        ("besselj(1.0,4097)", "Bessel numeric order exceeds 4096"),
        ("besselj(1.0,2147483648)", "Bessel numeric order exceeds 4096"),
        ("besselj(1.0,1.0e308*10.0)", "Bessel numeric order exceeds 4096"),
        ("besselj(1.0e308*10.0,2)", "Bessel numeric argument must be finite"),
        ("besselj(1.0e308*10.0,1/2)", "Bessel numeric argument must be finite"),
        ("bessely(1.0e308*10.0,1/2)", "Bessel numeric argument must be finite"),
        ("bessely(-1.0,0)", "bessely requires a positive real argument"),
        ("bessely(-1.0,1/2)", "bessely requires a positive real argument"),
        ("bessely(0.0,0)", "bessely requires a positive real argument"),
        ("erf(1,2)", "erf expects one argument"),
        ("Gamma(1,2)", "Gamma expects one argument"),
        ("besselj(1)", "besselj expects argument and order"),
    ):
        exact(expression, message, 1)
    for budget in (32768, 49152):
        numeric("erf(0.000000000001)", erf_series(D("1e-12")), heap_budget=budget)
        numeric("bessely(1.0,2)", yn_series(D(1), 2), heap_budget=budget)
        numeric("Gamma(float(1/3))", gamma_integral(Fraction(1, 3)), heap_budget=budget)
        exact("besselj(1.0,4096)", "0", heap_budget=budget)
        exact(
            "Gamma(99999/2)",
            "cancelled",
            6,
            heap_budget=budget,
            fault="cancel-poll",
            after=8,
            session="a=quote(7)\nlast=quote(1/3)\n",
        )
    report = {
        "status": "PASS",
        "case_count": len(records),
        "host_sanitizers": ["address", "undefined"],
        "oracle": "110-digit Decimal power/harmonic series; independently integrated Euler Gamma integral; exact Fraction/factorial identities",
        "numeric_backend": "host libm, not original OS",
        "original_os_execution": False,
        "build_receipt_sha256": hashlib.sha256((build / "build.json").read_bytes()).hexdigest(),
        "cases": records,
    }
    (build / "special-host-contract.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}))


if __name__ == "__main__":
    main()
