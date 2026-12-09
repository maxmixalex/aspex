"""The same host compiler command used by tests and Clang's compile database."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def compile_command(output: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-pedantic",
        "-I",
        str(ROOT / "migration/include"),
        str(ROOT / "migration/src/values.c"),
        str(ROOT / "migration/tests/driver.c"),
        "-o",
        str(output),
    ]


def environment_compile_command(output: Path) -> list[str]:
    """Real FatFs/native migration writer contract, without original OS mocks."""
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O1",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-Imigration/include",
        "-Istorage/include",
        "-Istorage",
        "-Iservices/include",
        "-Iexternal/fatfs",
        "services/src/resources.c",
        "services/src/exchange.c",
        "storage/src/exchange.c",
        "storage/src/inspect.c",
        "external/fatfs/ff.c",
        "external/fatfs/ffunicode.c",
        "migration/src/environment.c",
        "migration/tests/environment_test.c",
        "-o",
        str(output),
    ]


def native_compile_command(output: Path, *, module: bool = False) -> list[str]:
    """Native legacy inventory and interrupted retirement over real FatFs."""
    command = environment_compile_command(output)
    command.remove("migration/tests/environment_test.c")
    return [
        *command[:-2],
        "-Iruntime/include",
        "-Icatalog/include",
        "-Ibootstrap/include",
        "-Isdk/include",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wl,--gc-sections",
        "services/src/usb_transfer.c",
        "migration/src/native.c",
        "migration/tests/native_test.c",
        *(
            [
                "-DASPEX_MIGRATION_MODULE=1",
                "integration/migration_host.c",
                "integration/migration_imports.c",
            ]
            if module
            else []
        ),
        *command[-2:],
    ]
