"""The same host compiler command used by tests and Clang's compile database."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(output: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic",
        "-I",
        str(ROOT / "migration/include"),
        str(ROOT / "migration/src/values.c"),
        str(ROOT / "migration/tests/driver.c"),
        "-o",
        str(output),
    ]
