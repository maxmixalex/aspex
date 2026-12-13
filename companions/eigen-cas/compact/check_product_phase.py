#!/usr/bin/env python3
"""Exercise exact/decimal UI requests through complete fresh engine phases."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
from pathlib import Path
from typing import Any

from check_engine import HERE, verify
from check_math_adapter import check as check_adapter
from check_math_bridge import check as check_bridge
from check_paged_math import compile_fixture, execute

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("build", type=Path)
args = parser.parse_args()
build = args.build.resolve()
bridge_result = check_bridge(build)
receipt = json.loads((build / "build.json").read_text())
verify(HERE, {"phase.h": receipt["companion_sources"]["compact/phase.h"]})
phase = re.search(
    r"^#define CAS_PHASE_VERSION (0x[0-9a-fA-F]+)u$", (HERE / "phase.h").read_text(), re.MULTILINE
)
if phase is None:
    raise ValueError("Matched phase version is missing")
binary = compile_fixture(build / "source/eigenmath-port", build / "product-phase-host")
rows: list[dict[str, Any]] = []
for budget in (32768, 49152):
    session = ""

    def run(
        expression: str, answer: str, mode: int, *, status: int = 0, budget: int = budget
    ) -> None:
        global session
        previous = session
        os.environ["ASPEX_TEST_MODE"] = str(mode)
        os.environ["ASPEX_TEST_ANSWER"] = "previous complete answer"
        row = execute(binary, expression, "none", enabled=1, session=session, heap_budget=budget)
        assert row["evaluation_status"] == status and row["answer"].strip() == answer, row
        assert not row["retained"] and row["engine_peak"] <= budget, row
        if mode >= 2 or status:
            assert row["session"] == previous, row
        session = row["session"]
        rows.append(dict(row, mode=mode, heap_budget=budget))

    os.environ["ASPEX_TEST_ERROR_OFFSET"] = "2"
    run("1+)", "syntax error", 0, status=1)
    os.environ["ASPEX_TEST_ERROR_OFFSET"] = str(2**32 - 1)
    run("1/0", "divide by zero", 0, status=1)
    del os.environ["ASPEX_TEST_ERROR_OFFSET"]
    run("1/3", "1/3", 0)
    exact = session
    run("danger=999", "0.3333333333", 3)
    assert session == exact and "danger=" not in session
    run("danger=999", "1/3", 2)
    run("1/7", "0.1428571429", 1)
    assert "last=quote(1/7)" in session
    run("", "1/7", 2)
    run("x", "x", 0)
    run("x=9", "", 0)
    run("", "x", 3)
    run("", "x", 2)
    run("200!", str(math.factorial(200)), 1)
    run("", "previous complete answer", 3, status=1)
    run("", str(math.factorial(200)), 2)

# Five numeric values need another pool allocation while terminal rendering;
# injecting after exact export therefore exercises a real shared-pool OOM.
expression = "(" + ",".join(f"log({n})/log(10)" for n in range(100, 105)) + ")"
os.environ["ASPEX_TEST_MODE"] = "0"
baseline = execute(binary, expression, enabled=1, session="", compact_session=True)
assert baseline["evaluation_status"] == 0
os.environ["ASPEX_TEST_MODE"] = "1"
decimal = execute(binary, expression, enabled=1, session="", compact_session=True)
assert decimal["evaluation_status"] == 0 and decimal["answer"] != baseline["answer"]
terminal_rows = []
for mode in (1, 3):
    for fault, terminal_status in (("none", 0), ("oom", 2), ("cancel", 6)):
        os.environ["ASPEX_TEST_MODE"] = str(mode)
        os.environ["ASPEX_TEST_TERMINAL_FAULT"] = fault
        os.environ["ASPEX_TEST_TERMINAL_STATUS"] = str(terminal_status)
        row = execute(
            binary,
            "danger=999\n1/0" if mode == 3 else expression,
            enabled=1,
            session=baseline["session"] if mode == 3 else "",
            compact_session=True,
        )
        expected = (
            decimal["answer"]
            if not terminal_status
            else ("previous complete answer" if mode == 3 else baseline["answer"])
        )
        assert row["answer"] == expected and row["session"] == baseline["session"], row
        assert row["evaluation_status"] == (terminal_status if mode == 3 else 0), row
        assert not row["retained"], row
        terminal_rows.append(dict(row, mode=mode, terminal_fault=fault))
del os.environ["ASPEX_TEST_TERMINAL_FAULT"]
del os.environ["ASPEX_TEST_TERMINAL_STATUS"]
os.environ["ASPEX_TEST_MODE"] = "2"
restored = execute(binary, "danger=999", enabled=1, session=baseline["session"])
assert restored["answer"] == baseline["answer"] and restored["session"] == baseline["session"]
report = {
    "status": "PASS",
    "cases": rows,
    "terminal_render_cases": terminal_rows,
    "phase_version": hex(int(phase[1], 16)),
    "original_os_execution": False,
    "physical_hardware_execution": False,
}
(build / "product-phase-host.json").write_text(json.dumps(report, indent=2) + "\n")
adapter = check_adapter(build, binary)
print(
    json.dumps(
        {
            "status": "PASS",
            "case_count": len(rows),
            "terminal_render_cases": len(terminal_rows),
            "adapter_cases": len(adapter["cases"]),
            "unsupported_preserved": len(adapter["unsupported_preserved"]),
            "numeric_retry_bridge": bridge_result,
            "heap_budgets": [32768, 49152],
        }
    )
)
