"""Run a standard Linux USB storage host against the original-OS calculator model.

Only physical cable inputs and the model's USB host-transfer staging are writable.
The calculator's Files App owns storage; Linux usb-storage and vfat do all host I/O.
"""

from __future__ import annotations

import argparse
import hashlib
import http.server
import json
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from aspex_manager.model import Model, ModelConfig
from catalog.tools.observe_catalog import CatalogObserver
from emulator.linux_storage import accept
from emulator.prepare_linux_host import digest
from emulator.ui import BootRSP
from emulator.usb_transport import HidHost
from tools.axrt import parse as parse_runtime
from tools.model_protocol import RunStop, port
from tools.usb_updater import Host


class FrameServer:
    """Read-only actual Panel frames, compatible with emulator.record."""

    def __init__(self, model: Model) -> None:
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if self.path != "/frame.png":
                    self.send_error(404)
                    return
                try:
                    frame = model.frame()
                except (RuntimeError, OSError, ValueError):
                    self.send_error(503, "The original-OS panel frame is not yet available")
                    return
                if not frame:
                    self.send_error(503, "The original-OS panel has not booted yet")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(frame)))
                self.end_headers()
                self.wfile.write(frame)

            def log_message(self, _format: str, *args: object) -> None:
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=10)


class PhysicalUSB:
    """Use one existing Panel RSP; qtest writes are restricted to USB host inputs."""

    def __init__(self, rsp: BootRSP, qtest_port: int) -> None:
        self.rsp = rsp
        self.qtest_port = qtest_port
        self.inputs: list[dict[str, object]] = []

    def qtest(self, command: str) -> str:
        with socket.create_connection(("127.0.0.1", self.qtest_port), timeout=10) as peer:
            peer.sendall((command + "\n").encode())
            with peer.makefile("rb") as stream:
                response = stream.readline().decode().strip()
        if not response.startswith("OK"):
            raise RuntimeError("Physical USB input rejected: " + response)
        return response

    def cable(self, connected: bool) -> None:
        level = int(connected)
        # Device-mode ID pad, then VBUS/PHY cable detection. These are the
        # same modeled physical inputs used by the original HID transport.
        commands = ["set_irq_in /machine/soc/pinctrl pin 60 1"]
        if connected:
            commands.extend(
                [
                    f"set_irq_in /machine/soc/power vbus-present 0 {level}",
                    f"set_irq_in /machine/soc/usbphy host-connected 0 {level}",
                ]
            )
        else:
            commands.extend(
                [
                    f"set_irq_in /machine/soc/usbphy host-connected 0 {level}",
                    f"set_irq_in /machine/soc/power vbus-present 0 {level}",
                ]
            )
        for command in commands:
            self.inputs.append({"command": command, "response": self.qtest(command)})

    def staging_read(self, address: int, count: int) -> bytes:
        if not (address >= 0x78000 and address + count <= 0x80000):
            raise ValueError("Read outside the physical USB host staging window")
        if not count:
            return b""
        value = bytes.fromhex(self.qtest(f"read {address:#x} {count:#x}").split("0x", 1)[1])
        if len(value) != count:
            raise RuntimeError("Physical USB staging read length mismatch")
        return value

    def write(self, address: int, data: bytes) -> None:
        if not (
            (address >= 0x78000 and address + len(data) <= 0x80000)
            or (address >= 0x80080800 and address + len(data) <= 0x8008081C)
        ):
            raise ValueError("Write is not a physical USB host transfer")
        if data:
            self.qtest(f"write {address:#x} {len(data):#x} 0x{data.hex()}")

    def command(self, body: str) -> str:
        if body.startswith(("M", "X", "P", "G", "Z0")):
            raise ValueError("The USB host cannot patch guest code, registers or memory")
        return self.rsp.command(body)

    def bp(self, address: int, enabled: bool = True) -> None:
        self.rsp.bp(address, enabled)

    def read(self, address: int, count: int) -> bytes:
        return self.rsp.read(address, count)

    def reg(self, number: int) -> int:
        return self.rsp.reg(number)

    def registers(self) -> dict[str, str]:
        return self.rsp.registers()

    def run(self, seconds: float) -> RunStop:
        return self.rsp.run(seconds)


class ControllerHost(Host):
    def __init__(self, physical: PhysicalUSB, out: Path) -> None:
        super().__init__(physical, out)
        self.physical = physical
        self.compact = True

    def read(self, address: int, count: int) -> bytes:
        if address >= 0x78000 and address + count <= 0x80000:
            return self.physical.staging_read(address, count)
        return super().read(address, count)


def enter_storage(model: Model, out: Path, workspace: str, enter_key: str = "f1") -> ControllerHost:
    """Ordinary Catalog selection and key entry, followed by a physical cable."""
    qtest_port = port()
    model.boot(qtest_port=qtest_port)
    revision = parse_runtime(model.config.runtime.read_bytes())["firmware_revision"]
    panel = model.panel
    assert panel is not None and panel.rsp is not None
    physical = PhysicalUSB(panel.rsp, qtest_port)
    physical.cable(False)
    panel.action({"kind": "key", "key": "esc"})
    panel.action({"kind": "button", "name": "apps"})
    for _ in range(100):
        panel.rsp.wait_running(0.001)
        snapshot = CatalogObserver.read_catalog(panel.rsp, include_ui=True, revision=revision)
        if not snapshot["ui"]["is_apps_catalog"]:
            # The ordinary Apps key is asynchronous. Do not interpret another
            # view's widget as a Catalog selection while its event is pending.
            panel.rsp.run(0.1)
            panel.rsp.send("c")
            continue
        panel.rsp.send("c")
        if snapshot["ui"]["selected_name"] == workspace:
            break
        panel.action({"kind": "key", "key": "down"})
    else:
        raise RuntimeError(f"Workspace is not selectable in the original Catalog: {workspace}")
    (out / "catalog.json").write_text(json.dumps(snapshot, indent=2) + "\n")
    # The original Catalog labels F6 as START. Enter can leave a selected
    # installed workspace in the Catalog without invoking its native entry.
    panel.action({"kind": "key", "key": "f6"})
    panel.rsp.wait_running(0.001)
    start_ticks = panel.rsp.word(0x1BD30)
    startup_deadline = time.monotonic() + 30
    while (panel.rsp.word(0x1BD30) - start_ticks) & 0xFFFFFFFF < 300:
        if time.monotonic() > startup_deadline:
            raise RuntimeError("Original App did not advance through its startup interval")
        panel.rsp.run(0.1)
    (out / "app-start-clock.json").write_text(
        json.dumps({"before_ticks_10ms": start_ticks, "after_ticks_10ms": panel.rsp.word(0x1BD30)})
        + "\n"
    )
    (out / "app-start.png").write_bytes(panel.screenshot(force=True))
    panel.action({"kind": "key", "key": enter_key})
    (out / "usb-entry.png").write_bytes(panel.screenshot(force=True))
    panel.rsp.wait_running(0.001)
    host = ControllerHost(physical, out)
    (out / "usb-entry-clock.json").write_text(
        json.dumps(
            {
                "unix_ns": time.time_ns(),
                "original_ticks_10ms": host.word(0x1BD30),
                "original_counter": host.word(0x8001C0C0),
            }
        )
        + "\n"
    )
    physical.cable(True)
    deadline = time.monotonic() + 20
    while not (host.word(0x80080140) & 1 and host.word(0x80080148) & 1 and host.word(0x80080158)):
        if time.monotonic() > deadline:
            raise RuntimeError(
                "Original OS did not start the USB controller; inspect usb-entry.png"
            )
        host.run(0.1)
    host.enumerate()
    configuration = bytes.fromhex(str(host.log["configuration_descriptor_hex"]))
    interfaces = []
    offset = 0
    while offset < len(configuration):
        length = configuration[offset]
        if length < 2 or offset + length > len(configuration):
            raise RuntimeError("Original USB configuration descriptor is malformed")
        if configuration[offset + 1] == 4:
            interfaces.append(configuration[offset + 5 : offset + 8])
        offset += length
    if interfaces != [b"\x08\x06\x50"]:
        raise RuntimeError("The selected App did not expose the single exchange MSC interface")
    return host


def wait_for_hid(host: ControllerHost, seconds: float = 20) -> None:
    deadline = time.monotonic() + seconds
    while host.word(0x1ABCC) != 0x44AC:
        if time.monotonic() > deadline:
            raise RuntimeError("Exchange callbacks are still active; no saved checkpoint promoted")
        host.run(0.1)
    host.run(0.1)


def verify_hid(host: ControllerHost, out: Path) -> dict[str, object]:
    """Enumerate and handshake through the restored original HID controller."""
    out.mkdir(parents=True, exist_ok=False)
    host.physical.cable(True)
    deadline = time.monotonic() + 20
    while not host.word(0x80080158) or not host.word(0x1ABD0):
        if time.monotonic() > deadline:
            raise RuntimeError("The original HID controller did not initialize after reconnection")
        host.run(0.1)
    hid = HidHost(host.physical, out)
    hid.physical_staging_read = host.physical.staging_read
    hid.compact = True
    try:
        hid.enumerate_hid()
        hid.handshake()
        return hid.log
    finally:
        # Preserve incomplete SETUP/DMA evidence as well as successful reports.
        hid.save(force=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--host-root", type=Path, required=True)
    parser.add_argument("--workspace", default="Aspex Files")
    parser.add_argument("--payload", type=Path, action="append", default=[])
    parser.add_argument(
        "--mode", choices=("copy", "acceptance", "interrupt", "repair"), default="copy"
    )
    parser.add_argument(
        "--record", type=Path, help="save continuous actual frames in a new directory"
    )
    parser.add_argument("--record-fps", type=float, default=5)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    config = ModelConfig.load(args.model)
    # Each run has its own writable configuration and NAND checkpoint. The
    # input model configuration/seed remains an independently reusable source.
    config.path = out / "model.json"
    config.sessions = out / "sessions"
    config.save()
    model = Model(config)
    payloads: dict[str, Path] = {}
    for path in args.payload:
        path = path.resolve(strict=True)
        if path.name in payloads:
            raise ValueError("Duplicate payload basename: " + path.name)
        payloads[path.name] = path
    report: dict[str, object] = {
        "schema": "aspex.linux-usb-run.v1",
        "physical_device": False,
        "workspace": args.workspace,
        "mode": args.mode,
        "input_model": str(args.model.resolve()),
        "calculator_input_sha256": {
            name: digest(getattr(config, name))
            for name in ("binary", "binary_receipt", "firmware", "seed", "runtime")
        },
        "runner_source_sha256": {
            name: digest(Path(__file__).resolve().parents[1] / name)
            for name in (
                "emulator/linux_usb.py",
                "emulator/linux_storage.py",
                "emulator/usbip.py",
                "emulator/ui.py",
                "emulator/prepare_linux_host.py",
                "aspex_manager/model.py",
                "tools/usb_updater.py",
                "tools/model_protocol.py",
            )
        },
        "payload_sha256": {
            name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in payloads.items()
        },
    }
    host: ControllerHost | None = None
    frames = FrameServer(model)
    report["frame_url"] = frames.url
    print(json.dumps({"frame_url": frames.url, "output": str(out)}), flush=True)
    recorder = None
    if args.record:
        recorder = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "emulator.record",
                "--manager",
                frames.url,
                "--out",
                str(args.record.resolve()),
                "--seconds",
                "3600",
                "--fps",
                str(args.record_fps),
            ]
        )
    try:
        host = enter_storage(model, out, args.workspace)
        device = host.control(bytes.fromhex("8006000100001200"))
        configuration = bytes.fromhex(str(host.log["configuration_descriptor_hex"]))
        report["linux"] = accept(
            host,
            device,
            configuration,
            out / "linux",
            payloads,
            args.host_root.resolve(strict=True),
            disconnect_during_write=(
                (lambda: host.physical.cable(False)) if args.mode == "interrupt" else None
            ),
            disconnect_after_eject=lambda: host.physical.cable(False),
            exercise=args.mode in ("acceptance", "interrupt"),
            repair=args.mode == "repair",
        )
        assert model.panel is not None
        if args.mode == "interrupt":
            host.rsp.run(0.5)
            (out / "unplug-confirmation.png").write_bytes(model.panel.screenshot(force=True))
            # Complete the ordinary force-stop before dismissing its result.
            # Files retains ownership until all original callbacks have ended.
            model.action({"kind": "key", "key": "f6"})
            host.physical.rsp.wait_running(0.001)
            host.rsp.run(0.5)
            if host.word(0x1ABCC) != 0x44AC:
                # If the App had not observed the connection edge, the first
                # F6 opens its confirmation. A second F6 confirms it; an
                # already forced stop ignores that key while callbacks drain.
                (out / "stop-confirmation.png").write_bytes(model.panel.screenshot(force=True))
                model.action({"kind": "key", "key": "f6"})
                host.physical.rsp.wait_running(0.001)
            wait_for_hid(host)
            (out / "forced-stop-result.png").write_bytes(model.panel.screenshot(force=True))
            model.action({"kind": "key", "key": "f6"})
            host.physical.rsp.wait_running(0.001)
        wait_for_hid(host)
        report["returned_platform"] = hex(host.word(0x1ABCC))
        host.rsp.run(0.1)
        (out / "returned-app.png").write_bytes(model.panel.screenshot(force=True))
        # Return to the original foreground event loop before asking its HID
        # application protocol to answer. A native App's raw key wait owns
        # that foreground thread until its ordinary F6 exit.
        model.action({"kind": "key", "key": "f6"})
        (out / "returned-stock.png").write_bytes(model.panel.screenshot(force=True))
        host.physical.rsp.wait_running(0.001)
        report["hid"] = verify_hid(host, out / "restored-hid")
        report["physical_inputs"] = host.physical.inputs
        host.physical.cable(False)
        report["saved"] = model.save_and_stop()
        report["status"] = "completed"
        return 0
    except Exception as error:
        report["status"] = "failed"
        report["error"] = repr(error)
        if model.panel is not None:
            try:
                (out / "failed-app.png").write_bytes(model.panel.screenshot(force=True))
            except (RuntimeError, OSError, ValueError) as snapshot_error:
                report["failed_frame_error"] = repr(snapshot_error)
        if host is not None:
            # The Linux helper has released its sole RSP ownership here.
            # Preserve a read-only failure snapshot before closing the model.
            try:
                report["failed_controller"] = {
                    hex(address): hex(host.word(address))
                    for address in (
                        0x80080140,
                        0x80080144,
                        0x80080148,
                        0x80080158,
                        0x80080184,
                        0x800801AC,
                        0x800801B0,
                        0x800801B8,
                        0x800801BC,
                        0x800801C0,
                        0x800801CC,
                        0x800801D0,
                    )
                }
                report["failed_registers"] = host.rsp.registers()
                stack = host.rsp.reg(13)
                report["failed_stack"] = {"sp": hex(stack), "hex": host.read(stack, 256).hex()}
                report["failed_lifecycle"] = {
                    hex(address): host.read(address, length).hex()
                    for address, length in (
                        (0x1ABC0, 32),
                        (0x11488, 84),
                        (0x1150C, 40),
                        (0x34250, 0x238),
                        (0x1AFE0, 160),
                        (0x1BD30, 4),
                        (0x8001C0C0, 4),
                        (0x800440B0, 4),
                        (0x1FD48, 64),
                        (0x1A41C, 64),
                        (0x22050, 64),
                        (0x22024, 64),
                        (0x1FF44, 64),
                        (0xA3C4, 160),
                    )
                }
            except (OSError, RuntimeError, ValueError) as snapshot_error:
                report["failure_snapshot_error"] = repr(snapshot_error)
        raise
    finally:
        if host is not None:
            report["physical_inputs"] = host.physical.inputs
        if recorder is not None:
            if recorder.poll() is None:
                recorder.send_signal(signal.SIGINT)
            try:
                report["recording_exit_status"] = recorder.wait(timeout=15)
            except subprocess.TimeoutExpired:
                recorder.kill()
                report["recording_exit_status"] = recorder.wait(timeout=5)
                report["recording_error"] = "Recorder did not finish after SIGINT"
            report["recording_path"] = str(args.record.resolve())
        frames.close()
        model.close()
        (out / "run.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    raise SystemExit(main())
