#!/usr/bin/env python3
"""Local interactive HP 39gII front panel backed by the real EmuGII display.

The seed is copied into a new session directory. Normal panel input is sent
through QMP; no guest-memory or register writes occur after the SB boot.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import FrameType
from typing import BinaryIO
from urllib.parse import urlsplit

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.input_keys import BUTTONS, LETTERS
from emulator.observer_transport import ObservedRSP
from firmware.sb_gate import inspect
from tools.json_data import bool_value, decode_object, int_value, object_value, str_value
from tools.model_checkpoint import digest, source_stream, stream_copy
from tools.model_install import dispatch_updater
from tools.model_protocol import QMP, port
from tools.run_resources import admit_run, atomic_json

KEYS = set("0123456789") | {
    "ret",
    "esc",
    "backspace",
    "delete",
    "up",
    "down",
    "left",
    "right",
    "home",
    "shift",
    "a",
    "dot",
    "comma",
    "minus",
    "kp_add",
    "asterisk",
    "slash",
    "bracket_left",
    "bracket_right",
    *[f"f{i}" for i in range(1, 7)],
}


class PanelArguments(argparse.Namespace):
    binary: Path
    candidate: Path
    seed: Path
    out: Path
    library_path: Path | None
    port: int
    boot_seconds: float
    hold_ms: int
    release_ms: int
    qtest_port: int = 0


class BootRSP(ObservedRSP):
    sealed = False
    writes = 0

    def send(self, body: str) -> None:
        if body.startswith(("M", "X", "P", "G")):
            if self.sealed:
                raise RuntimeError("Guest writes are disabled after boot")
            self.writes += 1
        return super().send(body)


class Panel:
    def __init__(self, args: PanelArguments) -> None:
        self.args = args
        self.out = args.out.resolve()
        self.out.mkdir(parents=True, exist_ok=False)
        self.process: subprocess.Popen[bytes] | None = None
        self.qmp: QMP | None = None
        self.rsp: BootRSP | None = None
        self.errors: BinaryIO | None = None
        self.qmp_lock = threading.Lock()
        self.action_lock = threading.Lock()
        self.frame = b""
        self.frame_time = 0.0
        self.width, self.height = 576, 1152
        self.closed = False
        self.nand = self.out / "nand-working.bin"
        self.actions: list[dict[str, object]] = []
        self.report: dict[str, object] = {
            "schema": "aspex.local-front-panel.v1",
            "physical_device_test": False,
            "seed_sha256": digest(args.seed),
            "candidate_sha256": digest(args.candidate),
            "binary_sha256": digest(args.binary),
            "input_model": "normal QMP front-panel mouse and key down/up",
            "boot_events": [],
            "actions": self.actions,
        }

    def save(self) -> None:
        atomic_json(self.out / "session.json", self.report)

    def boot(self) -> None:
        self.report["host_budget"] = admit_run(self.out)
        tcg_cache_mib = int(os.environ.get("ASPEX_MODEL_TCG_CACHE_MIB", "64"))
        if not 8 <= tcg_cache_mib <= 64:
            raise ValueError("ASPEX_MODEL_TCG_CACHE_MIB must be between 8 and 64")
        gate: dict[str, object] = {}
        sections = inspect(self.args.candidate.read_bytes(), gate)
        with source_stream(self.args.seed) as reader, self.nand.open("xb") as writer:
            size, raw_hash = stream_copy(reader, writer)
        self.report.update({"initial_nand_sha256": raw_hash, "nand_bytes": size})
        gp, qp = port(), port()
        cmd = [
            str(self.args.binary.resolve()),
            "-M",
            "stmp3770,boot-lcd-rs=1,boot-lcd-data=6",
            "-accel",
            f"tcg,tb-size={tcg_cache_mib}",
            "-S",
            "-display",
            "none",
            "-monitor",
            "none",
            "-serial",
            "file:" + str(self.out / "serial.log"),
            "-qmp",
            f"tcp:127.0.0.1:{qp},server=on,wait=off",
            "-gdb",
            f"tcp:127.0.0.1:{gp}",
            "-global",
            "stmp3770-gpmi.nand-profile=k9f1g08u0d-cs0",
            "-drive",
            f"file={self.nand},if=none,format=raw",
        ]
        if self.args.qtest_port:
            cmd.extend(
                [
                    "-qtest",
                    f"tcp:127.0.0.1:{self.args.qtest_port},server=on,wait=off",
                    "-qtest-log",
                    "/dev/null",
                ]
            )
        environment = os.environ.copy()
        if self.args.library_path:
            libraries = self.args.library_path.resolve()
            environment["LD_LIBRARY_PATH"] = str(libraries)
            loader = libraries / "ld-linux-x86-64.so.2"
            with self.args.binary.open("rb") as binary:
                is_elf = binary.read(4) == b"\x7fELF"
            if loader.is_file() and is_elf:
                # Use the matching bundled loader as well as bundled libc.
                cmd = [str(loader), "--library-path", str(libraries), *cmd]
                self.report["host_loader_sha256"] = digest(loader)
        self.report["qemu_command"] = cmd
        self.report["host_TCG_cache_MiB"] = tcg_cache_mib
        self.errors = (self.out / "stderr.log").open("wb")
        self.process = subprocess.Popen(
            cmd, env=environment, stdout=subprocess.DEVNULL, stderr=self.errors
        )
        self.report["owned_pid"] = self.process.pid
        self.qmp = QMP(qp, self.process)
        self.qmp.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.rsp = BootRSP(gp, self.out)
        if self.args.qtest_port:
            # Hold the USB device-mode ID pad before the original OTG timer
            # can classify a floating-low pad as a peer cable. Setting these
            # external inputs after SB boot is too late to establish a cold
            # disconnected device. The CPU remains stopped by QEMU -S here.
            from emulator.linux_usb import PhysicalUSB

            physical = PhysicalUSB(self.rsp, self.args.qtest_port)
            self.report["pre_boot_physical_usb_inputs"] = physical.inputs
            physical.cable(False)
        dispatch_updater(self.rsp, sections, gate, self.report)
        self.rsp.sealed = True
        self.report["post_boot_guest_write_guard"] = True
        self.report["SB_boot_guest_write_packets"] = self.rsp.writes
        self.rsp.run(self.args.boot_seconds)
        self.qmp.command("cont")
        self.report["ready"] = True
        self.screenshot(force=True)
        (self.out / "boot.png").write_bytes(self.frame)
        self.save()

    def alive(self) -> bool:
        return bool(self.process and self.process.poll() is None and not self.closed)

    def screenshot(self, force: bool = False) -> bytes:
        with self.qmp_lock:
            if not force and self.frame and time.monotonic() - self.frame_time < 0.12:
                return self.frame
            if not self.alive():
                if self.frame:
                    return self.frame
                raise RuntimeError("Emulator has stopped")
            ppm = self.out / "frame.ppm"
            if self.qmp is None:
                raise RuntimeError("Emulator QMP is not connected")
            self.qmp.command("screendump", filename=str(ppm))
            with Image.open(ppm) as im:
                self.width, self.height = im.size
                output = io.BytesIO()
                im.save(output, format="PNG")
            ppm.unlink(missing_ok=True)
            self.frame = output.getvalue()
            self.frame_time = time.monotonic()
            return self.frame

    def press(
        self, event: Callable[[bool], list[dict[str, object]]], record: dict[str, object]
    ) -> None:
        if not self.alive() or self.qmp is None:
            raise RuntimeError("Emulator has stopped")
        with self.qmp_lock:
            if not bool_value(object_value(self.qmp.command("query-status"))["running"]):
                self.qmp.command("cont")
            self.qmp.command("input-send-event", events=event(True))
        try:
            time.sleep(self.args.hold_ms / 1000)
        finally:
            with self.qmp_lock:
                if self.alive():
                    self.qmp.command("input-send-event", events=event(False))
        time.sleep(self.args.release_ms / 1000)
        self.actions.append(record)

    def key(self, name: str) -> None:
        if name not in KEYS:
            raise ValueError("Unsupported key")
        self.press(
            lambda down: [
                {"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": name}}}
            ],
            {"key": name},
        )

    def click(self, x: int, y: int) -> None:
        x, y = int(x), int(y)
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise ValueError("Click is outside the panel")

        def event(down: bool) -> list[dict[str, object]]:
            return [
                {
                    "type": "abs",
                    "data": {"axis": "x", "value": round(x * 32767 / (self.width - 1))},
                },
                {
                    "type": "abs",
                    "data": {"axis": "y", "value": round(y * 32767 / (self.height - 1))},
                },
                {"type": "btn", "data": {"button": "left", "down": down}},
            ]

        self.press(event, {"click": [x, y]})

    @staticmethod
    def text_actions(text: object) -> list[str]:
        if not isinstance(text, str) or not 1 <= len(text) <= 160:
            raise ValueError("Enter 1–160 command characters")
        punctuation = {
            "(": "bracket_left",
            ")": "bracket_right",
            ",": "comma",
            ".": "dot",
            "+": "kp_add",
            "-": "minus",
            "*": "asterisk",
            "/": "slash",
        }
        actions = []
        for ch in text:
            if ch in " \t":
                continue
            if ch.upper() in LETTERS:
                actions.extend(["key:a", LETTERS[ch.upper()]])
            elif ch in "0123456789":
                actions.append("key:" + ch)
            elif ch in punctuation:
                actions.append("key:" + punctuation[ch])
            else:
                raise ValueError(
                    "This input supports letters, digits, parentheses, commas and arithmetic operators"
                )
        return actions

    def action(self, request: dict[str, object]) -> dict[str, bool]:
        # Validate the entire command before sending its first physical key.
        kind = request.get("kind")
        actions = self.text_actions(request.get("text")) if kind == "text" else None
        with self.action_lock:
            if kind == "key":
                self.key(str_value(request.get("key")))
            elif kind == "click":
                self.click(int_value(request.get("x")), int_value(request.get("y")))
            elif kind == "button":
                name = str_value(request.get("name"))
                if name not in BUTTONS:
                    raise ValueError("Unknown panel button")
                self.click(*BUTTONS[name])
            elif kind == "text":
                assert actions is not None
                for action in actions:
                    category, name = action.split(":", 1)
                    self.key(name) if category == "key" else self.click(*BUTTONS[name])
                if request.get("enter"):
                    self.key("ret")
            else:
                raise ValueError("Unknown input action")
            self.save()
        return {"ok": True}

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        if self.process and self.process.poll() is None:
            try:
                with self.qmp_lock:
                    if self.qmp is not None:
                        self.qmp.command("quit")
                    else:
                        self.process.terminate()
                self.process.wait(timeout=5)
            except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
                # A malformed/truncated QMP reply may follow an accepted quit.
                # Preserve the transport error and still join the actual child;
                # a closed flag alone is not evidence of process cleanup.
                self.report["shutdown_errors"] = [repr(error)]
                self.process.terminate()
                try:
                    self.process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=5)
        if self.rsp:
            self.rsp.close()
            self.rsp.s.close()
        if self.qmp:
            self.qmp.file.close()
            self.qmp.socket.close()
        if self.errors:
            self.errors.close()
        if self.nand.exists():
            self.report["final_nand_sha256"] = digest(self.nand)
        self.report["seed_unchanged"] = digest(self.args.seed) == self.report["seed_sha256"]
        self.report["exit_code"] = self.process.returncode if self.process else None
        if sys.platform != "win32":
            try:
                import resource

                self.report["child_peak_RSS_KiB"] = resource.getrusage(
                    resource.RUSAGE_CHILDREN
                ).ru_maxrss
            except ImportError:
                pass
        self.report["closed"] = True
        self.save()


def make_server(panel: Panel, http_port: int) -> ThreadingHTTPServer:
    token = secrets.token_hex(24)
    document = (
        Path(__file__).with_suffix(".html").read_text().replace("__ASPEX_TOKEN__", token).encode()
    )

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def respond(self, status: int, data: bytes, mime: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            with suppress(BrokenPipeError, ConnectionResetError):
                self.wfile.write(data)

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            try:
                if path == "/":
                    self.respond(200, document, "text/html; charset=utf-8")
                elif path == "/screen.png":
                    self.respond(200, panel.screenshot(), "image/png")
                elif path == "/api/status":
                    self.respond(
                        200,
                        json.dumps(
                            {"running": panel.alive(), "width": panel.width, "height": panel.height}
                        ).encode(),
                    )
                else:
                    self.respond(404, b'{"error":"Not found"}')
            except (OSError, RuntimeError) as error:
                self.respond(503, json.dumps({"error": str(error)}).encode())

        def do_POST(self) -> None:
            if self.headers.get("X-Aspex-Token") != token:
                self.respond(403, b'{"error":"Invalid session"}')
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 4096:
                    raise ValueError("Invalid request size")
                request = decode_object(self.rfile.read(length))
                path = urlsplit(self.path).path
                if path == "/api/input":
                    result = panel.action(request)
                elif path == "/api/stop":
                    result = {"ok": True}
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                else:
                    self.respond(404, b'{"error":"Not found"}')
                    return
                self.respond(200, json.dumps(result).encode())
            except (ValueError, TypeError, OSError, RuntimeError) as error:
                self.respond(400, json.dumps({"error": str(error)}).encode())

    return ThreadingHTTPServer(("127.0.0.1", http_port), Handler)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "candidate", "seed"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--library-path", type=Path)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("aspex-session-" + datetime.now().strftime("%Y%m%d-%H%M%S")),
    )
    parser.add_argument(
        "--port", type=int, default=8765, help="Loopback HTTP port; 0 chooses a free port"
    )
    parser.add_argument("--boot-seconds", type=float, default=6)
    parser.add_argument("--hold-ms", type=int, default=200)
    parser.add_argument("--release-ms", type=int, default=100)
    args = parser.parse_args(namespace=PanelArguments())
    if (
        not 0 <= args.port <= 65535
        or not 50 <= args.hold_ms <= 1000
        or not 30 <= args.release_ms <= 1000
    ):
        parser.error("Invalid port or key timing")
    if not 1 <= args.boot_seconds <= 60:
        parser.error("boot-seconds must be 1..60")
    panel = server = None

    def stop_signal(signum: int, frame: FrameType | None) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_signal)
    try:
        panel = Panel(args)
        panel.boot()
        server = make_server(panel, args.port)
        address = f"http://127.0.0.1:{server.server_address[1]}/"
        panel.report["url"] = address
        panel.save()
        print(
            json.dumps(
                {"ready": True, "url": address, "session": str(panel.out)}, ensure_ascii=False
            ),
            flush=True,
        )
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        pass
    finally:
        if server:
            server.server_close()
        if panel:
            panel.close()


if __name__ == "__main__":
    main()
