"""Original-updater reads through the Windows storage class driver.

This is a transport building block, not physical admission or a ROM launcher.
The updater can change NAND while starting even if this host only reads. No
live CLI, write CDB, driver replacement, retry, reset or updater exit is offered.
The CLI only checks a saved logical table and an SB file without opening devices.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import re
import struct
import threading
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from aspex_manager.windows import (
    HANDLE,
    INVALID_HANDLE,
    U16,
    U32,
    Api,
    Guid,
    InterfaceData,
    integer,
    native_loader,
)
from tools.json_data import load_object
from tools.usb_journal import EventJournal

SECTOR = 2048
MAX_TRANSFER = 4 * SECTOR
SYSTEM_TAGS = (0x50, 0x60, 0x70)
PORT_SCHEME = "pci-usb-location-v2"  # Same canonical key as ReaderV2 DevicePath.cs.
DISK_GUID = "53f56307-b6bf-11d0-94f2-00a0c91efb8b"
SPT = 0x4D004
STORAGE_QUERY = 0x2D1400
STORAGE_NUMBER = 0x2D1080
SCSI_ADDRESS = 0x41018
USB_INSTANCE = re.compile(r"USB\\VID_066F&PID_37FF(?:&REV_0001)?\\[^\\\x00-\x1F]+\Z")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def strings(raw: bytes) -> tuple[str, ...]:
    if not 4 <= len(raw) <= 8192 or len(raw) % 2:
        raise ValueError("Invalid bounded Windows MULTI_SZ size")
    text = raw.decode("utf-16-le", errors="strict")
    if not text.endswith("\0\0"):
        raise ValueError("Unterminated Windows MULTI_SZ")
    original = text[:-2].split("\0")
    if any(any(not 32 <= ord(c) <= 126 for c in value) for value in original):
        raise ValueError("Invalid Windows MULTI_SZ characters")
    values = tuple(sorted(value.upper() for value in original))
    if not 1 <= len(values) <= 16 or len(set(values)) != len(values):
        raise ValueError("Invalid or duplicate Windows MULTI_SZ entries")
    if any(not 1 <= len(v) <= 1024 or any(not 32 <= ord(c) <= 126 for c in v) for v in values):
        raise ValueError("Invalid Windows MULTI_SZ characters")
    return values


def port_key(raw: bytes) -> str:
    candidates = [
        value
        for value in strings(raw)
        if re.fullmatch(
            r"PCIROOT\([0-9A-F]+\)(?:#PCI\([0-9A-F]+\))*#USBROOT\([0-9]+\)(?:#USB\([1-9][0-9]*\))+",
            value,
        )
        and all(int(n) <= 255 for n in re.findall(r"#USB\(([0-9]+)\)", value))
    ]
    if len(candidates) != 1:
        raise ValueError("Exactly one canonical physical USB port is required")
    return sha((PORT_SCHEME + "\n" + candidates[0]).encode("ascii"))


@dataclass(frozen=True)
class Endpoint:
    """PnP identity observed at the storage-class interface, not a disk number."""

    path: str
    instance_sha256: str
    port_sha256: str

    def validate(self) -> None:
        if not self.path.startswith("\\\\?\\") or len(self.path) > 32768 or "\0" in self.path:
            raise ValueError("Exact storage-class interface path required")
        for digest in (self.instance_sha256, self.port_sha256):
            if not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError("Exact USB instance and Reader-compatible port hashes required")


@dataclass(frozen=True)
class Drive:
    number: int
    kind: int
    tag: int
    capacity: int


def logical_table(raw: bytes) -> tuple[Drive, ...]:
    if len(raw) < 2:
        raise ValueError("Logical table count is truncated")
    count = int.from_bytes(raw[:2], "big")
    if not 1 <= count <= 8 or len(raw) != 2 + 11 * count:
        raise ValueError("Logical table count/length mismatch")
    drives = tuple(Drive(*struct.unpack_from(">BBBQ", raw, 2 + 11 * i)) for i in range(count))
    if len({d.number for d in drives}) != count:
        raise ValueError("Logical table reuses a drive number")
    if any(not 0 < d.capacity <= 1 << 30 for d in drives):
        raise ValueError("Logical capacity is outside the bounded read profile")
    for tag in SYSTEM_TAGS:
        matches = [d for d in drives if d.tag == tag]
        if len(matches) != 1 or matches[0].kind != 1 or matches[0].capacity % SECTOR:
            raise ValueError(f"System tag {tag:02x} is missing, ambiguous or has invalid geometry")
    return drives


@dataclass(frozen=True)
class Metadata:
    table: bytes
    sectors: tuple[tuple[int, int], ...]

    def systems(self) -> tuple[Drive, ...]:
        drives = logical_table(self.table)
        systems = tuple(next(d for d in drives if d.tag == tag) for tag in SYSTEM_TAGS)
        if len(self.sectors) != 3 or dict(self.sectors) != {d.number: SECTOR for d in systems}:
            raise ValueError("All three actual system-sector replies must equal 2048")
        return systems


def read_command(cdb: bytes, length: int) -> None:
    """Validate the entire CDB, not only an opcode/direction supplied by a caller."""
    if len(cdb) != 16 or type(length) is not int:
        raise ValueError("One exact 16-byte original read CDB is required")
    if cdb[:2] == b"\xc0\x05" and cdb[3:] == bytes(13):
        count = cdb[2]
        if 0 <= count <= 8 and length == 2 + 11 * count:
            return
    elif cdb[:2] == b"\xc0\x12" and cdb[3:] == bytes(13) and length == 4:
        return
    elif cdb[:2] == b"\xc0\x13" and cdb[15] == 0:
        start, count = struct.unpack(">QI", cdb[3:15])
        if 1 <= count <= 4 and start <= (1 << 64) - count and length == count * SECTOR:
            return
    raise ValueError("Only exact C005/C012/C013 data-in commands are supported")


class DeviceInfo(ctypes.Structure):
    _fields_ = [("size", U32), ("guid", Guid), ("instance", U32), ("reserved", HANDLE)]


class PropertyKey(ctypes.Structure):
    _fields_ = [("format", Guid), ("id", U32)]


class PassThrough(ctypes.Structure):
    _fields_ = [
        ("length", U16),
        ("status", ctypes.c_ubyte),
        ("path", ctypes.c_ubyte),
        ("target", ctypes.c_ubyte),
        ("lun", ctypes.c_ubyte),
        ("cdb_length", ctypes.c_ubyte),
        ("sense_length", ctypes.c_ubyte),
        ("direction", ctypes.c_ubyte),
        ("transfer", U32),
        ("timeout", U32),
        ("data_offset", ctypes.c_size_t),
        ("sense_offset", U32),
        ("cdb", ctypes.c_ubyte * 16),
    ]


def packet(cdb: bytes, length: int, address: bytes, alignment: int) -> ctypes.Array[ctypes.c_char]:
    read_command(cdb, length)
    if len(address) != 8 or struct.unpack_from("<I", address)[0] != 8 or address[7] != 0:
        raise ValueError("One exact LUN zero SCSI address is required")
    if alignment not in (0, 1, 3, 7):
        raise ValueError("Unsupported storage alignment mask")
    size = ctypes.sizeof(PassThrough)
    if size != (56 if ctypes.sizeof(HANDLE) == 8 else 44):
        raise ValueError("Unexpected Windows SCSI_PASS_THROUGH layout")
    offset = (size + 32 + 7) & ~7
    result = ctypes.create_string_buffer(offset + length)
    header = PassThrough.from_buffer(result)
    header.length, header.path, header.target, header.lun = size, address[5], address[6], address[7]
    header.cdb_length, header.sense_length, header.direction = 16, 32, 1
    header.transfer, header.timeout = length, 10
    header.data_offset, header.sense_offset = offset, size
    header.cdb[:] = cdb
    return result


def response_error(
    message: str, buffer: ctypes.Array[ctypes.c_char], request: bytes, returned: int
) -> OSError:
    """Describe only returned native fields and a bounded original sense range."""
    size = ctypes.sizeof(PassThrough)
    details: dict[str, object] = {
        "returned_bytes": returned,
        "cdb_hex": None,
        "requested_transfer_bytes": None,
        "scsi_status": None,
        "transfer_bytes": None,
        "sense_length": None,
        "sense_hex": None,
    }
    if len(request) >= size:
        before = PassThrough.from_buffer_copy(request)
        details["cdb_hex"] = bytes(before.cdb).hex()
        details["requested_transfer_bytes"] = before.transfer
        if size <= returned <= len(buffer):
            after = PassThrough.from_buffer(buffer)
            details.update(
                scsi_status=after.status,
                transfer_bytes=after.transfer,
                sense_length=after.sense_length,
                returned_cdb_hex=bytes(after.cdb).hex(),
            )
            start, count = before.sense_offset, after.sense_length
            if (
                after.sense_offset == start
                and size <= start
                and count <= before.sense_length <= 32
                and start + before.sense_length <= min(len(request), len(buffer))
                and start + count <= returned
            ):
                details["sense_hex"] = buffer.raw[start : start + count].hex()
    return OSError(message + "; diagnostics=" + json.dumps(details, sort_keys=True))


def response_fields(
    buffer: ctypes.Array[ctypes.c_char], request: bytes, returned: int
) -> dict[str, object]:
    """Decode a bounded reply; a decoded nonzero SCSI status is still a failure."""
    size = ctypes.sizeof(PassThrough)
    if not size <= returned <= len(buffer) or len(request) < size:
        raise response_error(
            "SCSI reply lacks its complete native header", buffer, request, returned
        )
    before = PassThrough.from_buffer_copy(request)
    after = PassThrough.from_buffer(buffer)
    for name in (
        "length",
        "path",
        "target",
        "lun",
        "cdb_length",
        "direction",
        "timeout",
        "data_offset",
        "sense_offset",
    ):
        if getattr(before, name) != getattr(after, name):
            raise response_error(
                f"SCSI reply changed request field {name}", buffer, request, returned
            )
    if bytes(after.cdb) != bytes(before.cdb):
        raise response_error("SCSI reply changed CDB", buffer, request, returned)
    if (
        before.sense_offset < size
        or after.sense_length > before.sense_length
        or before.sense_length > 32
        or before.sense_offset + before.sense_length > min(len(request), len(buffer))
    ):
        raise response_error("SCSI sense range is invalid", buffer, request, returned)
    sense_end = before.sense_offset + after.sense_length
    if (
        before.direction not in (0, 1)
        or before.data_offset < size
        or before.data_offset + before.transfer > min(len(request), len(buffer))
        or after.transfer > before.transfer
    ):
        raise response_error("SCSI transfer range is invalid", buffer, request, returned)
    data_end = before.data_offset + after.transfer
    required = max(
        size,
        sense_end if after.sense_length else size,
        data_end if before.direction == 1 and after.transfer else size,
    )
    if returned < required:
        raise response_error("SCSI reply truncates its reported ranges", buffer, request, returned)
    sense = buffer.raw[before.sense_offset : sense_end]
    data = buffer.raw[before.data_offset : data_end] if before.direction == 1 else b""
    return {
        "scsi_status": after.status,
        "sense_length": after.sense_length,
        "sense_hex": sense.hex(),
        "transfer_bytes": after.transfer,
        "requested_transfer_bytes": before.transfer,
        "returned_bytes": returned,
        "cdb_hex": bytes(before.cdb).hex(),
        "data_hex": data.hex(),
        "native_hex": buffer.raw[:returned].hex(),
    }


def response(buffer: ctypes.Array[ctypes.c_char], request: bytes, returned: int) -> bytes:
    response_fields(buffer, request, returned)
    before = PassThrough.from_buffer_copy(request)
    after = PassThrough.from_buffer(buffer)
    if after.status:
        raise response_error(
            f"SCSI failure status={after.status} sense_length={after.sense_length}",
            buffer,
            request,
            returned,
        )
    if after.transfer != before.transfer:
        raise response_error(
            f"SCSI short/invalid transfer: {after.transfer}/{before.transfer}",
            buffer,
            request,
            returned,
        )
    sense = buffer.raw[before.sense_offset : before.sense_offset + after.sense_length]
    if any(sense):
        raise response_error("Unexpected SCSI sense data", buffer, request, returned)
    return buffer.raw[before.data_offset : before.data_offset + before.transfer]


class StorageApi:
    """Synchronous buffered SPT on a storage-class handle; no raw BOT bypass."""

    interface_guid = DISK_GUID

    def __init__(self) -> None:
        loader = native_loader()
        kernel = loader("kernel32.dll", winmode=0x800)
        setup = loader("setupapi.dll", winmode=0x800)
        cfg = loader("cfgmgr32.dll", winmode=0x800)
        self.error_code = Api.function(kernel, "GetLastError", U32, [])
        self.create_file = Api.function(
            kernel, "CreateFileW", HANDLE, [ctypes.c_wchar_p, U32, U32, HANDLE, U32, U32, HANDLE]
        )
        self.close_handle = Api.function(kernel, "CloseHandle", U32, [HANDLE])
        self.control = Api.function(
            kernel, "DeviceIoControl", U32, [HANDLE, U32, HANDLE, U32, HANDLE, U32, HANDLE, HANDLE]
        )
        self.get_devices = Api.function(
            setup, "SetupDiGetClassDevsW", HANDLE, [HANDLE, ctypes.c_wchar_p, HANDLE, U32]
        )
        self.enum_interfaces = Api.function(
            setup, "SetupDiEnumDeviceInterfaces", U32, [HANDLE, HANDLE, HANDLE, U32, HANDLE]
        )
        self.detail = Api.function(
            setup,
            "SetupDiGetDeviceInterfaceDetailW",
            U32,
            [HANDLE, HANDLE, HANDLE, U32, HANDLE, HANDLE],
        )
        self.destroy = Api.function(setup, "SetupDiDestroyDeviceInfoList", U32, [HANDLE])
        self.device_id = Api.function(cfg, "CM_Get_Device_IDW", U32, [U32, HANDLE, U32, U32])
        self.parent = Api.function(cfg, "CM_Get_Parent", U32, [HANDLE, U32, U32])
        self.property = Api.function(
            cfg, "CM_Get_DevNode_PropertyW", U32, [U32, HANDLE, HANDLE, HANDLE, HANDLE, U32]
        )

    def error(self, operation: str) -> OSError:
        code = integer(self.error_code())
        return OSError(code, f"{operation} failed (Windows error {code}); no retry")

    def property_strings(self, node: int, identifier: int) -> bytes:
        key = PropertyKey(
            Guid.from_buffer_copy(uuid.UUID("a45c254e-df1c-4efd-8020-67d146a850e0").bytes_le),
            identifier,
        )
        kind, size = U32(), U32()
        status = integer(
            self.property(node, ctypes.byref(key), ctypes.byref(kind), None, ctypes.byref(size), 0)
        )
        if status != 0x1A or not 4 <= size.value <= 8192 or size.value % 2:
            raise OSError("Cannot measure physical USB PnP property")
        result = ctypes.create_string_buffer(size.value)
        capacity = size.value
        status = integer(
            self.property(
                node, ctypes.byref(key), ctypes.byref(kind), result, ctypes.byref(size), 0
            )
        )
        if status or kind.value != 0x2012 or size.value != capacity:
            raise OSError("USB PnP property changed or is not a string list")
        return result.raw

    def endpoint(self, path: str, node: int) -> Endpoint | None:
        visited: set[int] = set()
        for _ in range(8):
            if node in visited:
                raise OSError("Cyclic storage PnP parent chain")
            visited.add(node)
            value = ctypes.create_unicode_buffer(512)
            if self.device_id(node, value, 512, 0):
                raise OSError("Cannot read storage PnP identity")
            identity = value.value.upper()
            if USB_INSTANCE.fullmatch(identity):
                hardware = strings(self.property_strings(node, 3))
                compatible = strings(self.property_strings(node, 4))
                if (
                    "USB\\VID_066F&PID_37FF&REV_0001" not in hardware
                    or "USB\\CLASS_08&SUBCLASS_06&PROT_50" not in compatible
                ):
                    raise OSError(
                        "Updater PnP release or SCSI/BOT class does not match the reviewed model"
                    )
                return Endpoint(
                    path, sha(identity.encode("ascii")), port_key(self.property_strings(node, 37))
                )
            if identity.startswith("USB\\VID_"):
                return None
            parent = U32()
            if self.parent(ctypes.byref(parent), node, 0):
                return None
            node = parent.value
        return None

    def endpoints(self) -> tuple[Endpoint, ...]:
        guid = Guid.from_buffer_copy(uuid.UUID(self.interface_guid).bytes_le)
        device_set = self.get_devices(ctypes.byref(guid), None, None, 0x12)
        if device_set is None or device_set == INVALID_HANDLE:
            raise self.error("Enumerate storage interfaces")
        found: list[Endpoint] = []
        try:
            for index in range(256):
                interface = InterfaceData()
                interface.size = ctypes.sizeof(interface)
                if not self.enum_interfaces(
                    device_set, None, ctypes.byref(guid), index, ctypes.byref(interface)
                ):
                    if integer(self.error_code()) == 259:
                        return tuple(found)
                    raise self.error("Enumerate storage interface")
                required = U32()
                info = DeviceInfo()
                info.size = ctypes.sizeof(info)
                ok = self.detail(
                    device_set,
                    ctypes.byref(interface),
                    None,
                    0,
                    ctypes.byref(required),
                    ctypes.byref(info),
                )
                if ok or integer(self.error_code()) != 122 or not 8 <= required.value <= 65536:
                    raise OSError("Invalid storage interface detail size")
                detail = ctypes.create_string_buffer(required.value)
                ctypes.cast(detail, ctypes.POINTER(U32))[0] = 8 if ctypes.sizeof(HANDLE) == 8 else 6
                if not self.detail(
                    device_set,
                    ctypes.byref(interface),
                    detail,
                    required.value,
                    None,
                    ctypes.byref(info),
                ):
                    raise self.error("Read storage interface detail")
                # Bounded UTF-16 decode also avoids scanning beyond a malformed
                # native response; wchar_t is Windows UTF-16 on the live path.
                raw = detail.raw[4:]
                end = next((i for i in range(0, len(raw) - 1, 2) if raw[i : i + 2] == b"\0\0"), -1)
                if end < 0:
                    raise OSError("Unterminated storage interface path")
                endpoint = self.endpoint(raw[:end].decode("utf-16-le"), info.instance)
                if endpoint is not None:
                    endpoint.validate()
                    found.append(endpoint)
            raise OSError("Storage interface inventory exceeds its bound")
        finally:
            if not self.destroy(device_set):
                raise self.error("Release storage interface inventory")

    def open(self, endpoint: Endpoint) -> int:
        # SPT's IOCTL requires read/write handle access even for DATA_IN. There
        # is no WriteFile or DATA_OUT API here. This is not a zero-media-write claim.
        handle = self.create_file(endpoint.path, 0xC0000000, 3, None, 3, 0, None)
        if handle is None or handle == INVALID_HANDLE:
            raise self.error("Open the exact updater storage interface")
        return integer(handle)

    def close(self, handle: int) -> None:
        if not self.close_handle(handle):
            raise self.error("Close updater storage handle")

    def query(self, handle: int, code: int, source: bytes, size: int) -> bytes:
        if code not in (STORAGE_QUERY, STORAGE_NUMBER, SCSI_ADDRESS) or not 8 <= size <= 65536:
            raise ValueError("Unsupported local storage query")
        incoming = ctypes.create_string_buffer(source) if source else None
        outgoing, returned = ctypes.create_string_buffer(size), U32()
        if not self.control(
            handle, code, incoming, len(source), outgoing, size, ctypes.byref(returned), None
        ):
            raise self.error("Read same-handle storage identity")
        if not 8 <= returned.value <= size:
            raise OSError("Truncated storage identity")
        return outgoing.raw[: returned.value]

    def descriptor(self, handle: int, kind: int) -> bytes:
        query = struct.pack("<III", kind, 0, 0)
        header = self.query(handle, STORAGE_QUERY, query, 8)
        version, size = struct.unpack("<II", header)
        if not 32 <= version <= size <= 65536:
            raise OSError("Unsupported storage descriptor size")
        result = self.query(handle, STORAGE_QUERY, query, size)
        if len(result) != size or result[:8] != header:
            raise OSError("Storage descriptor changed during inspection")
        return result

    def identity(self, handle: int) -> bytes:
        device = self.descriptor(handle, 0)
        adapter = self.descriptor(handle, 1)
        number = self.query(handle, STORAGE_NUMBER, b"", 12)
        address = self.query(handle, SCSI_ADDRESS, b"", 8)
        if len(device) < 36 or device[8] != 0 or struct.unpack_from("<I", device, 28)[0] != 7:
            raise OSError("Same-handle storage device is not a USB direct-access disk")
        if adapter[24] != 7 or struct.unpack_from("<I", adapter, 8)[0] < MAX_TRANSFER:
            raise OSError("Storage adapter is not the expected bounded USB transport")
        if struct.unpack_from("<I", adapter, 16)[0] not in (0, 1, 3, 7):
            raise OSError("Storage adapter alignment is unsupported")
        if (
            len(number) != 12
            or struct.unpack("<III", number)[0] != 7
            or struct.unpack("<III", number)[2] not in (0, 0xFFFFFFFF)
        ):
            raise OSError("Storage handle is not a whole disk")
        if len(address) != 8 or int.from_bytes(address[:4], "little") != 8 or address[7] != 0:
            raise OSError("Storage SCSI address is not exact LUN zero")
        # Length-prefix each descriptor so no ambiguous concatenation can pass.
        return b"".join(struct.pack("<I", len(v)) + v for v in (device, adapter, number, address))

    def read(self, handle: int, cdb: bytes, length: int) -> bytes:
        read_command(cdb, length)
        address = self.query(handle, SCSI_ADDRESS, b"", 8)
        # identity() checked adapter alignment <=7; every packet uses 8-byte
        # offsets. Buffered SPT keeps the complete request owned until return.
        buffer = packet(cdb, length, address, 7)
        request = buffer.raw
        returned = U32()
        if not self.control(
            handle, SPT, buffer, len(buffer), buffer, len(buffer), ctypes.byref(returned), None
        ):
            raise self.error("Original-updater read")
        return response(buffer, request, returned.value)


class ReadApi(Protocol):
    def endpoints(self) -> tuple[Endpoint, ...]: ...
    def open(self, endpoint: Endpoint) -> int: ...
    def close(self, handle: int) -> None: ...
    def identity(self, handle: int) -> bytes: ...
    def read(self, handle: int, cdb: bytes, length: int) -> bytes: ...


class WindowsReadOnly:
    """One admitted, already-running updater; a fault permanently poisons it.

    Admission must precede construction. Endpoint pins are identity constraints,
    not permission to start the updater. No host-supplied boolean grants safety.
    """

    def __init__(
        self,
        endpoint: Endpoint,
        journal: EventJournal,
        api: ReadApi | None = None,
        *,
        owner_check: Callable[[], None] | None = None,
    ) -> None:
        endpoint.validate()
        self._owner_check = owner_check
        if owner_check is not None:
            owner_check()
        self._journal = journal
        if api is None:
            from tools.windows_updater_worker import WindowsReadWorker

            api = WindowsReadWorker(endpoint, journal)
        self._api = api
        self._endpoint = endpoint
        self._owner = threading.get_ident()
        self._failed = False
        self._close_failed = False
        self._handle: int | None = None
        if self._api.endpoints() != (endpoint,):
            raise OSError("Exactly one unchanged updater at the pinned physical port is required")
        self._handle = self._api.open(endpoint)
        try:
            self._identity = self._api.identity(self._handle)
            self._check()
            self._journal.append(
                "transactions",
                [
                    {
                        "kind": "windows-updater-open",
                        "endpoint": asdict(endpoint),
                        "storage_identity_sha256": sha(self._identity),
                    }
                ],
            )
        except BaseException:
            self._failed = True
            self.close()
            raise

    def _check(self) -> None:
        if self._failed or self._handle is None or threading.get_ident() != self._owner:
            raise OSError("Updater handle is closed, faulted or used by another thread")
        if (
            self._api.endpoints() != (self._endpoint,)
            or self._api.identity(self._handle) != self._identity
        ):
            raise OSError("Updater USB port, instance or same-handle storage identity changed")

    def _read(self, cdb: bytes, length: int) -> bytes:
        try:
            read_command(cdb, length)
            if self._owner_check is not None:
                self._owner_check()
            self._check()
            assert self._handle is not None
            request: dict[str, object] = {
                "kind": "windows-spt-read",
                "cdb_hex": cdb.hex(),
                "requested_bytes": length,
                "direction": "IN",
            }
            self._journal.append("transactions", [{**request, "phase": "issued"}])
            result = self._api.read(self._handle, cdb, length)
            if len(result) != length:
                raise OSError(f"Original read length {len(result)} != {length}")
            self._journal.append(
                "transactions",
                [
                    {
                        **request,
                        "phase": "complete",
                        "response_bytes": len(result),
                        "response_sha256": sha(result),
                    }
                ],
            )
            return result
        except BaseException:
            self._failed = True
            raise

    def close(self) -> None:
        if self._handle is not None:
            if self._close_failed:
                raise OSError("Updater close already failed; retain owner until process exit")
            if threading.get_ident() != self._owner:
                raise OSError("Only the updater handle owner may close it")
            faulted = self._failed
            self._failed = True
            try:
                self._api.close(self._handle)
            except BaseException:
                self._close_failed = True
                raise
            self._handle = None
            if not self._journal.failed and not self._journal.sealed:
                self._journal.append(
                    "transactions", [{"kind": "windows-updater-close", "faulted_session": faulted}]
                )

    def metadata(self) -> Metadata:
        count = int.from_bytes(self._read(b"\xc0\x05" + bytes(14), 2), "big")
        if not 1 <= count <= 8:
            self._failed = True
            raise OSError(f"Unsupported original logical count {count}")
        table = self._read(bytes((0xC0, 5, count)) + bytes(13), 2 + 11 * count)
        try:
            if int.from_bytes(table[:2], "big") != count:
                raise ValueError("Original logical count changed between replies")
            drives = logical_table(table)
            sectors = tuple(
                (
                    d.number,
                    int.from_bytes(self._read(bytes((0xC0, 0x12, d.number)) + bytes(13), 4), "big"),
                )
                for d in drives
                if d.kind == 1 and d.tag in SYSTEM_TAGS
            )
            result = Metadata(table, sectors)
            result.systems()
            return result
        except BaseException:
            self._failed = True
            raise

    def verify_replicas(self, expected: bytes) -> dict[str, object]:
        """Read each expected SB span and its FF sector padding, never write it."""
        # Validate the supplied reference before any device command. This gate
        # checks the existing model SB format/key only, not physical acceptance.
        from firmware.sb_gate import inspect

        inspect(expected, {})
        records: list[dict[str, object]] = []
        try:
            metadata = self.metadata()
            plan = readback_plan(metadata, expected)
            for drive in metadata.systems():
                digest = hashlib.sha256()
                total = (len(expected) + SECTOR - 1) // SECTOR
                for start in range(0, total, 4):
                    count = min(4, total - start)
                    cdb = (
                        bytes((0xC0, 0x13, drive.number)) + struct.pack(">QI", start, count) + b"\0"
                    )
                    data = self._read(cdb, count * SECTOR)
                    if data != expected[start * SECTOR : (start + count) * SECTOR].ljust(
                        count * SECTOR, b"\xff"
                    ):
                        raise OSError(
                            f"System tag {drive.tag:02x} mismatch at sector {start}; no retry"
                        )
                    digest.update(data)
                records.append(
                    {
                        "tag": drive.tag,
                        "drive": drive.number,
                        "sectors": total,
                        "padded_sha256": digest.hexdigest(),
                    }
                )
            if self.metadata() != metadata:
                raise OSError("Logical metadata changed during three-replica readback")
        except BaseException:
            self._failed = True
            raise
        return {**plan, "replicas": records, "complete": True}


def readback_plan(metadata: Metadata, expected: bytes) -> dict[str, object]:
    from firmware.sb_gate import inspect

    gate: dict[str, object] = {}
    inspect(expected, gate)
    systems = metadata.systems()
    padded = (len(expected) + SECTOR - 1) // SECTOR * SECTOR
    if any(padded > d.capacity for d in systems):
        raise ValueError("Reference SB exceeds an actual enumerated system capacity")
    return {
        "schema": "aspex.original-updater.readback.v1",
        "transport": "windows-storage-class-synchronous-spt",
        "reference_bytes": len(expected),
        "reference_sha256": sha(expected),
        "logical_table_hex": metadata.table.hex(),
        "systems": [asdict(d) for d in systems],
        "sector_bytes": SECTOR,
        "read_bytes_per_replica": padded,
        "host_media_write_commands": 0,
        "physical_admission": False,
        "full_nand_backup": False,
        "sb_gate_scope": "existing model reset-key format consistency only",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--metadata", type=Path, required=True, help="Saved logical_table_hex + sectors pairs"
    )
    parser.add_argument("--reference-sb", type=Path, required=True)
    args = parser.parse_args()
    saved = load_object(args.metadata)
    table = saved.get("logical_table_hex")
    sectors = saved.get("sectors")
    if (
        not isinstance(table, str)
        or not isinstance(sectors, list)
        or any(
            not isinstance(p, list) or len(p) != 2 or any(type(v) is not int for v in p)
            for p in sectors
        )
    ):
        raise ValueError(
            "Saved metadata requires a table hex string and integer [drive, sector] pairs"
        )
    pairs = tuple((int(p[0]), int(p[1])) for p in sectors)
    plan = readback_plan(Metadata(bytes.fromhex(table), pairs), args.reference_sb.read_bytes())
    print(json.dumps({**plan, "dry_run": True, "device_opened": False}, indent=2))


if __name__ == "__main__":
    main()
