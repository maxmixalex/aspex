"""Windows native HID transport; no replacement USB driver is needed.

The calling convention, pointer widths and overlapped I/O come from Win32.
Only the HP 39gII vendor collection with exact 64-byte reports is accepted.
No bootloader or firmware-write commands are implemented by this backend.
"""

from __future__ import annotations

import ctypes
import math
import sys
import threading
from dataclasses import dataclass
from typing import Protocol, cast

from aspex_manager.protocol import REPORT_BYTES, validate_report

U16 = ctypes.c_uint16
U32 = ctypes.c_uint32
HANDLE = ctypes.c_void_p
INVALID_HANDLE = ctypes.c_void_p(-1).value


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


class Overlapped(ctypes.Structure):
    _fields_ = [
        ("internal", ctypes.c_size_t),
        ("internal_high", ctypes.c_size_t),
        ("offset", U32),
        ("offset_high", U32),
        ("event", HANDLE),
    ]


class PendingInput:
    """Own every address passed to one overlapped read until it completes."""

    def __init__(self) -> None:
        # Allocate Python-owned memory before acquiring the native event.
        self.overlapped = Overlapped()
        self.data = ctypes.create_string_buffer(REPORT_BYTES)
        self.count = U32()
        self.event: int | None = None
        self.issued = False
        self.completed = False


class NativeFunction(Protocol):
    argtypes: list[object]
    restype: object

    def __call__(self, *args: object) -> object: ...


class NativeLoader(Protocol):
    def __call__(self, name: str, *, winmode: int) -> ctypes.CDLL: ...


def native_loader() -> NativeLoader:
    if sys.platform != "win32":
        raise OSError("Physical USB access is available on Windows; use the model elsewhere")
    return cast(NativeLoader, ctypes.WinDLL)


def integer(value: object) -> int:
    if not isinstance(value, int):
        raise OSError("Windows returned an invalid scalar or handle")
    return value


class Api:
    def __init__(self) -> None:
        # WinDLL is available only on Windows. This small typed FFI boundary
        # retains stdcall on 32-bit hosts and the native Windows x64 convention.
        loader = native_loader()
        self.kernel = loader("kernel32.dll", winmode=0x800)
        self.hid = loader("hid.dll", winmode=0x800)
        self.setup = loader("setupapi.dll", winmode=0x800)
        self.get_error = self.function(self.kernel, "GetLastError", U32, [])
        self.create_file = self.function(
            self.kernel,
            "CreateFileW",
            HANDLE,
            [ctypes.c_wchar_p, U32, U32, HANDLE, U32, U32, HANDLE],
        )
        self.close_handle = self.function(self.kernel, "CloseHandle", U32, [HANDLE])
        self.get_guid = self.function(self.hid, "HidD_GetHidGuid", None, [HANDLE])
        self.get_attributes = self.function(
            self.hid, "HidD_GetAttributes", ctypes.c_ubyte, [HANDLE, HANDLE]
        )
        self.get_preparsed = self.function(
            self.hid, "HidD_GetPreparsedData", ctypes.c_ubyte, [HANDLE, HANDLE]
        )
        self.free_preparsed = self.function(
            self.hid, "HidD_FreePreparsedData", ctypes.c_ubyte, [HANDLE]
        )
        self.get_caps = self.function(self.hid, "HidP_GetCaps", ctypes.c_int32, [HANDLE, HANDLE])
        self.set_output = self.function(
            self.hid, "HidD_SetOutputReport", ctypes.c_ubyte, [HANDLE, HANDLE, U32]
        )
        self.get_devices = self.function(
            self.setup, "SetupDiGetClassDevsW", HANDLE, [HANDLE, ctypes.c_wchar_p, HANDLE, U32]
        )
        self.enum_interfaces = self.function(
            self.setup, "SetupDiEnumDeviceInterfaces", U32, [HANDLE, HANDLE, HANDLE, U32, HANDLE]
        )
        self.get_detail = self.function(
            self.setup,
            "SetupDiGetDeviceInterfaceDetailW",
            U32,
            [HANDLE, HANDLE, HANDLE, U32, HANDLE, HANDLE],
        )
        self.destroy_devices = self.function(
            self.setup, "SetupDiDestroyDeviceInfoList", U32, [HANDLE]
        )
        self.create_event = self.function(
            self.kernel, "CreateEventW", HANDLE, [HANDLE, U32, U32, ctypes.c_wchar_p]
        )
        self.read_file = self.function(
            self.kernel, "ReadFile", U32, [HANDLE, HANDLE, U32, HANDLE, HANDLE]
        )
        self.wait = self.function(self.kernel, "WaitForSingleObject", U32, [HANDLE, U32])
        self.cancel = self.function(self.kernel, "CancelIoEx", U32, [HANDLE, HANDLE])
        self.get_result = self.function(
            self.kernel, "GetOverlappedResult", U32, [HANDLE, HANDLE, HANDLE, U32]
        )

    @staticmethod
    def function(
        library: ctypes.CDLL, name: str, result: object, arguments: list[object]
    ) -> NativeFunction:
        function = cast(NativeFunction, getattr(library, name))
        function.argtypes = arguments
        function.restype = result
        return function

    def error(self, operation: str, code: int | None = None) -> OSError:
        if code is None:
            code = integer(self.get_error())
        return OSError(code, f"{operation} failed (Windows error {code})")

    def open(self, path: str, *, writable: bool) -> int:
        handle = self.create_file(path, 0xC0000000 if writable else 0, 3, None, 3, 0x40000000, None)
        if handle is None or handle == INVALID_HANDLE:
            raise self.error("Open HP 39gII; close HP Connectivity Kit and try again")
        return integer(handle)

    def capabilities(self, handle: int) -> Capabilities:
        pointer = HANDLE()
        if not self.get_preparsed(handle, ctypes.byref(pointer)):
            raise self.error("Read HID descriptor")
        try:
            caps = Capabilities()
            if integer(self.get_caps(pointer, ctypes.byref(caps))) != 0x00110000:
                raise OSError("Windows could not parse the HID collection")
            return caps
        finally:
            self.free_preparsed(pointer)


@dataclass(frozen=True)
class Device:
    path: str
    vendor_id: int
    product_id: int
    usb_release: int
    usage_page: int
    usage: int
    input_bytes: int
    output_bytes: int


def describe(api: Api, path: str, handle: int) -> Device:
    attributes = Attributes()
    attributes.size = ctypes.sizeof(attributes)
    if not api.get_attributes(handle, ctypes.byref(attributes)):
        raise api.error("Read HID identity")
    caps = api.capabilities(handle)
    return Device(
        path,
        attributes.vendor,
        attributes.product,
        attributes.release,
        caps.usage_page,
        caps.usage,
        caps.input_bytes,
        caps.output_bytes,
    )


def validate_device(device: Device) -> None:
    if (
        device.vendor_id,
        device.product_id,
        device.usage_page,
        device.usage,
        device.input_bytes,
        device.output_bytes,
    ) != (0x03F0, 0xD507, 0xFF00, 1, 64, 64):
        raise OSError("This is not the supported original HP 39gII HID collection")


def enumerate_devices() -> list[Device]:
    api = Api()
    guid = Guid()
    api.get_guid(ctypes.byref(guid))
    devices = api.get_devices(ctypes.byref(guid), None, None, 0x12)
    if devices is None or devices == INVALID_HANDLE:
        raise api.error("Enumerate HID collections")
    result = []
    try:
        index = 0
        while True:
            interface = InterfaceData()
            interface.size = ctypes.sizeof(interface)
            if not api.enum_interfaces(
                devices, None, ctypes.byref(guid), index, ctypes.byref(interface)
            ):
                if integer(api.get_error()) == 259:
                    break
                raise api.error("Enumerate HID interface")
            index += 1
            required = U32()
            api.get_detail(devices, ctypes.byref(interface), None, 0, ctypes.byref(required), None)
            if integer(api.get_error()) != 122 or required.value < 8:
                raise api.error("Measure HID interface path")
            buffer = ctypes.create_string_buffer(required.value)
            ctypes.cast(buffer, ctypes.POINTER(U32))[0] = 8 if ctypes.sizeof(HANDLE) == 8 else 6
            if not api.get_detail(
                devices, ctypes.byref(interface), buffer, required.value, None, None
            ):
                raise api.error("Read HID interface path")
            path = ctypes.wstring_at(ctypes.addressof(buffer) + 4)
            # Only open the device requested by this application. Other HID
            # collections can include keyboards and unrelated personal devices.
            if "vid_03f0&pid_d507" not in path.lower():
                continue
            handle = api.open(path, writable=False)
            try:
                device = describe(api, path, handle)
                validate_device(device)
                result.append(device)
            finally:
                api.close_handle(handle)
    finally:
        api.destroy_devices(devices)
    return result


class WindowsHid:
    def __init__(self, device: Device) -> None:
        validate_device(device)
        self._lock = threading.RLock()
        self._pending: PendingInput | None = None
        self.api = Api()
        self.handle: int | None = self.api.open(device.path, writable=True)
        try:
            validate_device(describe(self.api, device.path, self.handle))
        except BaseException:
            self.close()
            raise

    def send_report(self, data: bytes) -> None:
        validate_report(data)
        with self._lock:
            if self.handle is None:
                raise OSError("The calculator connection is closed")
            if self._pending is not None:
                raise OSError("An input request still owns this connection; close it first")
            buffer = ctypes.create_string_buffer(data, REPORT_BYTES)
            if not self.api.set_output(self.handle, buffer, len(data)):
                raise self.api.error("Send HID control output report")

    def _release_input(self) -> BaseException | None:
        """Drain first; a second Ctrl+C cannot release a live kernel buffer.

        GetOverlappedResult(TRUE) may finish with ERROR_OPERATION_ABORTED.
        OVERLAPPED.Internal != STATUS_PENDING is the documented
        HasOverlappedIoCompleted condition, including error completions.
        Unresolved native errors retain the owner and event for close/retry.
        """
        request = self._pending
        if request is None:
            return None
        interruption: BaseException | None = None
        while request.issued and not request.completed:
            try:
                self.api.cancel(self.handle, ctypes.byref(request.overlapped))
                finished = self.api.get_result(
                    self.handle, ctypes.byref(request.overlapped), ctypes.byref(request.count), 1
                )
                if finished or request.overlapped.internal != 0x103:
                    request.completed = True
                else:
                    raise self.api.error("Drain canceled HID input report")
            except (KeyboardInterrupt, SystemExit) as error:
                # Cancellation is idempotent. If an interrupt arrives as the
                # native call returns, repeat the completion observation.
                if interruption is None:
                    interruption = error
        # No outstanding IRP can now reference the buffer or event. Clear
        # ownership before closing the handle so an interrupted CloseHandle
        # is never retried against a potentially recycled handle value.
        self._pending = None
        event = request.event
        request.event = None
        if event is not None:
            self.api.close_handle(event)
        return interruption

    def read_report(self, timeout: float = 4) -> bytes:
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("A finite positive input deadline is required")
        # Clamp before multiplying: a finite float can overflow at * 1000.
        milliseconds = max(1, math.ceil(min(timeout, 0xFFFFFFFE / 1000) * 1000))
        with self._lock:
            if self.handle is None:
                raise OSError("The calculator connection is closed")
            if self._pending is not None:
                raise OSError("An input request still owns this connection; close it first")
            request = PendingInput()
            self._pending = request
            body_failed = False
            try:
                event = self.api.create_event(None, 1, 0, None)
                if event is None:
                    raise self.api.error("Create HID input event")
                request.event = integer(event)
                request.overlapped.event = request.event
                # Ownership and the possible-pending state precede the FFI
                # call. Python may deliver Ctrl+C immediately as it returns.
                request.issued = True
                if self.api.read_file(
                    self.handle,
                    request.data,
                    REPORT_BYTES,
                    ctypes.byref(request.count),
                    ctypes.byref(request.overlapped),
                ):
                    request.completed = True
                else:
                    code = integer(self.api.get_error())
                    if code != 997:
                        request.completed = True
                        raise self.api.error("Read HID input report", code)
                    status = integer(self.api.wait(event, milliseconds))
                    if status == 258:
                        raise TimeoutError("The calculator did not send an input report")
                    if status:
                        raise self.api.error("Wait for HID input report")
                    if not self.api.get_result(
                        self.handle,
                        ctypes.byref(request.overlapped),
                        ctypes.byref(request.count),
                        0,
                    ):
                        request.completed = request.overlapped.internal != 0x103
                        raise self.api.error("Complete HID input report")
                    request.completed = True
                if request.count.value != REPORT_BYTES:
                    raise OSError(f"Short HID input report: {request.count.value} bytes")
                return request.data.raw
            except BaseException:
                body_failed = True
                raise
            finally:
                interruption = self._release_input()
                if interruption is not None and not body_failed:
                    raise interruption

    def close(self) -> None:
        with self._lock:
            interruption = self._release_input()
            if self.handle is not None:
                handle = self.handle
                self.handle = None
                self.api.close_handle(handle)
            if interruption is not None:
                raise interruption
