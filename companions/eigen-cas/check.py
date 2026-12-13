#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Explicit independent GPL companion gate; not part of the Runtime build closure."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = Path(os.getenv("ASPEX_SOURCE", str(ROOT.parents[1])))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--download", action="store_true", help="Fetch only checksum-verified pinned upstream text"
    )
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    environment = dict(os.environ)
    environment["PATH"] = (
        str(Path(sys.executable).parent) + os.pathsep + environment.get("PATH", "")
    )
    source_files = [*ROOT.glob("*.py"), *ROOT.glob("*.json"), *ROOT.glob("*.md")]
    source_files += [
        p
        for p in (ROOT / "eigenmath-port").rglob("*")
        if p.is_file()
        and (p.parent == ROOT / "eigenmath-port" or p.parent.name == "include")
        and p.suffix in (".c", ".h", ".cpp")
    ]
    source_files = [
        p
        for p in source_files
        if not p.name.endswith("contract.json") and p.name != "cas-axf-build.json"
    ]
    original = {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files
    }
    commands: list[list[str]] = []

    def run(command: list[str], cwd: Path = ROOT) -> None:
        commands.append(command)
        subprocess.run(command, cwd=cwd, env=environment, check=True)

    run([sys.executable, "prepare_upstream.py", *(["--download"] if args.download else [])])
    run([sys.executable, "prepare_port.py"])
    run(["ruff", "check", str(ROOT)])
    run(["ruff", "format", "--check", str(ROOT)])
    run(["mypy", str(ROOT)], PROJECT)
    maintained = [str(p) for p in source_files if p.suffix in (".c", ".h", ".cpp")]
    run(["clang-format", "--dry-run", "--Werror", *maintained], PROJECT)
    for sources, includes in (
        (
            [
                "app.c",
                "session.c",
                "history.c",
                "session_test.c",
                "history_test.c",
                "target_contract.c",
            ],
            ["-std=c11"],
        ),
        (
            ["port.cpp", "host_main.cpp", "contract.cpp"],
            ["-std=c++11", "-DLINUX", "-Wno-writable-strings"],
        ),
    ):
        run(
            [
                "clang-tidy",
                "--checks=-*,clang-analyzer-core.*",
                "--warnings-as-errors=*",
                *["eigenmath-port/" + name for name in sources],
                "--",
                *includes,
                "-fsyntax-only",
                "-fno-builtin",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-Wno-unused-parameter",
                "-Wno-sign-compare",
                "-I" + str(PROJECT / "sdk/include"),
                "-I" + str(PROJECT / "services/include"),
                "-Ieigenmath-port",
                "-Ieigenmath-port/include",
                "-Ieigenmath-port/src",
            ]
        )
    for script in ("check_host.py", "build_arm.py", "check_arm.py", "check_axf_app.py"):
        run([sys.executable, script])
    # This adapter belongs to the GPL companion, not the MIT Core closure.
    # Reuse its actual sanitizer compile flags rather than a guessed prototype.
    sys.path.insert(0, str(ROOT / "compact"))
    from check_math_adapter import compile_command as math_adapter_command

    with tempfile.TemporaryDirectory(prefix="aspex-math-adapter-analysis-") as directory:
        database = Path(directory)
        command = math_adapter_command(database / "adapter")
        source = str(ROOT / "compact/math_adapter_contract.c")
        flags = [part for part in command[1:-2] if not part.endswith(".c") and part != "-no-pie"]
        (database / "compile_commands.json").write_text(
            json.dumps(
                [
                    {
                        "directory": str(PROJECT),
                        "file": source,
                        "arguments": [command[0], *flags, "-c", source],
                    }
                ]
            )
            + "\n"
        )
        run(["clang-tidy", "-p", str(database), source], PROJECT)
    if original != {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in source_files
    }:
        raise ValueError("Maintained companion source changed during checks")
    run([sys.executable, "bundle_source.py", "--out", str(args.out.resolve())])
    receipt = {
        "schema": "aspex.eigen-cas.gate.v1",
        "status": "passed",
        "commands": commands,
        "maintained_source_sha256": original,
        "runtime_core_linked": False,
        "original_os_execution": False,
        "physical_hardware_execution": False,
    }
    (args.out / "gate.json").write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
