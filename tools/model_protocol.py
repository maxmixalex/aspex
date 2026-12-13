"""QMP/RSP transport reused from the Aspex original-OS EmuGII runner."""

from __future__ import annotations

import json
import socket
import struct
import time
import xml.etree.ElementTree as ET
from typing import Protocol, TypedDict

from tools.json_data import decode_object


class RunStop(TypedDict):
    reason: str
    timeout: bool


class ProcessStatus(Protocol):
    def poll(self) -> int | None: ...


class RSPProtocol(Protocol):
    """Operations used by the virtual USB host; no model implementation is required."""

    def command(self, body: str) -> str: ...
    def write(self, address: int, data: bytes) -> None: ...
    def reg(self, num: int) -> int: ...
    def registers(self) -> dict[str, str]: ...
    def run(self, seconds: float) -> RunStop: ...


class QMP:
    def __init__(self, port: int, proc: ProcessStatus) -> None:
        self.socket = socket.socket(socket.AF_INET)
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        deadline = time.monotonic() + 10
        while True:
            try:
                self.socket.connect(("127.0.0.1", port))
                break
            except (FileNotFoundError, ConnectionRefusedError) as error:
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError(
                        "Emulator exited or QMP did not start; inspect stderr.log"
                    ) from error
                time.sleep(0.05)
        self.socket.settimeout(10)
        self.file = self.socket.makefile("rwb", buffering=8192)
        self.greeting = decode_object(self.file.readline(), "QMP greeting")
        self.events: list[dict[str, object]] = []
        self.shutdown_fragment: bytes | None = None
        self.command("qmp_capabilities")

    def command(self, name: str, **arguments: object) -> object:
        request: dict[str, object] = {"execute": name}
        if arguments:
            request["arguments"] = arguments
        self.file.write((json.dumps(request) + "\n").encode())
        self.file.flush()
        while True:
            try:
                raw = self.file.readline()
            except (ConnectionResetError, BrokenPipeError):
                if name == "quit":
                    return None
                raise
            if not raw:
                if name == "quit":
                    return None
                raise RuntimeError("QMP disconnected")
            if name == "quit" and not raw.endswith(b"\n"):
                # readline returns an unterminated final fragment only at EOF.
                # QEMU may close during SHUTDOWN emission after saving NAND.
                # Keep those bytes as evidence; callers still require exit 0.
                self.shutdown_fragment = raw
                return None
            reply = decode_object(raw, "QMP reply")
            if "event" in reply:
                self.events.append(reply)
                continue
            if "error" in reply:
                raise RuntimeError(f"QMP {name}: {reply['error']}")
            return reply.get("return")


def port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def arm_core_prefix(xml: str) -> bool:
    """The negotiated core XML must bind the first 64 g-packet bytes to r0..r15."""
    if not xml.startswith("l"):
        return False
    try:
        registers = list(ET.fromstring(xml[1:]).iter("reg"))
        number = 0
        for index, register in enumerate(registers[:16]):
            number = int(register.get("regnum", str(number)))
            names = {f"r{index}"}
            if index >= 13:
                names.add(("sp", "lr", "pc")[index - 13])
            if (
                number != index
                or register.get("bitsize") != "32"
                or register.get("name") not in names
            ):
                return False
            number += 1
        return len(registers) >= 16
    except (ET.ParseError, ValueError):
        return False


class RSP:
    def __init__(self, port: int) -> None:
        self.s = socket.create_connection(("127.0.0.1", port))
        self.s.settimeout(10)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.receive_buffer = bytearray()
        self.no_ack = False
        self.command("qSupported:multiprocess+;xmlRegisters=arm")
        self.target_xml = self.command("qXfer:features:read:target.xml:0,fff")
        self._bulk_core = arm_core_prefix(self.command("qXfer:features:read:arm-core.xml:0,fff"))
        if self.command("QStartNoAckMode") == "OK":
            self.no_ack = True
        parts = []
        off = 0
        while True:
            block = self.command(f"qXfer:features:read:system-registers.xml:{off:x},fff")
            if not block:
                break
            parts.append(block[1:])
            off += len(block) - 1
            if block[0] == "l":
                break
        self.system_xml = "".join(parts)
        self.system_fields: list[tuple[str, int]] = []
        if self.system_xml:
            for elem in ET.fromstring(self.system_xml).iter("reg"):
                if any(
                    n in elem.get("name", "").upper()
                    for n in ("SCTLR", "DACR", "TTBR", "FSR", "FAR", "VBAR", "FCSE")
                ):
                    name, regnum = elem.get("name"), elem.get("regnum")
                    if name is None or regnum is None:
                        raise ValueError("system register descriptor lacks name or number")
                    self.system_fields.append((name, int(regnum)))

    def send(self, body: str) -> None:
        data = body.encode()
        self.s.sendall(b"$" + data + b"#" + f"{sum(data) % 256:02x}".encode())

    def receive(self, timeout: float = 10) -> str:
        self.s.settimeout(timeout)
        # Preserve exact RSP packets while avoiding one host syscall per hex
        # character during full-image USB readback. This changes no guest state.
        while True:
            start = self.receive_buffer.find(b"$")
            if start >= 0:
                if start:
                    del self.receive_buffer[:start]
                end = self.receive_buffer.find(b"#", 1)
                if end >= 0 and len(self.receive_buffer) >= end + 3:
                    body = bytes(self.receive_buffer[1:end])
                    checksum = bytes(self.receive_buffer[end + 1 : end + 3])
                    del self.receive_buffer[: end + 3]
                    break
            part = self.s.recv(65536)
            if not part:
                raise RuntimeError("RSP closed")
            self.receive_buffer.extend(part)
        if int(checksum, 16) != sum(body) % 256:
            raise RuntimeError("RSP checksum mismatch")
        if not self.no_ack:
            self.s.sendall(b"+")
        return body.decode()

    def command(self, body: str) -> str:
        self.send(body)
        return self.receive()

    def putreg(self, num: int, value: int) -> None:
        response = self.command(f"P{num:x}=" + struct.pack("<I", value).hex())
        if response != "OK":
            raise RuntimeError(f"register write failed {num}: {response}")

    def reg(self, num: int) -> int:
        response = self.command(f"p{num:x}")
        if len(response) != 8:
            raise RuntimeError(f"register read failed {num}: {response}")
        return int.from_bytes(bytes.fromhex(response), "little")

    def core_registers(self) -> dict[str, int]:
        if self._bulk_core:
            reply = self.command("g")
            try:
                values = struct.unpack("<16I", bytes.fromhex(reply[:128]))
            except (ValueError, struct.error):
                # Unsupported/unavailable bulk replies retain the original reads.
                self._bulk_core = False
            else:
                # FPA/VFP layouts after r15 vary with negotiated XML. Keep the
                # established explicit CPSR register number instead of guessing.
                return {**{f"r{i}": value for i, value in enumerate(values)}, "cpsr": self.reg(25)}
        return {**{f"r{i}": self.reg(i) for i in range(16)}, "cpsr": self.reg(25)}

    def registers(self) -> dict[str, str]:
        return {name: hex(value) for name, value in self.core_registers().items()}

    def system_registers(self) -> dict[str, str]:
        return {name: self.command(f"p{number:x}") for name, number in self.system_fields}

    def write(self, address: int, data: bytes) -> None:
        for off in range(0, len(data), 1024):
            chunk = data[off : off + 1024]
            ret = self.command(f"M{address + off:x},{len(chunk):x}:" + chunk.hex())
            if ret != "OK":
                raise RuntimeError(f"memory write failed at {address + off:#x}: {ret}")

    def run(self, seconds: float) -> RunStop:
        self.send("c")
        return self.wait_running(seconds)

    def wait_running(self, seconds: float) -> RunStop:
        try:
            return {"reason": self.receive(seconds), "timeout": False}
        except TimeoutError:
            self.s.sendall(b"\x03")
            return {"reason": self.receive(5), "timeout": True}
