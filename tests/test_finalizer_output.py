"""Actual shared USB driver with separately modeled CPU cache and DMA memory."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT


def export_fixture(directory: Path, revision: int = 19148) -> tuple[bytes, bytes, bytes, bytes]:
    """Actual C fixture bytes for host rejection tests, never deployment inputs."""
    executable = directory / "output-fixture"
    subprocess.run(compile_command(executable, revision), cwd=ROOT, check=True, capture_output=True)
    paths = [
        directory / name for name in ("admission.bin", "terminal.bin", "proof.bin", "info.bin")
    ]
    subprocess.run(
        [str(executable), *(str(path) for path in paths)],
        check=True,
        capture_output=True,
        env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
    )
    return (
        paths[0].read_bytes(),
        paths[1].read_bytes(),
        paths[2].read_bytes(),
        paths[3].read_bytes(),
    )


def compile_command(output: Path, revision: int = 19148) -> list[str]:
    return [
        "cc",
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-g",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-DASPEX_FINALIZER_OUTPUT=1",
        "-DANR_WINDOWS_FEATURE_V2=1",
        f"-DASPEX_STOCK_REVISION={revision}",
        "-Ifinalizer/include",
        "-Ifinalizer/tests",
        "-Ihardware/reader",
        "-Imigration/include",
        "-Ibootstrap/include",
        "-Iruntime/src",
        "-Iruntime/include",
        "-Isdk/include",
        "-Iservices/include",
        "finalizer/tests/finalizer_output_test.c",
        "finalizer/tests/finalizer_admission_fixture.c",
        "finalizer/transaction/finalizer_output.c",
        "finalizer/transaction/finalizer_admission.c",
        "migration/src/removal_codec.c",
        "bootstrap/src/sha256.c",
        "hardware/reader/usb.c",
        "hardware/reader/gpmi.c",
        "-o",
        str(output),
    ]


class FinalizerOutput(unittest.TestCase):
    def test_evidence_protocol_and_cache_owned_ep0(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-finalizer-output-") as directory:
            executable = Path(directory) / "output"
            result = subprocess.run(
                compile_command(executable), cwd=ROOT, capture_output=True, text=True, check=False
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run(
                [str(executable)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("no NAND", result.stdout)


if __name__ == "__main__":
    unittest.main()
