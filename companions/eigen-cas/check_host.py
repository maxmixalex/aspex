#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build meaningful host contracts, retaining compact structured results only."""

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = Path(
    os.getenv(
        "ASPEX_SOURCE",
        ROOT / "aspex-sdk-snapshot" if (ROOT / "aspex-sdk-snapshot").is_dir() else ROOT.parents[1],
    )
)
env = dict(os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="halt_on_error=1")


def run(command: list[str], cwd: Path = ROOT) -> str:
    result = subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    return result.stdout


flags = "-std=c++11 -O1 -g -fno-strict-aliasing -fno-exceptions -fno-rtti -ffunction-sections -fdata-sections -Wno-write-strings -fsanitize=address,undefined -fno-omit-frame-pointer -no-pie"
run(
    [
        "make",
        "-C",
        "eigenmath-port",
        "-j4",
        "BUILD=build-sanitize",
        "CXXFLAGS=" + flags,
        "build-sanitize/contract",
    ]
)
engine = json.loads(run([str(ROOT / "eigenmath-port/build-sanitize/contract")]))
tests = {
    "graphics": [
        str(PROJECT / "sdk/src/ax_softgfx.c"),
        str(PROJECT / "sdk/src/ax_font.c"),
        str(PROJECT / "sdk/tests/graphics_test.c"),
    ],
    "mathui": [str(PROJECT / "sdk/src/ax_mathui.c"), str(PROJECT / "sdk/tests/mathui_test.c")],
    "mathdoc": [str(PROJECT / "sdk/src/ax_mathdoc.c"), str(PROJECT / "sdk/tests/mathdoc_test.c")],
    "history": ["eigenmath-port/history.c", "eigenmath-port/history_test.c"],
    "session": ["eigenmath-port/session.c", "eigenmath-port/session_test.c"],
}
out = ROOT / "host-contract-build"
out.mkdir(exist_ok=True)
results = {"engine": engine}
for name, sources in tests.items():
    target = out / name
    run(
        [
            os.environ.get("CC", "cc"),
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fsanitize=address,undefined",
            "-no-pie",
            "-g",
            "-I" + str(PROJECT / "sdk/include"),
            "-Ieigenmath-port",
            *sources,
            "-o",
            str(target),
        ]
    )
    results[name] = json.loads(run([str(target)], cwd=out))
report = {
    "status": "passed",
    "address_sanitizer": True,
    "undefined_behavior_sanitizer": True,
    "leak_sanitizer": False,
    "leak_note": "LSan is not enabled in this contract. Explicit owned-allocation and invocation-scope balances are separate checks.",
    "contracts": results,
}
(ROOT / "host-contract.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps(report))
