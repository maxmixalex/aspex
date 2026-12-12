"""Private NTFS journal directory; no calculator transport or write admission.

The existing update Journal owns the state machine. This module supplies only
its immutable byte store. Publication keeps the source file handle through a
no-replace rename, flushes data and file metadata, then reopens and compares it.
It does not pretend that FlushFileBuffers is a portable directory fsync.

Native contracts: Microsoft NtCreateFile, NtSetInformationFile, FILE_RENAME_INFORMATION, File Caching,
MoveFileExW(MOVEFILE_WRITE_THROUGH), and GetSecurityInfo documentation. Actual
Windows tests are required; a Linux fake cannot establish NTFS durability.
"""

from __future__ import annotations

import ctypes
import re
import sys
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import Protocol, Self

from aspex_manager.windows import HANDLE, U16, U32, Api, integer, native_loader

MAX_BYTES = 32 * 1024 * 1024
MAX_NAMES = 32768
ALL_ACCESS = 0x1F01FF
READ_CONTROL = 0x20000
SYNCHRONIZE = 0x100000
READ_ATTRIBUTES = 0x80
REPARSE = 0x400
DIRECTORY = 0x10
BAD_ATTRIBUTES = (
    REPARSE | 0x200 | 0x800 | 0x4000
)  # Sparse/compressed/encrypted storage is outside this profile.
OPEN_REPARSE = 0x200000
WRITE_THROUGH = 2
SYNC = 0x20


class UnicodeString(ctypes.Structure):
    _fields_ = [("length", U16), ("maximum", U16), ("buffer", HANDLE)]


class ObjectAttributes(ctypes.Structure):
    _fields_ = [
        ("length", U32),
        ("root", HANDLE),
        ("name", HANDLE),
        ("attributes", U32),
        ("security", HANDLE),
        ("quality", HANDLE),
    ]


class IoStatus(ctypes.Structure):
    _fields_ = [("status", HANDLE), ("information", ctypes.c_size_t)]


class FileInfo(ctypes.Structure):
    _fields_ = [
        ("attributes", U32),
        ("created", U32 * 2),
        ("accessed", U32 * 2),
        ("written", U32 * 2),
        ("volume", U32),
        ("size_high", U32),
        ("size_low", U32),
        ("links", U32),
        ("index_high", U32),
        ("index_low", U32),
    ]


class RenameInfo(ctypes.Structure):
    _fields_ = [("replace", U32), ("root", HANDLE), ("name_bytes", U32), ("name", U16)]


@dataclass(frozen=True)
class Identity:
    volume: int
    index: int
    attributes: int
    links: int
    size: int

    def key(self) -> tuple[int, int]:
        return self.volume, self.index


def components(path: Path) -> tuple[str, ...]:
    value = str(path).replace("/", "\\")
    if not re.fullmatch(r"[A-Za-z]:\\.+", value) or len(value.encode("utf-16-le")) > 30000:
        raise ValueError("A local absolute Windows path below a drive root is required")
    parts = (value[:3], *value[3:].split("\\"))
    for part in parts[1:]:
        if (
            not part
            or part in (".", "..")
            or part[-1:] in (".", " ")
            or len(part.encode("utf-16-le")) > 510
            or re.search(r'[\x00-\x1f<>:"/\\|?*]', part)
            or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", part, re.IGNORECASE)
        ):
            raise ValueError("Journal path contains an unsafe Windows component")
    return parts


def filename(name: str) -> None:
    if re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,127}", name) is None:
        raise ValueError("Unsafe immutable journal filename")


class Boundary(Protocol):
    def open_root(self, path: str) -> int: ...
    def open_directory(self, parent: int, name: str) -> int: ...
    def create_directory(self, parent: int, parent_path: str, name: str) -> int: ...
    def open_file(self, parent: int, name: str, mode: str) -> int: ...
    def identity(self, handle: int) -> Identity: ...
    def private(self, handle: int) -> None: ...
    def names(self, handle: int) -> tuple[str, ...]: ...
    def read(self, handle: int, length: int) -> bytes: ...
    def write(self, handle: int, data: bytes) -> None: ...
    def flush(self, handle: int) -> None: ...
    def rename(self, handle: int, parent: int, name: str) -> None: ...
    def close(self, handle: int) -> None: ...


class UnknownCloseError(OSError):
    """Do not release the surrounding owner after an uncertain native close."""


def require_windows() -> None:
    if sys.platform != "win32":
        raise OSError("This journal backend requires actual Windows NTFS")


class Native:
    """Only fixed filesystem APIs; no volume/device I/O or arbitrary controls."""

    def __init__(self) -> None:
        require_windows()
        loader = native_loader()
        kernel = loader("kernel32.dll", winmode=0x800)
        advapi = loader("advapi32.dll", winmode=0x800)
        ntdll = loader("ntdll.dll", winmode=0x800)
        self.error_code = Api.function(kernel, "GetLastError", U32, [])
        self.close_handle = Api.function(kernel, "CloseHandle", U32, [HANDLE])
        self.local_free = Api.function(kernel, "LocalFree", HANDLE, [HANDLE])
        self.create = Api.function(
            ntdll,
            "NtCreateFile",
            ctypes.c_int32,
            [HANDLE, U32, HANDLE, HANDLE, HANDLE, U32, U32, U32, U32, HANDLE, U32],
        )
        self.nt_error = Api.function(ntdll, "RtlNtStatusToDosError", U32, [ctypes.c_int32])
        self.info = Api.function(kernel, "GetFileInformationByHandle", U32, [HANDLE, HANDLE])
        self.file_type = Api.function(kernel, "GetFileType", U32, [HANDLE])
        self.volume = Api.function(
            kernel,
            "GetVolumeInformationByHandleW",
            U32,
            [HANDLE, HANDLE, U32, HANDLE, HANDLE, HANDLE, HANDLE, U32],
        )
        self.drive_type = Api.function(kernel, "GetDriveTypeW", U32, [ctypes.c_wchar_p])
        self.reader = Api.function(kernel, "ReadFile", U32, [HANDLE, HANDLE, U32, HANDLE, HANDLE])
        self.writer = Api.function(kernel, "WriteFile", U32, [HANDLE, HANDLE, U32, HANDLE, HANDLE])
        self.flusher = Api.function(kernel, "FlushFileBuffers", U32, [HANDLE])
        self.setter = Api.function(
            ntdll, "NtSetInformationFile", ctypes.c_int32, [HANDLE, HANDLE, HANDLE, U32, U32]
        )
        self.mover = Api.function(
            kernel, "MoveFileExW", U32, [ctypes.c_wchar_p, ctypes.c_wchar_p, U32]
        )
        self.query = Api.function(
            ntdll,
            "NtQueryDirectoryFile",
            ctypes.c_int32,
            [
                HANDLE,
                HANDLE,
                HANDLE,
                HANDLE,
                HANDLE,
                HANDLE,
                U32,
                U32,
                ctypes.c_ubyte,
                HANDLE,
                ctypes.c_ubyte,
            ],
        )
        self.security = Api.function(
            advapi,
            "GetSecurityInfo",
            U32,
            [HANDLE, U32, U32, HANDLE, HANDLE, HANDLE, HANDLE, HANDLE],
        )
        self.control = Api.function(
            advapi, "GetSecurityDescriptorControl", U32, [HANDLE, HANDLE, HANDLE]
        )
        self.ace = Api.function(advapi, "GetAce", U32, [HANDLE, U32, HANDLE])
        self.sid_length = Api.function(advapi, "GetLengthSid", U32, [HANDLE])
        self.equal_sid = Api.function(advapi, "EqualSid", U32, [HANDLE, HANDLE])
        open_token = Api.function(advapi, "OpenProcessToken", U32, [HANDLE, U32, HANDLE])
        token_info = Api.function(
            advapi, "GetTokenInformation", U32, [HANDLE, U32, HANDLE, U32, HANDLE]
        )
        sid_string = Api.function(advapi, "ConvertSidToStringSidW", U32, [HANDLE, HANDLE])
        convert = Api.function(
            advapi,
            "ConvertStringSecurityDescriptorToSecurityDescriptorW",
            U32,
            [ctypes.c_wchar_p, U32, HANDLE, HANDLE],
        )
        token, needed, sid_text, descriptor = HANDLE(), U32(), HANDLE(), HANDLE()
        if not open_token(HANDLE(-1), 8, ctypes.byref(token)):
            raise self.error("Open current-user token")
        try:
            token_info(token, 1, None, 0, ctypes.byref(needed))
            if not 8 <= needed.value <= 8192:
                raise OSError("Invalid current-user token size")
            buffer = ctypes.create_string_buffer(needed.value)
            if not token_info(token, 1, buffer, len(buffer), ctypes.byref(needed)):
                raise self.error("Read current-user token")
            sid = HANDLE.from_buffer(buffer).value
            if sid is None or not ctypes.addressof(buffer) <= sid < ctypes.addressof(buffer) + len(
                buffer
            ):
                raise OSError("Current-user SID is outside its token buffer")
            size = integer(self.sid_length(sid))
            if not 8 <= size <= 68 or sid + size > ctypes.addressof(buffer) + len(buffer):
                raise OSError("Invalid current-user SID size")
            self.sid = ctypes.create_string_buffer(ctypes.string_at(sid, size))
            if not sid_string(self.sid, ctypes.byref(sid_text)):
                raise self.error("Convert current-user SID")
            if sid_text.value is None:
                raise OSError("Missing converted current-user SID")
            text = ctypes.wstring_at(sid_text.value)
            if re.fullmatch(r"S-1-[0-9]+(?:-[0-9]+)+", text) is None:
                raise OSError("Invalid current-user SID")
            security = f"O:{text}D:P(A;OICI;FA;;;{text})"
            length = U32()
            if not convert(security, 1, ctypes.byref(descriptor), ctypes.byref(length)):
                raise self.error("Build protected journal security")
            if descriptor.value is None or not 20 <= length.value <= 4096:
                raise OSError("Invalid journal security size")
            self.descriptor = ctypes.create_string_buffer(
                ctypes.string_at(descriptor.value, length.value)
            )
        finally:
            if descriptor.value:
                self.local_free(descriptor)
            if sid_text.value:
                self.local_free(sid_text)
            self.close(integer(token.value))

    def error(self, operation: str) -> OSError:
        code = integer(self.error_code())
        return OSError(code, f"{operation} failed (Windows error {code})")

    def _open(
        self,
        parent: int | None,
        name: str,
        access: int,
        share: int,
        disposition: int,
        options: int,
        *,
        secure: bool = False,
    ) -> int:
        raw = name.encode("utf-16-le")
        storage = ctypes.create_string_buffer(raw + b"\0\0")
        text = UnicodeString(len(raw), len(raw) + 2, ctypes.addressof(storage))
        attributes = ObjectAttributes(
            ctypes.sizeof(ObjectAttributes),
            parent,
            ctypes.addressof(text),
            0x40,
            ctypes.addressof(self.descriptor) if secure else None,
            None,
        )
        handle, status = HANDLE(), IoStatus()
        result = integer(
            self.create(
                ctypes.byref(handle),
                access,
                ctypes.byref(attributes),
                ctypes.byref(status),
                None,
                0,
                share,
                disposition,
                options,
                None,
                0,
            )
        )
        if result != 0 or handle.value is None:
            raise OSError(
                integer(self.nt_error(result)),
                f"Open journal object failed (NTSTATUS {result & 0xFFFFFFFF:08x})",
            )
        return handle.value

    def open_root(self, path: str) -> int:
        if integer(self.drive_type(path)) != 3:
            raise OSError("Journal requires a local fixed NTFS volume")
        handle = self._open(
            None, "\\??\\" + path, READ_CONTROL | SYNCHRONIZE | 0xA1, 3, 1, SYNC | OPEN_REPARSE
        )
        try:
            fs = ctypes.create_unicode_buffer(32)
            if (
                not self.volume(handle, None, 0, None, None, None, fs, len(fs))
                or fs.value != "NTFS"
            ):
                raise OSError("Journal requires the NTFS identity and access-control contract")
            return handle
        except BaseException:
            self.close(handle)
            raise

    def open_directory(self, parent: int, name: str) -> int:
        # Do not follow a final reparse point. Inspect the returned object before
        # using it as the parent of the next single-component relative open.
        return self._open(
            parent, name, READ_CONTROL | SYNCHRONIZE | 0xA1, 3, 1, SYNC | OPEN_REPARSE
        )

    def create_directory(self, parent: int, parent_path: str, name: str) -> int:
        temporary = ".aspex-journal-" + uuid.uuid4().hex
        handle = self._open(
            parent,
            temporary,
            READ_CONTROL | SYNCHRONIZE | 0xA1,
            0,
            2,
            SYNC | WRITE_THROUGH | 1,
            secure=True,
        )
        try:
            before = self.identity(handle)
            self.private(handle)
        finally:
            self.close(handle)
        source = parent_path.rstrip("\\") + "\\" + temporary
        target = parent_path.rstrip("\\") + "\\" + name
        # No replace/copy/across-volume flag. A failed/uncertain operation is
        # retained for inspection, never retried or cleaned up speculatively.
        if not self.mover("\\\\?\\" + source, "\\\\?\\" + target, 8):
            raise self.error("Publish new journal directory with write-through")
        result = self.open_directory(parent, name)
        try:
            if self.identity(result).key() != before.key():
                raise OSError("Published journal directory identity changed")
            return result
        except BaseException:
            self.close(result)
            raise

    def open_file(self, parent: int, name: str, mode: str) -> int:
        if mode == "lock":
            return self._open(
                parent,
                name,
                0xC0000000 | READ_CONTROL | SYNCHRONIZE,
                0,
                3,
                SYNC | WRITE_THROUGH | OPEN_REPARSE | 0x40,
                secure=True,
            )
        if mode == "create":
            return self._open(
                parent,
                name,
                0xC0010000 | READ_CONTROL | SYNCHRONIZE,
                1,
                2,
                SYNC | WRITE_THROUGH | OPEN_REPARSE | 0x40,
                secure=True,
            )
        if mode in ("read", "verify"):
            return self._open(
                parent,
                name,
                0x80000000 | READ_CONTROL | SYNCHRONIZE,
                7 if mode == "verify" else 1,
                1,
                SYNC | OPEN_REPARSE | 0x40,
            )
        raise ValueError("Unknown fixed journal open mode")

    def identity(self, handle: int) -> Identity:
        info = FileInfo()
        if integer(self.file_type(handle)) != 1 or not self.info(handle, ctypes.byref(info)):
            raise self.error("Read journal disk-file identity")
        return Identity(
            info.volume,
            info.index_high << 32 | info.index_low,
            info.attributes,
            info.links,
            info.size_high << 32 | info.size_low,
        )

    def private(self, handle: int) -> None:
        owner, acl, descriptor = HANDLE(), HANDLE(), HANDLE()
        result = integer(
            self.security(
                handle,
                1,
                5,
                ctypes.byref(owner),
                None,
                ctypes.byref(acl),
                None,
                ctypes.byref(descriptor),
            )
        )
        if result:
            raise OSError(result, "Read journal security failed")
        try:
            control, revision = U16(), U32()
            if (
                not descriptor.value
                or not owner.value
                or not acl.value
                or not self.control(descriptor, ctypes.byref(control), ctypes.byref(revision))
                or control.value & 0x1004 != 0x1004
                or not self.equal_sid(owner, self.sid)
            ):
                raise OSError("Journal owner or protected DACL differs")
            header = ctypes.string_at(acl.value, 8)
            if int.from_bytes(header[4:6], "little") != 1:
                raise OSError("Journal DACL must contain only its current-user grant")
            ace = HANDLE()
            if not self.ace(acl, 0, ctypes.byref(ace)) or not ace.value:
                raise self.error("Read journal access grant")
            prefix = ctypes.string_at(ace.value, 8)
            size = int.from_bytes(prefix[2:4], "little")
            if (
                prefix[0] != 0
                or prefix[1] & ~3
                or int.from_bytes(prefix[4:8], "little") != ALL_ACCESS
                or not 16 <= size <= 76
                or not self.equal_sid(ace.value + 8, self.sid)
                or size != 8 + integer(self.sid_length(ace.value + 8))
            ):
                raise OSError("Journal grants access outside the exact current user")
        finally:
            if descriptor.value:
                self.local_free(descriptor)

    def names(self, handle: int) -> tuple[str, ...]:
        result: list[str] = []
        seen: set[str] = set()
        restart = 1
        while True:
            buffer, status = ctypes.create_string_buffer(65536), IoStatus()
            code = (
                integer(
                    self.query(
                        handle,
                        None,
                        None,
                        None,
                        ctypes.byref(status),
                        buffer,
                        len(buffer),
                        12,
                        0,
                        None,
                        restart,
                    )
                )
                & 0xFFFFFFFF
            )
            restart = 0
            if code == 0x80000006:
                return tuple(result)
            if code != 0 or not 12 <= status.information <= len(buffer):
                raise OSError("Invalid bounded NTFS directory enumeration")
            data = buffer.raw[: status.information]
            offset = 0
            while True:
                if offset + 12 > len(data):
                    raise OSError("Truncated NTFS directory entry")
                next_offset = int.from_bytes(data[offset : offset + 4], "little")
                size = int.from_bytes(data[offset + 8 : offset + 12], "little")
                if size == 0 or size % 2 or size > 510 or offset + 12 + size > len(data):
                    raise OSError("Invalid NTFS directory name length")
                name = data[offset + 12 : offset + 12 + size].decode("utf-16-le")
                if name not in (".", ".."):
                    if any(c in name for c in "\0/\\:") or name in seen or len(result) >= MAX_NAMES:
                        raise OSError("Unsafe, duplicate or excessive journal directory entry")
                    result.append(name)
                    seen.add(name)
                if not next_offset:
                    break
                if next_offset % 4 or next_offset < 12 + size:
                    raise OSError("Invalid NTFS directory entry link")
                offset += next_offset

    def read(self, handle: int, length: int) -> bytes:
        data = ctypes.create_string_buffer(length + 1)
        count = U32()
        if not self.reader(handle, data, length + 1, ctypes.byref(count), None):
            raise self.error("Read immutable journal bytes")
        if count.value != length:
            raise OSError("Journal file changed length while reading")
        return data.raw[:length]

    def read_chunk(self, handle: int, length: int) -> bytes:
        if type(length) is not int or not 0 < length <= 1024 * 1024:
            raise ValueError("Bounded exact stream read required")
        data = ctypes.create_string_buffer(length)
        count = U32()
        if not self.reader(handle, data, length, ctypes.byref(count), None):
            raise self.error("Read retained backup chunk")
        if count.value != length:
            raise OSError("Retained backup changed length while reading")
        return data.raw

    def write(self, handle: int, data: bytes) -> None:
        buffer = ctypes.create_string_buffer(data)
        count = U32()
        if not self.writer(handle, buffer, len(data), ctypes.byref(count), None):
            raise self.error("Write journal temporary file")
        if count.value != len(data):
            raise OSError("Short journal write; no publication")

    def flush(self, handle: int) -> None:
        if not self.flusher(handle):
            raise self.error("Flush journal data and file metadata")

    def rename(self, handle: int, parent: int, name: str) -> None:
        raw = name.encode("utf-16-le")
        # NtSetInformationFile resolves this single component relative to the
        # retained directory handle. Avoid the Win32 path conversion performed
        # by SetFileInformationByHandle on supported Windows Server builds.
        buffer = ctypes.create_string_buffer(ctypes.sizeof(RenameInfo) + len(raw))
        info = RenameInfo.from_buffer(buffer)
        info.replace, info.root, info.name_bytes = 0, parent, len(raw)
        ctypes.memmove(ctypes.addressof(buffer) + RenameInfo.name.offset, raw, len(raw))
        status = IoStatus()
        code = integer(self.setter(handle, ctypes.byref(status), buffer, len(buffer), 10))
        if code != 0:
            raise OSError(
                integer(self.nt_error(code)),
                f"Publish journal generation without replacement failed (NTSTATUS {code & 0xFFFFFFFF:08x})",
            )

    def close(self, handle: int) -> None:
        if not self.close_handle(handle):
            code = integer(self.error_code())
            raise UnknownCloseError(code, "Close journal handle failed; retain its owner")


class WindowsDirectory:
    """Thread-owned immutable Journal store with retained ancestor handles."""

    def __init__(self, path: Path, *, create: bool, api: Boundary | None = None) -> None:
        parts = components(path)
        self._api = api if api is not None else Native()
        self._owner = threading.get_ident()
        self._handles: list[int] = []
        self._identities: list[Identity] = []
        self._members: list[int] = []
        self._lock: int | None = None
        self._directory: int | None = None
        self._failed = False
        self._close_failed = False
        try:
            handle = self._api.open_root(parts[0])
            self._hold(handle)
            parent_path = parts[0]
            for index, name in enumerate(parts[1:]):
                if create and index == len(parts) - 2:
                    handle = self._api.create_directory(handle, parent_path, name)
                else:
                    handle = self._api.open_directory(handle, name)
                self._hold(handle)
                parent_path = parent_path.rstrip("\\") + "\\" + name
            self._directory = handle
            self._api.private(handle)
            self._lock = self._api.open_file(handle, ".lock", "lock")
            self._regular(self._lock, size=0)
            self._api.flush(self._lock)
            self._check()
        except BaseException as error:
            self._failed = True
            if isinstance(error, UnknownCloseError):
                self._close_failed = True
                raise
            self.close()
            raise

    def _hold(self, handle: int) -> None:
        self._handles.append(handle)
        info = self._api.identity(handle)
        if (
            info.attributes & BAD_ATTRIBUTES
            or not info.attributes & DIRECTORY
            or not info.index
            or (self._identities and info.volume != self._identities[0].volume)
        ):
            raise OSError("Journal ancestor is redirected or changes volume")
        self._identities.append(info)

    def _check(self) -> int:
        if self._failed or self._directory is None or threading.get_ident() != self._owner:
            raise OSError("Journal owner is closed, faulted or belongs to another thread")
        for handle, expected in zip(self._handles, self._identities, strict=True):
            actual = self._api.identity(handle)
            if (
                actual.key() != expected.key()
                or actual.attributes & BAD_ATTRIBUTES
                or not actual.attributes & DIRECTORY
            ):
                raise OSError("Retained journal directory identity changed")
        self._api.private(self._directory)
        return self._directory

    def _regular(self, handle: int, *, size: int | None = None) -> Identity:
        info = self._api.identity(handle)
        self._api.private(handle)
        if (
            info.attributes & (BAD_ATTRIBUTES | DIRECTORY)
            or info.links != 1
            or not info.index
            or info.volume != self._identities[0].volume
            or info.size > MAX_BYTES
            or (size is not None and info.size != size)
        ):
            raise OSError("Journal member is linked, redirected, oversized or changed")
        return info

    def read(self, name: str) -> bytes:
        return self._read(name, "read")

    def _close_member(self, handle: int) -> None:
        try:
            self._api.close(handle)
            self._members.remove(handle)
        except BaseException:
            self._failed = self._close_failed = True
            raise

    def _read(self, name: str, mode: str) -> bytes:
        filename(name)
        handle: int | None = None
        try:
            parent = self._check()
            handle = self._api.open_file(parent, name, mode)
            self._members.append(handle)
            before = self._regular(handle)
            data = self._api.read(handle, before.size)
            if self._regular(handle) != before or len(data) != before.size:
                raise OSError("Journal changed during immutable read")
            self._check()
            return data
        except BaseException:
            self._failed = True
            raise
        finally:
            if handle is not None:
                self._close_member(handle)

    def names(self) -> tuple[str, ...]:
        try:
            result = self._api.names(self._check())
            self._check()
            return result
        except BaseException:
            self._failed = True
            raise

    def publish(self, name: str, data: bytes) -> None:
        filename(name)
        if type(data) is not bytes or len(data) > MAX_BYTES:
            raise ValueError("Oversized or non-byte journal publication")
        handle: int | None = None
        try:
            parent = self._check()
            handle = self._api.open_file(parent, ".tmp-" + uuid.uuid4().hex, "create")
            self._members.append(handle)
            before = self._regular(handle, size=0)
            self._api.write(handle, data)
            self._api.flush(handle)
            if self._regular(handle, size=len(data)).key() != before.key():
                raise OSError("Temporary journal identity changed")
            self._check()
            self._api.rename(handle, parent, name)
            self._api.flush(handle)
            after = self._regular(handle, size=len(data))
            if after.key() != before.key() or self._read(name, "verify") != data:
                raise OSError("Published journal identity or bytes differ")
            # Reopen and compare the exact file identity, not just its content.
            reopened = self._api.open_file(parent, name, "verify")
            self._members.append(reopened)
            try:
                if self._regular(reopened) != after:
                    raise OSError("Published journal name was replaced")
            finally:
                self._close_member(reopened)
            self._check()
        except BaseException:
            self._failed = True
            raise
        finally:
            if handle is not None:
                self._close_member(handle)

    def close(self) -> None:
        if threading.get_ident() != self._owner or self._close_failed:
            raise OSError("Journal close is not owned or previously failed; retain owner")
        self._failed = True
        try:
            while self._members:
                self._close_member(self._members[-1])
            if self._lock is not None:
                self._api.close(self._lock)
                self._lock = None
            while self._handles:
                self._api.close(self._handles[-1])
                self._handles.pop()
            self._directory = None
        except BaseException:
            self._close_failed = True
            raise

    def __enter__(self) -> Self:
        self._check()
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()
