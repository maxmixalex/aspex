"""Manager recovery actions preserve the existing evidence-only boundary."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aspex_manager.__main__ import main
from aspex_manager.inspection import source_identity as inspection_source_identity
from aspex_manager.original_data_backup import source_identity as data_backup_source_identity
from aspex_manager.recovery import IMAGE_NAME, exact_image
from aspex_manager.web import Desktop
from firmware.compatibility import profile_path
from tools.bundle_manager import ENTRY_SOURCE, RECOVERY_HOST_FILES, ROOT
from tools.windows_deploy_admission import source_identity as updater_source_identity


class ManagerRecoveryTests(unittest.TestCase):
    def test_packaged_entry_reaches_recovery_crypto_without_usb(self) -> None:
        result = subprocess.run(
            [sys.executable, "-c", ENTRY_SOURCE, "--aspex-bundle-recovery-check"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=True,
        )
        self.assertEqual(
            json.loads(result.stdout),
            {
                "recovery_imports": True,
                "invalid_inputs_refused": True,
                "sb_crypto": True,
                "usb_executed": False,
                "inspection_source_sha256": inspection_source_identity(),
                "updater_source_sha256": updater_source_identity(),
                "data_backup_source_sha256": data_backup_source_identity(),
                "physical_profiles": {
                    str(revision): hashlib.sha256(profile_path(revision).read_bytes()).hexdigest()
                    for revision in (17818, 19148)
                },
            },
        )
        self.assertTrue(all((ROOT / name).is_file() for name in RECOVERY_HOST_FILES))

    def test_changed_image_fails_before_backup_or_continuation_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            raw = b"changed image"
            (root / IMAGE_NAME).write_bytes(raw)
            output = root / "continuation.bin"
            with (
                patch("aspex_manager.__main__.connect") as connect,
                patch("aspex_manager.recovery.verify_backup") as backup,
                patch("aspex_manager.recovery.prepare_usb") as prepare,
                contextlib.redirect_stderr(io.StringIO()) as errors,
            ):
                result = main(
                    [
                        "finalizer-continue",
                        "--image",
                        str(root),
                        "--image-sha256",
                        hashlib.sha256(b"expected image").hexdigest(),
                        "--usb-output",
                        str(root / "usb"),
                        "--backup",
                        str(root / "backup"),
                        "--out",
                        str(output),
                    ]
                )
            self.assertEqual(result, 1)
            self.assertIn("differs from", errors.getvalue())
            self.assertFalse(output.exists())
            connect.assert_not_called()
            backup.assert_not_called()
            prepare.assert_not_called()

    def test_independent_image_hash_is_required_before_any_file_read(self) -> None:
        for value in ("", "a" * 63, "A" * 64, "z" * 64):
            with self.subTest(value=value), patch("aspex_manager.recovery.bounded_file") as read:
                with self.assertRaisesRegex(ValueError, "exact lowercase"):
                    exact_image(Path("unused"), value)
                read.assert_not_called()

    def test_desktop_uses_existing_verifier_and_continuation_without_hid(self) -> None:
        desktop = Desktop(None)
        request: dict[str, object] = {
            "action": "finalizer-verify",
            "image": "image",
            "image_sha256": "a" * 64,
            "usb_output": "proof",
            "backup": "backup",
            "output": "continuation.bin",
        }
        with (
            patch("aspex_manager.web.connect") as connect,
            patch("aspex_manager.web.verify_recovery", return_value={"verified": True}) as verify,
            patch(
                "aspex_manager.web.prepare_continuation", return_value={"prepared": True}
            ) as prepare,
        ):
            self.assertEqual(desktop.perform(request), {"verified": True})
            verify.assert_called_once_with(Path("image"), "a" * 64, Path("proof"), Path("backup"))
            request["action"] = "finalizer-continue"
            self.assertEqual(desktop.perform(request), {"prepared": True})
            prepare.assert_called_once_with(
                Path("image"), "a" * 64, Path("proof"), Path("backup"), Path("continuation.bin")
            )
            connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
