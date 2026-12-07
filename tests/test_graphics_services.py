"""Native boundaries for the optional managed batch graphics service."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(binary: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O2",
        "-g",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-fno-pie",
        "-no-pie",
        "-ffunction-sections",
        "-fdata-sections",
        "-I" + str(ROOT / "services/include"),
        "-I" + str(ROOT / "sdk/include"),
        *[
            str(ROOT / name)
            for name in (
                "services/src/graphics.c",
                "services/src/graphics19148.c",
                "services/src/resources.c",
                "services/tests/graphics_test.c",
            )
        ],
        "-Wl,--gc-sections",
        "-o",
        str(binary),
    ]


class GraphicsServicesTest(unittest.TestCase):
    def test_public_header_is_cxx11_and_sdk_only(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-public-graphics-") as temporary:
            include = Path(temporary)
            for header in ("services/include/aspex.h", "sdk/include/aspex_graphics_service.h"):
                shutil.copyfile(ROOT / header, include / Path(header).name)
            subprocess.run(
                [
                    os.environ.get("CXX", "c++"),
                    "-std=c++11",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-I" + str(include),
                    "-x",
                    "c++",
                    "-fsyntax-only",
                    "-",
                ],
                input='#include "aspex_graphics_service.h"\nconstexpr ax_graphics_image image{};\n',
                check=True,
                capture_output=True,
                text=True,
            )

    def test_clipping_extent_mapping_alias_and_scope(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-graphics-") as temporary:
            binary = Path(temporary) / "check"
            subprocess.run(
                compile_command(binary),
                check=True,
                capture_output=True,
                text=True,
            )
            completed = subprocess.run(
                [str(binary)],
                check=True,
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            record = json.loads(completed.stdout)
            self.assertEqual(record["status"], "passed")
            self.assertEqual(record["random_clipped_blits"], 2000)
            self.assertGreater(record["checks"], 12000)


if __name__ == "__main__":
    unittest.main()
