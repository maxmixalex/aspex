"""Executable phase loader is exercised by the maintained unittest suite."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sdk.tests.check_overlay import check


class OverlayContracts(unittest.TestCase):
    def test_checked_publication_and_owned_cleanup(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-overlay-") as temporary:
            self.assertIn("overlay checks=37 PASS", check(Path(temporary) / "contract"))


if __name__ == "__main__":
    unittest.main()
