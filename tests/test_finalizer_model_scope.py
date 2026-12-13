"""Independent finalizer scope cannot authorize ordinary or physical builds."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from finalizer.build_finalizer import loader_flags, validate_component_scope
from finalizer.build_transaction_core import FINALIZER_MODEL_FLAGS, FLAGS, ROOT, build


class FinalizerModelScopeTest(unittest.TestCase):
    def preprocess(self, flags: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["cc", "-E", "-x", "c", "-Iservices/include", *flags, "-"],
            cwd=ROOT,
            input='#include "stock_profile.h"\n',
            capture_output=True,
            text=True,
            check=False,
        )

    def test_native_header_requires_all_independent_boundaries(self) -> None:
        good = self.preprocess(FINALIZER_MODEL_FLAGS)
        self.assertEqual(good.returncode, 0, good.stderr)
        for flag in FINALIZER_MODEL_FLAGS:
            with self.subTest(missing=flag):
                result = self.preprocess(
                    tuple(item for item in FINALIZER_MODEL_FLAGS if item != flag)
                )
                self.assertNotEqual(result.returncode, 0)
        for name in (
            "ASPEX_STOCK_MODEL_NATIVE",
            "ASPEX_STOCK_MODEL_ROLE",
            "ASPEX_STOCK_READONLY_MODEL",
            "ASPEX_STOCK_CHAIN_TRIAL",
            "ASPEX_STOCK_JOURNAL_TRIAL",
            "ASPEX_STOCK_WORKER_LEASE",
        ):
            with self.subTest(mixed=name):
                self.assertNotEqual(
                    self.preprocess((*FINALIZER_MODEL_FLAGS, f"-D{name}=1")).returncode, 0
                )
        flags = tuple(
            "-DASPEX_STOCK_FINALIZER_MODEL=0" if "FINALIZER_MODEL=" in item else item
            for item in FINALIZER_MODEL_FLAGS
        )
        self.assertNotEqual(self.preprocess(flags).returncode, 0)

    def test_builder_selection_is_explicit_before_any_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "absent"
            for revision, native, trial in (
                (19148, True, False),
                (17818, False, False),
                (17818, True, True),
            ):
                with self.subTest(revision=revision, native=native, trial=trial):
                    with self.assertRaises(ValueError):
                        build(
                            out,
                            "missing-compiler",
                            revision=revision,
                            native_finalizer=native,
                            stock_chain=trial,
                            model_only_finalizer=True,
                        )
                    self.assertFalse(out.exists())
            with self.assertRaisesRegex(ValueError, "read-only"):
                build(out, "missing-compiler", revision=17818, native_finalizer=True)
            self.assertFalse(out.exists())

    def test_loader_preserves_default_and_refuses_unscoped_revision(self) -> None:
        path = Path("header")
        self.assertEqual(
            loader_flags(path),
            [
                *FLAGS,
                "-Iheader",
                "-Iservices/include",
                "-Ifinalizer/include",
                "-Imigration/include",
            ],
        )
        with self.assertRaises(ValueError):
            loader_flags(path, 17818)
        with self.assertRaises(ValueError):
            loader_flags(path, 19148, model_only_finalizer=True)
        admitted = loader_flags(path, 17818, model_only_finalizer=True)
        self.assertTrue(all(flag in admitted for flag in FINALIZER_MODEL_FLAGS))

    def test_component_receipt_must_bind_actual_compile_scope(self) -> None:
        receipt = {
            "native_admission": "finalizer-model-only",
            "physical_device_admission": False,
            "commands": [["cc", *FINALIZER_MODEL_FLAGS, "-c", "entry.c"]],
        }
        validate_component_scope(receipt, 17818, True)
        for revision, scoped in ((17818, False), (19148, True), (19148, False), (0, True)):
            with self.subTest(revision=revision, scoped=scoped), self.assertRaises(ValueError):
                validate_component_scope(receipt, revision, scoped)
        for key, value in (
            ("native_admission", "ordinary-model-only"),
            ("physical_device_admission", True),
            ("commands", []),
        ):
            with self.subTest(field=key), self.assertRaises(ValueError):
                validate_component_scope(dict(receipt, **{key: value}), 17818, True)
        for flag in FINALIZER_MODEL_FLAGS:
            changed = [
                ["cc", *(item for item in FINALIZER_MODEL_FLAGS if item != flag), "-c", "entry.c"]
            ]
            with self.subTest(missing=flag), self.assertRaises(ValueError):
                validate_component_scope(dict(receipt, commands=changed), 17818, True)
        changed = [["cc", *FINALIZER_MODEL_FLAGS, "-DASPEX_STOCK_MODEL_ROLE=4", "-c", "entry.c"]]
        with self.assertRaises(ValueError):
            validate_component_scope(dict(receipt, commands=changed), 17818, True)


if __name__ == "__main__":
    unittest.main()
