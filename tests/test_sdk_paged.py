"""Explicit SDK paging contracts, using real host files and injected failures."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from sdk.tests.check_paged import check


class PagedContracts(unittest.TestCase):
    def test_real_files_eviction_and_fault_recovery(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-paged-") as temporary:
            self.assertIn("cleanup PASS", check(Path(temporary) / "paged-test"))


if __name__ == "__main__":
    unittest.main()
