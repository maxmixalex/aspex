# SPDX-License-Identifier: GPL-2.0-or-later
"""Move only numeric nroots state and work into a synchronous optional leaf."""

from pathlib import Path


def transform_nroots(port: Path) -> None:
    (port / "src/nroots.cpp").write_text((Path(__file__).parent / "nroots_adapter.cpp").read_text())

    path = port / "src/mprime.cpp"
    source = path.read_text()
    old = "t[i] = rand();"
    if source.count(old) != 1:
        raise ValueError("Pinned mprime rand call changed")
    source = source.replace(old, "t[i] = cas_numeric_random(&compact_prime_random);")
    path.write_text(
        '#include "numeric_random.h"\nstatic uint64_t compact_prime_random = 1;\n' + source
    )
