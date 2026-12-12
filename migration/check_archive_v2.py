"""Host contract compilation for the pure archive-v2 record codecs."""

from __future__ import annotations

import os
from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as host_compile_command

SOURCES = ("migration/src/archive_v2.c", "bootstrap/src/sha256.c")


def compile_command(output: Path) -> list[str]:
    return host_compile_command([*SOURCES, "migration/tests/archive_v2_test.c"], (), output)


def shared_compile_command(output: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O1",
        "-g",
        "-shared",
        "-fPIC",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I",
        str(ROOT / "migration/include"),
        "-I",
        str(ROOT / "bootstrap/include"),
        *[str(ROOT / source) for source in SOURCES],
        "-o",
        str(output),
    ]
