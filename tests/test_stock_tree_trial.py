"""Read-only subtree observation uses original calls and retains uncertain owners."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from finalizer.build_transaction_core import READONLY_MODEL_FLAGS, build

ROOT = Path(__file__).resolve().parents[1]


def compile_command(output: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-O1",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        *READONLY_MODEL_FLAGS,
        "-DASPEX_STOCK_TREE_TRIAL=1",
        "-Imigration/include",
        "-Ifinalizer/include",
        "-Ifinalizer/transaction",
        "-Ibootstrap/include",
        "-Iservices/include",
        "finalizer/tests/stock_tree_trial_test.c",
        "migration/src/archive_v2.c",
        "bootstrap/src/sha256.c",
        "-o",
        str(output),
    ]


def compile_object_commands(output: Path) -> list[list[str]]:
    command = compile_command(output)
    flags = command[: command.index("finalizer/tests/stock_tree_trial_test.c")]
    return [
        [
            *flags,
            "-c",
            source,
            "-o",
            str(output.with_name(output.name + "-" + Path(source).stem + ".o")),
        ]
        for source in (
            "finalizer/transaction/stock_tree_trial.c",
            "migration/src/archive_directory_native.c",
        )
    ]


class StockTreeTrialTests(unittest.TestCase):
    def test_native_call_sequence_retains_unknown_owners(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-tree-trial-") as folder:
            output = Path(folder) / "check"
            for command in compile_object_commands(output):
                subprocess.run(command, cwd=ROOT, check=True, capture_output=True)
            subprocess.run(compile_command(output), cwd=ROOT, check=True, capture_output=True)
            result = subprocess.run(
                [str(output)],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("PASS", result.stdout)

    def test_tree_scope_rejects_incomplete_or_mutating_selection(self) -> None:
        flags = {
            "stock_chain": True,
            "stock_tree": True,
            "stock_boot_quiet": True,
            "stock_worker_continuity": True,
            "stock_producer_fence": True,
            "stock_power_live": True,
        }
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "absent"
            with self.assertRaises(ValueError):
                build(output, "missing-compiler", revision=19148, **flags)
            self.assertFalse(output.exists())
            for key in flags:
                if key == "stock_tree":
                    continue
                changed = dict(flags, **{key: False})
                with self.subTest(missing=key), self.assertRaises(ValueError):
                    build(output, "missing-compiler", revision=17818, **changed)
                self.assertFalse(output.exists())
            for key in ("native_finalizer", "stock_journal", "stock_worker_lease"):
                with self.subTest(mixed=key), self.assertRaises(ValueError):
                    build(output, "missing-compiler", revision=17818, **dict(flags, **{key: True}))
                self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
