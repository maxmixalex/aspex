"""Check resident session and retained legacy migration contracts."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(sources: Sequence[str], defines: Sequence[str], binary: Path) -> list[str]:
    command = [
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
        *["-D" + value for value in defines],
    ]
    for directory in (
        "integration",
        "services/include",
        "runtime/include",
        "catalog/include",
        "bootstrap/include",
        "migration/include",
        "sdk/include",
        "storage/include",
    ):
        command += ["-I", str(ROOT / directory)]
    command += [*[str(ROOT / source) for source in sources], "-o", str(binary)]
    return command


class CatalogManagement(unittest.TestCase):
    def check_sources(self, sources: Sequence[str], defines: Sequence[str] = ()) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-management-") as temporary:
            binary = Path(temporary) / "catalog-control"
            command = compile_command(sources, defines, binary)
            compiled = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            # The harness counts every live allocation. LeakSanitizer's process
            # tracing is unavailable in some containers; keep ASan/UBSan active.
            environment = dict(os.environ, ASAN_OPTIONS="detect_leaks=0")
            checked = subprocess.run(
                [str(binary)], capture_output=True, text=True, env=environment, check=False
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_resident_session_recovers_each_child_scope(self) -> None:
        self.check_sources(
            [
                "integration/module.c",
                "integration/runtime_session.c",
                "integration/tests/catalog_control.c",
            ]
        )

    def test_shell_module_is_unloaded_before_deferred_application_entry(self) -> None:
        self.check_sources(
            [
                "integration/module.c",
                "integration/runtime_session.c",
                "integration/tests/catalog_control.c",
            ],
            defines=["ASPEX_SPLIT_SHELL"],
        )

    def test_command_commit_projection_and_barrier_order(self) -> None:
        self.check_sources(
            ["integration/command.c", "integration/tests/command_storage.c"],
            defines=["ASPEX_CATALOG"],
        )

    def test_home_input_captures_before_cleanup_and_exits_only_after_quiescence(self) -> None:
        self.check_sources(
            [
                "integration/module.c",
                "integration/runtime_session.c",
                "integration/tests/catalog_control.c",
                "runtime/src/home_input.c",
            ],
            defines=["ASPEX_SPLIT_SHELL", "ASPEX_EXPERIMENTAL_HOME_INPUT"],
        )


if __name__ == "__main__":
    unittest.main()
