#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded host checks for the extracted synchronous nroots numeric leaf."""

from __future__ import annotations

import ctypes as ct
import json
import math
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
POLL = ct.CFUNCTYPE(ct.c_int32, ct.c_void_p)


class Request(ct.Structure):
    _fields_ = [
        ("version", ct.c_uint32),
        ("bytes", ct.c_uint32),
        ("count", ct.c_uint32),
        ("capacity", ct.c_uint32),
        ("coefficients", ct.POINTER(ct.c_double)),
        ("poll", POLL),
        ("context", ct.c_void_p),
    ]


def check() -> dict[str, object]:
    with tempfile.TemporaryDirectory(prefix="aspex-nroots-") as temp:
        library = Path(temp) / "nroots.so"
        subprocess.run(
            [
                "cc",
                "-std=c11",
                "-O2",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-shared",
                "-fPIC",
                str(HERE / "nroots.c"),
                "-lm",
                "-o",
                str(library),
            ],
            check=True,
        )
        leaf = ct.CDLL(str(library)).cas_nroots_entry
        leaf.argtypes = [ct.POINTER(Request)]
        leaf.restype = ct.c_int32
        rows = []

        def run(
            name: str,
            coefficients: list[complex],
            expected: list[complex] | None = None,
            status: int = 0,
            callback_status: int = 0,
            version: int = 1,
            capacity: int | None = None,
            tolerance: float = 1e-5,
        ) -> list[complex]:
            count = len(coefficients)
            guard = 1234567.25
            array = (ct.c_double * (2 * count + 2))()
            array[0] = array[-1] = guard
            for index, value in enumerate(coefficients):
                array[2 * index + 1], array[2 * index + 2] = value.real, value.imag
            pointer = ct.cast(ct.byref(array, ct.sizeof(ct.c_double)), ct.POINTER(ct.c_double))
            calls = 0

            def poll_callback(_: object) -> int:
                nonlocal calls
                calls += 1
                return callback_status

            poll = POLL(poll_callback)
            request = Request(
                version,
                ct.sizeof(Request),
                count,
                count if capacity is None else capacity,
                pointer,
                poll,
                None,
            )
            actual = leaf(ct.byref(request))
            assert actual == status, (name, actual, status)
            assert array[0] == guard and array[-1] == guard, name
            roots = [complex(pointer[2 * i], pointer[2 * i + 1]) for i in range(count - 1)]
            if expected is not None:
                unmatched = list(roots)
                for wanted in expected:
                    closest = min(range(len(unmatched)), key=lambda i: abs(unmatched[i] - wanted))
                    found = unmatched.pop(closest)
                    assert abs(found - wanted) < tolerance, (name, found, wanted)
                assert not unmatched, name
            rows.append({"case": name, "status": actual, "polls": calls})
            return roots

        run("linear", [0j, 1 + 0j], [0j])
        run("real-quadratic", [-2 + 0j, 0j, 1 + 0j], [-math.sqrt(2) + 0j, math.sqrt(2) + 0j])
        first = run("complex-roots", [1 + 0j, 0j, 1 + 0j], [1j, -1j])
        run("repeated-root", [1 + 0j, -2 + 0j, 1 + 0j], [1 + 0j, 1 + 0j], tolerance=1e-4)
        run(
            "pinned-complex-leading",
            [1 + 0j, 0j, 1 + 1j],
            [-0.17178 - 0.727673j, 0.17178 + 0.727673j],
        )
        run("full-degree-100", [0j] * 100 + [1 + 0j], [0j] * 100)
        assert run("repeat-isolated-state", [1 + 0j, 0j, 1 + 0j], [1j, -1j]) == first
        run("cancel", [1 + 0j, 0j, 1 + 0j], status=5, callback_status=5)
        run("work-limit", [1 + 0j, 0j, 1 + 0j], status=6, callback_status=6)
        run("invalid-callback", [1 + 0j, 0j, 1 + 0j], status=7, callback_status=99)
        run("nonfinite", [complex(float("nan")), 1 + 0j], status=2)
        run("bad-version", [0j, 1 + 0j], status=1, version=2)
        run("short-buffer", [0j, 1 + 0j], status=1, capacity=1)
        run("too-large", [0j] * 101 + [1 + 0j], status=1)
        assert leaf(None) == 1
        return {
            "schema": "aspex.nroots-leaf-host.v1",
            "passed": True,
            "cases": rows,
            "null_request_rejected": True,
        }


if __name__ == "__main__":
    print(json.dumps(check(), indent=2))
