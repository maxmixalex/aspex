#!/usr/bin/env python3
"""Import ordinary Programs through the original main-OS USB HID consumer.

Programs are source files. Default import does not execute them. The explicit
--execute-stream mode validates a bounded carrier manifest, then enters each
carrier through the original Program Catalog and observes its native returns.
Only functional-ROM boot, physical connector inputs, USB host transfers and
normal front-panel input write state; CPU registers and executable bytes
are sealed after ROM JUMP. F8 proves current source readback; persistence is
assessed by a subsequent cold boot, never by that readback alone.
"""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import time
import traceback
from PIL import Image
from usb_transport import make_host_class

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "firmware")]
import model_protocol as base
from model_install import qemu_host_command
from model_identity import check_model
from observer_transport import ObservedRSP
from sb_gate import inspect
from compatibility import check as check_compatibility
from usb_updater import Host
from input_keys import BUTTONS
from program_stream import validate_stream, StreamObserver, load_runtime
import save_profile


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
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
    ap.add_argument(
        "--execute-stream",
        action="store_true",
        help="explicitly execute a validated aspex.program-stream.v1 carrier through normal Program Catalog RUN",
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
    ap.add_argument("--observe-dispatch", action="store_true")
    ap.add_argument("--keep-working-nand", action="store_true")
    args = ap.parse_args()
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
    imports, stream, bootstrap, runtimes = [], None, None, []
    firmware_compatibility = None
    if args.execute_stream:
        if not args.imports or args.source or args.enumerate_only or not args.build_dir:
            ap.error(
                "--execute-stream requires --imports and --build-dir, without --source or --enumerate-only"
            )
        if not 0 < args.stream_timeout < float("inf"):
            ap.error("--stream-timeout must be finite and positive")
        try:
            stream = validate_stream(args.imports)
            imports = stream["parts"]
            bootstrap = json.loads((args.build_dir / "build.json").read_text())
            if (
                digest(args.build_dir / "addon.bin") != bootstrap["binary_sha256"]
                or digest(args.build_dir / "addon.elf") != bootstrap["elf_sha256"]
            ):
                raise ValueError("bootstrap build differs from its receipt")
            if "ax_stock_storage_sync" not in bootstrap["symbols"]:
                raise ValueError(
                    "stream installation requires a bootstrap with explicit storage synchronization"
                )
            firmware_compatibility = check_compatibility(args.firmware.read_bytes())
            storage_patch = next(
                (
                    item
                    for item in firmware_compatibility["verified_integration_variants"]
                    if item["role"] == "mapper_empty_zone_map_uses_reserved_data_start"
                ),
                None,
            )
            if storage_patch is None or storage_patch["variant"] != "aspex":
                raise ValueError(
                    "stream installation requires the current firmware integration image "
                    "with the mapper reserved-region repair"
                )
            if bool(args.runtime) != bool(args.runtime_build):
                raise ValueError("--runtime and --runtime-build must be supplied together")
            if args.runtime:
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
    elif args.imports:
        rows = json.loads(args.imports.read_text())
        if not isinstance(rows, list):
            ap.error(
                "default import accepts a source list; a stream manifest requires explicit --execute-stream"
            )
        for row in rows:
            imports.append(
                {
                    "name": row["name"],
                    "source_path": (args.imports.resolve().parent / row["source"]).resolve(),
                }
            )
    elif not args.enumerate_only:
        imports = [
            {"name": args.name, "source_path": args.source.resolve() if args.source else None}
        ]
    out.mkdir(parents=True, exist_ok=False)

    class UsbRSP(ObservedRSP):
        transfers_only = False
        physical_staging_write = None

        def write(self, address, data):
            if self.transfers_only and self.physical_staging_write and 0x78000 <= address < 0x80000:
                return self.physical_staging_write(address, data)
            return super().write(address, data)

        def send(self, body):
            if self.transfers_only:
                if body.startswith("M"):
                    location, count = body[1:].split(":", 1)[0].split(",")
                    address, size = int(location, 16), int(count, 16)
                    if not (
                        (0x78000 <= address and address + size <= 0x80000)
                        or (0x80080800 <= address and address + size <= 0x8008081C)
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
    report = {
        "schema": "aspex.main-os-usb.v1",
        "physical_device_test": False,
        "guest_cpu_call_injection": False,
        "normal_usb_source_import": False,
        "native_app_installation_executed": False,
        "native_app_execution": False,
        "normal_off_requested": False,
        "program_persistence_verified": False,
        "explicit_stream_execution": args.execute_stream,
        "runtime_installation_executed": False,
        "normal_ui_actions": [],
        "boot_events": [],
        "physical_inputs": [],
        "physical_staging": [],
        "programs": [],
        "firmware_sha256": digest(args.firmware),
        "seed_sha256": digest(args.seed),
        "initial_nand_sha256": digest(nand),
        "nand_bytes": nand.stat().st_size,
    }
    report["sources"] = {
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
            ROOT / "firmware/profiles/rev19148.json",
            ROOT / "tools/model_identity.py",
            ROOT / "emulator/sources.lock.json",
        ]
    }
    if stream:
        report["firmware_compatibility"] = firmware_compatibility
        report["stream"] = {
            key: stream[key] for key in ("path", "manifest_sha256", "name", "packages")
        }
        report["stream"].update(completed_parts=[], committed_packages=[])
        report["bootstrap"] = {
            "build_receipt_sha256": digest(args.build_dir / "build.json"),
            "binary_sha256": bootstrap["binary_sha256"],
        }
        report["runtime_inputs"] = [
            {key: rt[key] for key in ("path", "build_dir", "sha256", "build_receipt_sha256")}
            for rt in runtimes
        ]
    if imports:
        for path in [
            ROOT / "emulator/program_stream.py",
            ROOT / "emulator/save_profile.py",
            ROOT / "emulator/observe.py",
            ROOT / "emulator/input_keys.py",
            ROOT / "catalog/tools/observe_catalog.py",
        ]:
            report["sources"][str(path.relative_to(ROOT))] = digest(path)
    for relative, source_sha in report["sources"].items():
        destination = out / "source-snapshot" / source_sha / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, destination)
    gp, qp, tp = base.port(), base.port(), base.port()
    binary = args.binary.resolve()
    report["emulator"] = {"file": str(binary), "sha256": binary_sha}
    report["emulator_identity"] = identity
    command = qemu_host_command(binary, args.library_path, report) + [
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
    proc = rsp = qmp = host = observer = None
    try:
        with (out / "stderr.log").open("wb") as error:
            proc = subprocess.Popen(
                command, cwd=ROOT, env=environment, stdout=subprocess.DEVNULL, stderr=error
            )
            report["owned_pid"] = proc.pid
            qmp, rsp = base.QMP(qp, proc), UsbRSP(gp, out)

            def qtest(command):
                with socket.create_connection(("127.0.0.1", tp), timeout=5) as s:
                    s.sendall((command + "\n").encode())
                    response = s.makefile("rb").readline().decode().strip()
                if not response.startswith("OK"):
                    raise RuntimeError("qtest rejected: " + response)
                return response

            def physical_input(device, name, number, level):
                command = f"set_irq_in /machine/soc/{device} {name} {number} {level}"
                response = qtest(command)
                report["physical_inputs"].append({"command": command, "response": response})

            def staging_read(address, count):
                if not (0x78000 <= address and address + count <= 0x80000):
                    raise RuntimeError("physical read outside host staging")
                if not count:
                    return b""
                data = bytes.fromhex(qtest(f"read {address:#x} {count:#x}").split("0x", 1)[1])
                if len(data) != count:
                    raise RuntimeError("physical host staging read length")
                return data

            def staging_write(address, data):
                if not (0x78000 <= address and address + len(data) <= 0x80000):
                    raise RuntimeError("physical write outside host staging")
                if data:
                    qtest(f"write {address:#x} {len(data):#x} 0x{data.hex()}")
                report["physical_staging"].append(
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
            gate = {}
            sections = inspect(args.firmware.read_bytes(), gate)
            image = sections["host"]
            report["firmware_gate"] = gate
            if stream:
                addon = (args.build_dir / "addon.bin").read_bytes()
                offset = 0x6B85B0 - 0xE8000
                if sections["hvmi"][offset : offset + len(addon)] != addon:
                    raise RuntimeError("candidate does not contain the supplied bootstrap binary")
                report["bootstrap"]["candidate_bytes_match"] = True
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
                    report["boot_events"].append(
                        {"op": op, "execution": execution, "pc": rsp.reg(15)}
                    )
                    if rsp.reg(15) != target:
                        raise RuntimeError("original boot did not reach expected boundary")
                    rsp.bp(target, False)
                    if op == 4:
                        break
                elif op != 0:
                    raise RuntimeError("unknown original SB command")
            rsp.run(5)
            host = make_host_class(Host)(rsp, out)
            host.physical_staging_read = staging_read
            host.observe_dispatch = args.observe_dispatch
            host.compact = True
            if imports:
                report["save_profile"] = save_profile.verify(rsp, sections)
                observer = StreamObserver(
                    rsp, out, bootstrap["symbols"] if bootstrap else {}, runtimes
                )
            observing, connected = False, False

            def wait_virtual(microseconds, running=False):
                if observing:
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

            def normal_action(action, release_us=400000):
                kind, value = action.split(":", 1)
                if kind == "key":

                    def events(down):
                        return [
                            {
                                "type": "key",
                                "data": {"down": down, "key": {"type": "qcode", "data": value}},
                            }
                        ]
                elif kind == "click":
                    x, y = BUTTONS[value]

                    def events(down):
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
                event = {
                    "action": action,
                    "wire_seq": rsp.seq,
                    "hold_us": 300000,
                    "released_us": release_us,
                }
                for down in (True, False):
                    for attempt in range(1000):
                        if observing and rsp.reg(15) in observer.active:
                            observer.process()
                        rsp.send("c")
                        if not qmp.command("query-status").get("running"):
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
                report["normal_ui_actions"].append(event)

            def normal_key(qcode):
                normal_action("key:" + qcode, 300000)

            def screenshot(label):
                path = out / (label + ".ppm")
                qmp.command("screendump", filename=str(path))
                Image.open(path).save(path.with_suffix(".png"))
                result = {
                    "file": path.with_suffix(".png").name,
                    "png_sha256": digest(path.with_suffix(".png")),
                    "wire_seq": rsp.seq,
                }
                path.unlink()
                return result

            def connect_usb():
                nonlocal connected
                if connected:
                    raise RuntimeError("USB is already connected")
                connection = {"before": host.state(full=True), "wire_seq": rsp.seq}
                report.setdefault("usb_connections", []).append(connection)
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
                if not args.enumerate_only:
                    host.handshake()
                report.setdefault("usb_sessions", []).append(
                    {"after_plug": state, "hid": host.log["hid"], "wire_seq": rsp.seq}
                )
                connected = True
                print(
                    json.dumps({"usb_session": len(report["usb_sessions"]), "enumerated": True}),
                    flush=True,
                )

            def disconnect_usb():
                nonlocal connected
                if not connected:
                    return
                released = sorted(host.dispatch_breakpoints)
                for pc in released:
                    rsp.bp(pc, False)
                report.setdefault("released_usb_observation_breakpoints", []).extend(released)
                host.dispatch_breakpoints.clear()
                physical_input("usbphy", "host-connected", 0, 0)
                physical_input("power", "vbus-present", 0, 0)
                removal = {"wire_seq": rsp.seq}
                report.setdefault("usb_disconnections", []).append(removal)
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

            def transfer_program(name, source, path, label):
                host.put_program(name, source)
                message = host.get_program(name)
                n = message[7]
                received = message[10 + n :]
                record = {
                    "name": name,
                    "source_file": str(path) if path else None,
                    "source_utf16_sha256": hashlib.sha256(source.encode("utf-16le")).hexdigest(),
                    "readback_utf16_sha256": hashlib.sha256(received).hexdigest(),
                    "source_equal": received == source.encode("utf-16le"),
                    "source_bytes": len(received),
                    "saved_source": label + ".ppl",
                    "saved_readback": label + ".readback.utf16le",
                }
                report["programs"].append(record)
                (out / (label + ".ppl")).write_text(source)
                (out / (label + ".readback.utf16le")).write_bytes(received)
                (out / "run.json").write_text(json.dumps(report, indent=2) + "\n")
                host.save(force=True)
                print(json.dumps(record), flush=True)
                if not record["source_equal"]:
                    raise RuntimeError("Program source readback mismatch")
                return record

            def execute_uploaded(name, source, label, record, expected_calls, expected_result):
                nonlocal observing
                disconnect_usb()
                wait_virtual(2000000)
                observer.resume()
                observing = True
                first_id = observer.seq
                # Select the current, newly imported Program through
                # its original Catalog. This avoids typing an Alpha
                # modifier for every character on every carrier.
                navigation = []
                deadline = time.monotonic() + 120
                while True:
                    selected = observer.program_selection(name, source)
                    navigation.append(selected)
                    if selected["is_program_catalog"]:
                        break
                    if time.monotonic() >= deadline:
                        raise RuntimeError("normal keys did not open the original Program Catalog")
                    normal_action("click:home")
                    normal_action("key:shift")
                    normal_action("key:1")
                while selected["selected_row"] != selected["target_row"]:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("normal keys did not select the uploaded Program")
                    normal_action(
                        "key:down"
                        if selected["selected_row"] < selected["target_row"]
                        else "key:up"
                    )
                    selected = observer.program_selection(name, source)
                    navigation.append(selected)
                    if not selected["is_program_catalog"]:
                        raise RuntimeError("Program Catalog closed during carrier selection")
                record["program_selection"] = selected
                record["selection_navigation"] = navigation
                record["before_run"] = screenshot(label + "-selected")
                normal_action("key:f6")
                deadline = time.monotonic() + args.stream_timeout
                while True:
                    actual = observer.completed(first_id, expected_calls)
                    if len(actual) == len(expected_calls):
                        break
                    if time.monotonic() >= deadline:
                        raise RuntimeError("carrier did not return all expected native commands")
                    observer.until(0.1)
                # The outer native gateway has returned through the
                # interpreter. Allow ordinary RETURN/UI processing to
                # proceed before replacing this Program's object.
                observer.until_virtual(600000)
                actual = observer.completed(first_id, expected_calls)
                record["after_execution"] = screenshot(label + "-completed")
                record["execution"] = {
                    "expected_result": expected_result,
                    "actual_commands": actual,
                    "last_result": actual[-1]["result"],
                    "all_expected_returns_observed": True,
                }
                # A returned Program can still have a result popup.
                # Always acknowledge it through normal front-panel
                # input, independently of the observed call lifetime.
                normal_action("key:esc")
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
            if not args.enumerate_only:
                for index, row in enumerate(imports):
                    if not connected:
                        connect_usb()
                    name, path = row["name"], row["source_path"]
                    source = (
                        row["source_text"]
                        if stream
                        else path.read_text()
                        if path
                        else f"EXPORT {name}()\nBEGIN\nRETURN 42;\nEND;\n"
                    )
                    label = f"carrier-{index + 1:03}" if stream else name
                    record = transfer_program(name, source, path, label)
                    if stream:
                        actual = execute_uploaded(
                            name,
                            source,
                            label,
                            record,
                            row["expected_calls"],
                            row["expected_result"],
                        )
                        completed = {
                            "package_sha256": row["package_sha256"],
                            "index": row["index"],
                            "count": row["count"],
                            "program_record": len(report["programs"]) - 1,
                            "expected_result": row["expected_result"],
                            "actual_commands": actual,
                        }
                        report["stream"]["completed_parts"].append(completed)
                        if row["index"] + 1 == row["count"]:
                            report["stream"]["committed_packages"].append(row["package_sha256"])
                            report[
                                "runtime_installation_executed"
                                if row["package_kind"] == "AXRT"
                                else "native_app_installation_executed"
                            ] = True
                        (out / "run.json").write_text(json.dumps(report, indent=2) + "\n")
                        print(
                            json.dumps(
                                {"stream_part_completed": index + 1, "result": actual[-1]["result"]}
                            ),
                            flush=True,
                        )
                report["normal_usb_source_import"] = bool(imports)
                if stream:
                    # F7 replaces the last carrier after SEAL. Run only this
                    # host-generated sync receipt so its source and all package
                    # files reach the original media mapping before success.
                    connect_usb()
                    source = f"EXPORT\n{stream['name']}()\nBEGIN\nRETURN(ASPEXRT(7,0,0));\nEND;\n"
                    record = transfer_program(stream["name"], source, None, "stream-receipt")
                    report["stream"]["receipt_program"] = record
                    execute_uploaded(
                        stream["name"],
                        source,
                        "stream-receipt",
                        record,
                        [{"command": "ASPEXRT", "operation": 7, "offset": 0, "result": 0}],
                        0,
                    )
                    report["stream"]["receipt_sync_completed"] = True
                    report["stream"]["completed"] = True
            disconnect_usb()
            # Complete a normal OFF/save. Readback and observed execution do
            # not, by themselves, assert persistence across a new cold boot.
            if imports and not args.enumerate_only:
                report["after_unplug_wait"] = wait_virtual(2000000)
                observer.begin_persistence(
                    save_profile.FUNCTIONS,
                    save_profile.CHECKPOINTS,
                    entry_guard=save_profile.live_entry_guard,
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
                    report["original_save"] = observer.persistence_status()
                    report["original_save_assessment"] = save_profile.assess(
                        report["original_save"]
                    )
                    if report["original_save_assessment"]["completed"]:
                        break
                    if time.monotonic() >= deadline:
                        raise RuntimeError(
                            "original OS save did not reach its observed completion boundary"
                        )
                    observer.until(0.1)
                if not report["original_save_assessment"]["successful"]:
                    raise RuntimeError("original OS save reported an unsuccessful flush")
                observer.suspend()
                observing = False
                report["normal_off_wait"] = wait_virtual(10000000)
                report["after_normal_off"] = host.state(full=True)
                report["after_normal_off"]["thread"] = int.from_bytes(
                    rsp.read(0x1BB90, 4), "little"
                )
            host.save(force=True)
            qmp.command("screendump", filename=str(out / "screen.ppm"))
            Image.open(out / "screen.ppm").save(out / "screen.png")
            (out / "screen.ppm").unlink()
            qmp.command("quit")
            proc.wait(timeout=10)
    except Exception as error:
        report["error"] = repr(error)
        report["traceback"] = traceback.format_exc()
        print(report["traceback"], flush=True)
    finally:
        if observer:
            if getattr(observer, "persistence", None) is not None:
                report["original_save"] = observer.persistence_status()
            observer.save(force=True)
        if host:
            host.save(force=True)
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
        if rsp:
            rsp.log.close()
        report["exit_code"] = proc.returncode if proc else None
        report["nand_final_sha256"] = digest(nand)
        with (
            nand.open("rb") as src,
            gzip.open(out / "nand-checkpoint.bin.gz", "wb", compresslevel=1) as dst,
        ):
            shutil.copyfileobj(src, dst)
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
