"""Windows HID descriptor inspection only; no calculator commands or payload.

Standalone standard-library tool. It opens matching HID collection handles
with desired access zero and queries Windows descriptor metadata. Native calls
run in a bounded child process so an unresponsive driver cannot block the UI.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import platform
import re
import subprocess
import sys
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, cast

SCHEMA = "aspex.windows-hid-preflight.v1"
MAX_INTERFACES = 4096
MAX_MATCHES = 64
MAX_DETAIL_BYTES = 65536
MAX_WORKER_BYTES = 262144
DEADLINE_SECONDS = 20
KNOWN_IDS = {(0x03F0, 0xD507): "original-hp", (0x066F, 0x3770): "rom", (0x1209, 1): "sram-reader"}
PATH_ID = re.compile(r"^\\\\\?\\hid#vid_([0-9a-f]{4})&pid_([0-9a-f]{4})(?:[&#])", re.IGNORECASE)
U16, U32, HANDLE = ctypes.c_uint16, ctypes.c_uint32, ctypes.c_void_p
INVALID_HANDLE = ctypes.c_void_p(-1).value


class InspectionError(Exception):
    def __init__(self, operation: str, code: int | None = None) -> None:
        super().__init__(operation)
        self.operation, self.code = operation, code

    def record(self) -> dict[str, object]:
        return {"operation": self.operation, "native_code": self.code}


class Guid(ctypes.Structure):
    _fields_ = [("a", U32), ("b", U16), ("c", U16), ("d", ctypes.c_ubyte * 8)]


class InterfaceData(ctypes.Structure):
    _fields_ = [("size", U32), ("guid", Guid), ("flags", U32), ("reserved", HANDLE)]


class Attributes(ctypes.Structure):
    _fields_ = [("size", U32), ("vendor", U16), ("product", U16), ("release", U16)]


class Capabilities(ctypes.Structure):
    _fields_ = [
        ("usage", U16),
        ("usage_page", U16),
        ("input_bytes", U16),
        ("output_bytes", U16),
        ("feature_bytes", U16),
        ("reserved", U16 * 17),
        ("link_nodes", U16),
        ("input_buttons", U16),
        ("input_values", U16),
        ("input_indices", U16),
        ("output_buttons", U16),
        ("output_values", U16),
        ("output_indices", U16),
        ("feature_buttons", U16),
        ("feature_values", U16),
        ("feature_indices", U16),
    ]


class NativeFunction(Protocol):
    argtypes: list[object]
    restype: object

    def __call__(self, *args: object) -> object: ...


class NativeLoader(Protocol):
    def __call__(self, name: str, *, winmode: int) -> ctypes.CDLL: ...


def integer(value: object) -> int:
    if not isinstance(value, int):
        raise InspectionError("invalid-native-scalar")
    return value


def path_identity(path: str) -> tuple[int, int] | None:
    match = PATH_ID.match(path)
    if not match:
        return None
    identity = int(match[1], 16), int(match[2], 16)
    return identity if identity in KNOWN_IDS else None


@dataclass(frozen=True)
class Descriptor:
    vendor: int
    product: int
    release: int
    caps: dict[str, int]


@dataclass(frozen=True)
class Inventory:
    paths: tuple[str, ...]
    examined: int


class Backend(Protocol):
    def inventory(self) -> Inventory: ...
    def describe(self, path: str, expected: tuple[int, int]) -> Descriptor: ...


class WindowsDescriptors:
    """Small read-only subset of the existing Aspex native Windows HID FFI.

    This deliberately has no report, stream, feature-transfer or device-control
    bindings. System DLLs load only from System32; no replacement driver.
    """

    def __init__(self, loader: NativeLoader | None = None) -> None:
        if loader is None:
            if sys.platform != "win32":
                raise InspectionError("windows-required")
            loader = cast(NativeLoader, ctypes.WinDLL)
        self.kernel = loader("kernel32.dll", winmode=0x800)
        self.hid = loader("hid.dll", winmode=0x800)
        self.setup = loader("setupapi.dll", winmode=0x800)
        self.get_error = self.bind(self.kernel, "GetLastError", U32, [])
        self.create_file = self.bind(
            self.kernel,
            "CreateFileW",
            HANDLE,
            [ctypes.c_wchar_p, U32, U32, HANDLE, U32, U32, HANDLE],
        )
        self.close_handle = self.bind(self.kernel, "CloseHandle", U32, [HANDLE])
        self.get_guid = self.bind(self.hid, "HidD_GetHidGuid", None, [HANDLE])
        self.get_attributes = self.bind(
            self.hid, "HidD_GetAttributes", ctypes.c_ubyte, [HANDLE, HANDLE]
        )
        self.get_preparsed = self.bind(
            self.hid, "HidD_GetPreparsedData", ctypes.c_ubyte, [HANDLE, HANDLE]
        )
        self.free_preparsed = self.bind(
            self.hid, "HidD_FreePreparsedData", ctypes.c_ubyte, [HANDLE]
        )
        self.get_caps = self.bind(self.hid, "HidP_GetCaps", ctypes.c_int32, [HANDLE, HANDLE])
        self.get_devices = self.bind(
            self.setup, "SetupDiGetClassDevsW", HANDLE, [HANDLE, ctypes.c_wchar_p, HANDLE, U32]
        )
        self.enum_interfaces = self.bind(
            self.setup, "SetupDiEnumDeviceInterfaces", U32, [HANDLE, HANDLE, HANDLE, U32, HANDLE]
        )
        self.get_detail = self.bind(
            self.setup,
            "SetupDiGetDeviceInterfaceDetailW",
            U32,
            [HANDLE, HANDLE, HANDLE, U32, HANDLE, HANDLE],
        )
        self.destroy_devices = self.bind(self.setup, "SetupDiDestroyDeviceInfoList", U32, [HANDLE])

    @staticmethod
    def bind(
        library: ctypes.CDLL, name: str, result: object, arguments: list[object]
    ) -> NativeFunction:
        function = cast(NativeFunction, getattr(library, name))
        function.argtypes, function.restype = arguments, result
        return function

    def error(self, operation: str) -> InspectionError:
        return InspectionError(operation, integer(self.get_error()))

    def inventory(self) -> Inventory:
        guid = Guid()
        self.get_guid(ctypes.byref(guid))
        devices = self.get_devices(ctypes.byref(guid), None, None, 0x12)
        if devices is None or devices == INVALID_HANDLE:
            raise self.error("list-hid-interfaces")
        handle = integer(devices)
        paths: list[str] = []
        try:
            for index in range(MAX_INTERFACES):
                interface = InterfaceData()
                interface.size = ctypes.sizeof(interface)
                if not self.enum_interfaces(
                    handle, None, ctypes.byref(guid), index, ctypes.byref(interface)
                ):
                    code = integer(self.get_error())
                    if code == 259:  # ERROR_NO_MORE_ITEMS
                        return Inventory(tuple(paths), index)
                    raise InspectionError("enumerate-hid-interface", code)
                needed = U32()
                result = self.get_detail(
                    handle, ctypes.byref(interface), None, 0, ctypes.byref(needed), None
                )
                code = integer(self.get_error())
                if result or code != 122:  # ERROR_INSUFFICIENT_BUFFER
                    raise InspectionError("size-interface-detail", code)
                if needed.value < 8 or needed.value > MAX_DETAIL_BYTES or needed.value & 1:
                    raise InspectionError("invalid-interface-detail-size", needed.value)
                buffer = ctypes.create_string_buffer(needed.value)
                # SP_DEVICE_INTERFACE_DETAIL_DATA_W cbSize is 8 on Win64,
                # 6 on Win32. DevicePath starts at byte 4 on both.
                U32.from_buffer(buffer).value = 8 if ctypes.sizeof(HANDLE) == 8 else 6
                capacity = needed.value
                if not self.get_detail(
                    handle, ctypes.byref(interface), buffer, capacity, ctypes.byref(needed), None
                ):
                    raise self.error("read-interface-detail")
                if needed.value > capacity:
                    raise InspectionError("changed-interface-detail-size")
                raw = buffer.raw[4:capacity]
                end = next((i for i in range(0, len(raw), 2) if raw[i : i + 2] == b"\0\0"), None)
                if end is None:
                    raise InspectionError("unterminated-interface-path")
                try:
                    path = raw[:end].decode("utf-16-le")
                except UnicodeError as error:
                    raise InspectionError("invalid-interface-path") from error
                if path_identity(path) is not None:
                    if len(paths) >= MAX_MATCHES:
                        raise InspectionError("too-many-matching-interfaces")
                    paths.append(path)
            raise InspectionError("too-many-hid-interfaces")
        finally:
            if not self.destroy_devices(handle):
                raise self.error("close-interface-list")

    def describe(self, path: str, expected: tuple[int, int]) -> Descriptor:
        if path_identity(path) != expected:
            raise InspectionError("path-identity-rejected")
        # Metadata-only handle: no GENERIC_READ, GENERIC_WRITE or overlapped I/O.
        opened = self.create_file(path, 0, 3, None, 3, 0, None)
        if opened is None or opened == INVALID_HANDLE:
            raise self.error("open-descriptor-handle")
        handle = integer(opened)
        try:
            attributes = Attributes()
            attributes.size = ctypes.sizeof(attributes)
            if not self.get_attributes(handle, ctypes.byref(attributes)):
                raise self.error("read-hid-attributes")
            if (attributes.vendor, attributes.product) != expected:
                raise InspectionError("attribute-identity-mismatch")
            pointer = HANDLE()
            if not self.get_preparsed(handle, ctypes.byref(pointer)):
                raise self.error("read-preparsed-descriptor")
            if not pointer.value:
                raise InspectionError("empty-preparsed-descriptor")
            try:
                caps = Capabilities()
                status = integer(self.get_caps(pointer, ctypes.byref(caps)))
                if status != 0x00110000:
                    raise InspectionError("parse-hid-capabilities", status & 0xFFFFFFFF)
                fields = {
                    field[0]: int(getattr(caps, field[0]))
                    for field in caps._fields_
                    if field[0] != "reserved"
                }
                return Descriptor(attributes.vendor, attributes.product, attributes.release, fields)
            finally:
                if not self.free_preparsed(pointer):
                    raise self.error("free-preparsed-descriptor")
        finally:
            if not self.close_handle(handle):
                raise self.error("close-descriptor-handle")


def profile(identity: tuple[int, int], descriptor: Descriptor) -> dict[str, object]:
    expected: dict[str, int]
    if identity == (0x03F0, 0xD507):
        expected = {"usage_page": 0xFF00, "usage": 1, "input_bytes": 64, "output_bytes": 64}
    elif identity == (0x1209, 1):
        expected = {
            "usage_page": 0xFF00,
            "usage": 1,
            "input_bytes": 2,
            "output_bytes": 0,
            "feature_bytes": 2145,
        }
    else:
        return {
            "status": "no-verified-rom-report-profile",
            "expected_fields": None,
            "transport_authorized": False,
        }
    mismatches = [key for key, value in expected.items() if descriptor.caps.get(key) != value]
    if identity == (0x1209, 1) and descriptor.release != 0x0100:
        mismatches.append("usb_release")
    return {
        "status": "descriptor-fields-match" if not mismatches else "descriptor-mismatch",
        "expected_fields": expected,
        "expected_usb_release": "0100" if identity == (0x1209, 1) else None,
        "mismatches": mismatches,
        "transport_authorized": False,
    }


def report_base() -> dict[str, object]:
    return {
        "schema": SCHEMA,
        "purpose": "hid-descriptor-enumeration-only",
        "utc": datetime.now(UTC).isoformat(),
        "host": {
            "platform": sys.platform,
            "python": platform.python_version(),
            "pointer_bits": ctypes.sizeof(HANDLE) * 8,
            "os_release": platform.release(),
            "native_windows_execution": sys.platform == "win32",
        },
        "operations": {
            "handle_desired_access": 0,
            "input_reports": 0,
            "output_reports": 0,
            "feature_reports": 0,
            "rom_commands": 0,
            "code_downloads": 0,
        },
        "firmware_revision": None,
        "physical_nand_read_acceptance": False,
        "rom_transport_acceptance": False,
        "devices": [],
    }


def collect(backend: Backend) -> dict[str, object]:
    report = report_base()
    inventory = backend.inventory()
    if len(inventory.paths) > MAX_MATCHES or inventory.examined > MAX_INTERFACES:
        raise InspectionError("inventory-limit")
    records: list[dict[str, object]] = []
    for path in inventory.paths:
        identity = path_identity(path)
        if identity is None:
            continue
        item: dict[str, object] = {
            "kind": KNOWN_IDS[identity],
            "path_sha256": hashlib.sha256(path.casefold().encode("utf-16-le")).hexdigest(),
            "vid": f"{identity[0]:04x}",
            "pid": f"{identity[1]:04x}",
        }
        try:
            descriptor = backend.describe(path, identity)
            if (descriptor.vendor, descriptor.product) != identity:
                raise InspectionError("attribute-identity-mismatch")
            item.update(
                status="observed",
                usb_release=f"{descriptor.release:04x}",
                capabilities=descriptor.caps,
                profile=profile(identity, descriptor),
            )
        except InspectionError as error:
            item.update(status="unavailable", error=error.record())
        records.append(item)
    report.update(
        status="complete" if all(x["status"] == "observed" for x in records) else "partial",
        interfaces_examined=inventory.examined,
        devices=records,
    )
    return report


def worker() -> dict[str, object]:
    try:
        return collect(WindowsDescriptors())
    except InspectionError as error:
        report = report_base()
        report.update(status="failed", error=error.record())
        return report
    except (OSError, ValueError, TypeError):
        # Do not leak interface paths, serial suffixes or loader paths in errors.
        report = report_base()
        report.update(
            status="failed", error={"operation": "native-inspection-error", "native_code": None}
        )
        return report


def bounded_worker(timeout: int = DEADLINE_SECONDS) -> dict[str, object]:
    if not 1 <= timeout <= 30:
        raise ValueError("Inspection timeout must be 1..30 seconds")
    command = [sys.executable, "-I", str(Path(__file__).resolve()), "--worker"]
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        output, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        with suppress(OSError):
            process.kill()
        # A second deadline bounds termination. Never close a pipe while
        # Windows communicate()'s daemon reader may hold its buffer lock.
        with suppress(subprocess.TimeoutExpired):
            process.communicate(timeout=2)
        report = report_base()
        report.update(
            status="timed-out",
            deadline_seconds=timeout,
            worker_exit_observed=process.poll() is not None,
        )
        return report
    if process.returncode or len(output) > MAX_WORKER_BYTES:
        raise InspectionError("worker-failed-or-output-limit", process.returncode)
    try:
        value: object = json.loads(output)
    except (ValueError, UnicodeError) as error:
        raise InspectionError("invalid-worker-output") from error
    if not isinstance(value, dict) or value.get("schema") != SCHEMA:
        raise InspectionError("invalid-worker-schema")
    return cast(dict[str, object], value)


def self_check() -> dict[str, object]:
    assert ctypes.sizeof(Guid) == 16 and ctypes.sizeof(Attributes) == 12
    assert ctypes.sizeof(Capabilities) == 64
    assert ctypes.sizeof(InterfaceData) == (32 if ctypes.sizeof(HANDLE) == 8 else 28)
    for identity in KNOWN_IDS:
        path = f"\\\\?\\hid#vid_{identity[0]:04x}&pid_{identity[1]:04x}#local#{{guid}}"
        assert path_identity(path) == identity
    receipt: dict[str, object] = {
        "status": "passed",
        "native_calls": 0,
        "windows_runtime_test": False,
        "physical_device_test": False,
    }
    manifest = Path(__file__).with_name("kit.json")
    if manifest.exists():
        value: object = json.loads(manifest.read_bytes())
        if not isinstance(value, dict) or value.get("schema") != "aspex.hid-preflight-kit.v1":
            raise ValueError("Invalid package manifest")
        hashes = value.get("sha256")
        if not isinstance(hashes, dict) or set(hashes) != {
            "preflight.py",
            "run-preflight.cmd",
            "README.md",
            "LICENSE",
        }:
            raise ValueError("Invalid package member list")
        for name, expected in hashes.items():
            if hashlib.sha256(manifest.with_name(name).read_bytes()).hexdigest() != expected:
                raise ValueError("Package integrity mismatch")
        receipt["package_integrity"] = "passed"
    else:
        receipt["package_integrity"] = "not-packaged"
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    if sys.version_info < (3, 12):  # noqa: UP036 -- standalone package has no installer version gate
        parser.error("CPython 3.12 or later is required")
    parser.add_argument(
        "--out", type=Path, help="new JSON report; existing files are never replaced"
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="offline structure/package checks; no native calls",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=DEADLINE_SECONDS,
        help="metadata deadline, 1..30 seconds (default20)",
    )
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(), ensure_ascii=True))
        return 0
    if args.self_check:
        print(json.dumps(self_check(), indent=2))
        return 0
    if not 1 <= args.timeout <= 30:
        parser.error("--timeout must be 1..30 seconds")
    output = args.out or Path(
        "aspex-hid-preflight-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + ".json"
    )
    # Reserve the new report before loading native libraries or opening a handle.
    with output.open("x", encoding="utf-8") as stream:
        try:
            report = bounded_worker(args.timeout)
        except (InspectionError, OSError) as error:
            report = report_base()
            detail = (
                error.record()
                if isinstance(error, InspectionError)
                else {"operation": "worker-start-failed", "native_code": None}
            )
            report.update(status="failed", error=detail)
        json.dump(report, stream, indent=2, ensure_ascii=True)
        stream.write("\n")
    print(f"Report: {output.resolve()}")
    print(f"Status: {report['status']}. Descriptor inspection only; no calculator commands sent.")
    return 0 if report["status"] == "complete" else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, AssertionError) as error:
        print(f"Preflight did not complete: {type(error).__name__}", file=sys.stderr)
        raise SystemExit(2) from None
