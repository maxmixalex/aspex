"""Check actual numeric bridge retry boundaries without replaying any expression."""

from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path

from check_engine import HERE, PROJECT


def check(build: Path) -> str:
    port = build / "source/eigenmath-port"
    binary = build / "math-bridge-host"
    command = [
        os.environ.get("CXX", "g++"),
        "-std=c++11",
        "-O1",
        "-g",
        "-fno-builtin",
        "-fno-exceptions",
        "-fno-rtti",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-DLINUX",
        *[
            "-I" + str(path)
            for path in (
                HERE,
                port,
                port / "include",
                port / "src",
                PROJECT / "sdk/include",
                PROJECT / "services/include",
            )
        ],
        str(HERE / "math_bridge.cpp"),
        str(HERE / "math_bridge_test.cpp"),
        "-o",
        str(binary),
    ]
    subprocess.run(command, check=True)
    result = subprocess.run(
        [str(binary)],
        check=True,
        text=True,
        capture_output=True,
        env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="halt_on_error=1"),
    )
    return result.stdout.strip()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    print(check(parser.parse_args().build.resolve()))
