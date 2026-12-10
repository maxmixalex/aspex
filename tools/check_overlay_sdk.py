#!/usr/bin/env python3
"""Build an executable phase and a freestanding client from an isolated SDK kit."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from runtime.tools.axf import parse as parse_application
from tools.axrt import parse as parse_phase
from tools.bundle_platform import sdk_entries

PHASE_SOURCE = """static volatile unsigned increment = 1;
unsigned ax_runtime_dispatch(unsigned value) { return value + increment; }
"""
CLIENT_SOURCE = """#include "ax_overlay.h"
static struct ax_overlay image;
static const struct ax_overlay_identity identity = {%du, %du, %du};
static ax_status invoke(void* context, uintptr_t entry) {
  struct ax_result* result = context;
  result->kind = AX_RESULT_U32;
  result->value.number = ((ax_u32 (*)(ax_u32))entry)(41);
  return AX_OK;
}
ax_status axf_app_entry(const struct ax_api* api, const struct ax_call* call,
                        struct ax_result* result) {
  if (!call || call->argc || !result) return AX_E_ARGUMENT;
  ax_status status = ax_overlay_load(api, "/Resources/phase.axrt", &identity, &image);
  if (status) return status;
  status = ax_overlay_invoke(&image, invoke, result);
  ax_status cleanup = ax_overlay_unload(api, &image);
  return cleanup ? cleanup : status;
}
"""


def check(output: Path, prefix: str) -> dict[str, object]:
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    compiler = shutil.which(prefix + "gcc")
    symbols_tool = shutil.which(prefix + "nm")
    if not compiler or not symbols_tool:
        raise ValueError("The pinned ARM compiler and symbol reader are required")
    # A fully qualified prefix lets the extracted build find both gcc and ar.
    resolved_prefix = compiler.removesuffix("gcc")
    kit = output / "SDK"
    for name, data in sdk_entries("3.1.0").items():
        path = kit / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    project = kit / "overlay-check"
    project.mkdir()
    phase = project / "phase.c"
    phase.write_text(PHASE_SOURCE)
    commands: list[list[str]] = []
    environment = dict(os.environ, PYTHONPATH="", PYTHONDONTWRITEBYTECODE="1")

    def run(command: list[str | Path], cwd: Path = kit) -> str:
        argv = [str(part) for part in command]
        commands.append(argv)
        result = subprocess.run(
            argv, cwd=cwd, env=environment, capture_output=True, text=True, check=False
        )
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        return result.stdout

    run(
        [
            sys.executable,
            "-I",
            kit / "sdk/build_overlay.py",
            "--out",
            project,
            "--name",
            "phase",
            "--source",
            phase,
            "--version",
            "0x10000",
            "--toolchain-prefix",
            resolved_prefix,
        ]
    )
    metadata = parse_phase((project / "phase.axrt").read_bytes())
    (project / "main.c").write_text(
        CLIENT_SOURCE % (metadata["module_version"], metadata["file_bytes"], metadata["crc32"])
    )
    manifest = {
        "abi": 65544,
        "min_core": 65544,
        "apps": [
            {
                "artifact": "overlay-sdk-check",
                "source": "main.c",
                "name": "OVERLAY_CHECK",
                "display_name": "Overlay SDK check",
                "app_id": 0x41584F56,
                "app_version": 0x10000,
                "capabilities": 180992,
                "stack_bytes": 8192,
                "heap_bytes": 0,
                "entry_kind": "gui",
                "sdk_libraries": ["overlay"],
            }
        ],
    }
    (project / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    run(
        [
            sys.executable,
            "-I",
            kit / "apps/build.py",
            "--manifest",
            project / "manifest.json",
            "--out",
            output / "build",
            "--dist",
            output / "dist",
            "--toolchain-prefix",
            resolved_prefix,
        ]
    )
    unresolved = run([symbols_tool, "-u", output / "build/sdk-libraries/libaspex_overlay.a"])
    if any(line.strip() and not line.rstrip().endswith(":") for line in unresolved.splitlines()):
        raise ValueError("The freestanding overlay archive has unresolved support symbols")
    host = run([sys.executable, "-I", kit / "sdk/tests/check_overlay.py"], cwd=output)
    if "overlay checks=37 PASS" not in host:
        raise ValueError("The isolated host loader contract did not complete")
    pipeline = output / "pipeline"
    run(
        [
            sys.executable,
            "-I",
            kit / "sdk/examples/overlay-pipeline/build_pipeline.py",
            "--out",
            pipeline,
            "--toolchain-prefix",
            resolved_prefix,
        ]
    )
    run(
        [
            sys.executable,
            "-I",
            kit / "sdk/examples/overlay-pipeline/check_pipeline_arm.py",
            "--build",
            pipeline,
        ]
    )
    combined = output / "paged-analysis"
    run(
        [
            sys.executable,
            "-I",
            kit / "sdk/examples/paged-analysis/build_analysis.py",
            "--out",
            combined,
            "--toolchain-prefix",
            resolved_prefix,
        ]
    )
    run(
        [
            sys.executable,
            "-I",
            kit / "sdk/examples/paged-analysis/check_analysis_arm.py",
            "--build",
            combined,
        ]
    )
    axf = output / "dist/overlay-sdk-check.axf"
    data = axf.read_bytes()
    application = parse_application(data).metadata
    if application["app_id"] != 0x41584F56 or application["app_version"] != 0x10000:
        raise ValueError("The isolated AXF has the wrong application identity")
    result: dict[str, object] = {
        "schema": "aspex.sdk.overlay-isolation.v1",
        "status": "passed",
        "isolated_sdk": True,
        "arm_linked_client": True,
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "phase": metadata,
        "axf_sha256": hashlib.sha256(data).hexdigest(),
        "axf_file_bytes": len(data),
        "overlay_undefined_symbols": [],
        "two_phase_arm_contract": "pipeline/arm-contract.json",
        "combined_paged_phase_arm_contract": "paged-analysis/arm-contract.json",
        "commands": commands,
    }
    (output / "verification.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--toolchain-prefix", default=os.getenv("CROSS_COMPILE", "arm-none-eabi-"))
    args = parser.parse_args()
    result = check(args.out, args.toolchain_prefix)
    print(json.dumps({key: result[key] for key in ("status", "isolated_sdk", "axf_sha256")}))


if __name__ == "__main__":
    main()
