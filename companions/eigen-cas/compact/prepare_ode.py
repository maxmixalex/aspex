# SPDX-License-Identifier: GPL-2.0-or-later
"""Replace the unproved upstream dsolve dispatch with certified linear support."""

from collections.abc import Callable
from pathlib import Path


def transform_ode(port: Path, change: Callable[[str, str, str], None]) -> None:
    (port / "src/compact_ode.cpp").write_text((Path(__file__).parent / "ode.cpp").read_text())
    change(
        "src/defs.h",
        '#include "prototypes.h"',
        '#include "prototypes.h"\nvoid eval_compact_dsolve(void);',
    )
    change(
        "src/eval.cpp", "case DSOLVE:\t\teval_dsolve();", "case DSOLVE:\t\teval_compact_dsolve();"
    )
