#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Persist Ans through separate real engine phases, errors and process restarts."""

from __future__ import annotations

import argparse
import hashlib
import json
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
    verify(
        HERE,
        {
            name: receipt["companion_sources"]["compact/" + name]
            for name in ("ans.cpp", "engine.c", "paged_math_test.cpp")
        },
    )
    binary = compile_fixture(port, build / "ans-host")
    records = []
    for budget in (32768, 49152):
        session = ""

        def step(
            expression: str, answer: str, status: int = 0, fault: str = "none", budget: int = budget
        ) -> None:
            nonlocal session
            row = execute(binary, expression, fault, enabled=1, session=session, heap_budget=budget)
            if row["evaluation_status"] != status or row["answer"].strip() != answer:
                raise ValueError((expression, answer, row))
            if status and row["session"] != session:
                raise ValueError(("failed phase changed serialized Ans/bindings", row))
            if row["engine_peak"] > budget or row["retained"]:
                raise ValueError(("quota/owner", row))
            session = row["session"]
            records.append(dict(row, heap_budget=budget))

        step("last", "Ans is not available", 1)
        step("2+3", "5")
        if "last=quote(5)\n" not in session:
            raise ValueError("successful result was not explicitly saved")
        step("a=19", "")
        step("last", "5")
        step("last+1", "6")
        step("1/0", "divide by zero", 1)
        step("last", "6")
        for expression in ("last=99", "last=quote(99)", "last(t)=t+1", "sum(last,last,1,3)"):
            step(expression, "last is reserved for Ans", 1)
            step("last", "6")
        step("mod(2^100000,97)", "cancelled", 6, "cancel-poll")
        step("last", "6")
        for expression, message, status in (
            ("1.0e308*10.0", "session value cannot be represented by replay syntax", 5),
            ("1.0e309", "floating literal out of range", 1),
            ("mod(2^200000,97)", "memory budget exhausted", 2),
            ("2^16000", "output buffer full", 4),
        ):
            step(expression, message, status)
            step("last", "6")
        step("x", "x")
        step("x=9", "")
        # Ans is the previous symbolic value, not reevaluated using x=9.
        step("last", "x")
        step("(1/3,2/7)", "(1/3,2/7)")
        step("last[2]", "2/7")
        step("(1/3,2/7)", "(1/3,2/7)")
        step("last[1]=8", "last is reserved for Ans", 1)
        step("last", "(1/3,2/7)")
        step("1/7", "1/7")
        saved = session
        step("last+2/7", "3/7")
        # Reload the earlier save into a fresh engine process, as a restart does.
        session = saved
        step("last", "1/7")
        step("float(1/7)", "0.1428571429")
        if "0.14285714285714285" not in session:
            raise ValueError("Ans binary64 roundtrip lost precision")
        step("last==float(1/7)", "1")
        step("100!", str(__import__("math").factorial(100)))
        step("last/99!", "100")
        step('"saved string"', "saved string")
        step("last", "saved string")
    report = {
        "status": "PASS",
        "case_count": len(records),
        "phase_restart": "each evaluation starts a new host process and fresh real engine",
        "host_sanitizers": ["address", "undefined"],
        "heap_budgets": [32768, 49152],
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "build_receipt_sha256": hashlib.sha256((build / "build.json").read_bytes()).hexdigest(),
        "cases": records,
    }
    (build / "ans-host-contract.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}))


if __name__ == "__main__":
    main()
