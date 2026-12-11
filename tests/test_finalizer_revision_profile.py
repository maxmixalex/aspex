"""Version selection cannot turn a read-only model profile into native admission."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bootstrap.build import build as build_bootstrap
from bootstrap.build import verify_embedded_scope, verify_recovery_scope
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
from firmware.layout import image_layout
from migration.build_helper import build_helper, compile_command
from tests.test_axrt import package
from tools.axrt import parse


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

    def test_ordinary_model_is_a_separate_non_destructive_role(self) -> None:
        def preprocess(flags: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
            return subprocess.run(
                ["cc", "-E", "-x", "c", "-Iservices/include", *flags, "-"],
                cwd=ROOT,
                input='#include "stock_profile.h"\n',
                text=True,
                capture_output=True,
                check=False,
            )

        base = ("-DASPEX_STOCK_REVISION=17818", "-DASPEX_STOCK_MODEL_NATIVE=1")
        for role, extra in (
            (1, ()),
            (2, ("-DASPEX_CATALOG=1",)),
            (3, ("-DAX_UNINSTALL_ARCHIVE_ONLY=1",)),
        ):
            flags = (*base, f"-DASPEX_STOCK_MODEL_ROLE={role}", *extra)
            result = preprocess(flags)
            self.assertEqual(result.returncode, 0, result.stderr)
            for forbidden in (
                "ASPEX_NATIVE_FINALIZER",
                "ASPEX_STOCK_JOURNAL_TRIAL",
                "ASPEX_STOCK_WORKER_LEASE",
                "ASPEX_STOCK_READONLY_MODEL",
                "ASPEX_STOCK_CHAIN_TRIAL",
                "ASPEX_STOCK_POWER_LIVE",
            ):
                self.assertNotEqual(preprocess((*flags, f"-D{forbidden}=1")).returncode, 0)
        for flags in (
            base,
            (*base, "-DASPEX_STOCK_MODEL_ROLE=0"),
            (*base, "-DASPEX_STOCK_MODEL_ROLE=4"),
            (*base, "-DASPEX_STOCK_MODEL_ROLE=2"),
            (*base, "-DASPEX_STOCK_MODEL_ROLE=3"),
            (
                "-DASPEX_STOCK_REVISION=19148",
                "-DASPEX_STOCK_MODEL_NATIVE=1",
                "-DASPEX_STOCK_MODEL_ROLE=1",
            ),
        ):
            self.assertNotEqual(preprocess(flags).returncode, 0)

    def test_model_build_selection_cannot_enable_uninstall_helper(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "uncreated"
            with self.assertRaisesRegex(ValueError, "Rev17818"):
                build_bootstrap(output, model_only_native=True)
            self.assertFalse(output.exists())
            for mode, revision in (
                ("archive", 19148),
                ("legacy", 17818),
                ("uninstall", 17818),
                ("archive-v3", 17818),
            ):
                with self.assertRaisesRegex(ValueError, "archive"):
                    build_helper(output, mode, revision=revision, model_only_native=True)
                self.assertFalse(output.exists())
            old = compile_command(output, "archive", "cc")
            self.assertNotIn("-DASPEX_STOCK_MODEL_NATIVE=1", old)
            new = compile_command(output, "archive", "cc", 17818, model_only_native=True)
            self.assertIn("-DASPEX_STOCK_MODEL_NATIVE=1", new)
            self.assertIn("-DASPEX_STOCK_MODEL_ROLE=3", new)
            self.assertIn("-DAX_UNINSTALL_ARCHIVE_ONLY=1", new)
            for script, arguments in (
                ("integration/build_runtime.py", ()),
                ("reproduce.py", ("--out", str(output))),
                ("reproduce.py", ("--out", str(output), "--revision", "17818")),
            ):
                result = subprocess.run(
                    [sys.executable, script, "--model-only-native", *arguments],
                    cwd=ROOT,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--model-only-native", result.stderr)
                self.assertFalse(output.exists())

    def test_embedded_runtime_scope_and_bytes_are_reopened(self) -> None:
        data = bytes(package(module_version=0x30133, revision=17818))
        receipt: dict[str, object] = dict(parse(data))
        receipt.update(
            native_admission="ordinary-model-only",
            physical_device_admission=False,
            commands=[
                [
                    "cc",
                    "-DASPEX_STOCK_REVISION=17818",
                    "-DASPEX_STOCK_MODEL_NATIVE=1",
                    "-DASPEX_STOCK_MODEL_ROLE=2",
                    "-c",
                    "runtime.c",
                ]
            ],
        )
        verify_recovery_scope(data, receipt, 17818, True)
        for field, value in (
            ("native_admission", "physical"),
            ("physical_device_admission", True),
            ("firmware_revision", 19148),
            ("sha256", "0" * 64),
            ("commands", []),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify_recovery_scope(data, dict(receipt, **{field: value}), 17818, True)
        with self.assertRaises(ValueError):
            verify_recovery_scope(data, receipt, 17818, False)
        with self.assertRaises(ValueError):
            verify_recovery_scope(data, receipt, 19148, True)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            raw = (json.dumps(receipt) + "\n").encode()
            (directory / "recovery-runtime-build.json").write_bytes(raw)
            (directory / "recovery-runtime.axrt").write_bytes(data)
            base = image_layout(17818).addon_address
            manifest: dict[str, object] = {
                "native_admission": "ordinary-model-only",
                "physical_device_admission": False,
                "recovery_runtime": {
                    "bytes": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "build_receipt_sha256": hashlib.sha256(raw).hexdigest(),
                },
                "symbols": {
                    "ax_boot_recovery_start": base + 4,
                    "ax_boot_recovery_end": base + 4 + len(data),
                },
            }
            addon = bytes(4) + data
            result = verify_embedded_scope(directory, manifest, addon, 17818)
            self.assertIs(result["physical_device_admission"], False)
            self.assertEqual(result["native_admission"], "ordinary-model-only")
            with self.assertRaisesRegex(ValueError, "contain"):
                verify_embedded_scope(directory, manifest, addon[:-1] + b"X", 17818)
            (directory / "recovery-runtime-build.json").write_bytes(raw + b" ")
            with self.assertRaisesRegex(ValueError, "receipt changed"):
                verify_embedded_scope(directory, manifest, addon, 17818)
        self.assertEqual(verify_embedded_scope(Path("unused"), {}, b"", 19148), {})
        with self.assertRaises(ValueError):
            verify_embedded_scope(Path("unused"), {}, b"", 17818)

    def test_model_bootstrap_refuses_missing_scope_before_compilation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "absent"
            with self.assertRaisesRegex(ValueError, "Runtime and build receipt"):
                build_bootstrap(output, revision=17818, model_only_native=True)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
