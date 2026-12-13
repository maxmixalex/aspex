"""Cross the optional SDK dialect adapter into the real compact CAS engine."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from check_engine import HERE, PROJECT
from check_paged_math import execute

# Every expectation is exact mathematics, using the pinned canonical printer.
# Unsupported structures must remain byte-for-byte available, never evaluate
# a changed meaning, assign an equation, or flatten a singleton tensor axis.
CASES = (
    ("1/3+1/6", "1/2"),
    ("(2+3)^2", "25"),
    ("sqrt(9)", "3"),
    ("root(16,4)", "2"),
    ("abs(-5)", "5"),
    ("d(x^3,x,2)", "6 x"),
    ("d(sin(x^2),x,2)", "2 cos(x^2) - 4 x^2 sin(x^2)"),
    ("integral(x,x)", "1/2 x^2"),
    ("defint(x,x,0,1)", "1/2"),
    ("sum(k^2,k,1,3)", "14"),
    ("product(k+1,k,1,4)", "120"),
    ("sum(product(k+j,j,1,2),k,1,2)", "18"),
    ("defint(sum(k^2,k,1,3)*x,x,0,1)", "7"),
    ("limit((x^2-1)/(x-1),x,1,0)", "2"),
    ("limit(1/x,x,0,-1)", "minfty"),
    ("limit(1/x,x,0,1)", "infty"),
    ("limit(1/x,x,constant(infinity),0)", "0"),
    ("matrix(vector(1,2),vector(3,4))", "((1,2),(3,4))"),
    ("det(matrix(vector(1,2),vector(3,4)))", "-2"),
    ("matrix(vector(1,2),vector(3,4))[2,1]", "3"),
    ("vector(1,2)+vector(3,4)", "(4,6)"),
    ("vector(7,9)[2]", "9"),
    ("solve(eq(x^2,1),x)", "(-1,1)"),
    ("solve(system(eq(x+y,3),eq(x-y,1)),vector(x,y))", "(2,1)"),
    ("nsolve(eq(x^2,4),x,1,3)", "2"),
    ("complex(1,2)", "1 + 2 i"),
    ("constant(i)^2", "-1"),
    ("log(constant(e))", "1"),
    ("sin(constant(pi)/2)", "1"),
    ("constant(infinity)", "infty"),
    ("-constant(infinity)", "minfty"),
    ("constant(ans)+1", "7"),
    ("symbol(alpha)+symbol(alpha)", "2 alpha"),
    ("log10(100)", "log(100) / log(10)"),
    ("float(log10(100))", "2"),
)
UNSUPPORTED = (
    "list(1,2)",
    "vector(1)",
    "matrix(vector(1,2))",
    "eq(x,1)",
    "system(eq(x,1),eq(y,2))",
)
VALUE_CASES = (
    ("list()", "list()"),
    ("list(1)", "list(1)"),
    ('list(1,vector(2),"label")', 'list(1,vector(2),"label")'),
    ("list(1,2)[2]", "2"),
    ("length(list(1,vector(2)))", "2"),
    ("item(list(1,vector(2)),2)", "vector(2)"),
    ("append(list(1),list(2,3))", "list(1,list(2,3))"),
    ("concat(list(1),list(2,3))", "list(1,2,3)"),
    ("vector(1)", "vector(1)"),
    ("vector(1)+vector(2)", "vector(3)"),
    ("matrix(vector(1))", "matrix(vector(1))"),
    ("matrix(vector(1,2))", "matrix(vector(1,2))"),
    ("matrix(vector(1),vector(2))", "matrix(vector(1),vector(2))"),
    ("matrix(vector(1,2))[1,2]", "2"),
    ("det(matrix(vector(3)))", "3"),
    ("solve(system(eq(x,2)),vector(x))", "vector(2)"),
)
SOLVE_CASES = (
    ("eq(x^2,1)", "x", "(-1,1)"),
    ("system(eq(x,2))", "x", "vector(2)"),
    ("system(eq(x+y,3),eq(x-y,1))", "x,y", "(2,1)"),
)


def compile_command(binary: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-O1",
        "-g",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-I" + str(PROJECT / "sdk/include"),
        str(HERE / "math_adapter_contract.c"),
        *[
            str(PROJECT / "sdk/src" / (name + ".c"))
            for name in ("ax_mathui", "ax_mathdoc", "ax_mathedit", "ax_mathlayout")
        ],
        "-o",
        str(binary),
    ]


def check(build: Path, engine: Path) -> dict[str, Any]:
    output = build / "math-adapter-host"
    output.mkdir(exist_ok=False)
    binary = output / "math-adapter"
    command = compile_command(binary)
    subprocess.run(command, check=True)
    (output / "commands.json").write_text(json.dumps([command], indent=2) + "\n")
    environment = dict(os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="halt_on_error=1")

    def adapt(source: str, explicit: bool = False, unknowns: str = "") -> tuple[int, str]:
        arguments = [str(binary), source]
        if explicit:
            arguments.append("aspex")
        if unknowns:
            arguments.append(unknowns)
        result = subprocess.run(
            arguments, text=True, capture_output=True, check=True, env=environment
        )
        status, eigen = result.stdout.split("\n", 1)
        return int(status), eigen

    rules = build / "source/integral-rules.bin"
    receipt = json.loads((build / "build.json").read_text())
    assert (
        hashlib.sha256(rules.read_bytes()).hexdigest() == receipt["resources"]["integral-rules.bin"]
    )
    os.environ["ASPEX_TEST_RULES"] = str(rules)
    os.environ["ASPEX_TEST_MODE"] = "0"
    os.environ.pop("ASPEX_TEST_ERROR_OFFSET", None)
    rows = []
    for source, expected in CASES:
        status, eigen = adapt(source)
        assert status == 0, (source, status, eigen)
        for budget in (32768, 49152):
            session = "last=quote(6)\n" if source == "constant(ans)+1" else ""
            row = execute(engine, eigen, enabled=1, session=session, heap_budget=budget)
            rows.append(dict(row, neutral=source, expected=expected, heap_budget=budget))
            assert row["evaluation_status"] == 0 and row["answer"].strip() == expected, rows[-1]
            assert not row["retained"] and row["engine_peak"] <= budget, row
    for source in UNSUPPORTED:
        status, eigen = adapt(source)
        assert status == -4 and eigen == "unchanged", (source, status, eigen)
    explicit_values = (build / "source/eigenmath-port/src/compact_values.cpp").is_file()
    if explicit_values:
        for source, unknowns, expected in (
            *((source, "", expected) for source, expected in (*CASES, *VALUE_CASES)),
            *SOLVE_CASES,
        ):
            status, eigen = adapt(source, True, unknowns)
            assert status == 0, (source, status, eigen)
            for budget in (32768, 49152):
                session = "last=quote(6)\n" if source == "constant(ans)+1" else ""
                if unknowns:
                    session = "x=quote(9)\ny=quote(8)\n"
                row = execute(engine, eigen, enabled=1, session=session, heap_budget=budget)
                rows.append(
                    dict(
                        row,
                        neutral=source,
                        expected=expected,
                        heap_budget=budget,
                        dialect="aspex",
                        unknowns=unknowns,
                    )
                )
                assert row["evaluation_status"] == 0 and row["answer"].strip() == expected, rows[-1]
                assert not row["retained"] and row["engine_peak"] <= budget, row
                if unknowns:
                    assert "x=quote(9)" in row["session"] and "y=quote(8)" in row["session"], row
        for source in UNSUPPORTED[-2:]:
            status, eigen = adapt(source, True)
            assert status == -4 and eigen == "unchanged", (source, status, eigen)
    manifest = json.loads((HERE / "product-acceptance.json").read_text())
    for case in manifest["cases"]:
        row = execute(engine, case["cas_source"], enabled=1, session="", heap_budget=32768)
        rows.append(
            dict(
                row,
                physical_template=case["name"],
                expected=case["expected_answer"],
                heap_budget=32768,
            )
        )
        assert row["evaluation_status"] == 0 and row["answer"].strip() == case["expected_answer"], (
            rows[-1]
        )
        assert not row["retained"] and row["engine_peak"] <= 32768, row
    os.environ.pop("ASPEX_TEST_RULES", None)
    report = {
        "status": "PASS",
        "cases": rows,
        "unsupported_preserved": list(UNSUPPORTED),
        "aspex_value_profile": explicit_values,
        "rules_sha256": hashlib.sha256(rules.read_bytes()).hexdigest(),
        "original_os_execution": False,
        "physical_hardware_execution": False,
    }
    (build / "math-adapter-host.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
