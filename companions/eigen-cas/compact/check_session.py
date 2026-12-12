"""Sanitized direct-public-API session persistence contract."""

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
with tempfile.TemporaryDirectory(prefix="cas-session-") as temporary:
    executable = Path(temporary) / "session"
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-O1",
            "-g",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fsanitize=address,undefined",
            "-fno-omit-frame-pointer",
            "-no-pie",
            *[
                "-I" + str(path)
                for path in (
                    ROOT / "sdk/include",
                    ROOT / "services/include",
                    HERE.parent / "eigenmath-port",
                )
            ],
            str(HERE / "session.c"),
            str(HERE / "session_test.c"),
            str(HERE / "persistence.c"),
            str(HERE / "format.c"),
            str(HERE.parent / "eigenmath-port/history.c"),
            "-o",
            str(executable),
        ],
        check=True,
    )
    subprocess.run(
        [str(executable)],
        cwd=temporary,
        check=True,
        env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
    )
