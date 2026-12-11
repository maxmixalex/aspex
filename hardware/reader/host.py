"""Restricted ROM download and two-pass raw NAND acquisition. No device opens on import."""

from __future__ import annotations

import ctypes
import ctypes.util
import hashlib
import json
import os
import secrets
import struct
import time
import zlib
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from hardware.reader.image import validate

MAGIC = 0x31524E41
MAIN_BYTES = 2048
SPARE_BYTES = 64
PAGE_BYTES = 2112
PAGE_COUNT = 65536
RESPONSE_BYTES = 2144
KNOWN_ID = bytes.fromhex("ecf1009540")
HYNIX_ID = bytes.fromhex("adf1001dadf1001d")
ROM_ID = (0x066F, 0x3770)
READER_ID = (0x1209, 0x0001)


class Reports(Protocol):
    def set_report(self, kind: int, ident: int, data: bytes, timeout_ms: int = 2000) -> int: ...
    def get_report(self, kind: int, ident: int, length: int, timeout_ms: int = 2000) -> bytes: ...
    def interrupt(self, length: int, timeout_ms: int = 2000) -> bytes: ...


class USB:
    """libusb transport, restricted to an explicitly selected bus/address."""

    def __init__(
        self, bus: int, address: int, identity: tuple[int, int], library: str | None = None
    ):
        if not 1 <= bus <= 255 or not 1 <= address <= 127:
            raise ValueError("An explicit USB bus and address are required")
        name = library or ctypes.util.find_library("usb-1.0")
        if not name:
            raise FileNotFoundError("Install libusb-1.0 or provide --libusb")
        self.lib = ctypes.CDLL(name)
        ptr = ctypes.c_void_p
        bindings = {
            "init": ([ctypes.POINTER(ptr)], ctypes.c_int),
            "exit": ([ptr], None),
            "get_device_list": ([ptr, ctypes.POINTER(ctypes.POINTER(ptr))], ctypes.c_ssize_t),
            "free_device_list": ([ctypes.POINTER(ptr), ctypes.c_int], None),
            "get_bus_number": ([ptr], ctypes.c_uint8),
            "get_device_address": ([ptr], ctypes.c_uint8),
            "get_device_descriptor": ([ptr, ptr], ctypes.c_int),
            "open": ([ptr, ctypes.POINTER(ptr)], ctypes.c_int),
            "close": ([ptr], None),
            "set_auto_detach_kernel_driver": ([ptr, ctypes.c_int], ctypes.c_int),
            "claim_interface": ([ptr, ctypes.c_int], ctypes.c_int),
            "release_interface": ([ptr, ctypes.c_int], ctypes.c_int),
            "get_configuration": ([ptr, ctypes.POINTER(ctypes.c_int)], ctypes.c_int),
            "set_configuration": ([ptr, ctypes.c_int], ctypes.c_int),
            "control_transfer": (
                [
                    ptr,
                    ctypes.c_uint8,
                    ctypes.c_uint8,
                    ctypes.c_uint16,
                    ctypes.c_uint16,
                    ptr,
                    ctypes.c_uint16,
                    ctypes.c_uint,
                ],
                ctypes.c_int,
            ),
            "interrupt_transfer": (
                [
                    ptr,
                    ctypes.c_uint8,
                    ptr,
                    ctypes.c_int,
                    ctypes.POINTER(ctypes.c_int),
                    ctypes.c_uint,
                ],
                ctypes.c_int,
            ),
        }
        for suffix, (arguments, result) in bindings.items():
            function = getattr(self.lib, "libusb_" + suffix)
            function.argtypes, function.restype = arguments, result
        self.context = ptr()
        self.handle = ptr()
        self.claimed = False
        self._check(int(self.lib.libusb_init(ctypes.byref(self.context))), "initialize")
        try:
            devices = ctypes.POINTER(ptr)()
            count = int(self.lib.libusb_get_device_list(self.context, ctypes.byref(devices)))
            self._check(count, "enumerate")
            try:
                for i in range(count):
                    device = devices[i]
                    if (
                        int(self.lib.libusb_get_bus_number(device)),
                        int(self.lib.libusb_get_device_address(device)),
                    ) != (bus, address):
                        continue
                    descriptor = (ctypes.c_ubyte * 18)()
                    self._check(
                        int(self.lib.libusb_get_device_descriptor(device, descriptor)), "descriptor"
                    )
                    data = bytes(descriptor)
                    if struct.unpack_from("<HH", data, 8) != identity:
                        raise ValueError("Selected USB device has a different VID/PID")
                    if identity == READER_ID and data != bytes(
                        (18, 1, 0, 2, 0, 0, 0, 64, 9, 18, 1, 0, 0, 1, 1, 2, 0, 1)
                    ):
                        raise ValueError("Selected private-test device is not this reader profile")
                    self._check(
                        int(self.lib.libusb_open(device, ctypes.byref(self.handle))), "open"
                    )
                    break
                else:
                    raise FileNotFoundError("Selected USB bus/address is not present")
            finally:
                self.lib.libusb_free_device_list(devices, 1)
            # libusb automatically reattaches a detached HID driver on release.
            status = int(self.lib.libusb_set_auto_detach_kernel_driver(self.handle, 1))
            if status not in (0, -12):  # NOT_SUPPORTED on platforms without kernel detach.
                self._check(status, "auto-detach")
            configuration = ctypes.c_int()
            self._check(
                int(self.lib.libusb_get_configuration(self.handle, ctypes.byref(configuration))),
                "configuration",
            )
            if configuration.value == 0:
                self._check(int(self.lib.libusb_set_configuration(self.handle, 1)), "configure")
            elif configuration.value != 1:
                raise ValueError("Unexpected USB configuration")
            self._check(int(self.lib.libusb_claim_interface(self.handle, 0)), "claim HID interface")
            self.claimed = True
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _check(value: int, operation: str) -> int:
        if value < 0:
            raise OSError(f"libusb {operation} failed: {value}")
        return value

    def close(self) -> None:
        if self.handle:
            if self.claimed:
                self.lib.libusb_release_interface(self.handle, 0)
            self.lib.libusb_close(self.handle)
            self.handle = ctypes.c_void_p()
            self.claimed = False
        if self.context:
            self.lib.libusb_exit(self.context)
            self.context = ctypes.c_void_p()

    def set_report(self, kind: int, ident: int, data: bytes, timeout_ms: int = 2000) -> int:
        if kind not in (2, 3) or not 1 <= ident <= 2 or not data or data[0] != ident:
            raise ValueError("Unsupported HID output report")
        if len(data) > RESPONSE_BYTES + 1 or not 1 <= timeout_ms <= 10000:
            raise ValueError("HID transfer bounds exceeded")
        buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        return self._check(
            int(
                self.lib.libusb_control_transfer(
                    self.handle, 0x21, 9, kind << 8 | ident, 0, buffer, len(data), timeout_ms
                )
            ),
            "SET_REPORT",
        )

    def get_report(self, kind: int, ident: int, length: int, timeout_ms: int = 2000) -> bytes:
        if kind != 3 or ident != 2 or length != RESPONSE_BYTES + 1 or not 1 <= timeout_ms <= 10000:
            raise ValueError("Unsupported HID feature response")
        buffer = (ctypes.c_ubyte * length)()
        count = self._check(
            int(
                self.lib.libusb_control_transfer(
                    self.handle, 0xA1, 1, kind << 8 | ident, 0, buffer, length, timeout_ms
                )
            ),
            "GET_REPORT",
        )
        return bytes(buffer[:count])

    def interrupt(self, length: int, timeout_ms: int = 2000) -> bytes:
        if length != 14 or not 1 <= timeout_ms <= 10000:
            raise ValueError("Only the ROM BLTS status report is accepted")
        buffer = (ctypes.c_ubyte * length)()
        actual = ctypes.c_int()
        self._check(
            int(
                self.lib.libusb_interrupt_transfer(
                    self.handle, 0x81, buffer, length, ctypes.byref(actual), timeout_ms
                )
            ),
            "ROM status",
        )
        if not 0 <= actual.value <= length:
            raise OSError("Invalid libusb status length")
        return bytes(buffer[: actual.value])


def download(
    transport: Reports, image: bytes, record: dict[str, object], tag: int | None = None
) -> dict[str, object]:
    """BLTC command 2 only. Validate the complete image before touching USB."""
    validate(image, record)
    if tag is None:
        tag = secrets.randbits(32) or 1
    if not 1 <= tag <= 0xFFFFFFFF:
        raise ValueError("Invalid ROM transaction tag")
    deadline = time.monotonic() + 30

    def remaining() -> int:
        value = int((deadline - time.monotonic()) * 1000)
        if value <= 0:
            raise TimeoutError("ROM download deadline expired")
        return min(value, 2000)

    cdb = bytes((2,)) + struct.pack(">I", len(image)) + bytes(11)
    command = bytes((1,)) + struct.pack("<IIIBBB16s", 0x43544C42, tag, len(image), 0, 0, 0, cdb)
    if transport.set_report(2, 1, command, remaining()) != len(command):
        raise OSError("Short ROM BLTC command write")
    chunks = 0
    for offset in range(0, len(image), 48):
        data = image[offset : offset + 48]
        report = bytes((2,)) + data + bytes(48 - len(data))
        if transport.set_report(2, 2, report, remaining()) != 49:
            raise OSError("Short ROM data write")
        chunks += 1
    status = transport.interrupt(14, remaining())
    if len(status) != 14:
        raise OSError("Short ROM BLTS response")
    ident, signature, returned_tag, residue, code = struct.unpack("<BIIIB", status)
    if (ident, signature, returned_tag, residue, code) != (4, 0x53544C42, tag, 0, 0):
        raise OSError("ROM BLTS status rejected or does not match this download")
    return {
        "schema": "aspex.sram-reader-download.v1",
        "transport_status": "success",
        "bytes": len(image),
        "chunks": chunks,
        "tag": tag,
        "image_sha256": hashlib.sha256(image).hexdigest(),
        "reader_execution_verified": False,
        "physical_acquisition_verified": False,
    }


class ReaderError(RuntimeError):
    def __init__(self, status: int):
        self.status = status
        super().__init__(f"SRAM reader status {status}")


@dataclass(frozen=True)
class Identity:
    nand_id: str
    main_bytes: int
    spare_bytes: int
    pages: int
    pages_per_block: int
    raw: int
    pages_read: int
    build_id: str
    payload_bytes: int

    def stable(self) -> tuple[object, ...]:
        return (
            self.nand_id,
            self.main_bytes,
            self.spare_bytes,
            self.pages,
            self.pages_per_block,
            self.raw,
            self.build_id,
            self.payload_bytes,
        )

    def require_known(self, build_id: str) -> None:
        if bytes.fromhex(self.nand_id)[:5] != KNOWN_ID and bytes.fromhex(self.nand_id) != HYNIX_ID:
            raise ValueError("Unknown NAND ID; no acquisition is permitted")
        if (
            self.main_bytes,
            self.spare_bytes,
            self.pages,
            self.pages_per_block,
            self.raw,
            self.payload_bytes,
        ) != (MAIN_BYTES, SPARE_BYTES, PAGE_COUNT, 64, 1, PAGE_BYTES):
            raise ValueError("Reader geometry/raw mode differs from the reviewed NAND profile")
        if self.build_id != build_id:
            raise ValueError("Connected SRAM reader differs from the selected build manifest")


class Reader:
    def __init__(self, transport: Reports):
        self.transport = transport
        self.sequence = 0

    def request(self, operation: int, page: int = 0) -> bytes:
        if operation not in (1, 2, 3) or not 0 <= page < PAGE_COUNT or (operation != 2 and page):
            raise ValueError("Only INFO, bounded READ_PAGE and STOP are permitted")
        self.sequence += 1
        if self.sequence > 0xFFFFFFFF:
            raise OverflowError("Reader sequence exhausted")
        head = struct.pack(
            "<7I",
            MAGIC,
            0x10000 | operation,
            self.sequence,
            page,
            0,
            PAGE_BYTES if operation == 2 else 0,
            0,
        )
        frame = bytes((1,)) + head + struct.pack("<I", zlib.crc32(head))
        if self.transport.set_report(3, 1, frame) != 33:
            raise OSError("Short reader request write")
        raw = self.transport.get_report(3, 2, RESPONSE_BYTES + 1)
        if len(raw) != RESPONSE_BYTES + 1 or raw[0] != 2:
            raise OSError("Short or invalid reader feature response")
        response = raw[1:]
        magic, version_op, sequence, status, returned_page, length, payload_crc, header_crc = (
            struct.unpack_from("<IIIiIIII", response)
        )
        if (magic, version_op, sequence, returned_page) != (
            MAGIC,
            0x10000 | operation,
            self.sequence,
            page,
        ):
            raise OSError("Reader response belongs to another operation or sequence")
        if header_crc != zlib.crc32(response[:28]) or length > PAGE_BYTES:
            raise OSError("Reader response header integrity failure")
        payload = response[32 : 32 + length]
        if payload_crc != zlib.crc32(payload) or any(response[32 + length :]):
            raise OSError("Reader payload integrity or zero-padding failure")
        if status:
            if length:
                raise OSError("Reader error leaked a payload")
            raise ReaderError(status)
        if length != (64 if operation == 1 else PAGE_BYTES if operation == 2 else 0):
            raise OSError("Reader operation returned an unexpected length")
        return payload

    def info(self) -> Identity:
        data = self.request(1)
        if any(data[52:]):
            raise OSError("Reader INFO reserved bytes are nonzero")
        values = struct.unpack_from("<6I", data, 8)
        return Identity(
            data[:8].hex(),
            values[0],
            values[1],
            values[2],
            values[3],
            values[4],
            values[5],
            data[32:48].hex(),
            struct.unpack_from("<I", data, 48)[0],
        )

    def page(self, page: int) -> bytes:
        return self.request(2, page)

    def stop(self) -> None:
        self.request(3)


def _save_receipt(path: Path, receipt: dict[str, object]) -> None:
    temporary = path.with_suffix(".json.partial")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(receipt, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def _pass(
    reader: Reader, path: Path, expected: Identity, progress: Callable[[int, int], None]
) -> dict[str, object]:
    before = reader.info()
    if before.stable() != expected.stable():
        raise OSError("NAND identity or reader build changed before the pass")
    whole, prefix, suffix, chunk = (hashlib.sha256() for _ in range(4))
    chunks: list[dict[str, object]] = []
    with path.open("xb") as stream:
        for page in range(expected.pages):
            raw = reader.page(page)
            if len(raw) != expected.main_bytes + expected.spare_bytes:
                raise OSError("Raw page length mismatch")
            stream.write(raw)
            whole.update(raw)
            # These slices are physical offsets, not decoded data/OOB regions.
            prefix.update(raw[:MAIN_BYTES])
            suffix.update(raw[MAIN_BYTES:])
            chunk.update(raw)
            if (page + 1) % 256 == 0 or page + 1 == expected.pages:
                first = page - (page % 256)
                chunks.append(
                    {"first_page": first, "pages": page - first + 1, "sha256": chunk.hexdigest()}
                )
                chunk = hashlib.sha256()
                progress(page + 1, expected.pages)
        stream.flush()
        os.fsync(stream.fileno())
    after = reader.info()
    if (
        after.stable() != expected.stable()
        or after.pages_read != before.pages_read + expected.pages
    ):
        raise OSError("Reader identity or page counter changed during the pass")
    return {
        "file": path.name,
        "bytes": path.stat().st_size,
        "sha256": whole.hexdigest(),
        "raw_prefix_2048_sha256": prefix.hexdigest(),
        "raw_suffix_64_sha256": suffix.hexdigest(),
        "chunks": chunks,
        "before": asdict(before),
        "after": asdict(after),
    }


def acquire(
    reader: Reader,
    output: Path,
    build_id: str,
    progress: Callable[[int, int], None] = lambda done, total: None,
) -> dict[str, object]:
    """Keep two complete physical serial captures without interpreting ECC layout."""
    output.mkdir(parents=True, exist_ok=False)
    receipt: dict[str, object] = {
        "schema": "aspex.raw-nand-acquisition.v2",
        "status": "incomplete",
        "two_pass_equal": False,
        "main_bytes": MAIN_BYTES,
        "spare_bytes": SPARE_BYTES,
        "pages": PAGE_COUNT,
        "format": "physical NAND serial order, 2112 unmodified bytes per page",
        "logical_page_decoded": False,
        "digest_slices": "per-page raw offsets [0,2048) and [2048,2112), not decoded main/OOB",
        "passes": [],
        "stop_confirmed": False,
    }
    path = output / "acquisition.json"
    _save_receipt(path, receipt)
    try:
        identity = reader.info()
        identity.require_known(build_id)
        receipt["identity"] = asdict(identity)
        passes: list[dict[str, object]] = []
        receipt["passes"] = passes
        for number in (1, 2):
            passes.append(_pass(reader, output / f"pass-{number}.raw", identity, progress))
            _save_receipt(path, receipt)
        comparison = ("bytes", "sha256", "raw_prefix_2048_sha256", "raw_suffix_64_sha256", "chunks")
        if any(passes[0][key] != passes[1][key] for key in comparison):
            raise OSError("The two independent NAND reads differ; both captures were retained")
        reader.stop()
        receipt["stop_confirmed"] = True
        receipt["two_pass_equal"] = True
        receipt["status"] = "verified-two-pass"
        _save_receipt(path, receipt)
        return receipt
    except BaseException as error:
        receipt["status"] = "failed"
        receipt["error"] = f"{type(error).__name__}: {error}"
        try:
            reader.stop()
            receipt["stop_confirmed"] = True
        except (OSError, RuntimeError, ValueError) as stopped:
            receipt["stop_error"] = f"{type(stopped).__name__}: {stopped}"
        _save_receipt(path, receipt)
        raise
