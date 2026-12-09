"""Sanitized, unload/reentry CAS UI contract using public synthetic drawing."""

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
    HERE / "ui.c",
    HERE / "objects.c",
    HERE / "notebook.c",
    HERE / "objects_test.c",
    HERE / "objects_backing_test.c",
    HERE / "ui_test.c",
    HERE / "format.c",
    COMPANION / "eigenmath-port/history.c",
    ROOT / "sdk/src/ax_softgfx.c",
    ROOT / "sdk/src/ax_font.c",
    ROOT / "sdk/src/ax_ui.c",
    ROOT / "sdk/src/ax_object_reader.c",
    ROOT / "sdk/src/ax_mathui.c",
    ROOT / "sdk/src/ax_mathdoc.c",
    ROOT / "sdk/src/ax_mathedit.c",
    ROOT / "sdk/src/ax_mathlayout.c",
    ROOT / "sdk/src/paged.c",
    ROOT / "sdk/src/paged_api.c",
)


def compile_command(output: Path) -> list[str]:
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
                COMPANION / "eigenmath-port",
                HERE,
            )
        ],
        *map(str, SOURCES),
        "-o",
        str(output),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--captures", type=Path)
    args = parser.parse_args()
    # LeakSanitizer cannot attach in the maintained ptrace executor. The fixture
    # independently accounts for every editor allocation and requires zero live
    # bytes at each overlay return; ASan and UBSan remain active.
    environment = dict(os.environ, ASAN_OPTIONS="detect_leaks=0")
    if args.captures:
        args.captures.mkdir(parents=True, exist_ok=True)
        environment["CAS_UI_CAPTURE_DIR"] = str(args.captures.resolve())
    with tempfile.TemporaryDirectory(prefix="aspex-cas-ui-") as temporary:
        executable = Path(temporary) / "ui"
        subprocess.run(compile_command(executable), check=True)
        subprocess.run([str(executable)], env=environment, check=True)


if __name__ == "__main__":
    main()
