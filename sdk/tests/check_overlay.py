#!/usr/bin/env python3
"""Sanitized AXRT loader failure and ownership gates, with low32-bit memory."""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def compile_command(executable: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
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
        str(ROOT / "sdk/tests/overlay.c"),
        str(ROOT / "sdk/src/ax_overlay.c"),
        "-o",
        str(executable),
    ]


def check(executable: Path) -> str:
    subprocess.run(compile_command(executable), check=True)
    # This executor uses ptrace, which prevents LeakSanitizer's attach. Every
    # allocation is separately asserted released; ASan/UBSan remain active.
    result = subprocess.run(
        [str(executable)],
        check=True,
        capture_output=True,
        text=True,
        env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
    )
    return result.stdout


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="keep the compiled host fixture at this path")
    args = parser.parse_args()
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        print(check(args.out), end="")
        return
    with tempfile.TemporaryDirectory(prefix="ax-overlay-") as temporary:
        print(check(Path(temporary) / "overlay"), end="")


if __name__ == "__main__":
    main()
