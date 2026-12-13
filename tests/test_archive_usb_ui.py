"""Optional copied-glyph archive UI; synthetic contracts, never LCD acceptance."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import compile_command


def archive_ui_compile_command(output: Path) -> list[str]:
    return compile_command(
        [
            "migration/src/archive_usb_ui.c",
            "sdk/src/unicode.c",
            "migration/tests/archive_usb_ui_test.c",
        ],
        (),
        output,
    )


class ArchiveUsbUI(unittest.TestCase):
    def test_glyphs_survive_retiring_the_original_source(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-archive-ui-") as temporary:
            output = Path(temporary) / "ui"
            command = archive_ui_compile_command(output)
            built = subprocess.run(command, text=True, capture_output=True, check=False)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            checked = subprocess.run(
                [str(output)],
                text=True,
                capture_output=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
