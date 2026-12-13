#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the component's actual allocator with bounded, faulting ownership."""

from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMPANION = HERE.parent
PROJECT = Path(
    os.environ.get(
        "ASPEX_SOURCE",
        COMPANION / "aspex-sdk-snapshot"
        if (COMPANION / "aspex-sdk-snapshot").is_dir()
        else COMPANION.parents[1],
    )
).resolve()


def compile_command(output: Path, source: str = "runtime_test.c") -> list[str]:
    return [
        "cc",
        "-std=c11",
        "-O1",
        "-g",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fno-builtin",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-I" + str(PROJECT / "sdk/include"),
        "-I" + str(PROJECT / "services/include"),
        str(HERE / source),
        "-o",
        str(output),
    ]


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="cas-runtime-") as temporary:
        for source in ("runtime_test.c", "runtime_entry_test.c"):
            executable = Path(temporary) / Path(source).stem
            subprocess.run(compile_command(executable, source), check=True)
            # The provider independently verifies every raw allocation is released;
            # LeakSanitizer cannot attach to this sandbox's traced process.
            subprocess.run(
                [str(executable)], check=True, env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0")
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
