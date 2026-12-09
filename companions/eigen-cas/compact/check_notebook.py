#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise complete CAS records through real SDK paging and a temporary file."""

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


SOURCES = (
    HERE / "notebook.c",
    HERE / "notebook_test.c",
    HERE / "ui.c",
    HERE / "objects.c",
    HERE / "format.c",
    COMPANION / "eigenmath-port/history.c",
    *[
        ROOT / "sdk/src" / name
        for name in (
            "paged.c",
            "paged_api.c",
            "ax_softgfx.c",
            "ax_font.c",
            "ax_ui.c",
            "ax_object_reader.c",
            "ax_mathui.c",
            "ax_mathdoc.c",
            "ax_mathedit.c",
            "ax_mathlayout.c",
        )
    ],
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="aspex-cas-notebook-") as temporary:
        executable = Path(temporary) / "notebook"
        subprocess.run(
            [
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
                    "-I" + str(p)
                    for p in (
                        ROOT / "services/include",
                        ROOT / "sdk/include",
                        COMPANION / "eigenmath-port",
                        HERE,
                    )
                ],
                *map(str, SOURCES),
                "-o",
                str(executable),
            ],
            check=True,
        )
        result = subprocess.run(
            [str(executable)],
            text=True,
            capture_output=True,
            check=False,
            cwd=temporary,
            env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0", UBSAN_OPTIONS="halt_on_error=1"),
        )
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(result.stdout)
        print(result.stdout, end="")


if __name__ == "__main__":
    main()
