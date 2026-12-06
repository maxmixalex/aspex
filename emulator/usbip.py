"""Forward a real host USB/IP stack to EmuGII's device-controller transfers.

This adapter interprets USB/IP framing, never SCSI or FAT. The host kernel
generates USB requests; the original ARM OS executes every device transfer.
USB/IP protocol: https://docs.kernel.org/usb/usbip_protocol.html
"""

from __future__ import annotations

import hashlib
import json
import socket
import struct
import time
from collections.abc import Callable
from pathlib import Path

from tools.usb_updater import EndpointStallError, Host

VERSION = 0x0111
BUS_ID = b"1-1"
DEVICE = struct.Struct("!256s32sIIIHHHBBBBBB")
REQUEST = struct.Struct("!IIIIIiiiii8s")
REPLY = struct.Struct("!IIIIIiiiii8x")


def receive(connection: socket.socket, size: int) -> bytes:
    parts = bytearray()
    while len(parts) < size:
        part = connection.recv(size - len(parts))
        if not part:
            raise EOFError("USB/IP peer disconnected")
        parts.extend(part)
    return bytes(parts)


class Server:
    """One synchronous USB device; the caller exclusively owns the model host."""

    def __init__(
        self,
        host: Host,
        device: bytes,
        configuration: bytes,
        log: Path,
        after_out: Callable[[int, bytes], None] | None = None,
    ) -> None:
        if len(device) != 18 or device[:2] != b"\x12\x01":
            raise ValueError("Expected the actual device descriptor")
        self.host = host
        self.device = device
        self.log = log
        self.after_out = after_out
        self.interfaces: list[bytes] = []
        self.packet_sizes: dict[int, int] = {}
        offset = 0
        while offset < len(configuration):
            length = configuration[offset]
            if length < 2 or length > len(configuration) - offset:
                raise ValueError("Invalid actual configuration descriptor")
            record = configuration[offset : offset + length]
            if record[1] == 4 and length >= 9 and record[3] == 0:
                self.interfaces.append(record[5:8] + b"\0")
            if record[1] == 5 and length >= 7:
                self.packet_sizes[record[2]] = int.from_bytes(record[4:6], "little") & 0x7FF
            offset += length
        if not self.interfaces:
            raise ValueError("The actual configuration has no interface")
        self.configuration_value = configuration[5]
        self.transfers = 0

    def description(self) -> bytes:
        descriptor = self.device
        return DEVICE.pack(
            b"/sys/devices/platform/aspex-emugii/usb1/1-1",
            BUS_ID,
            1,
            1,
            2,  # The existing model transfer interface uses full-speed endpoints.
            int.from_bytes(descriptor[8:10], "little"),
            int.from_bytes(descriptor[10:12], "little"),
            int.from_bytes(descriptor[12:14], "little"),
            *descriptor[4:7],
            self.configuration_value,
            descriptor[17],
            len(self.interfaces),
        )

    def bulk(self, endpoint: int, incoming: bool, requested: int, data: bytes) -> bytes:
        address = endpoint | (0x80 if incoming else 0)
        packet_size = self.packet_sizes.get(address, 0)
        if not packet_size:
            raise EndpointStallError("Endpoint absent from the actual device descriptor")
        completed = bytearray()
        offset = 0
        while offset < requested:
            self.host.wait_ready(endpoint, incoming, 20)
            descriptor = self.host.descriptor(endpoint, incoming)
            token = int.from_bytes(bytes.fromhex(descriptor["overlay"])[4:8], "little")
            capacity = (token >> 16) & 0x3FFF
            if incoming:
                if capacity > requested - offset:
                    raise RuntimeError("Host URB is smaller than the model's queued transfer")
                part = self.host.staged(endpoint, True)
                completed.extend(part)
                offset += len(part)
                self.host.run()
                if not part or len(part) % packet_size:
                    break
            else:
                if not capacity:
                    raise RuntimeError("Device queued an empty OUT transfer while data remains")
                part = data[offset : offset + capacity]
                self.host.staged(endpoint, False, part)
                if self.after_out is not None:
                    self.after_out(endpoint, part)
                offset += len(part)
                self.host.run()
        return bytes(completed) if incoming else data[:offset]

    def connection(self, connection: socket.socket) -> None:
        version, operation, status = struct.unpack("!HHI", receive(connection, 8))
        if version != VERSION or status:
            raise ValueError("Unsupported USB/IP handshake")
        if operation == 0x8005:
            connection.sendall(
                struct.pack("!HHII", VERSION, 5, 0, 1)
                + self.description()
                + b"".join(self.interfaces)
            )
            return
        if operation != 0x8003:
            raise ValueError("Unsupported USB/IP operation")
        bus_id = receive(connection, 32).split(b"\0", 1)[0]
        connection.sendall(struct.pack("!HHI", VERSION, 3, int(bus_id != BUS_ID)))
        if bus_id != BUS_ID:
            return
        connection.sendall(self.description())
        with self.log.open("a", encoding="utf-8") as log:
            while True:
                try:
                    packet = receive(connection, REQUEST.size)
                except EOFError:
                    return
                command, sequence, device_id, direction, endpoint, _, length, _, iso, _, setup = (
                    REQUEST.unpack(packet)
                )
                if command == 2:
                    # All prior synchronous requests have already completed.
                    connection.sendall(REPLY.pack(4, sequence, 0, 0, 0, -2, 0, 0, 0, 0))
                    continue
                if command != 1 or device_id != 0x10001 or direction not in (0, 1):
                    raise ValueError("Invalid USB/IP URB header")
                if not 0 <= length <= 16 * 1024 * 1024 or iso not in (-1, 0):
                    raise ValueError("Unsupported USB/IP length/isochronous request")
                data = receive(connection, length) if direction == 0 else b""
                started = time.monotonic()
                started_unix_ns = time.time_ns()
                transfer_status = 0
                result = b""
                failure: str | None = None
                try:
                    if endpoint == 0:
                        if data:
                            raise ValueError("Control OUT payloads require the HID host adapter")
                        result = self.host.control(setup)
                    else:
                        result = self.bulk(endpoint, bool(direction), length, data)
                    if len(result) > length:
                        raise RuntimeError("Device response exceeds the actual host URB")
                except EndpointStallError as error:
                    transfer_status, failure = -32, str(error)  # EPIPE
                except (OSError, RuntimeError, ValueError) as error:
                    transfer_status, failure = -5, str(error)  # EIO
                self.transfers += 1
                log.write(
                    json.dumps(
                        {
                            "sequence": sequence,
                            "started_unix_ns": started_unix_ns,
                            "completed_unix_ns": time.time_ns(),
                            "endpoint": endpoint,
                            "direction": direction,
                            "requested": length,
                            "actual": len(result),
                            "status": transfer_status,
                            "setup": setup.hex() if endpoint == 0 else None,
                            "out_hex": data.hex() if endpoint and len(data) <= 64 else None,
                            "in_hex": result.hex()
                            if endpoint and direction and len(result) <= 64
                            else None,
                            "sha256": hashlib.sha256(result).hexdigest(),
                            "failure": failure,
                            "seconds": time.monotonic() - started,
                        }
                    )
                    + "\n"
                )
                log.flush()
                connection.sendall(
                    REPLY.pack(3, sequence, 0, 0, 0, transfer_status, len(result), 0, 0, 0)
                )
                if direction and result:
                    connection.sendall(result)
