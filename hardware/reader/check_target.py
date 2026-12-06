#!/usr/bin/env python3
"""Build/run the reader host and ARM instruction contracts; no physical USB access."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from hardware.reader.build import INPUTS, build
from hardware.reader.check_arm import check as check_arm
from tools.json_data import decode_object

HERE = Path(__file__).resolve().parent


def compile_command(output: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O2",
        "-g",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        *(str(HERE / name) for name in ("protocol.c", "gpmi.c", "usb.c", "test_driver.c")),
        "-o",
        str(output),
    ]


def check(
    output: Path, payload: Path | None = None, compiler: str | None = None
) -> dict[str, object]:
    output.mkdir(parents=True, exist_ok=True)
    command = compile_command(output / "driver-test")
    subprocess.run(command, check=True)
    result = subprocess.run(
        [str(output / "driver-test")],
        check=True,
        capture_output=True,
        text=True,
        # This freestanding driver fixture owns only static storage. Keep
        # ASan/UBSan active without ptrace-dependent LeakSanitizer in sandboxes.
        env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
    )
    (output / "host.log").write_text(result.stdout + result.stderr)
    host = decode_object(result.stdout)
    if host.get("status") != "pass":
        raise RuntimeError("Reader driver contract did not pass")
    if payload is None:
        payload = output / "payload"
        build(payload, compiler)
    arm = check_arm(payload)
    record: dict[str, object] = {
        "schema": "aspex.sram-reader-checks.v1",
        "status": "pass",
        "physical_device_acceptance": False,
        "host": host,
        "arm": arm,
        "commands": [command],
        "source_sha256": {
            str(p.relative_to(HERE.parents[1])): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (*INPUTS, HERE / "test_driver.c", HERE / "check_arm.py")
        },
    }
    (output / "checks.json").write_text(json.dumps(record, indent=2) + "\n")
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--payload", type=Path)
    parser.add_argument("--compiler")
    options = parser.parse_args()
    print(json.dumps(check(options.out, options.payload, options.compiler), indent=2))


if __name__ == "__main__":
    main()
