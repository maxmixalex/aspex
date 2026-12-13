#!/usr/bin/env python3
"""Run the explicit paged-store contract from the repository or extracted SDK.

Uses real host temporary files and injected errors under ASan/UBSan. This does
not execute the Runtime, original OS, ARM instructions or physical hardware.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def compile_command(binary: Path, *, compiler: str | None = None) -> list[str]:
    return [
        compiler or os.environ.get("CC", "cc"),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic",
        "-O2",
        "-g",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-I",
        str(ROOT / "services/include"),
        "-I",
        str(ROOT / "sdk/include"),
        str(ROOT / "sdk/src/paged.c"),
        str(ROOT / "sdk/tests/paged_test.c"),
        "-o",
        str(binary),
    ]


def check(binary: Path) -> str:
    subprocess.run(compile_command(binary), check=True)
    with tempfile.TemporaryDirectory(prefix="aspex-paged-store-") as temporary:
        backing = Path(temporary) / "backstore.tmp"
        # ptrace executors prevent LeakSanitizer attachment. The C fixture
        # separately asserts every allocation/file is retired; ASan/UBSan stay on.
        completed = subprocess.run(
            [str(binary), str(backing)],
            check=True,
            capture_output=True,
            text=True,
            env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
        )
        if backing.exists():
            raise RuntimeError("Paged contract retained its temporary backstore")
        return completed.stdout


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="keep the compiled host fixture at this path")
    args = parser.parse_args()
    if args.out:
        binary = args.out.resolve()
        binary.parent.mkdir(parents=True, exist_ok=True)
        print(check(binary), end="")
        return
    with tempfile.TemporaryDirectory(prefix="aspex-paged-check-") as temporary:
        print(check(Path(temporary) / "paged-test"), end="")


if __name__ == "__main__":
    main()
