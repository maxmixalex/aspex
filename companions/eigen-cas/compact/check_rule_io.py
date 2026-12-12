"""Sanitized supervisor rule-stream ownership with exact generated rule data."""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMPANION = HERE.parent
ROOT = Path(
    os.environ.get(
        "ASPEX_SOURCE",
        COMPANION / "aspex-sdk-snapshot"
        if (COMPANION / "aspex-sdk-snapshot").is_dir()
        else COMPANION.parents[1],
    )
).resolve()


def compile_command(output: Path, build: Path) -> list[str]:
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
        *[
            "-I" + str(path)
            for path in (
                ROOT / "services/include",
                ROOT / "sdk/include",
                HERE.parent / "eigenmath-port",
                HERE.parent / "eigenmath-port/include",
                HERE,
                build,
            )
        ],
        str(HERE / "rule_io_test.c"),
        "-o",
        str(output),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="aspex-rule-io-") as directory:
        executable = Path(directory) / "rule-io"
        subprocess.run(compile_command(executable, args.build.resolve()), check=True)
        subprocess.run(
            [str(executable), str(args.build / "source/integral-rules.bin")],
            env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"},
            check=True,
        )


if __name__ == "__main__":
    main()
