#!/usr/bin/env python3
"""Build both phases, pin their identities, then build the independent supervisor AXF."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SOURCE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from sdk.build_libraries import FLAGS
from sdk.build_overlay import build as build_phase
from tools.axrt import FIRMWARE_REVISIONS


def build(output: Path, prefix: str, revision: int = 19148) -> dict[str, object]:
    if revision not in FIRMWARE_REVISIONS:
        raise ValueError("unsupported phase firmware revision")
    output = output.resolve()
    project, resources = output / "project", output / "dist/Resources/PagedAnalysis"
    project.mkdir(parents=True, exist_ok=True)
    resources.mkdir(parents=True, exist_ok=True)
    phases = {}
    for name in ("import", "analyze"):
        folder = output / "phases" / name
        phases[name] = build_phase(
            folder,
            name,
            [SOURCE / (name + ".c")],
            version=0x10000,
            prefix=prefix,
            revision=revision,
        )
        shutil.copyfile(folder / (name + "_identity.h"), project / (name + "_identity.h"))
        shutil.copyfile(folder / (name + ".axrt"), resources / (name + ".axrt"))
    for name in ("main.c", "pipeline.c", "phase.h", "manifest.json"):
        shutil.copyfile(SOURCE / name, project / name)
    command = [
        sys.executable,
        str(ROOT / "apps/build.py"),
        "--manifest",
        str(project / "manifest.json"),
        "--out",
        str(output / "supervisor"),
        "--dist",
        str(output / "dist"),
        "--toolchain-prefix",
        prefix,
    ]
    subprocess.run(command, cwd=ROOT, check=True)
    # Compile the maintained originals too, with the same generated identities.
    # This gives the project-wide C gate exact commands for the source files;
    # the staged supervisor sources above are byte-for-byte copies.
    commands = []
    for name in ("main", "pipeline"):
        compile_command = [
            prefix + "gcc",
            *FLAGS,
            "-I" + str(project),
            "-c",
            str(SOURCE / (name + ".c")),
            "-o",
            str(output / (name + "-analysis.o")),
        ]
        subprocess.run(compile_command, cwd=ROOT, check=True)
        commands.append(compile_command)
    documents = output / "dist/Documents"
    documents.mkdir(exist_ok=True)
    values = [(index * 37) % 2001 - 1000 for index in range(4096)]
    (documents / "paged-input.csv").write_text(",".join(map(str, values)) + "\n")
    report: dict[str, object] = {
        "schema": "aspex.sdk.paged-analysis-build.v1",
        "status": "built",
        "firmware_revision": revision,
        "phases": phases,
        "commands": commands,
        "supervisor_command": command,
        "source_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(SOURCE.iterdir())
            if path.is_file()
        },
        "original_os_execution": False,
        "physical_device_acceptance": False,
    }
    (output / "build.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--revision", type=int, choices=FIRMWARE_REVISIONS, default=19148)
    parser.add_argument("--toolchain-prefix", default=os.getenv("CROSS_COMPILE", "arm-none-eabi-"))
    args = parser.parse_args()
    build(args.out, args.toolchain_prefix, args.revision)


if __name__ == "__main__":
    main()
