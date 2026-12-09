#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compare the three frozen matrix policies with independent determinant oracles."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from check_engine import HERE, identity_map, verify
from check_paged_math import compile_fixture, execute


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "builds", nargs=3, type=Path, help="auto paged legacy-paged builds, in order"
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    records = []
    for policy, path in enumerate(args.builds):
        build = path.resolve()
        receipt = json.loads((build / "build.json").read_text())
        name = ("auto", "paged", "legacy-paged")[policy]
        if receipt["profile"]["matrix_policy"] != name:
            raise ValueError("Comparison builds are out of order")
        port = build / "source/eigenmath-port"
        verify(port / "src", identity_map(receipt["generated_engine_sources"]))
        verify(HERE, {"paged_math.cpp": receipt["companion_sources"]["compact/paged_math.cpp"]})
        binary = compile_fixture(port, build / "matrix-policy-host", policy)
        for expression, expected in (
            ("det(float(2*unit(24)))", "16777216"),
            ("m=float(2*unit(12))\nm[1,1]=0.0\nm[1,2]=3.0\nm[2,1]=2.0\ndet(m)", "-6144"),
            ("m=float(unit(12))\nm[12,12]=0.0\ndet(m)", "0"),
        ):
            row = execute(binary, expression, enabled=1)
            if row["evaluation_status"] or row["answer"].strip() != expected or row["retained"]:
                raise ValueError((name, expression, row))
            if "unit(24)" in expression:
                expected_io = ((0, 0), (111, 9), (270, 154))[policy]
                if (row["page_reads"], row["page_writes"]) != expected_io:
                    raise ValueError(("Policy I/O differed from original sequence", name, row))
            records.append(dict(row, policy=name))
        if policy:
            for fault in ("read", "write", "cancel", "close-always", "release-always"):
                row = execute(binary, "det(float(2*unit(24)))", fault, enabled=1)
                if row["evaluation_status"] != (6 if fault == "cancel" else 1):
                    raise ValueError(("Policy fault boundary", name, fault, row))
                records.append(dict(row, policy=name))
    report = {
        "status": "PASS",
        "case_count": len(records),
        "cases": records,
        "host_sanitizers": ["address", "undefined"],
        "original_os_execution": False,
        "physical_hardware_execution": False,
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}))


if __name__ == "__main__":
    main()
