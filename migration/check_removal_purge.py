"""Build the resident purge engine with its faulting host backend."""

from pathlib import Path

from tests.test_catalog_control import ROOT
from tests.test_catalog_control import compile_command as host_compile_command


def compile_command(output: Path) -> list[str]:
    command = host_compile_command(
        [
            "migration/src/removal_codec.c",
            "migration/src/removal_journal.c",
            "migration/src/removal_owner.c",
            "migration/src/removal_purge.c",
            "bootstrap/src/sha256.c",
            "migration/tests/removal_purge_test.c",
        ],
        (),
        output,
    )
    command[1:1] = ["-I", str(ROOT / "runtime/src")]
    return command
