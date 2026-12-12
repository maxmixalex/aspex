"""Sanitized Home handoff, failed-save retry and phase retirement policy."""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from check_rule_io import HERE, compile_command


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="aspex-cas-supervisor-") as directory:
        executable = Path(directory) / "supervisor"
        command = compile_command(executable, args.build.resolve())
        command[command.index(str(HERE / "rule_io_test.c"))] = str(HERE / "supervisor_test.c")
        lifecycle = Path(directory) / "numeric-lifecycle"
        lifecycle_command = compile_command(lifecycle, args.build.resolve())
        lifecycle_command[lifecycle_command.index(str(HERE / "rule_io_test.c"))] = str(
            HERE / "numeric_lifecycle_test.c"
        )
        subprocess.run(lifecycle_command, check=True)
        subprocess.run(
            [str(lifecycle)], env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}, check=True
        )
        checkpoint = Path(directory) / "checkpoint"
        checkpoint_command = compile_command(checkpoint, args.build.resolve())
        checkpoint_command[checkpoint_command.index(str(HERE / "rule_io_test.c"))] = str(
            HERE / "checkpoint_test.c"
        )
        checkpoint_command.append(str(HERE / "checkpoint.c"))
        subprocess.run(checkpoint_command, check=True)
        subprocess.run(
            [str(checkpoint)], env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}, check=True
        )
        command.extend(
            [
                str(HERE / "format.c"),
                str(HERE / "persistence.c"),
                str(HERE / "session.c"),
                str(HERE / "checkpoint.c"),
                str(HERE.parent / "eigenmath-port/history.c"),
                "-Wl,--wrap=session_load,--wrap=session_save,--wrap=cas_draft_stage,--wrap=cas_draft_load",
            ]
        )
        subprocess.run(command, check=True)
        subprocess.run(
            [str(executable)], env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}, check=True
        )


if __name__ == "__main__":
    main()
