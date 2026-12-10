# SPDX-License-Identifier: GPL-2.0-or-later
"""Harden the existing binary64 inverse without enabling another keyword."""

from collections.abc import Callable
from pathlib import Path


def transform_inverse(port: Path, change: Callable[[str, str, str], None]) -> None:
    (port / "src/compact_inverse.cpp").write_text(
        (Path(__file__).parent / "inverse.cpp").read_text()
    )
    change(
        "src/defs.h",
        '#include "prototypes.h"',
        '#include "prototypes.h"\nint compact_numeric_inverse(void);',
    )
    change(
        "src/inv.cpp",
        "yyinvg(void)\n{",
        "yyinvg(void)\n{\n\tif (compact_numeric_inverse()) return;",
    )
    change(
        "src/eval.cpp",
        "eval_inv(void)\n{",
        'eval_inv(void)\n{\n\tif (length(p1) != 2) stop((char*)"inv expects one argument");',
    )
