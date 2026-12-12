"""Scope-bound service discovery and explicit experimental-provider selection."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(output: Path, experimental: bool, *, threads: bool = False) -> list[str]:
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
        *(
            ["-DASPEX_EXPERIMENTAL_SERVICES=1", "-DASPEX_EXPERIMENTAL_HARDWARE=1"]
            if experimental
            else []
        ),
        *(["-DASPEX_EXPERIMENTAL_THREADS=1"] if threads else []),
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
        "-I" + str(ROOT / "integration"),
        *[
            str(ROOT / name)
            for name in (
                "services/src/system_services.c",
                "services/src/text_scope.c",
                "services/src/graphics_scope.c",
                "services/src/graphics.c",
                "services/src/graphics19148.c",
                "services/src/text.c",
                "services/src/resources.c",
                "sdk/src/unicode.c",
                "services/tests/system_services_test.c",
            )
        ],
        "-o",
        str(output),
    ]


class SystemServices(unittest.TestCase):
    def test_default_and_experimental_invocation_boundaries(self) -> None:
        for enabled, threads in ((False, False), (True, False), (True, True)):
            with (
                self.subTest(experimental=enabled, threads=threads),
                tempfile.TemporaryDirectory() as temporary,
            ):
                output = Path(temporary) / "contract"
                compiled = subprocess.run(
                    compile_command(output, enabled, threads=threads),
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
                checked = subprocess.run(
                    [str(output)],
                    capture_output=True,
                    text=True,
                    check=False,
                    env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                )
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)


if __name__ == "__main__":
    unittest.main()
