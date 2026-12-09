"""Build and run exchange-volume ownership and persistence contract checks."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from migration.check import environment_compile_command
from storage.tests.check_stock_backing import check as check_stock_backing
from storage.tests.check_usb_dma import check as check_usb_dma


def compile_command(output: Path, test: str = "exchange") -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O1",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-Istorage/include",
        "-Istorage",
        "-Iservices/include",
        "-Iexternal/fatfs",
        "storage/src/exchange.c",
        "storage/src/inspect.c",
        "external/fatfs/ff.c",
        "external/fatfs/ffunicode.c",
        f"storage/tests/{test}_test.c",
        "-o",
        str(output),
    ]


def check(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    for test in ("exchange", "capacity", "scope_storage", "inspection"):
        executable = output / (test + "-test")
        command = compile_command(executable, test)
        if test == "scope_storage":
            command[1:1] = ["services/src/resources.c", "services/src/exchange.c"]
        subprocess.run(command, cwd=ROOT, check=True)
        subprocess.run([str(executable)], cwd=ROOT, check=True)
    migration = output / "environment-test"
    subprocess.run(environment_compile_command(migration), cwd=ROOT, check=True)
    subprocess.run([str(migration)], cwd=ROOT, check=True)
    compiler = shutil.which("arm-none-eabi-gcc") or str(
        ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
    )
    check_usb_dma(output / "usb-dma", compiler)
    check_stock_backing(output / "stock-backing", compiler)
    check_stock_backing(output / "stock-backing-mixed", compiler, "arm-thumb-v5tej")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/storage-checks")
    check(parser.parse_args().out.resolve())


if __name__ == "__main__":
    main()
