#!/usr/bin/env python3
"""Import ordinary Programs through the original main-OS USB HID consumer.

Programs are source files. Default import does not execute them. The explicit
--execute-stream mode validates a bounded carrier manifest, then enters each
carrier through the original Program Catalog and observes its native returns.
--execute-chain uploads distinct bounded helpers and runs their driver once.
Only functional-ROM boot, physical connector inputs, USB host transfers and
normal front-panel input write state; CPU registers and executable bytes
are sealed after ROM JUMP. F8 proves current source readback; persistence is
assessed by a subsequent cold boot, never by that readback alone.
"""

import argparse
import gzip
import hashlib
import json
import logging
import os
import shutil
import socket
import struct
import subprocess
import sys
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TypedDict

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tools.model_protocol as base
from apps.tools.make_installer import ExpectedCall
from aspex_manager.app_transfer import NativeWorkspace, app_name
from aspex_manager.control import CONTROL_ACTIONS, ControlPlan, prepare_control
from catalog.tools.observe_catalog import CatalogObserver
from emulator import save_profile
from emulator.app_restore import FirmwareResources, restore_workspace
from emulator.contracts import (
    ProgramSelection,
    RuntimeInput,
    VerifiedChain,
    VerifiedPart,
    VerifiedStream,
)
from emulator.input_keys import BUTTONS
from emulator.observer_transport import ObservedRSP
from emulator.program_stream import StreamObserver, load_runtime, validate_chain, validate_stream
from emulator.usb_transport import HidHost, app_sections, make_host_class, validate_app_name
from firmware.compatibility import FirmwareIdentity
from firmware.compatibility import check as check_compatibility
from firmware.sb_gate import inspect
from tools.json_data import int_value, list_value, load_object, object_value, str_value
from tools.model_identity import check_model
from tools.model_install import qemu_host_command
from tools.usb_updater import Host

LOGGER = logging.getLogger(__name__)


class ImportArguments(argparse.Namespace):
    out: Path
    seed: Path
    firmware: Path
    binary: Path
    binary_receipt: Path | None
    library_path: Path | None
    name: str
    source: Path | None
    imports: Path | None
    execute_stream: bool
    execute_chain: bool
    usb_run: bool
    usb_run_probe: bool
    usb_ui: bool
    restore_app: Path | None
    app_name: str | None
    execute_control: str | None
    app_id: int | None
    build_dir: Path | None
    runtime: Path | None
    runtime_build: Path | None
    additional_runtime: list[tuple[Path, Path]]
    stream_timeout: float
    save_timeout: float
    enumerate_only: bool
    read_app: list[str]
    observe_dispatch: bool
    keep_working_nand: bool


class BootstrapReceipt(TypedDict):
    binary_sha256: str
    elf_sha256: str
    symbols: dict[str, int]


def bootstrap_receipt(build_dir: Path) -> BootstrapReceipt:
    receipt = load_object(build_dir / "build.json")
    return {
        "binary_sha256": str_value(receipt["binary_sha256"], "bootstrap binary_sha256"),
        "elf_sha256": str_value(receipt["elf_sha256"], "bootstrap elf_sha256"),
        "symbols": {
            name: int_value(address, "bootstrap symbol " + name)
            for name, address in object_value(receipt["symbols"], "bootstrap symbols").items()
        },
    }


@dataclass(frozen=True)
class UploadPart:
    name: str
    source_path: Path | None
    verified: VerifiedPart | None = None
    text: str | None = None


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def installation_profile(firmware: Path) -> FirmwareIdentity:
    identity = check_compatibility(firmware.read_bytes())
    storage_patch = next(
        (
            item
            for item in identity["verified_integration_variants"]
            if item["role"] == "mapper_empty_zone_map_uses_reserved_data_start"
        ),
        None,
    )
    if storage_patch is None or storage_patch["variant"] != "aspex":
        raise ValueError(
            "model installation requires the current firmware integration image "
            "with the mapper reserved-region repair"
        )
    return identity


def installation_bootstrap(build_dir: Path) -> BootstrapReceipt:
    receipt = bootstrap_receipt(build_dir)
    if (
        digest(build_dir / "addon.bin") != receipt["binary_sha256"]
        or digest(build_dir / "addon.elf") != receipt["elf_sha256"]
    ):
        raise ValueError("bootstrap build differs from its receipt")
    if "ax_stock_storage_sync" not in receipt["symbols"]:
        raise ValueError("model installation requires a bootstrap with storage synchronization")
    return receipt


def main(argv: list[str] | None = None, *, progress: Callable[[str], None] | None = None) -> int:
    def publish_progress(message: str) -> None:
        if progress is not None:
            progress(message)

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seed", type=Path, required=True)
    ap.add_argument("--firmware", "--candidate", dest="firmware", type=Path, required=True)
    ap.add_argument("--binary", "--qemu", dest="binary", type=Path, required=True)
    ap.add_argument("--binary-receipt", type=Path)
    ap.add_argument("--library-path", type=Path)
    ap.add_argument("--name", default="USBTEST")
    ap.add_argument("--source", type=Path)
    ap.add_argument(
        "--imports", type=Path, help="JSON list of {name,source}; source relative to manifest"
    )
    execution_mode = ap.add_mutually_exclusive_group()
    execution_mode.add_argument(
        "--execute-stream",
        action="store_true",
        help="explicitly execute a validated aspex.program-stream.v1 carrier through normal Program Catalog RUN",
    )
    execution_mode.add_argument(
        "--execute-chain",
        action="store_true",
        help="upload a validated aspex.program-chain.v1 and RUN its driver once through the original Catalog",
    )
    execution_mode.add_argument(
        "--usb-run-probe",
        action="store_true",
        help="explicit model-only experiment: import ASPEX5 returning 2+3, select normally, and post USB EC F6",
    )
    execution_mode.add_argument(
        "--restore-app",
        type=Path,
        metavar="F7_FILE",
        help="model-only: restore a validated class-15 App export to an absent Catalog name",
    )
    execution_mode.add_argument(
        "--execute-control",
        choices=CONTROL_ACTIONS,
        help="generate and execute one exact management Program through original USB and Catalog RUN",
    )
    ap.add_argument(
        "--app-id", type=int, help="application ID for an application control operation"
    )
    ap.add_argument(
        "--app-name", help="new workspace name for --restore-app; preserve all sections"
    )
    ap.add_argument(
        "--usb-run",
        action="store_true",
        help="experimental original USB EC F6 for an explicitly executed carrier; other navigation uses front-panel input",
    )
    ap.add_argument(
        "--usb-ui",
        action="store_true",
        help="model-only original USB EC key navigation and result acknowledgement; implies --usb-run",
    )
    ap.add_argument(
        "--build-dir",
        type=Path,
        help="exact installed bootstrap build, required for stream return observation",
    )
    ap.add_argument(
        "--runtime",
        type=Path,
        help="AXRT file used for read-only identity checks during AXF installation",
    )
    ap.add_argument("--runtime-build", type=Path)
    ap.add_argument(
        "--additional-runtime",
        type=Path,
        nargs=2,
        action="append",
        default=[],
        metavar=("AXRT", "BUILD_DIR"),
    )
    ap.add_argument(
        "--stream-timeout",
        type=float,
        default=600,
        help="host deadline for each carrier's actual command returns",
    )
    ap.add_argument(
        "--save-timeout",
        type=float,
        default=180,
        help="host deadline for observing the original OS save before shutdown",
    )
    ap.add_argument("--enumerate-only", action="store_true")
    ap.add_argument(
        "--read-app",
        action="append",
        default=[],
        metavar="NAME",
        help="read an existing App twice after confirming its name in the Rev 19148 Catalog; no Program upload",
    )
    ap.add_argument("--observe-dispatch", action="store_true")
    ap.add_argument("--keep-working-nand", action="store_true")
    args = ap.parse_args(argv, namespace=ImportArguments())
    out = args.out.resolve()
    try:
        identity = check_model(args.binary, args.binary_receipt, require_usb_inputs=True)
    except (OSError, ValueError, KeyError, TypeError) as error:
        ap.error(str(error))
    binary_sha = identity["binary_sha256"]
    if not 0 < args.save_timeout < float("inf"):
        ap.error("--save-timeout must be finite and positive")
    if args.source and args.imports:
        ap.error("use either --source or --imports")
    if args.read_app and (
        args.source
        or args.imports
        or args.execute_stream
        or args.execute_chain
        or args.enumerate_only
        or args.usb_run_probe
        or args.restore_app
        or args.execute_control
    ):
        ap.error("--read-app cannot be combined with uploads, execution or --enumerate-only")
    if args.execute_control:
        args.usb_ui = True
    if args.usb_ui:
        args.usb_run = True
    if args.usb_run and not (
        args.execute_stream or args.execute_chain or args.usb_run_probe or args.execute_control
    ):
        ap.error("--usb-run requires explicit stream, chain or probe execution")
    if args.usb_run_probe and (args.source or args.imports or args.enumerate_only):
        ap.error("--usb-run-probe uses only its fixed harmless arithmetic source")
    if args.app_name is not None and not args.restore_app:
        ap.error("--app-name requires --restore-app")
    if args.app_id is not None and not args.execute_control:
        ap.error("--app-id requires --execute-control")
    if args.execute_control and (
        args.source or args.imports or args.enumerate_only or not args.build_dir
    ):
        ap.error("--execute-control requires --build-dir without supplied Program sources")
    if args.restore_app and (
        args.source or args.imports or args.enumerate_only or not args.build_dir
    ):
        ap.error("--restore-app requires --build-dir without Program uploads or enumeration-only")
    if args.usb_run_probe:
        args.usb_run = True
    if len(set(args.read_app)) != len(args.read_app):
        ap.error("--read-app names must be distinct")
    imports: list[UploadPart] = []
    stream: VerifiedStream | None = None
    chain: VerifiedChain | None = None
    bootstrap: BootstrapReceipt | None = None
    runtimes: list[RuntimeInput] = []
    firmware_compatibility: FirmwareIdentity | None = None
    restored_workspace: NativeWorkspace | None = None
    control: ControlPlan | None = None
    if args.execute_stream or args.execute_chain:
        if not args.imports or args.source or args.enumerate_only or not args.build_dir:
            ap.error(
                "explicit execution requires --imports and --build-dir, without --source or --enumerate-only"
            )
        if not 0 < args.stream_timeout < float("inf"):
            ap.error("--stream-timeout must be finite and positive")
        try:
            if args.execute_chain:
                chain = validate_chain(args.imports)
                stream = chain
            else:
                stream = validate_stream(args.imports)
            imports = [
                UploadPart(part["name"], part["source_path"], part) for part in stream["parts"]
            ]
            if chain:
                driver = chain["driver"]
                imports.append(
                    UploadPart(driver["name"], driver["source_path"], text=driver["source_text"])
                )
            bootstrap = installation_bootstrap(args.build_dir)
            firmware_compatibility = installation_profile(args.firmware)
            if bool(args.runtime) != bool(args.runtime_build):
                raise ValueError("--runtime and --runtime-build must be supplied together")
            if args.runtime:
                assert args.runtime_build is not None
                runtimes.append(load_runtime(args.runtime, args.runtime_build))
            runtimes.extend(
                load_runtime(binary, build) for binary, build in args.additional_runtime
            )
            if any(package["kind"] == "AXF" for package in stream["packages"]) and not runtimes:
                raise ValueError(
                    "AXF stream execution requires the installed Runtime's --runtime/--runtime-build"
                )
        except (OSError, ValueError, KeyError, TypeError) as error:
            ap.error(str(error))
    elif args.execute_control:
        assert args.build_dir is not None
        try:
            control = prepare_control(args.execute_control, args.app_id, args.name)
            bootstrap = installation_bootstrap(args.build_dir)
            firmware_compatibility = installation_profile(args.firmware)
            if bool(args.runtime) != bool(args.runtime_build):
                raise ValueError("--runtime and --runtime-build must be supplied together")
            if args.runtime:
                assert args.runtime_build is not None
                runtimes.append(load_runtime(args.runtime, args.runtime_build))
            runtimes.extend(
                load_runtime(binary, build) for binary, build in args.additional_runtime
            )
            if control.expected_call["command"] == "ASPEXCTL" and not runtimes:
                raise ValueError("application control requires the installed Runtime build receipt")
            imports = [UploadPart(control.name, None, text=control.source)]
        except (OSError, ValueError, KeyError, TypeError) as error:
            ap.error(str(error))
    elif args.restore_app:
        assert args.build_dir is not None
        try:
            restored_workspace = NativeWorkspace.parse(args.restore_app.read_bytes())
            if args.app_name is not None:
                app_name(args.app_name)
            bootstrap = installation_bootstrap(args.build_dir)
            receipt = load_object(args.build_dir / "build.json")
            abi = object_value(receipt["abi"], "Bootstrap ABI")
            distribution = restored_workspace.embedded_axf is not None
            minimum_minor = 2 if distribution else 1
            minimum_runtime = 0x20200 if distribution else 0x20100
            if (
                int_value(abi["major"]) != 1
                or int_value(abi["minor"]) < minimum_minor
                or int_value(receipt["minimum_runtime"]) < minimum_runtime
            ):
                requirement = "1.2 and Runtime 2.2" if distribution else "1.1 and Runtime 2.1"
                raise ValueError("App restore requires Bootstrap ABI " + requirement)
            firmware_compatibility = installation_profile(args.firmware)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
            ap.error(str(error))
    elif args.read_app or args.usb_run_probe:
        try:
            for name in args.read_app:
                validate_app_name(name)
            firmware_compatibility = check_compatibility(args.firmware.read_bytes())
            if args.usb_run_probe:
                imports = [
                    UploadPart("ASPEX5", None, text="EXPORT ASPEX5()\nBEGIN\nRETURN 2+3;\nEND;\n")
                ]
        except (OSError, ValueError, KeyError, TypeError) as error:
            ap.error(str(error))
    elif args.imports:
        rows: object = json.loads(args.imports.read_text())
        if not isinstance(rows, list):
            ap.error(
                "default import accepts a source list; a stream manifest requires explicit --execute-stream"
            )
        for item in list_value(rows, "imports"):
            row = object_value(item, "import")
            imports.append(
                UploadPart(
                    str_value(row["name"], "Program name"),
                    (
                        args.imports.resolve().parent / str_value(row["source"], "Program source")
                    ).resolve(),
                )
            )
    elif not args.enumerate_only:
        imports = [UploadPart(args.name, args.source.resolve() if args.source else None)]
    out.mkdir(parents=True, exist_ok=False)

    class UsbRSP(ObservedRSP):
        transfers_only = False
        physical_staging_write: Callable[[int, bytes], None] | None = None

        def write(self, address: int, data: bytes) -> None:
            if self.transfers_only and self.physical_staging_write and 0x78000 <= address < 0x80000:
                return self.physical_staging_write(address, data)
            return super().write(address, data)

        def send(self, body: str) -> None:
            if self.transfers_only:
                if body.startswith("M"):
                    location, count = body[1:].split(":", 1)[0].split(",")
                    address, size = int(location, 16), int(count, 16)
                    if not (
                        (address >= 0x78000 and address + size <= 0x80000)
                        or (address >= 0x80080800 and address + size <= 0x8008081C)
                    ):
                        raise RuntimeError("not USB host staging or virtual-host MMIO")
                elif body.startswith(("X", "P", "G", "Z0")):
                    raise RuntimeError("guest CPU/code mutation forbidden after ROM JUMP")
                elif len(body) > 1 and body[0] in "cs" and body[1] in "0123456789abcdef":
                    raise RuntimeError("forced resume address forbidden")
            return super().send(body)

    nand = out / "nand-working.bin"
    opener = gzip.open if args.seed.suffix == ".gz" else open
    with opener(args.seed, "rb") as src, nand.open("xb") as dst:
        shutil.copyfileobj(src, dst)
    normal_ui_actions: list[dict[str, object]] = []
    boot_events: list[dict[str, object]] = []
    physical_inputs: list[dict[str, str]] = []
    physical_staging: list[dict[str, object]] = []
    programs: list[dict[str, object]] = []
    usb_connections: list[dict[str, object]] = []
    usb_sessions: list[dict[str, object]] = []
    released_breakpoints: list[int] = []
    usb_disconnections: list[dict[str, object]] = []
    completed_parts: list[dict[str, object]] = []
    committed_packages: list[str] = []
    stream_report: dict[str, object] | None = None
    bootstrap_report: dict[str, object] | None = None
    report: dict[str, object] = {
        "schema": "aspex.main-os-usb.v1",
        "physical_device_test": False,
        "guest_cpu_call_injection": False,
        "normal_usb_source_import": False,
        "native_app_installation_executed": False,
        "native_app_execution": False,
        "normal_off_requested": False,
        "program_persistence_verified": False,
        "explicit_stream_execution": args.execute_stream,
        "explicit_chain_execution": args.execute_chain,
        "experimental_usb_run": args.usb_run,
        "experimental_usb_navigation": args.usb_ui,
        "usb_arithmetic_probe": args.usb_run_probe,
        "read_only_app_requests": args.read_app,
        "app_workspace_restore_requested": bool(args.restore_app),
        "app_workspace_restored": False,
        "native_control_executed": False,
        "runtime_installation_executed": False,
        "normal_ui_actions": normal_ui_actions,
        "boot_events": boot_events,
        "physical_inputs": physical_inputs,
        "physical_staging": physical_staging,
        "programs": programs,
        "firmware_sha256": digest(args.firmware),
        "seed_sha256": digest(args.seed),
        "initial_nand_sha256": digest(nand),
        "nand_bytes": nand.stat().st_size,
    }
    sources = {
        str(path.relative_to(ROOT)): digest(path)
        for path in [
            Path(__file__),
            ROOT / "emulator/usb_transport.py",
            ROOT / "emulator/observer_transport.py",
            ROOT / "tools/model_install.py",
            ROOT / "tools/model_protocol.py",
            ROOT / "tools/usb_updater.py",
            ROOT / "firmware/sb_gate.py",
            ROOT / "firmware/compatibility.py",
            ROOT / "firmware/host_load.py",
            ROOT / "firmware/profiles/rev19148.json",
            ROOT / "tools/model_identity.py",
            ROOT / "emulator/sources.lock.json",
        ]
    }
    report["sources"] = sources
    if firmware_compatibility:
        report["firmware_compatibility"] = firmware_compatibility
    if stream:
        assert args.build_dir is not None and bootstrap is not None
        report["firmware_compatibility"] = firmware_compatibility
        stream_report = {
            "path": stream["path"],
            "manifest_sha256": stream["manifest_sha256"],
            "name": stream["name"],
            "packages": stream["packages"],
            "completed_parts": completed_parts,
            "committed_packages": committed_packages,
        }
        report["chain" if chain else "stream"] = stream_report
        if chain:
            stream_report["helper_names"] = chain["driver"]["helpers"]
            stream_report["part_bytes"] = chain["part_bytes"]
            stream_report["requested_program_runs"] = 1
    if bootstrap:
        assert args.build_dir is not None
        bootstrap_report = {
            "build_receipt_sha256": digest(args.build_dir / "build.json"),
            "binary_sha256": bootstrap["binary_sha256"],
        }
        report["bootstrap"] = bootstrap_report
        report["runtime_inputs"] = [
            {
                "path": rt["path"],
                "build_dir": rt["build_dir"],
                "sha256": rt["sha256"],
                "build_receipt_sha256": rt["build_receipt_sha256"],
            }
            for rt in runtimes
        ]
    if imports or args.read_app or args.restore_app:
        for path in [
            ROOT / "emulator/program_stream.py",
            ROOT / "emulator/save_profile.py",
            ROOT / "emulator/observe.py",
            ROOT / "emulator/input_keys.py",
            ROOT / "catalog/tools/observe_catalog.py",
        ]:
            sources[str(path.relative_to(ROOT))] = digest(path)
    if args.restore_app:
        report["app_restore_source_sha256"] = digest(args.restore_app)
        for path in [
            ROOT / "aspex_manager/app_transfer.py",
            ROOT / "aspex_manager/protocol.py",
            ROOT / "runtime/tools/axf.py",
            ROOT / "emulator/app_restore.py",
        ]:
            sources[str(path.relative_to(ROOT))] = digest(path)
    if control:
        report["control"] = {
            "action": control.action,
            "app_id": control.app_id,
            "program_name": control.name,
            "expected_result": control.expected_result,
            "variable_version_result": control.variable_result,
        }
        for path in [ROOT / "aspex_manager/control.py", ROOT / "aspex_manager/packages.py"]:
            sources[str(path.relative_to(ROOT))] = digest(path)
    for relative, source_sha in sources.items():
        destination = out / "source-snapshot" / source_sha / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, destination)
    gp, qp, tp = base.port(), base.port(), base.port()
    binary = args.binary.resolve()
    report["emulator"] = {"file": str(binary), "sha256": binary_sha}
    report["emulator_identity"] = identity
    command = [
        *qemu_host_command(binary, args.library_path, report),
        "-M",
        "stmp3770,boot-lcd-rs=1,boot-lcd-data=6",
        "-accel",
        "tcg,tb-size=64",
        "-S",
        "-display",
        "none",
        "-monitor",
        "none",
        "-serial",
        "file:" + str(out / "serial.log"),
        "-qmp",
        f"tcp:127.0.0.1:{qp},server=on,wait=off",
        "-gdb",
        f"tcp:127.0.0.1:{gp}",
        "-global",
        "stmp3770-gpmi.nand-profile=k9f1g08u0d-cs0",
        "-global",
        "stmp3770-power.vbus-present=off",
        "-global",
        "stmp3770-usbphy.host-connected=off",
        "-qtest",
        f"tcp:127.0.0.1:{tp},server=on,wait=off",
        "-drive",
        f"file={nand},if=none,format=raw",
    ]
    report["qemu_command"] = command
    environment = dict(os.environ)
    if args.library_path:
        environment["LD_LIBRARY_PATH"] = str(args.library_path.resolve())
    proc: subprocess.Popen[bytes] | None = None
    cleanup_rsp: UsbRSP | None = None
    cleanup_host: HidHost | None = None
    observer: StreamObserver | None = None
    try:
        with (out / "stderr.log").open("wb") as stderr_stream:
            proc = subprocess.Popen(
                command, cwd=ROOT, env=environment, stdout=subprocess.DEVNULL, stderr=stderr_stream
            )
            report["owned_pid"] = proc.pid
            qmp, rsp = base.QMP(qp, proc), UsbRSP(gp, out)
            cleanup_rsp = rsp

            def qtest(command: str) -> str:
                with socket.create_connection(("127.0.0.1", tp), timeout=5) as s:
                    s.sendall((command + "\n").encode())
                    with s.makefile("rb") as response_stream:
                        response = response_stream.readline().decode().strip()
                if not response.startswith("OK"):
                    raise RuntimeError("qtest rejected: " + response)
                return response

            def physical_input(device: str, name: str, number: int, level: int) -> None:
                command = f"set_irq_in /machine/soc/{device} {name} {number} {level}"
                response = qtest(command)
                physical_inputs.append({"command": command, "response": response})

            def staging_read(address: int, count: int) -> bytes:
                if not (address >= 0x78000 and address + count <= 0x80000):
                    raise RuntimeError("physical read outside host staging")
                if not count:
                    return b""
                data = bytes.fromhex(qtest(f"read {address:#x} {count:#x}").split("0x", 1)[1])
                if len(data) != count:
                    raise RuntimeError("physical host staging read length")
                return data

            def staging_write(address: int, data: bytes) -> None:
                if not (address >= 0x78000 and address + len(data) <= 0x80000):
                    raise RuntimeError("physical write outside host staging")
                if data:
                    qtest(f"write {address:#x} {len(data):#x} 0x{data.hex()}")
                physical_staging.append(
                    {
                        "address": address,
                        "bytes": len(data),
                        "sha256": hashlib.sha256(data).hexdigest(),
                    }
                )

            rsp.physical_staging_write = staging_write
            # Hold the separate peer-cable detector high before boot. This is
            # a physical pad level; the firmware controls mux/DOE/IRQ fields.
            physical_input("pinctrl", "pin", 60, 1)
            gate: dict[str, object] = {}
            sections = inspect(args.firmware.read_bytes(), gate)
            image = sections["host"]
            report["firmware_gate"] = gate
            if bootstrap:
                assert args.build_dir is not None and bootstrap_report is not None
                addon = (args.build_dir / "addon.bin").read_bytes()
                offset = 0x6B85B0 - 0xE8000
                if sections["hvmi"][offset : offset + len(addon)] != addon:
                    raise RuntimeError("candidate does not contain the supplied bootstrap binary")
                bootstrap_report["candidate_bytes_match"] = True
            pos = 0
            while pos < len(image):
                op = image[pos + 1]
                address, count, argument = struct.unpack_from("<III", image, pos + 4)
                pos += 16
                if op == 2:
                    rsp.write(address, image[pos : pos + count])
                    pos += (count + 15) // 16 * 16
                elif op == 3:
                    rsp.write(address, (struct.pack("<I", argument) * (count // 4 + 1))[:count])
                elif op in (4, 5):
                    rsp.putreg(25, (rsp.reg(25) & ~32) | (32 if address & 1 else 0))
                    rsp.putreg(0, argument)
                    rsp.putreg(15, address & ~1)
                    target = 0xFFFF0000 if op == 5 else 0x13B10E
                    if op == 5:
                        rsp.putreg(13, 0x7F000)
                        rsp.putreg(14, target)
                    else:
                        rsp.transfers_only = True
                    rsp.bp(target)
                    execution = rsp.run(3 if op == 5 else 40)
                    boot_events.append({"op": op, "execution": execution, "pc": rsp.reg(15)})
                    if rsp.reg(15) != target:
                        raise RuntimeError("original boot did not reach expected boundary")
                    rsp.bp(target, False)
                    if op == 4:
                        break
                elif op != 0:
                    raise RuntimeError("unknown original SB command")
            rsp.run(5)
            host = make_host_class(Host)(rsp, out)
            cleanup_host = host
            host.physical_staging_read = staging_read
            host.observe_dispatch = args.observe_dispatch
            host.compact = True
            if imports or args.restore_app:
                save_revision = save_profile.select_revision(sections)
                report["save_profile"] = save_profile.verify(rsp, sections, revision=save_revision)
                observer = StreamObserver(
                    rsp,
                    out,
                    bootstrap["symbols"] if bootstrap else {},
                    runtimes,
                    observe_control=control is not None,
                )
            observing, connected = False, False

            def observe_host_stop() -> None:
                if observing and observer is not None and rsp.reg(15) in observer.active:
                    observer.process()

            host.observe_execution_stop = observe_host_stop

            def wait_virtual(microseconds: int, running: bool = False) -> dict[str, int]:
                if observing:
                    assert observer is not None
                    return observer.until_virtual(microseconds, running)
                if running:
                    rsp.wait_running(0.001)
                start = int.from_bytes(rsp.read(0x8001C0C0, 4), "little")
                deadline = time.monotonic() + 300
                while True:
                    now = int.from_bytes(rsp.read(0x8001C0C0, 4), "little")
                    elapsed = (now - start) & 0xFFFFFFFF
                    if elapsed >= microseconds:
                        return {
                            "start_us": start,
                            "end_us": now,
                            "elapsed_us": elapsed,
                            "requested_us": microseconds,
                        }
                    if time.monotonic() > deadline:
                        raise RuntimeError("normal OFF virtual-time wait exceeded host bound")
                    host.run(0.025)

            def normal_action(action: str, release_us: int = 400000) -> None:
                kind, value = action.split(":", 1)
                if kind == "key":

                    def events(down: bool) -> list[dict[str, object]]:
                        return [
                            {
                                "type": "key",
                                "data": {"down": down, "key": {"type": "qcode", "data": value}},
                            }
                        ]
                elif kind == "click":
                    x, y = BUTTONS[value]

                    def events(down: bool) -> list[dict[str, object]]:
                        return [
                            {"type": "abs", "data": {"axis": "x", "value": round(x * 32767 / 575)}},
                            {
                                "type": "abs",
                                "data": {"axis": "y", "value": round(y * 32767 / 1151)},
                            },
                            {"type": "btn", "data": {"button": "left", "down": down}},
                        ]
                else:
                    raise ValueError("unknown normal front-panel action")
                event: dict[str, object] = {
                    "action": action,
                    "wire_seq": rsp.seq,
                    "hold_us": 300000,
                    "released_us": release_us,
                }
                for down in (True, False):
                    for _ in range(1000):
                        if observing:
                            assert observer is not None
                            if rsp.reg(15) in observer.active:
                                observer.process()
                        rsp.send("c")
                        if not object_value(qmp.command("query-status"), "QMP status").get(
                            "running"
                        ):
                            rsp.wait_running(0.001)
                            continue
                        try:
                            qmp.command("input-send-event", events=events(down))
                            break
                        except RuntimeError as error:
                            if "VM not running" not in str(error):
                                raise
                            rsp.wait_running(0.001)
                    else:
                        raise RuntimeError("could not deliver normal front-panel input")
                    event["down_interval" if down else "released_interval"] = wait_virtual(
                        300000 if down else release_us, True
                    )
                normal_ui_actions.append(event)

            def normal_key(qcode: str) -> None:
                normal_action("key:" + qcode, 300000)

            def usb_key(key: int, action: str) -> None:
                # This is the original EC event path, not a physical key
                # pad injection. Keep one ordinary event per command.
                message = b"\xec\x01" + struct.pack(">I", 1) + bytes((key,))
                event: dict[str, object] = {
                    "action": action,
                    "kind": "original_usb_ec_key",
                    "key": key,
                    "message_hex": message.hex(),
                    "wire_seq": rsp.seq,
                }
                event["reports"] = [packet.hex() for packet in host.send_message(message)]
                event["settle"] = wait_virtual(200000)
                normal_ui_actions.append(event)

            def screenshot(label: str) -> dict[str, object]:
                path = out / (label + ".ppm")
                qmp.command("screendump", filename=str(path))
                Image.open(path).save(path.with_suffix(".png"))
                result: dict[str, object] = {
                    "file": path.with_suffix(".png").name,
                    "png_sha256": digest(path.with_suffix(".png")),
                    "wire_seq": rsp.seq,
                }
                path.unlink()
                return result

            def connect_usb() -> None:
                nonlocal connected
                if connected:
                    raise RuntimeError("USB is already connected")
                connection: dict[str, object] = {
                    "before": host.state(full=True),
                    "wire_seq": rsp.seq,
                }
                report["usb_connections"] = usb_connections
                usb_connections.append(connection)
                physical_input("power", "vbus-present", 0, 1)
                physical_input("usbphy", "host-connected", 0, 1)
                # Physical insertion schedules original firmware work. A
                # fixed host delay does not establish that it has restarted
                # the controller after the previous disconnect.
                deadline = time.monotonic() + 30
                while not (
                    host.word(0x80080140) & 1
                    and host.word(0x80080158)
                    and host.word(0x80080148) & 1
                    and host.word(0x800801C0) & 0x800080 == 0x800080
                    and not host.word(0x8007C030) & 0xC0000000
                ):
                    if time.monotonic() >= deadline:
                        connection["not_ready"] = host.state(full=True)
                        raise RuntimeError(
                            "original USB controller did not start after physical insertion"
                        )
                    host.run(0.1)
                state = host.state(full=True)
                connection["ready"] = state
                if "after_plug" not in report:
                    report["after_plug"] = state
                host.enumerate_hid()
                identity_reports: list[str] = []
                if not args.enumerate_only:
                    host.handshake()
                    identity_reports = [packet.hex() for packet in host.send_message(b"\xfa")]
                report["usb_sessions"] = usb_sessions
                usb_sessions.append(
                    {
                        "after_plug": state,
                        "hid": host.log["hid"],
                        "wire_seq": rsp.seq,
                        "fa_identity_reports": identity_reports,
                        "fa_semantics_verified": False,
                    }
                )
                connected = True
                print(
                    json.dumps({"usb_session": len(usb_sessions), "enumerated": True}),
                    flush=True,
                )

            def disconnect_usb() -> None:
                nonlocal connected
                if not connected:
                    return
                released = sorted(host.dispatch_breakpoints)
                for pc in released:
                    rsp.bp(pc, False)
                report["released_usb_observation_breakpoints"] = released_breakpoints
                released_breakpoints.extend(released)
                host.dispatch_breakpoints.clear()
                physical_input("usbphy", "host-connected", 0, 0)
                physical_input("power", "vbus-present", 0, 0)
                removal: dict[str, object] = {"wire_seq": rsp.seq}
                report["usb_disconnections"] = usb_disconnections
                usb_disconnections.append(removal)
                deadline = time.monotonic() + 30
                while host.word(0x80080140) & 1 or not host.word(0x8007C030) & 0xC0000000:
                    if time.monotonic() >= deadline:
                        removal["not_stopped"] = host.state(full=True)
                        raise RuntimeError(
                            "original USB controller did not stop after physical removal"
                        )
                    host.run(0.1)
                removal["stopped"] = host.state(full=True)
                connected = False

            def transfer_program(
                name: str, source: str, path: Path | None, label: str
            ) -> dict[str, object]:
                host.put_program(name, source)
                message = host.get_program(name)
                n = message[7]
                received = message[10 + n :]
                record: dict[str, object] = {
                    "name": name,
                    "source_file": str(path) if path else None,
                    "source_utf16_sha256": hashlib.sha256(source.encode("utf-16le")).hexdigest(),
                    "readback_utf16_sha256": hashlib.sha256(received).hexdigest(),
                    "source_equal": received == source.encode("utf-16le"),
                    "source_bytes": len(received),
                    "saved_source": label + ".ppl",
                    "saved_readback": label + ".readback.utf16le",
                }
                programs.append(record)
                (out / (label + ".ppl")).write_text(source)
                (out / (label + ".readback.utf16le")).write_bytes(received)
                (out / "run.json").write_text(json.dumps(report, indent=2) + "\n")
                host.save(force=True)
                print(json.dumps(record), flush=True)
                if not record["source_equal"]:
                    raise RuntimeError("Program source readback mismatch")
                return record

            def execute_uploaded(
                name: str,
                source: str,
                label: str,
                record: dict[str, object],
                expected_calls: list[ExpectedCall],
                expected_result: int | None,
            ) -> list[dict[str, object]]:
                nonlocal observing
                assert observer is not None
                if not args.usb_run:
                    disconnect_usb()
                    wait_virtual(2000000)
                observer.resume()
                observing = True
                first_id = observer.seq
                # Select the current, newly imported Program through
                # its original Catalog. This avoids typing an Alpha
                # modifier for every character on every carrier.
                navigation: list[ProgramSelection] = []
                deadline = time.monotonic() + 120
                while True:
                    selected = observer.program_selection(name, source)
                    navigation.append(selected)
                    if selected["is_program_catalog"]:
                        break
                    if args.usb_ui and len(navigation) > 1:
                        record["selection_navigation"] = navigation
                        record["usb_navigation_failure"] = screenshot(label + "-navigation-failed")
                        raise RuntimeError("original USB key sequence did not open Program Catalog")
                    if time.monotonic() >= deadline:
                        raise RuntimeError("normal keys did not open the original Program Catalog")
                    if args.usb_ui:
                        usb_key(11, "home")
                        usb_key(41, "shift")
                        usb_key(42, "1")
                    else:
                        normal_action("click:home")
                        normal_action("key:shift")
                        normal_action("key:1")
                while selected["selected_row"] != selected["target_row"]:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("normal keys did not select the uploaded Program")
                    direction = (
                        "down" if selected["selected_row"] < selected["target_row"] else "up"
                    )
                    if args.usb_ui:
                        usb_key(15 if direction == "down" else 9, direction)
                    else:
                        normal_action("key:" + direction)
                    selected = observer.program_selection(name, source)
                    navigation.append(selected)
                    if not selected["is_program_catalog"]:
                        raise RuntimeError("Program Catalog closed during carrier selection")
                record["program_selection"] = selected
                record["selection_navigation"] = navigation
                record["before_run"] = screenshot(label + "-selected")
                if args.usb_run:
                    # Rev 19148 0x13FF9C decodes this ordinary key byte as
                    # kind-1 UI event data. Its command may remain pending
                    # while a result dialog awaits acknowledgement.
                    message = bytes.fromhex("ec010000000105")
                    record["run_input"] = {
                        "kind": "original_usb_ec_key",
                        "key": 5,
                        "message_hex": message.hex(),
                        "wire_seq": rsp.seq,
                    }
                    host.send_report(b"\x01\0" + message.ljust(62, b"\0"))
                    acknowledgement = host.read_report(timeout=30)
                    record["usb_run_initial_ack"] = acknowledgement.hex()
                    if acknowledgement[:3] != b"\x01\xff\xff":
                        raise RuntimeError("original USB EC command did not acknowledge receipt")
                else:
                    normal_action("key:f6")
                    record["run_input"] = {"kind": "normal_front_panel_f6"}
                deadline = time.monotonic() + args.stream_timeout
                while True:
                    actual = observer.completed(
                        first_id,
                        expected_calls,
                        variable_result=bool(control and control.variable_result),
                    )
                    if len(actual) == len(expected_calls):
                        break
                    if time.monotonic() >= deadline:
                        raise RuntimeError("carrier did not return all expected native commands")
                    observer.until(0.1)
                # The outer native gateway has returned through the
                # interpreter. Allow ordinary RETURN/UI processing to
                # proceed before replacing this Program's object.
                observer.until_virtual(600000)
                actual = observer.completed(
                    first_id,
                    expected_calls,
                    variable_result=bool(control and control.variable_result),
                )
                record["after_execution"] = screenshot(label + "-completed")
                record["execution"] = {
                    "run_program": name,
                    "expected_result": expected_result,
                    "actual_commands": actual,
                    "last_result": actual[-1]["result"] if actual else None,
                    "all_expected_returns_observed": True,
                    "numeric_result_verified": bool(actual),
                }
                # A returned Program can still have a result popup.
                # Always acknowledge it through normal front-panel
                # input, independently of the observed call lifetime.
                if args.usb_ui:
                    record["usb_run_completion_reports"] = [
                        packet.hex() for packet in host.read_until_done(timeout=30)
                    ]
                    usb_key(5, "result-ok")
                else:
                    normal_action("key:esc")
                if args.usb_run and not args.usb_ui:
                    record["usb_run_completion_reports"] = [
                        packet.hex() for packet in host.read_until_done(timeout=30)
                    ]
                deadline = time.monotonic() + 30
                while not observer.program_returned(first_id):
                    if time.monotonic() >= deadline:
                        raise RuntimeError(
                            "ordinary Program RUN did not finish after result acknowledgement"
                        )
                    observer.until(0.1)
                record["original_program_returns"] = observer.program_returned(first_id)
                record["after_result_acknowledgement"] = screenshot(label + "-acknowledged")
                record["selection_after_acknowledgement"] = observer.program_selection(name, source)
                observer.suspend()
                observing = False
                return actual

            report["before_usb"] = host.state(full=True)
            print(json.dumps({"before_usb": report["before_usb"]}), flush=True)
            connect_usb()
            screenshot("boot")
            if args.read_app:
                catalog_before = CatalogObserver.read_catalog(rsp)
                report["catalog_before_app_read"] = catalog_before
                existing = {app["name"] for app in catalog_before["apps"]}
                if any(name not in existing for name in args.read_app):
                    raise RuntimeError(
                        "read-only App request does not name an existing Catalog App"
                    )
                app_reads: list[dict[str, object]] = []
                report["app_reads"] = app_reads
                for index, name in enumerate(args.read_app, 1):
                    first = host.get_app(name)
                    first_sections = app_sections(first)
                    second = host.get_app(name)
                    second_sections = app_sections(second)
                    label = f"app-{index:03}"
                    (out / (label + ".first.f7")).write_bytes(first)
                    (out / (label + ".second.f7")).write_bytes(second)
                    sections_read = []
                    for kind, value in zip(
                        ("body", "note", "program"), first_sections, strict=True
                    ):
                        filename = f"{label}.{kind}.bin"
                        (out / filename).write_bytes(value)
                        sections_read.append(
                            {
                                "kind": kind,
                                "bytes": len(value),
                                "sha256": hashlib.sha256(value).hexdigest(),
                                "file": filename,
                            }
                        )
                    app_read: dict[str, object] = {
                        "name": name,
                        "kind": first[6],
                        "index": first[8],
                        "header_byte_9": [first[9], second[9]],
                        "name_bytes": first[7],
                        "message_bytes": len(first),
                        "first_sha256": hashlib.sha256(first).hexdigest(),
                        "second_sha256": hashlib.sha256(second).hexdigest(),
                        "identical_wire_reads": first == second,
                        "identical_content_reads": (
                            first[:9] == second[:9]
                            and first[10:] == second[10:]
                            and first_sections == second_sections
                        ),
                        "header_byte_9_semantics": "not initialized by the original Rev 19148 sender",
                        "sections": sections_read,
                    }
                    app_reads.append(app_read)
                    (out / "run.json").write_text(json.dumps(report, indent=2) + "\n")
                    print(json.dumps({"app_read": app_read}), flush=True)
                    if not app_read["identical_content_reads"]:
                        raise RuntimeError("consecutive original App reads differed")
                report["catalog_after_app_read"] = CatalogObserver.read_catalog(rsp)
            if restored_workspace is not None:
                restore_evidence: dict[str, object] = {}
                report["app_workspace_restore"] = restore_evidence
                restore_workspace(
                    host,
                    rsp,
                    restored_workspace,
                    args.app_name,
                    out,
                    restore_evidence,
                    FirmwareResources(sections["hvmi"]),
                )
                report["app_workspace_restored"] = True
                print(json.dumps({"app_workspace_restore": restore_evidence}), flush=True)
            if not args.enumerate_only:
                for index, upload in enumerate(imports):
                    if not connected:
                        connect_usb()
                    publish_progress(f"Transferring part {index + 1}/{len(imports)}")
                    name, upload_path = upload.name, upload.source_path
                    part = upload.verified
                    source = (
                        part["source_text"]
                        if part is not None
                        else upload.text
                        if upload.text is not None
                        else upload_path.read_text()
                        if upload_path
                        else f"EXPORT {name}()\nBEGIN\nRETURN 42;\nEND;\n"
                    )
                    label = f"carrier-{index + 1:03}" if stream else name
                    record = transfer_program(name, source, upload_path, label)
                    if args.usb_run_probe:
                        execute_uploaded(name, source, label, record, [], 5)
                        report["usb_arithmetic_probe_returned"] = True
                    if control:
                        actual = execute_uploaded(
                            name,
                            source,
                            label,
                            record,
                            [control.expected_call],
                            control.expected_result,
                        )
                        report["control_result"] = actual[0]
                        report["native_control_executed"] = True
                        publish_progress("Management command returned successfully")
                    if stream and chain is None:
                        assert part is not None
                        actual = execute_uploaded(
                            name,
                            source,
                            label,
                            record,
                            part["expected_calls"],
                            part["expected_result"],
                        )
                        completed: dict[str, object] = {
                            "package_sha256": part["package_sha256"],
                            "index": part["index"],
                            "count": part["count"],
                            "program_record": len(programs) - 1,
                            "expected_result": part["expected_result"],
                            "actual_commands": actual,
                        }
                        completed_parts.append(completed)
                        if part["index"] + 1 == part["count"]:
                            committed_packages.append(part["package_sha256"])
                            report[
                                "runtime_installation_executed"
                                if part["package_kind"] == "AXRT"
                                else "native_app_installation_executed"
                            ] = True
                        (out / "run.json").write_text(json.dumps(report, indent=2) + "\n")
                        print(
                            json.dumps(
                                {"stream_part_completed": index + 1, "result": actual[-1]["result"]}
                            ),
                            flush=True,
                        )
                        publish_progress(f"Completed part {index + 1}/{len(imports)}")
                report["normal_usb_source_import"] = bool(imports)
                if chain:
                    assert stream_report is not None
                    driver = chain["driver"]
                    record = programs[-1]
                    stream_report["driver_program"] = record
                    actual = execute_uploaded(
                        driver["name"],
                        driver["source_text"],
                        "chain-driver",
                        record,
                        driver["expected_calls"],
                        driver["expected_result"],
                    )
                    cursor = 0
                    for part_index, verified in enumerate(chain["parts"]):
                        end = cursor + len(verified["expected_calls"])
                        completed_parts.append(
                            {
                                "name": verified["name"],
                                "package_sha256": verified["package_sha256"],
                                "index": verified["index"],
                                "count": verified["count"],
                                "program_record": part_index,
                                "expected_result": verified["expected_result"],
                                "actual_commands": actual[cursor:end],
                                "execution_scope": "ordered native commands inside the one driver RUN",
                            }
                        )
                        cursor = end
                        if verified["index"] + 1 == verified["count"]:
                            committed_packages.append(verified["package_sha256"])
                            report[
                                "runtime_installation_executed"
                                if verified["package_kind"] == "AXRT"
                                else "native_app_installation_executed"
                            ] = True
                    stream_report["completed"] = True
                    stream_report["receipt_program_replaced"] = False
                    stream_report["persistence_policy"] = (
                        "package SEAL barriers followed by original normal OFF/save"
                    )
                    (out / "run.json").write_text(json.dumps(report, indent=2) + "\n")
                    print(
                        json.dumps(
                            {
                                "chain_completed": True,
                                "driver": driver["name"],
                                "helpers": len(chain["parts"]),
                                "native_returns": len(actual),
                            }
                        ),
                        flush=True,
                    )
                elif stream:
                    assert stream_report is not None
                    # F7 replaces the last carrier after SEAL. Run only this
                    # host-generated sync receipt so its source and all package
                    # files reach the original media mapping before success.
                    if not connected:
                        connect_usb()
                    publish_progress("Finalizing the installation")
                    source = f"EXPORT\n{stream['name']}()\nBEGIN\nRETURN(ASPEXRT(7,0,0));\nEND;\n"
                    record = transfer_program(stream["name"], source, None, "stream-receipt")
                    stream_report["receipt_program"] = record
                    execute_uploaded(
                        stream["name"],
                        source,
                        "stream-receipt",
                        record,
                        [{"command": "ASPEXRT", "operation": 7, "offset": 0, "result": 0}],
                        0,
                    )
                    stream_report["receipt_sync_completed"] = True
                    stream_report["completed"] = True
            disconnect_usb()
            # Complete a normal OFF/save. Readback and observed execution do
            # not, by themselves, assert persistence across a new cold boot.
            if (imports or args.restore_app) and not args.enumerate_only:
                assert observer is not None
                publish_progress("Saving the original calculator workspace")
                report["after_unplug_wait"] = wait_virtual(2000000)
                save_binding = save_profile.binding(save_revision)
                observer.begin_persistence(
                    save_binding.functions,
                    save_binding.checkpoints,
                    entry_guard=partial(save_profile.live_entry_guard, revision=save_revision),
                )
                observing = True
                # Use the original Home view so a lingering Catalog/view
                # context cannot consume the shutdown shortcut locally.
                normal_action("click:home")
                qmp.command("screendump", filename=str(out / "before-off.ppm"))
                Image.open(out / "before-off.ppm").save(out / "before-off.png")
                (out / "before-off.ppm").unlink()
                normal_key("shift")
                normal_key("esc")
                report["normal_off_requested"] = True
                print(json.dumps({"normal_off_requested": True}), flush=True)
                deadline = time.monotonic() + args.save_timeout
                while True:
                    original_save = observer.persistence_status()
                    save_assessment = save_profile.assess(original_save, revision=save_revision)
                    report["original_save"] = original_save
                    report["original_save_assessment"] = save_assessment
                    if save_assessment["completed"]:
                        break
                    if time.monotonic() >= deadline:
                        raise RuntimeError(
                            "original OS save did not reach its observed completion boundary"
                        )
                    observer.until(0.1)
                if not save_assessment["successful"]:
                    raise RuntimeError("original OS save reported an unsuccessful flush")
                publish_progress("Original calculator workspace saved")
                observer.suspend()
                observing = False
                report["normal_off_wait"] = wait_virtual(10000000)
                after_off = host.state(full=True)
                after_off["thread"] = int.from_bytes(rsp.read(0x1BB90, 4), "little")
                report["after_normal_off"] = after_off
            host.save(force=True)
            qmp.command("screendump", filename=str(out / "screen.ppm"))
            Image.open(out / "screen.ppm").save(out / "screen.png")
            (out / "screen.ppm").unlink()
            qmp.command("quit")
            proc.wait(timeout=10)
    except Exception as error:
        report["error"] = repr(error)
        report["traceback"] = traceback.format_exc()
        LOGGER.exception("USB import failed")
    finally:
        if observer:
            if observer.persistence is not None:
                report["original_save"] = observer.persistence_status()
            observer.save(force=True)
        if cleanup_host:
            cleanup_host.save(force=True)
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
        if cleanup_rsp:
            cleanup_rsp.close()
        report["exit_code"] = proc.returncode if proc else None
        report["nand_final_sha256"] = digest(nand)
        with (
            nand.open("rb") as src,
            gzip.open(out / "nand-checkpoint.bin.gz", "wb", compresslevel=1) as checkpoint_stream,
        ):
            shutil.copyfileobj(src, checkpoint_stream)
        checkpoint = out / "nand-checkpoint.bin.gz"
        report["checkpoint_sha256"] = digest(checkpoint)
        with gzip.open(checkpoint, "rb") as check:
            compressed_raw_sha = hashlib.file_digest(check, "sha256").hexdigest()
        if compressed_raw_sha != report["nand_final_sha256"]:
            raise RuntimeError("checkpoint raw NAND digest mismatch")
        report["checkpoint_raw_verified"] = True
        if not args.keep_working_nand:
            nand.unlink()
        (out / "run.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {
                key: report.get(key)
                for key in (
                    "normal_usb_source_import",
                    "programs",
                    "nand_final_sha256",
                    "checkpoint_sha256",
                    "checkpoint_raw_verified",
                    "error",
                )
            }
        ),
        flush=True,
    )
    return int("error" in report)


if __name__ == "__main__":
    raise SystemExit(main())
