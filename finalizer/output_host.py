"""Read fixed terminal evidence over the separate, read-only EP0 profile.

This module opens no device and accepts no RAM address or storage-write command.
The native adapter must first identify the exact 0x0300 feature collection.
These bytes are USB evidence, never a replacement for a model RSP receipt or
authorization to flash a physical calculator.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from finalizer.admission import Admission, validate_control_proof
from migration.msc_format import sync_directory
from migration.removal_protocol import Binding
from tools.json_data import decode_object, list_value, object_value, str_value
from tools.model_deploy_journal import JournalDirectory

MAGIC = 0x314F4641
FEATURE_BYTES = 1057


class Features(Protocol):
    def set_report(self, kind: int, ident: int, data: bytes, timeout_ms: int = 2000) -> int: ...

    def get_report(self, kind: int, ident: int, length: int, timeout_ms: int = 2000) -> bytes: ...


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class OutputSession:
    def __init__(self, transport: Features) -> None:
        self.transport = transport
        self.sequence = 0
        self.closed = False
        self.failed = False
        self.trace: list[dict[str, object]] = []

    def exchange(self, operation: int, selector: int = 0) -> bytes:
        if self.closed or self.failed:
            raise ValueError("The terminal output session is closed or failed; no retry")
        if operation not in (1, 2, 3) or selector not in ((0, 1) if operation == 2 else (0,)):
            raise ValueError("Only fixed INFO, report/proof reads and STOP are available")
        if self.sequence == 0xFFFFFFFF:
            raise ValueError("Terminal output sequence exhausted")
        self.sequence += 1
        header = struct.pack(
            "<7I",
            MAGIC,
            0x10000 | operation,
            self.sequence,
            selector,
            0,
            1024 if operation == 2 else 0,
            0,
        )
        command = b"\x01" + header + struct.pack("<I", zlib.crc32(header)) + bytes(1024)
        event: dict[str, object] = {"command_hex": command.hex()}
        self.trace.append(event)
        try:
            sent = self.transport.set_report(3, 1, command)
            event["command_bytes"] = sent
            if sent != FEATURE_BYTES:
                raise OSError("Short terminal feature command")
            response = self.transport.get_report(3, 2, FEATURE_BYTES)
            event["response_hex"] = response.hex()
            if len(response) != FEATURE_BYTES or response[0] != 2:
                raise ValueError("Wrong terminal response length or report ID")
            raw = response[1:]
            magic, op, seq, status, returned, length, checksum, header_crc = struct.unpack_from(
                "<8I", raw
            )
            if (magic, op, seq, returned) != (MAGIC, 0x10000 | operation, self.sequence, selector):
                raise ValueError("Terminal response identity differs")
            if header_crc != zlib.crc32(raw[:28]) or length > 1024:
                raise ValueError("Invalid terminal response header")
            payload = raw[32 : 32 + length]
            if checksum != zlib.crc32(payload) or any(raw[32 + length :]):
                raise ValueError("Invalid terminal response payload or padding")
            if status:
                signed = status if status < 0x80000000 else status - 0x100000000
                raise ValueError(f"Native terminal output rejected the request: {signed}")
            if length != {1: 192, 2: 1024, 3: 0}[operation]:
                raise ValueError("Unexpected fixed terminal evidence length")
            self.closed = operation == 3
            return payload
        except BaseException as error:
            event["error"] = repr(error)
            self.failed = True
            raise


def verify_info(data: bytes, admission: Admission) -> None:
    expected_stage = 9 if admission.control_proof is not None else 7
    if (
        len(data) != 192
        or data[:8] != b"AXFOUT01"
        or struct.unpack_from("<6I", data, 8)
        != (1, 192, admission.code["firmware_revision"], expected_stage, 1024, 1024)
        or data[32:48] != admission.ready_record.transaction
        or data[48:80].hex() != admission.sha256
        or data[80:112] != admission.ready_record.hashes[Binding.FINALIZER_IMAGE]
        or struct.unpack_from("<4I", data, 176) != (1, 1024, FEATURE_BYTES, 0)
    ):
        raise ValueError("USB output does not match the exact admitted image and transaction")


def read_evidence(
    session: OutputSession, admission: Admission
) -> tuple[dict[str, bytes], dict[str, object]]:
    info = session.exchange(1)
    verify_info(info, admission)
    report = session.exchange(2, 0)
    proof = session.exchange(2, 1)
    if sha(report) != info[112:144].hex() or sha(proof) != info[144:176].hex():
        raise ValueError("Actual terminal payload differs from the device INFO hashes")
    from migration.terminal_receipt import terminal_frame

    _, facts = terminal_frame(report, admission, precontrol=admission.control_proof is None)
    validate_control_proof(proof, admission.ready_record)
    if proof[64:576] != report[256:768]:
        raise ValueError("Control proof and terminal report have different SEALED records")
    if admission.control_proof is not None and proof != admission.control_proof:
        raise ValueError("Continuation exported a different immutable control proof")
    # Reconstruct the native AXCTRL01 digest from the exact serialized slots,
    # tokens, chains and sealed-content hashes; no inferred filename identity.
    controls = hashlib.sha256(b"AXCTRL01")
    for index in range(2):
        row = proof[576 + index * 224 : 800 + index * 224]
        (slots,) = struct.unpack_from("<I", row, 24)
        controls.update(struct.pack("<I", index) + row[24:32])
        controls.update(row[32 : 32 + slots * 48])
        controls.update(row[128:168])
    if controls.digest() != report[768:800]:
        raise ValueError("Control proof differs from the native terminal manifest")
    if (
        session.exchange(1) != info
        or session.exchange(2, 0) != report
        or session.exchange(2, 1) != proof
    ):
        raise ValueError("The second complete USB evidence read differs")
    files = {"info.bin": info, "terminal.bin": report, "control-proof.bin": proof}
    return files, facts


def write_new(path: Path, data: bytes) -> None:
    with path.open("xb") as stream:
        if stream.write(data) != len(data):
            raise OSError("Short external terminal evidence write")
        stream.flush()
        os.fsync(stream.fileno())


def receipt_for(
    admission: Admission, files: dict[str, bytes], facts: dict[str, object], wire: bytes
) -> dict[str, object]:
    return {
        "schema": "aspex.finalizer.usb-output.v1",
        "admission_sha256": admission.sha256,
        "transaction": admission.ready_record.transaction.hex(),
        "native_terminal": facts,
        "files": {name: {"bytes": len(data), "sha256": sha(data)} for name, data in files.items()},
        "feature_wire_sha256": sha(wire),
        "feature_exchanges": 7,
        "independent_device_reads": 2,
        "fsynced_and_reopened": True,
        "stop_response_received": True,
        "controller_detachment_observed": False,
        "removal_authorized": False,
        "firmware_writes_performed": False,
        "physical_device_acceptance": False,
    }


def read_output(transport: Features, admission: Admission, output: Path) -> dict[str, object]:
    """Two complete device reads, durable external publication, then STOP.

    This is only an evidence export. It cannot execute continuation, deletion,
    ROM download, or original-updater writes. Partial outputs and every actual
    feature frame are retained on failure. No device is opened by this module.
    """
    output.mkdir(parents=True, exist_ok=False)
    session = OutputSession(transport)
    try:
        files, facts = read_evidence(session, admission)
        for name, data in files.items():
            write_new(output / name, data)
        sync_directory(output)
        for name, data in files.items():
            with (output / name).open("rb") as stream:
                if stream.read(len(data) + 1) != data:
                    raise ValueError("Reopened terminal evidence differs")
        session.exchange(3)
    finally:
        wire = (json.dumps(session.trace, sort_keys=True, separators=(",", ":")) + "\n").encode()
        write_new(output / "feature-wire.json", wire)
        sync_directory(output)
    receipt = receipt_for(admission, files, facts, wire)
    data = (json.dumps(receipt, indent=2, sort_keys=True) + "\n").encode()
    write_new(output / "receipt.json", data)
    sync_directory(output)
    sync_directory(output.parent)
    return verify_output(output, admission)


def verify_bytes(
    read: Callable[[str], bytes], names: set[str], admission: Admission
) -> dict[str, object]:
    """Reopen payloads and independently replay all seven exact feature exchanges."""
    sizes = {"info.bin": 192, "terminal.bin": 1024, "control-proof.bin": 1024}
    if names != {*sizes, "feature-wire.json", "receipt.json"}:
        raise ValueError("Unexpected terminal evidence directory members")
    wire = read("feature-wire.json")
    if len(wire) > 65536:
        raise ValueError("Invalid terminal feature wire file")
    rows = [object_value(item) for item in list_value(json.loads(wire))]
    if len(rows) != 7:
        raise ValueError("Incomplete terminal feature exchange log")

    class Replay:
        def __init__(self) -> None:
            self.index = 0

        def set_report(self, kind: int, ident: int, data: bytes, timeout_ms: int = 2000) -> int:
            row = rows[self.index]
            if (
                set(row) != {"command_hex", "command_bytes", "response_hex"}
                or row["command_hex"] != data.hex()
                or row["command_bytes"] != FEATURE_BYTES
            ):
                raise ValueError("Recorded terminal command differs")
            return FEATURE_BYTES

        def get_report(self, kind: int, ident: int, length: int, timeout_ms: int = 2000) -> bytes:
            data = bytes.fromhex(str_value(rows[self.index]["response_hex"]))
            self.index += 1
            return data

    session = OutputSession(Replay())
    files, facts = read_evidence(session, admission)
    session.exchange(3)
    for name, data in files.items():
        if read(name) != data:
            raise ValueError("External evidence differs from both actual USB reads")
    expected = receipt_for(admission, files, facts, wire)
    raw = read("receipt.json")
    if len(raw) > 16384 or decode_object(raw) != expected or read("feature-wire.json") != wire:
        raise ValueError("Terminal receipt or feature wire changed")
    return expected


def verify_output(output: Path, admission: Admission) -> dict[str, object]:
    def read(name: str) -> bytes:
        path = output / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
            raise ValueError("Invalid terminal evidence file")
        with path.open("r+b") as stream:
            os.fsync(stream.fileno())
            data = stream.read(65537)
        if len(data) > 65536:
            raise ValueError("Terminal evidence file changed extent")
        return data

    result = verify_bytes(read, {p.name for p in output.iterdir()}, admission)
    sync_directory(output)
    return result


def verify_owned_output(directory: JournalDirectory, admission: Admission) -> dict[str, object]:
    return verify_bytes(directory.read, set(directory.names()) - {".lock"}, admission)


def read_owned_output(
    transport: Features, admission: Admission, directory: JournalDirectory
) -> dict[str, object]:
    """Use the existing retained native immutable store for Windows publication.

    Its publish method flushes, renames without replacement and reopens each
    exact file identity before returning. STOP follows all payload publication.
    The parent retains this owner if native worker exit is not yet confirmed.
    """
    if set(directory.names()) - {".lock"}:
        raise ValueError("A new empty terminal evidence directory is required")
    session = OutputSession(transport)
    failure: BaseException | None = None
    try:
        files, facts = read_evidence(session, admission)
        for name, data in files.items():
            directory.publish(name, data)
        if any(directory.read(name) != data for name, data in files.items()):
            raise ValueError("Reopened terminal evidence differs")
        session.exchange(3)
    except BaseException as error:
        failure = error
        raise
    finally:
        wire = (json.dumps(session.trace, sort_keys=True, separators=(",", ":")) + "\n").encode()
        try:
            directory.publish("feature-wire.json", wire)
        except BaseException as publication_error:
            if failure is not None:
                raise failure from publication_error
            raise
    receipt = receipt_for(admission, files, facts, wire)
    directory.publish("receipt.json", (json.dumps(receipt, sort_keys=True) + "\n").encode())
    return verify_owned_output(directory, admission)
