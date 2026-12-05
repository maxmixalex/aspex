#!/usr/bin/env python3
"""QMP/RSP transport reused from the Aspex original-OS EmuGII runner."""

import json
import socket
import struct
import time
import xml.etree.ElementTree as ET


class QMP:
    def __init__(self, port, proc):
        self.socket = socket.socket(socket.AF_INET)
        self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        deadline = time.monotonic() + 10
        while True:
            try:
                self.socket.connect(("127.0.0.1", port))
                break
            except (FileNotFoundError, ConnectionRefusedError):
                if proc.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("Emulator exited or QMP did not start; inspect stderr.log")
                time.sleep(0.05)
        self.socket.settimeout(10)
        self.file = self.socket.makefile("rwb", buffering=0)
        self.greeting = json.loads(self.file.readline())
        self.events = []
        self.command("qmp_capabilities")

    def command(self, name, **arguments):
        request = {"execute": name}
        if arguments:
            request["arguments"] = arguments
        self.file.write((json.dumps(request) + "\n").encode())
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
            reply = json.loads(raw)
            if "event" in reply:
                self.events.append(reply)
                continue
            if "error" in reply:
                raise RuntimeError(f"QMP {name}: {reply['error']}")
            return reply.get("return")


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class RSP:
    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port))
        self.s.settimeout(10)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.receive_buffer = bytearray()
        self.no_ack = False
        self.command("qSupported:multiprocess+;xmlRegisters=arm")
        self.target_xml = self.command("qXfer:features:read:target.xml:0,fff")
        self.command("qXfer:features:read:arm-core.xml:0,fff")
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
        self.system_fields = []
        if self.system_xml:
            for elem in ET.fromstring(self.system_xml).iter("reg"):
                if any(
                    n in elem.get("name", "").upper()
                    for n in ("SCTLR", "DACR", "TTBR", "FSR", "FAR", "VBAR", "FCSE")
                ):
                    self.system_fields.append((elem.get("name"), int(elem.get("regnum"))))

    def send(self, body):
        data = body.encode()
        self.s.sendall(b"$" + data + b"#" + f"{sum(data) % 256:02x}".encode())

    def receive(self, timeout=10):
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

    def command(self, body):
        self.send(body)
        return self.receive()

    def putreg(self, num, value):
        response = self.command(f"P{num:x}=" + struct.pack("<I", value).hex())
        if response != "OK":
            raise RuntimeError(f"register write failed {num}: {response}")

    def reg(self, num):
        response = self.command(f"p{num:x}")
        if len(response) != 8:
            raise RuntimeError(f"register read failed {num}: {response}")
        return int.from_bytes(bytes.fromhex(response), "little")

    def registers(self):
        return {**{f"r{i}": hex(self.reg(i)) for i in range(16)}, "cpsr": hex(self.reg(25))}

    def system_registers(self):
        return {name: self.command(f"p{number:x}") for name, number in self.system_fields}

    def write(self, address, data):
        for off in range(0, len(data), 1024):
            chunk = data[off : off + 1024]
            ret = self.command(f"M{address + off:x},{len(chunk):x}:" + chunk.hex())
            if ret != "OK":
                raise RuntimeError(f"memory write failed at {address + off:#x}: {ret}")

    def run(self, seconds):
        self.send("c")
        return self.wait_running(seconds)

    def wait_running(self, seconds):
        try:
            return {"reason": self.receive(seconds), "timeout": False}
        except socket.timeout:
            self.s.sendall(b"\x03")
            return {"reason": self.receive(5), "timeout": True}
