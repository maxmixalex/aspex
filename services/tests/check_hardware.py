#!/usr/bin/env python3
"""Sanitized read-only hardware decoding and bounded sampling contracts."""

import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def compile_command(output: Path) -> list[str]:
    return [
        "cc",
        "-std=c11",
        "-O1",
        "-g",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-I" + str(ROOT / "sdk/include"),
        "-I" + str(ROOT / "services/include"),
        str(ROOT / "services/tests/hardware_test.c"),
        str(ROOT / "services/src/hardware.c"),
        "-o",
        str(output),
    ]


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="aspex-hardware-") as temporary:
        output = Path(temporary) / "hardware"
        subprocess.run(compile_command(output), check=True)
        subprocess.run(
            [str(output)], check=True, env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0")
        )


if __name__ == "__main__":
    main()
