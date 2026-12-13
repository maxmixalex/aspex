"""Bounded original-updater data-volume reads for a separately admitted census.

This borrows an existing transport and never starts, closes or grants admission
to a device. It does not alter the current three-system-image inspection flow.
Logical sectors contain no NAND OOB; updater initialization may maintain NAND.
"""

from __future__ import annotations

import struct
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from tools.windows_updater import SECTOR, Drive, WindowsReadOnly, logical_table, read_command

if TYPE_CHECKING:
    from tools.usb_updater import Host


@dataclass(frozen=True)
class DataMetadata:
    table: bytes
    drive: Drive
    sector_bytes: int


class DataVolume:
    """One owner-thread read session; any failure permanently rejects more I/O.

    The callback must finish and validate the original transport operation.
    Windows callers use ``from_windows`` to retain the existing same-handle,
    port/instance, worker deadline and durable journal checks. Model callers
    use ``from_model`` for the original BOT/SCSI path. The enclosing caller
    retains transport ownership, including its unknown-close obligations.
    """

    def __init__(self, read: Callable[[bytes, int], bytes]) -> None:
        self._read = read
        self._owner = threading.get_ident()
        self._failed = False
        self._finished = False
        try:
            self._selected = self._metadata()
            if self._metadata() != self.metadata:
                raise OSError("Data-volume metadata changed during selection")
        except BaseException:
            self._failed = True
            raise

    @classmethod
    def from_windows(cls, session: WindowsReadOnly) -> DataVolume:
        """Borrow a previously admitted Windows session; do not open another handle."""
        return cls(session._read)

    @classmethod
    def from_model(cls, host: Host) -> DataVolume:
        """Borrow an existing original-updater model host, never inspect raw NAND."""

        def read(cdb: bytes, length: int) -> bytes:
            event = host.scsi(cdb, length)
            csw = event.get("csw")
            if (
                csw is None
                or csw["signature"] != "0x53425355"
                or csw["tag"] != host.tag
                or csw["status"] != 0
                or csw["residue"] != 0
                or event.get("response_bytes") != length
            ):
                raise OSError("Original data-volume read lacks a complete successful CSW")
            return host.last_response

        return cls(read)

    @property
    def metadata(self) -> DataMetadata:
        return self._selected

    @property
    def sector_bytes(self) -> int:
        return self.metadata.sector_bytes

    @property
    def capacity_bytes(self) -> int:
        return self.metadata.drive.capacity

    def _ready(self) -> None:
        if self._failed or self._finished or threading.get_ident() != self._owner:
            raise OSError("Data-volume session is faulted, finished or used by another thread")

    def _request(self, cdb: bytes, length: int) -> bytes:
        self._ready()
        read_command(cdb, length)
        result = self._read(cdb, length)
        if type(result) is not bytes or len(result) != length:
            raise OSError("Original data-volume read length/type differs from request")
        return result

    def _metadata(self) -> DataMetadata:
        count = int.from_bytes(self._request(b"\xc0\x05" + bytes(14), 2), "big")
        if not 1 <= count <= 8:
            raise OSError("Unsupported original logical-drive count")
        table = self._request(bytes((0xC0, 5, count)) + bytes(13), 2 + 11 * count)
        if int.from_bytes(table[:2], "big") != count:
            raise OSError("Original logical-drive count changed between replies")
        drives = logical_table(table)
        candidates = [d for d in drives if d.kind == 0 or d.tag == 0x0A]
        if len(candidates) != 1 or candidates[0].kind != 0 or candidates[0].tag != 0x0A:
            raise OSError("Exactly one original type-zero/tag-0A data drive is required")
        drive = candidates[0]
        sector = int.from_bytes(
            self._request(bytes((0xC0, 0x12, drive.number)) + bytes(13), 4), "big"
        )
        if sector != SECTOR or drive.capacity % sector:
            raise OSError("Actual data-sector size/capacity is outside the 2048-byte profile")
        return DataMetadata(table, drive, sector)

    def read_sectors(self, start: int, count: int) -> bytes:
        """Read one to four sectors inside the actual selected data-drive extent."""
        try:
            self._ready()
            if (
                type(start) is not int
                or type(count) is not int
                or start < 0
                or not 1 <= count <= 4
                or start > self.capacity_bytes // self.sector_bytes - count
            ):
                raise ValueError("Data read must remain inside capacity with one to four sectors")
            cdb = (
                bytes((0xC0, 0x13, self.metadata.drive.number))
                + struct.pack(">QI", start, count)
                + b"\0"
            )
            return self._request(cdb, count * self.sector_bytes)
        except BaseException:
            self._failed = True
            raise

    def finish(self) -> None:
        """Recheck the entire drive table and data geometry, then seal this reader.

        This does not close the underlying transport, verify file contents or
        imply updater exit. A failed recheck leaves no successful census seal.
        """
        try:
            self._ready()
            if self._metadata() != self.metadata:
                raise OSError("Data-volume metadata changed during census")
            self._finished = True
        except BaseException:
            self._failed = True
            raise
