#!/usr/bin/env python3
"""Build bootstrap, external Runtime, apps and installers; optionally patch a local OS image.

This command runs the loader's host transaction checks. Original-OS execution
is recorded separately by the emulator workflow; building does not run apps.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import traceback

ROOT = Path(__file__).resolve().parent
STOCK_SHA256 = "1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5"


def digest(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def check_independent_links(core, applications, core_directory):
    if core.get("applications_linked") != [] or "axf_app_entry" in core.get("symbols", {}):
        raise ValueError("An application was linked into the Runtime")
    app_sources = {
        (ROOT / "apps" / source).resolve()
        for row in json.loads((ROOT / "apps/manifest.json").read_text())["apps"]
        for source in row.get("sources", [row.get("source")])
    }
    objects = set()
    for command in core["commands"]:
        if "-c" in command:
            source = (ROOT / command[command.index("-c") + 1]).resolve()
            if source in app_sources or source.is_relative_to(ROOT / "apps"):
                raise ValueError("Runtime compile command contains an application source")
            objects.add(Path(command[command.index("-o") + 1]).resolve())
    links = [command for command in core["commands"] if "-nostdlib" in command]
    if len(links) != 1:
        raise ValueError("Expected exactly one Runtime link command")
    linked = {Path(argument).resolve() for argument in links[0] if argument.endswith(".o")}
    if (
        not linked
        or linked != objects
        or any(not path.is_relative_to(core_directory) for path in linked)
    ):
        raise ValueError(
            "Runtime object/link inputs do not match its independently compiled sources"
        )
    if applications.get("core_link_inputs") != [] or any(
        row.get("core_link_inputs") != [] for row in applications["applications"]
    ):
        raise ValueError("An application links Runtime implementation objects")
    return {
        "runtime_has_no_app_objects": True,
        "runtime_linked_objects": sorted(path.name for path in linked),
        "applications_have_no_runtime_objects": True,
        "independent_application_count": len(applications["applications"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock", type=Path, help="Original HP Rev19148 firmware.sb")
    parser.add_argument(
        "--out", type=Path, required=True, help="New directory for all build artifacts and logs"
    )
    args = parser.parse_args()
    if sys.flags.optimize:
        parser.error("Use Python without -O so all underlying build checks remain enabled")
    stock = args.stock.resolve(strict=True) if args.stock else None
    if stock is not None and digest(stock) != STOCK_SHA256:
        parser.error("The input is not the supported original Rev19148 firmware.sb")
    required_tools = [
        "arm-none-eabi-" + name for name in ("gcc", "objcopy", "nm", "objdump", "readelf", "size")
    ]
    required_tools.append(os.environ.get("CC", "cc"))
    missing = [tool for tool in required_tools if shutil.which(tool) is None]
    if missing:
        parser.error("Missing tools on PATH: " + ", ".join(missing))
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    logs = out / "logs"
    logs.mkdir()
    receipt = {
        "schema": "aspex.reproducible-build.v1",
        "started_at": datetime.now(timezone.utc).isoformat(),
        "status": "building",
        "stock_sha256": STOCK_SHA256 if stock else None,
        "python": sys.version,
        "tools": {tool: shutil.which(tool) for tool in required_tools},
        "steps": [],
        "original_os_execution_performed": False,
        "physical_device_write": False,
    }
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", LC_ALL="C")

    def save():
        (out / "reproduce.json").write_text(json.dumps(receipt, indent=2) + "\n")

    def run_command(label, command):
        command = list(map(str, command))
        log = logs / (label + ".log")
        print(f"Building/checking {label} ...", flush=True)
        with log.open("w") as stream:
            completed = subprocess.run(
                command, cwd=ROOT, env=environment, stdout=stream, stderr=subprocess.STDOUT
            )
        receipt["steps"].append(
            {
                "label": label,
                "command": command,
                "exit_code": completed.returncode,
                "log": str(log.relative_to(out)),
            }
        )
        save()
        if completed.returncode:
            raise RuntimeError(f"{label} failed; inspect {log}")

    def run(label, script, *arguments):
        run_command(label, [sys.executable, str(ROOT / script), *arguments])

    save()
    try:
        run("bootstrap", "bootstrap/build.py", "--out", out / "bootstrap")
        run(
            "runtime-module",
            "integration/build_runtime.py",
            "--out",
            out / "runtime-build",
            "--dist",
            out / "runtime",
        )
        run(
            "applications",
            "apps/build.py",
            "--out",
            out / "app-build",
            "--dist",
            out / "apps",
            "--toolchain-prefix",
            "arm-none-eabi-",
        )
        core = json.loads((out / "runtime-build/build.json").read_text())
        applications = json.loads((out / "app-build/build-report.json").read_text())
        receipt["independent_build_check"] = check_independent_links(
            core, applications, out / "runtime-build"
        )
        run(
            "loader-contracts",
            "runtime/build.py",
            "--out",
            out / "loader-checks",
            "--apps",
            out / "apps",
            "--toolchain-prefix",
            "arm-none-eabi-",
        )
        loader = json.loads((out / "loader-checks/build.json").read_text())
        receipt["host_loader_contracts"] = loader["host_contracts"]
        run("sdk-contracts", "sdk/check.py", "--out", out / "sdk-checks")
        sdk_checks = json.loads((out / "sdk-checks/verification.json").read_text())
        if sdk_checks["result"] != "pass" or sdk_checks["arm_execution"]:
            raise ValueError("SDK host contract result is invalid")
        receipt["host_sdk_contracts"] = {"result": "pass", "report": "sdk-checks/verification.json"}
        receipt["host_resource_contracts"] = {
            "exit_code": 0,
            "log": "sdk-checks/resources-test.log",
        }
        installers = []
        for app in applications["applications"]:
            artifact = app["artifact"]
            run(
                "stream-" + artifact,
                "apps/tools/make_installer.py",
                out / "apps" / (artifact + ".axf"),
                "--name",
                "AXCHUNK",
                "--stream",
                "--out",
                out / "installers",
            )
            generated = json.loads((out / "installers" / (artifact + ".stream.json")).read_text())
            if generated["packages"][0]["sha256"] != app["sha256"]:
                raise ValueError("Installer does not reproduce its full independent AXF")
            installers.append(
                {
                    "artifact": artifact,
                    "program_name": "AXCHUNK",
                    "manifest": artifact + ".stream.json",
                    "app_id": app["app_id"],
                    "version": app["app_version"],
                }
            )
        run(
            "runtime-stream",
            "apps/tools/make_installer.py",
            out / "runtime/aspex-runtime.axrt",
            "--name",
            "AXCHUNK",
            "--stream",
            "--out",
            out / "installers",
        )
        primary_stream = {
            "schema": "aspex.program-stream.v1",
            "program_name": "AXCHUNK",
            "packages": [],
            "parts": [],
        }
        for stem in ("aspex-runtime", "graphpad-1.0.0"):
            stream = json.loads((out / "installers" / (stem + ".stream.json")).read_text())
            primary_stream["packages"].extend(stream["packages"])
            primary_stream["parts"].extend(stream["parts"])
        (out / "installers/imports-graphpad.stream.json").write_text(
            json.dumps(primary_stream, indent=2) + "\n"
        )
        receipt["primary_stream_manifest"] = "installers/imports-graphpad.stream.json"
        receipt["installers"] = installers
        receipt["runtime_sha256"] = core["sha256"]
        receipt["runtime_elf_sha256"] = core["elf_sha256"]
        receipt["firmware_sha256"] = None
        if stock:
            run(
                "firmware",
                "firmware/build_image.py",
                "--original",
                stock,
                "--build-dir",
                out / "bootstrap",
                "--out",
                out / "firmware",
            )
            image = json.loads((out / "firmware/candidate.json").read_text())
            bootstrap = json.loads((out / "bootstrap/build.json").read_text())
            if image["addon_sha256"] != bootstrap["binary_sha256"]:
                raise ValueError("Firmware embeds a different bootstrap")
            receipt["firmware_sha256"] = image["candidate_sha256"]
        receipt["applications"] = [
            {key: app[key] for key in ("artifact", "app_id", "app_version", "sha256", "file_bytes")}
            for app in applications["applications"]
        ]
        artifact_paths = [
            out / "bootstrap/addon.bin",
            out / "bootstrap/addon.elf",
            out / "runtime-build/aspex-runtime.elf",
            out / "runtime/aspex-runtime.axrt",
        ]
        if stock:
            artifact_paths.append(out / "firmware/aspex-runtime-rev19148.sb")
        artifact_paths += sorted((out / "apps").glob("*.axf"))
        artifact_paths += sorted((out / "installers").glob("*.ppl"))
        receipt["deliverable_sha256"] = {
            str(path.relative_to(out)): digest(path) for path in artifact_paths
        }
        receipt["status"] = "built-and-host-contracts-passed"
        receipt["finished_at"] = datetime.now(timezone.utc).isoformat()
        save()
    except Exception as error:
        receipt["status"] = "failed"
        receipt["error"] = str(error)
        receipt["traceback"] = traceback.format_exc()
        save()
        print(str(error), file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "status": receipt["status"],
                "receipt": str(out / "reproduce.json"),
                "runtime_sha256": receipt["runtime_sha256"],
                "firmware_sha256": receipt["firmware_sha256"],
                "original_os_execution_performed": False,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
