#!/usr/bin/env python3
"""Build the C numeric worker example from the actual extracted SDK allowlist."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from runtime.tools.axf import parse
from tools.bundle_platform import sdk_entries


def check(output: Path, dependency: Path, prefix: str) -> None:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    compiler = shutil.which(prefix + "gcc")
    if not compiler:
        raise ValueError("The pinned ARM compiler is required")
    prefix = compiler.removesuffix("gcc")
    dependency = dependency.resolve()
    environment = dict(os.environ, PYTHONPATH="", PYTHONDONTWRITEBYTECODE="1")
    commands: list[dict[str, object]] = []
    report: dict[str, object] = {
        "schema": "aspex.c-workers-sdk.v1",
        "status": "FAIL",
        "commands": commands,
        "original_os_execution": False,
        "physical_device_acceptance": False,
    }

    def run(arguments: list[str | Path], cwd: Path) -> None:
        argv = list(map(str, arguments))
        result = subprocess.run(
            argv, cwd=cwd, env=environment, capture_output=True, text=True, check=False
        )
        log = f"command-{len(commands):02d}.log"
        (output / log).write_text(result.stdout + result.stderr)
        commands.append(
            {"argv": argv, "cwd": str(cwd), "returncode": result.returncode, "log": log}
        )
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)

    try:
        entries = sdk_entries("3.1.0")
        archive_path = output / "sdk.zip"
        kit = output / "SDK"
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(entries.items()):
                archive.writestr(name, data)
        with zipfile.ZipFile(archive_path) as archive:
            archive.extractall(kit)  # Names are validated by sdk_entries/member_name.
        run([sys.executable, "-I", kit / "toolchain/build_newlib_threads.py", "--help"], kit)
        for label, source in (("repository", ROOT), ("standalone", kit)):
            run(
                [
                    sys.executable,
                    "-I",
                    source / "apps/build.py",
                    "--toolchain-prefix",
                    prefix,
                    "--newlib-threads-dir",
                    dependency,
                    "--manifest",
                    source / "sdk/examples/c-workers/manifest.json",
                    "--out",
                    output / label,
                    "--dist",
                    output / (label + "-dist"),
                ],
                source,
            )
        reference = (output / "repository-dist/c-workers-0.1.0.axf").read_bytes()
        standalone = (output / "standalone-dist/c-workers-0.1.0.axf").read_bytes()
        if reference != standalone:
            raise ValueError("Extracted SDK application differs from the repository build")
        metadata = parse(standalone).metadata
        if metadata["app_id"] != 0x41585457 or metadata["stack_bytes"] != 16384:
            raise ValueError("The standalone worker example identity or stack budget differs")
        report.update(
            status="PASS",
            isolated_python=True,
            standalone_byte_identical=True,
            sdk_files=len(entries),
            axf_sha256=hashlib.sha256(standalone).hexdigest(),
            memory_bytes=metadata["memory_bytes"],
            dependency_receipt_sha256=hashlib.sha256(
                (dependency / "receipt.json").read_bytes()
            ).hexdigest(),
        )
    finally:
        (output / "check.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({key: report[key] for key in ("status", "axf_sha256", "memory_bytes")}))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--newlib-threads-dir", type=Path, required=True)
    parser.add_argument(
        "--toolchain-prefix", default=os.environ.get("CROSS_COMPILE", "arm-none-eabi-")
    )
    args = parser.parse_args()
    check(args.out, args.newlib_threads_dir, args.toolchain_prefix)


if __name__ == "__main__":
    main()
