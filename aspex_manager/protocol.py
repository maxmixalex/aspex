"""Original-OS HID framing shared by physical and model transports.

The calculator receives 64-byte report ID 1 output reports through SET_REPORT
on endpoint zero. It has no interrupt-OUT endpoint. USB transfer completion
and Program source readback do not prove that a Program was run or saved.
"""

from __future__ import annotations

import hashlib
import re
import struct
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Protocol

REPORT_BYTES = 64
PAYLOAD_BYTES = 62
DONE = b"\x01\xff\x00"


class ProtocolError(RuntimeError):
    """A complete original-OS reply could not be validated."""


class ReportTransport(Protocol):
    def send_report(self, data: bytes) -> None: ...

    def read_report(self, timeout: float = 4) -> bytes: ...

    def close(self) -> None: ...


class ProgramTransport(Protocol):
    def put_program(self, name: str, source: str) -> list[bytes]: ...

    def get_program(self, name: str) -> bytes: ...


def program_name(name: str) -> str:
    if not re.fullmatch(r"[A-Z][A-Z0-9]{0,7}", name):
        raise ValueError("Use 1–8 uppercase letters or digits, beginning with a letter")
    return name


def reports(message: bytes) -> Iterator[bytes]:
    if not message:
        raise ValueError("An empty USB message has no completion boundary")
    for index, offset in enumerate(range(0, len(message), PAYLOAD_BYTES)):
        sequence = 0 if index == 0 else 1 + (index - 1) % 254
        yield bytes((1, sequence)) + message[offset : offset + PAYLOAD_BYTES].ljust(
            PAYLOAD_BYTES, b"\0"
        )


def validate_report(report: bytes) -> None:
    if len(report) != REPORT_BYTES or report[0] != 1:
        raise ProtocolError("Expected a complete 64-byte HID report with ID 1")


def messages(
    response: Iterable[bytes], opcode: int = 0xF7, *, directory: bool = False
) -> Iterator[bytes]:
    """Read length-delimited replies without treating report padding as data.

    In the real Rev 17818 capture an initial F7 reply uses sequence 0xff;
    continuation reports start at 1. Directory replies can contain many
    independent F7 objects, each starting in a new report.
    """
    pending = bytearray()
    needed = 0
    continuation = 1
    directory_ended = False
    for report in response:
        validate_report(report)
        if report.startswith(DONE):
            if pending:
                raise ProtocolError("Command ended before the complete object arrived")
            continue
        data = report[2:]
        if not pending:
            if report[:3] == b"\x01\xff\xff":
                continue
            # F9 ends its list with an unframed 0xf9 marker. Remaining
            # report bytes are stock buffer residue, not another object.
            # Accept this marker only in a directory request, never in F8.
            if directory and report[:12] == b"\x01\xff\xf9" + b"\0" * 9:
                if directory_ended:
                    raise ProtocolError("Duplicate directory completion marker")
                directory_ended = True
                continue
            if directory_ended:
                raise ProtocolError("Object arrived after directory completion")
            if data[:2] != bytes((opcode, 1)):
                raise ProtocolError("Unexpected object header or orphan continuation")
            needed = 6 + int.from_bytes(data[2:6], "big")
            if needed < 6 or needed > 0x7FFFFFFF:
                raise ProtocolError("Reply length exceeds the original signed byte count")
            continuation = 1
        else:
            if report[1] != continuation:
                raise ProtocolError("Missing or out-of-order object continuation")
            continuation = 1 + continuation % 254
        pending.extend(data[: needed - len(pending)])
        if len(pending) == needed:
            yield bytes(pending)
            pending.clear()
    if pending:
        raise ProtocolError("Incomplete object response")
    if directory and not directory_ended:
        raise ProtocolError("Missing original directory completion marker")


@dataclass(frozen=True)
class StockObject:
    """One opaque stock object with a parsed identity and exact original bytes."""

    kind: int
    index: int
    name: str
    message: bytes

    @property
    def key(self) -> str:
        encoded_name = self.name.encode("utf-16le").hex()
        return f"{self.kind:02x}-{self.index:02x}-{encoded_name}"

    @property
    def payload(self) -> bytes:
        return self.message[10 + self.message[7] :]

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.message).hexdigest()

    @property
    def source(self) -> str:
        if self.kind != 6:
            raise ValueError("This object is not a Program")
        try:
            return self.payload.decode("utf-16le")
        except UnicodeDecodeError as error:
            raise ProtocolError("Program source is not complete UTF-16") from error

    @property
    def request(self) -> bytes:
        body = self.message[6:9] + b"\0" + self.message[10 : 10 + self.message[7]]
        return b"\xf8\x01" + struct.pack(">I", len(body)) + body

    def equivalent(self, other: StockObject) -> bool:
        """Compare content, excluding the stock sender's uninitialized byte 9.

        Rev 19148's App sender leaves byte 9 as allocator residue. The
        receiver ignores it. Keep the original message for evidence, but do
        not mistake that byte for a flag or a changed workspace.
        """
        return self.key == other.key and self.payload == other.payload

    @classmethod
    def parse(cls, message: bytes) -> StockObject:
        if len(message) < 10 or message[:2] != b"\xf7\x01":
            raise ProtocolError("Expected a stock F7 object")
        if int.from_bytes(message[2:6], "big") != len(message) - 6:
            raise ProtocolError("Object length does not match the framing")
        name_bytes = message[7]
        if name_bytes % 2 or 10 + name_bytes > len(message):
            raise ProtocolError("Invalid UTF-16 object name extent")
        try:
            name = message[10 : 10 + name_bytes].decode("utf-16le")
        except UnicodeDecodeError as error:
            raise ProtocolError("Invalid UTF-16 object name") from error
        return cls(message[6], message[8], name, message)


@dataclass(frozen=True)
class AppSections:
    """The stock type-2 App body, Note and associated Program, without conversion."""

    body: bytes
    note: bytes
    program: bytes

    @classmethod
    def parse(cls, message: bytes) -> AppSections:
        item = StockObject.parse(message)
        if item.kind != 2:
            raise ProtocolError("This object is not an App workspace")
        payload = item.payload
        cursor = 0
        sections = []
        for _ in range(3):
            if len(payload) - cursor < 4:
                raise ProtocolError("Missing App section length")
            size = int.from_bytes(payload[cursor : cursor + 4], "big")
            cursor += 4
            if size > len(payload) - cursor:
                raise ProtocolError("App section exceeds the original object extent")
            sections.append(payload[cursor : cursor + size])
            cursor += size
        if cursor != len(payload):
            raise ProtocolError("Trailing data after the App sections")
        try:
            sections[1].decode("utf-16le")
            sections[2].decode("utf-16le")
        except UnicodeDecodeError as error:
            raise ProtocolError("App Note or Program is not complete UTF-16") from error
        return cls(*sections)


def program_message(name: str, source: str) -> bytes:
    name_bytes = program_name(name).encode("utf-16le")
    data = source.encode("utf-16le")
    body = bytes((6, len(name_bytes), 0, 0x3C)) + name_bytes + data
    if len(body) > 0x7FFFFFFF:
        raise ValueError("Program source exceeds the original signed byte count")
    return b"\xf7\x01" + struct.pack(">I", len(body)) + body


class StockClient:
    def __init__(
        self,
        transport: ReportTransport,
        progress: Callable[[int, int], None] | None = None,
    ) -> None:
        self.transport = transport
        self.progress = progress

    def send_message(self, message: bytes, timeout: float = 120) -> list[bytes]:
        if timeout <= 0 or not timeout < float("inf"):
            raise ValueError("A finite positive command deadline is required")
        response = []
        deadline = time.monotonic() + timeout
        total = (len(message) + PAYLOAD_BYTES - 1) // PAYLOAD_BYTES
        for index, report in enumerate(reports(message), 1):
            self.transport.send_report(report)
            if self.progress:
                self.progress(index, total)
            if index < total:
                ack = self.transport.read_report(min(4, max(0.001, deadline - time.monotonic())))
                validate_report(ack)
                if ack[:3] != b"\x01\xff\xff":
                    raise ProtocolError("Unexpected continuation acknowledgement")
                response.append(ack)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("The original OS did not complete the USB command")
            report = self.transport.read_report(remaining)
            validate_report(report)
            response.append(report)
            if report.startswith(DONE):
                return response

    def handshake(self) -> None:
        self.send_message(b"\xfe\xaa")
        self.send_message(b"\xff")

    def identity(self) -> bytes:
        result = list(messages(self.send_message(b"\xfa"), 0xFA))
        if len(result) != 1:
            raise ProtocolError("Expected one original-OS identity reply")
        return result[0]

    def list_objects(self) -> list[StockObject]:
        objects = [
            StockObject.parse(data) for data in messages(self.send_message(b"\xf9"), directory=True)
        ]
        if len({item.key for item in objects}) != len(objects):
            raise ProtocolError("The original object directory contains duplicate identities")
        return objects

    def get_object(self, item: StockObject) -> StockObject:
        replies = list(messages(self.send_message(item.request)))
        if len(replies) != 1:
            raise ProtocolError("The original OS did not return exactly one requested object")
        received = StockObject.parse(replies[0])
        if received.key != item.key:
            raise ProtocolError("The original OS returned a different object")
        return received

    def put_program(self, name: str, source: str) -> list[bytes]:
        return self.send_message(program_message(name, source))

    def get_program(self, name: str) -> bytes:
        request = StockObject.parse(program_message(name, ""))
        return self.get_object(request).message

    def close(self) -> None:
        self.transport.close()


def upload_verified(client: ProgramTransport, name: str, source: str) -> str:
    """Transfer once, then verify exact source through the stock F8 command."""
    client.put_program(name, source)
    received = StockObject.parse(client.get_program(name))
    if received.name != name or received.payload != source.encode("utf-16le"):
        raise ProtocolError("Program readback differs; do not run the transferred Program")
    return hashlib.sha256(received.payload).hexdigest()
