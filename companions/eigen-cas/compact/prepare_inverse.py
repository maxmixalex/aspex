# SPDX-License-Identifier: GPL-2.0-or-later
"""Harden binary64 inversion and expose Gaussian inversion on proved numbers."""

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
    change(
        "src/eval.cpp",
        "eval_invg(void)\n{",
        'eval_invg(void)\n{\n\tif (length(p1) != 2) stop((char*)"invg expects one argument");',
    )
    # Unlike inv's adjugate path, Gaussian elimination would introduce extra
    # unknown pivot denominators for symbolic input. Do not assert their
    # nonzero conditions. Every accepted exact entry is a rational number;
    # mixed binary64 input reaches the same certified implementation as inv.
    change(
        "src/inv.cpp",
        "invg(void)\n{\n\tsave();\n\n\tp1 = pop();",
        "invg(void)\n{\n\tsave();\n\n\tp1 = pop();\n"
        '\tif (!check_arg()) stop((char*)"invg: expected a square real numeric matrix");\n'
        "\tfor (int i = 0; i < p1->u.tensor->nelem; ++i) {\n"
        "\t\teigen_poll();\n"
        "\t\tif (!isnum(p1->u.tensor->elem[i]))\n"
        '\t\t\tstop((char*)"invg: symbolic pivot conditions are not established; use inv");\n'
        "\t}",
    )
