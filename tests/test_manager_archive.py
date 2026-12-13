"""Manager dispatch retains the mounted archive's independent-backup gates."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aspex_manager.__main__ import main
from aspex_manager.archive import verify_archive
from aspex_manager.web import Desktop
from tests.test_msc_archive import mounted_fixture


class ManagerArchiveTests(unittest.TestCase):
    def test_same_filesystem_copy_fails_without_hid_or_destination(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mount, capture = mounted_fixture(root)
            output = root / "backup"
            with (
                patch("aspex_manager.__main__.connect") as connect,
                contextlib.redirect_stderr(io.StringIO()) as error,
            ):
                status = main(
                    [
                        "archive-copy",
                        "--mount",
                        str(mount),
                        "--capture",
                        str(capture),
                        "--out",
                        str(output),
                    ]
                )
            self.assertEqual(status, 1)
            self.assertIn("filesystem", error.getvalue())
            self.assertFalse(output.exists())
            connect.assert_not_called()

    def test_verify_requires_exact_external_hash_before_opening_files(self) -> None:
        for value in ("", "a" * 63, "A" * 64, "z" * 64):
            with self.subTest(value=value), patch("aspex_manager.archive.verify_backup") as run:
                with self.assertRaisesRegex(ValueError, "exact lowercase"):
                    verify_archive(Path("unused"), value)
                run.assert_not_called()

    def test_web_copy_and_verify_use_archive_api_without_device_commands(self) -> None:
        desktop = Desktop(None)
        with patch("aspex_manager.web.copy_archive", return_value={"done": True}) as copy:
            self.assertEqual(
                desktop.perform(
                    {"action": "archive-copy", "mount": "M", "capture": "C", "output": "O"}
                ),
                {"done": True},
            )
            copy.assert_called_once_with(Path("M"), Path("C"), Path("O"))
        with patch("aspex_manager.web.verify_archive", return_value={"done": True}) as verify:
            desktop.perform({"action": "archive-verify", "backup": "O", "receipt_sha256": "a" * 64})
            verify.assert_called_once_with(Path("O"), "a" * 64)


if __name__ == "__main__":
    unittest.main()
