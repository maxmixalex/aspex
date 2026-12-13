"""Optional software libraries: independent references and malformed inputs."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    "softgfx": ("sdk/src/ax_softgfx.c", "sdk/src/ax_font.c", "sdk/tests/graphics_test.c"),
    "mathui": ("sdk/src/ax_mathui.c", "sdk/tests/mathui_test.c"),
    "mathedit": (
        "sdk/src/ax_mathui.c",
        "sdk/src/ax_mathdoc.c",
        "sdk/src/ax_mathedit.c",
        "sdk/src/ax_mathlayout.c",
        "sdk/tests/mathedit_test.c",
    ),
    "mathdoc": ("sdk/src/ax_mathdoc.c", "sdk/tests/mathdoc_test.c"),
    "uikit": ("sdk/src/ax_ui.c", "sdk/tests/ui_test.c"),
}


def compile_command(output: Path, name: str) -> list[str]:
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
        "-I",
        str(ROOT / "sdk/include"),
        "-I",
        str(ROOT / "services/include"),
        *[str(ROOT / source) for source in SOURCES[name]],
        "-o",
        str(output),
    ]


class ExtensionContracts(unittest.TestCase):
    def verify(self, name: str) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-" + name + "-") as temporary:
            output = Path(temporary) / "contract"
            compiled = subprocess.run(
                compile_command(output, name), capture_output=True, text=True, check=False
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

    def test_clipped_blended_and_overlapping_images(self) -> None:
        self.verify("softgfx")

    def test_natural_templates_and_invalid_trees(self) -> None:
        self.verify("mathui")

    def test_math_documents_and_exact_reuse(self) -> None:
        self.verify("mathdoc")

    def test_dynamic_math_editor_undo_and_failures(self) -> None:
        self.verify("mathedit")

    def test_lcd_controls_and_optional_fonts(self) -> None:
        self.verify("uikit")


if __name__ == "__main__":
    unittest.main()
