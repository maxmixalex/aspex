"""Bounded exit-only original Home text ownership, without firmware execution."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(
    output: Path,
    *,
    example: bool = False,
    loader: bool = False,
    enabled: bool = False,
    revision: int = 19148,
) -> list[str]:
    sources = (
        [
            "sdk/examples/home-input/main.c",
            "sdk/src/ax_ui.c",
            "bootstrap/tests/home_input_app_test.c",
        ]
        if example
        else [
            "bootstrap/src/home_input.c",
            "bootstrap/tests/home_input_test.c",
            "runtime/src/home_input.c",
        ]
    )
    if loader:
        sources = ["runtime/src/loader.c", "runtime/tests/home_input_result.c"]
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        f"-DASPEX_STOCK_REVISION={revision}",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-O1",
        "-g",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wl,--gc-sections",
        *(["-DASPEX_EXPERIMENTAL_HOME_INPUT"] if enabled else []),
        *[
            "-I" + str(ROOT / p)
            for p in (
                "bootstrap/src",
                "bootstrap/include",
                "services/include",
                "sdk/include",
                "runtime/include",
            )
        ],
        *[str(ROOT / p) for p in sources],
        "-o",
        str(output),
    ]


class HomeInput(unittest.TestCase):
    def test_loader_result_is_optional_and_preserves_return_guards(self) -> None:
        for revision in (19148, 17818):
            for enabled in (False, True):
                with (
                    self.subTest(enabled=enabled, revision=revision),
                    tempfile.TemporaryDirectory(prefix="aspex-home-result-") as folder,
                ):
                    binary = Path(folder) / "home-result"
                    subprocess.run(
                        compile_command(binary, loader=True, enabled=enabled, revision=revision),
                        check=True,
                        capture_output=True,
                    )
                    subprocess.run(
                        [str(binary)],
                        check=True,
                        capture_output=True,
                        env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                    )

    def test_bounded_copy_cancel_and_revalidation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-home-input-") as folder:
            binary = Path(folder) / "home-input"
            subprocess.run(compile_command(binary), check=True, capture_output=True)
            subprocess.run(
                [str(binary)],
                check=True,
                capture_output=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )

    def test_example_only_offers_supported_explicit_exit(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-home-app-") as folder:
            binary = Path(folder) / "home-app"
            command = compile_command(binary, example=True)
            subprocess.run(command, check=True, capture_output=True)
            subprocess.run(
                [str(binary)],
                check=True,
                capture_output=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )


if __name__ == "__main__":
    unittest.main()
