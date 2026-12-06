#!/usr/bin/env python3
"""Build bootstrap, resident Runtime and independent AXFs; optionally patch a local OS image.

This command runs host loader/Shell/resource checks and ARM newlib contracts.
Original-OS execution is recorded separately by the emulator workflow.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import traceback
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from tools.json_data import list_value, load_object, object_value, str_value

ROOT = Path(__file__).resolve().parent
STOCK_SHA256 = "1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5"


def digest(path: Path) -> str:
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def check_independent_links(
    core: Mapping[str, object], applications: Mapping[str, object], core_directory: Path
) -> dict[str, object]:
    if core.get("applications_linked") != [] or "axf_app_entry" in object_value(
        core.get("symbols", {}), "symbols"
    ):
        raise ValueError("An application was linked into the Runtime")
    app_manifest = load_object(ROOT / "apps/manifest.json")
    app_sources = {
        (ROOT / "apps" / str_value(source, "app source")).resolve()
        for entry in list_value(app_manifest["apps"], "apps")
        for row in [object_value(entry, "application manifest")]
        for source in list_value(row.get("sources", [row.get("source")]), "sources")
    }
    commands = [
        [str_value(argument, "command argument") for argument in list_value(value, "command")]
        for value in list_value(core["commands"], "commands")
    ]
    application_records = [
        object_value(value, "application")
        for value in list_value(applications["applications"], "applications")
    ]
    objects = set()
    for command in commands:
        if "-c" in command:
            source = (ROOT / command[command.index("-c") + 1]).resolve()
            if source in app_sources or source.is_relative_to(ROOT / "apps"):
                raise ValueError("Runtime compile command contains an application source")
            objects.add(Path(command[command.index("-o") + 1]).resolve())
    links = [command for command in commands if "-nostdlib" in command]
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
        row.get("core_link_inputs") != [] for row in application_records
    ):
        raise ValueError("An application links Runtime implementation objects")
    return {
        "runtime_has_no_app_objects": True,
        "runtime_linked_objects": sorted(path.name for path in linked),
        "applications_have_no_runtime_objects": True,
        "independent_application_count": len(application_records),
    }


def main() -> int:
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
    steps: list[dict[str, object]] = []
    receipt: dict[str, object] = {
        "schema": "aspex.reproducible-build.v1",
        "started_at": datetime.now(UTC).isoformat(),
        "status": "building",
        "stock_sha256": STOCK_SHA256 if stock else None,
        "python": sys.version,
        "tools": {tool: shutil.which(tool) for tool in required_tools},
        "steps": steps,
        "original_os_execution_performed": False,
        "physical_device_write": False,
    }
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", LC_ALL="C")

    def save() -> None:
        (out / "reproduce.json").write_text(json.dumps(receipt, indent=2) + "\n")

    def run_command(label: str, command: Sequence[str | Path]) -> None:
        command = list(map(str, command))
        log = logs / (label + ".log")
        print(f"Building/checking {label} ...", flush=True)
        with log.open("w") as stream:
            completed = subprocess.run(
                command,
                cwd=ROOT,
                env=environment,
                stdout=stream,
                stderr=subprocess.STDOUT,
                check=False,
            )
        steps.append(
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

    def run(label: str, script: str, *arguments: str | Path) -> None:
        run_command(label, [sys.executable, str(ROOT / script), *arguments])

    save()
    try:
        run(
            "runtime-module",
            "integration/build_runtime.py",
            "--out",
            out / "runtime-build",
            "--dist",
            out / "runtime",
        )
        run(
            "bootstrap",
            "bootstrap/build.py",
            "--out",
            out / "bootstrap",
            "--recovery-runtime",
            out / "runtime/aspex-runtime.axrt",
        )
        run(
            "applications",
            "apps/build.py",
            "--include-test-fixtures",
            "--out",
            out / "app-build",
            "--dist",
            out / "apps",
            "--toolchain-prefix",
            "arm-none-eabi-",
        )
        run_command(
            "archive-helper",
            [
                sys.executable,
                "-m",
                "migration",
                "build-helper",
                "--mode",
                "archive",
                "--output",
                out / "archive-helper",
            ],
        )
        archive_helper = load_object(out / "archive-helper/build.json")
        receipt["archive_helper"] = {
            "mode": "archive",
            "report": "archive-helper/build.json",
            "artifact_sha256": archive_helper["artifact_sha256"],
            "original_os_execution_in_this_build": False,
        }
        core = load_object(out / "runtime-build/build.json")
        applications = load_object(out / "app-build/build-report.json")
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
        loader = load_object(out / "loader-checks/build.json")
        receipt["host_loader_contracts"] = loader["host_contracts"]
        run("sdk-contracts", "sdk/check.py", "--out", out / "sdk-checks")
        sdk_checks = load_object(out / "sdk-checks/verification.json")
        if (
            sdk_checks["schema"] != "aspex.sdk.contract-checks.v2"
            or sdk_checks["result"] != "pass"
            or sdk_checks["original_os_execution"] is not False
        ):
            raise ValueError("SDK contract result is invalid")
        sdk_host = object_value(sdk_checks["host_contracts"], "host SDK contracts")
        if sdk_host["result"] != "pass" or sdk_host["arm_execution"] is not False:
            raise ValueError("SDK host contract result is invalid")
        sdk_target = object_value(sdk_checks["target_stdio_contract"], "target newlib contracts")
        if (
            sdk_target["status"] != "PASS"
            or sdk_target["arm_newlib_execution"] is not True
            or sdk_target["original_os_execution"] is not False
            or sdk_checks["target_newlib_execution"] is not True
            or sdk_checks["arm_execution"] is not True
        ):
            raise ValueError("SDK target-newlib contract result is invalid")
        receipt["host_sdk_contracts"] = {"result": "pass", "report": "sdk-checks/verification.json"}
        receipt["target_newlib_contracts"] = {
            "result": "pass",
            "report": "sdk-checks/newlib-modes.json",
            "original_os_execution": False,
        }
        receipt["host_resource_contracts"] = {
            "exit_code": 0,
            "log": "sdk-checks/resources-test.log",
        }
        run_command(
            "runtime-shell-contracts",
            [sys.executable, "-m", "unittest", "tests.test_shell", "-v"],
        )
        shell_report = {
            "schema": "aspex.shell.contract-checks.v1",
            "result": "pass",
            "arm_execution": False,
            "original_os_execution": False,
            "source_sha256": {
                name: digest(ROOT / name)
                for name in (
                    "runtime/src/shell.c",
                    "runtime/include/ax_shell.h",
                    "runtime/tests/test_shell.c",
                    "tests/test_shell.py",
                    "services/include/aspex.h",
                    "sdk/include/aspex_text.h",
                )
            },
        }
        (out / "shell-checks.json").write_text(json.dumps(shell_report, indent=2) + "\n")
        receipt["host_shell_contracts"] = {"result": "pass", "report": "shell-checks.json"}
        all_app_records = [
            object_value(value, "application")
            for value in list_value(applications["applications"], "applications")
        ]
        app_records = [app for app in all_app_records if not app.get("test_only", False)]
        receipt["test_fixture_applications"] = [
            app["artifact"] for app in all_app_records if app.get("test_only", False)
        ]
        receipt["deployment"] = "Bootstrap with immutable recovery Runtime; ordinary FAT AXFs"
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
            image = load_object(out / "firmware/candidate.json")
            bootstrap = load_object(out / "bootstrap/build.json")
            if image["addon_sha256"] != bootstrap["binary_sha256"]:
                raise ValueError("Firmware embeds a different bootstrap")
            receipt["firmware_sha256"] = image["candidate_sha256"]
        receipt["applications"] = [
            {key: app[key] for key in ("artifact", "app_id", "app_version", "sha256", "file_bytes")}
            for app in app_records
        ]
        artifact_paths = [
            out / "bootstrap/addon.bin",
            out / "bootstrap/addon.elf",
            out / "runtime-build/aspex-runtime.elf",
            out / "runtime/aspex-runtime.axrt",
            out / "archive-helper/aspex-original-archive.axf",
            out / "archive-helper/aspex-original-archive.elf",
        ]
        if stock:
            artifact_paths.append(out / "firmware/aspex-runtime-rev19148.sb")
        artifact_paths += sorted((out / "apps").glob("*.axf"))
        receipt["deliverable_sha256"] = {
            str(path.relative_to(out)): digest(path) for path in artifact_paths
        }
        receipt["status"] = "built-and-host-contracts-passed"
        receipt["finished_at"] = datetime.now(UTC).isoformat()
        save()
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AssertionError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as error:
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
