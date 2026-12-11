"""Version selection cannot turn a read-only model profile into native admission."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from finalizer.build_journal_trial import build as build_loader
from finalizer.build_transaction_core import READONLY_MODEL_FLAGS, ROOT
from finalizer.build_transaction_core import build as build_core
from finalizer.immutable_image import assemble
from finalizer.profile import (
    BASE,
    BOUND_LITERALS,
    ENTRY,
    ENTRY_BEFORE,
    ENTRY_HOOK_VA,
    OLD_PAGE_END,
    ORIGINAL_SHA,
    immutable_profile,
)


class RevisionProfileTest(unittest.TestCase):
    def test_default_preserves_established_hook_and_layout(self) -> None:
        p = immutable_profile()
        self.assertEqual(p, immutable_profile(19148))
        self.assertEqual(
            (
                p.layout.original_sha256,
                p.layout.hvmi_base,
                p.layout.addon_address,
                p.layout.original_page_end,
                p.layout.bound_literals,
                p.entry_hook,
                p.entry_before,
            ),
            (ORIGINAL_SHA, BASE, ENTRY, OLD_PAGE_END, BOUND_LITERALS, ENTRY_HOOK_VA, ENTRY_BEFORE),
        )

    def test_new_profile_is_explicit_and_exact(self) -> None:
        p = immutable_profile(17818)
        self.assertEqual(p.entry_hook, 0x13B128)
        self.assertEqual(p.entry_before.hex(), "98a075f295fe6421")
        self.assertEqual(p.layout.addon_address, 0x6B7EF0)
        self.assertEqual(p.layout.original_gap_bytes, 0x100)
        self.assertEqual(p.layout.bound_literals, (0xEC064, 0xEE6BC))
        self.assertNotEqual(p.layout.original_sha256, ORIGINAL_SHA)
        for revision in (0, 17817, 19149):
            with self.assertRaises(ValueError):
                immutable_profile(revision)
        for revision in (17818, 19148):
            with self.assertRaises(AssertionError):
                assemble(b"unidentified original", b"addon", revision=revision)

    def test_model_selection_does_not_enable_other_entries(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "uncreated"
            for chain, journal, native, usb in (
                (False, False, False, False),
                (True, False, False, False),
                (False, True, False, False),
                (False, False, True, False),
                (False, False, True, True),
            ):
                with self.assertRaisesRegex(ValueError, "read-only"):
                    build_core(
                        output,
                        revision=17818,
                        stock_chain=chain,
                        stock_journal=journal,
                        native_finalizer=native,
                        native_output=usb,
                    )
                self.assertFalse(output.exists())
            with self.assertRaisesRegex(ValueError, "read-only"):
                build_loader(None, output, output, "unavailable-compiler", revision=17818)
            self.assertFalse(output.exists())

    def test_native_header_requires_every_readonly_boundary(self) -> None:
        def preprocess(flags: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                ["cc", "-E", "-x", "c", "-Iservices/include", *flags, "-"],
                cwd=ROOT,
                input='#include "stock_profile.h"\n',
                text=True,
                capture_output=True,
                check=False,
            )

        self.assertEqual(preprocess(()).returncode, 0)
        allowed = preprocess(READONLY_MODEL_FLAGS)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        for flag in READONLY_MODEL_FLAGS[1:]:
            missing = tuple(item for item in READONLY_MODEL_FLAGS if item != flag)
            result = preprocess(missing)
            self.assertNotEqual(result.returncode, 0, flag)
            self.assertIn("fixed read-only model lifecycle", result.stderr)
        for forbidden in (
            "ASPEX_NATIVE_FINALIZER",
            "ASPEX_STOCK_JOURNAL_TRIAL",
            "ASPEX_STOCK_WORKER_LEASE",
        ):
            result = preprocess((*READONLY_MODEL_FLAGS, f"-D{forbidden}=1"))
            self.assertNotEqual(result.returncode, 0, forbidden)
        result = preprocess(("-DASPEX_STOCK_REVISION=17818",))
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
