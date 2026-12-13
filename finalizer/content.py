"""Capture actual original reads on bound handles, then compare a second pass.

This model observer writes only host ordinal files. It has no guest mutation,
name-based ownership inference, conversion permission or restore authority.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, BinaryIO

from finalizer.raw_directory import require
from tools.run_resources import atomic_json

CONTENT_FIELDS = ("pass", "ordinal", "size", "offset", "requested", "result", "status", "eof")
BUFFER_OFFSET = 244
BUFFER_BYTES = 3072
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
E_STATE = 0xFFFFFFFE  # AX_FENCE_E_STATE is checked against the C header in tests.
IDENTITY_FIELDS = ("ordinal", "slot_index", "token", "first_cluster", "entry_hex", "raw_slot_hex")


class ContentEvidence:
    def __init__(self, out: Path) -> None:
        self.out = out / "content-capture"
        self.out.mkdir(exist_ok=False)
        self.pass_number = 0
        self.finished: list[dict[str, Any]] = []
        self.files: list[dict[str, Any]] = []
        self.closed_files = self.total_bytes = self.reads = self.markers = 0
        self.live: dict[str, Any] | None = None
        self.pending: dict[str, int] | None = None
        self.host: BinaryIO | None = None
        self.hash = hashlib.sha256()
        self.failed: str | None = None
        self.finalized = False

    def begin_pass(self, number: int) -> None:
        require(
            number == self.pass_number + 1 <= 2
            and self.live is None
            and self.pending is None
            and len(self.finished) == self.pass_number,
            "Content pass started before the previous pass closed",
        )
        self.pass_number = number
        self.closed_files = self.total_bytes = 0

    def opened(self, identity: dict[str, Any], name: dict[str, Any]) -> None:
        require(
            self.pass_number in (1, 2)
            and self.live is None
            and self.host is None
            and identity["identity_proven"]
            and identity["ordinal"] == self.closed_files + 1 <= 65536,
            "Content open lacks a unique constructor-bound handle",
        )
        stable = {key: identity[key] for key in IDENTITY_FIELDS}
        stable["name"] = name
        size = int.from_bytes(bytes.fromhex(identity["entry_hex"])[4:8], "little")
        require(
            size <= MAX_FILE_BYTES and self.total_bytes + size <= MAX_TOTAL_BYTES,
            "Content byte budget",
        )
        ordinal = identity["ordinal"]
        path = self.out / f"{ordinal:06d}.dat"
        if self.pass_number == 2:
            require(
                ordinal <= len(self.files) and self.files[ordinal - 1]["identity"] == stable,
                "Second pass raw identity or name differs",
            )
        self.host = path.open("xb" if self.pass_number == 1 else "rb")
        self.hash = hashlib.sha256()
        self.live = {
            "identity": stable,
            "handle": identity["handle"],
            "size": size,
            "offset": 0,
            "eof": False,
            "status": 0,
            "path": path.name,
            "reads": 0,
        }

    def begin_read(
        self, handle: int, address: int, requested: int, arena: int, sequence: int
    ) -> None:
        require(self.live is not None and self.pending is None, "Read lacks one live content owner")
        assert self.live is not None
        left = self.live["size"] - self.live["offset"]
        require(
            handle == self.live["handle"]
            and not self.live["eof"]
            and not self.live["status"]
            and address == arena + BUFFER_OFFSET
            and requested == (min(left, BUFFER_BYTES) if left else 1),
            "Original read differs from bound handle, owned buffer or remaining size",
        )
        self.pending = {
            "handle": handle,
            "address": address,
            "requested": requested,
            "entry_wire_seq": sequence,
        }
        self.reads += 1

    def returned(self, value: int, sequence: int) -> None:
        require(
            self.pending is not None and "result" not in self.pending,
            "Read return lacks its actual call",
        )
        assert self.pending is not None
        self.pending.update(result=value, return_wire_seq=sequence)

    def record(self, state: dict[str, int], data: bytes) -> dict[str, Any]:
        require(
            self.live is not None and self.pending is not None and "result" in self.pending,
            "Content marker lacks an actual read entry/return",
        )
        assert self.live is not None and self.pending is not None and self.host is not None
        live, call = self.live, self.pending
        result = call["result"]
        left = live["size"] - live["offset"]
        error = (
            result
            if result & 0x80000000
            else (
                E_STATE
                if (left and (result == 0 or result > call["requested"])) or (not left and result)
                else 0
            )
        )
        eof = int(not left and not error)
        expected = {
            "pass": self.pass_number,
            "ordinal": live["identity"]["ordinal"],
            "size": live["size"],
            "offset": live["offset"],
            "requested": call["requested"],
            "result": result,
            "status": error,
            "eof": eof,
        }
        require(
            state == expected, "Guest content state differs from actual read and current identity"
        )
        length = result if 0 < result <= call["requested"] and not result & 0x80000000 else 0
        require(len(data) == length, "Observed content bytes differ from actual bounded return")
        chunk_hash = hashlib.sha256(data).hexdigest()
        if not error and not eof:
            if self.pass_number == 1:
                require(self.host.write(data) == len(data), "Short host capture write")
            else:
                require(self.host.read(len(data)) == data, "Second pass actual bytes differ")
            self.hash.update(data)
            live["offset"] += len(data)
        if eof and self.pass_number == 2:
            require(self.host.read(1) == b"", "Host capture has an extra tail")
        live.update(eof=bool(eof), status=error, reads=live["reads"] + 1)
        if error:
            self.failed = "Original read failed or did not establish exact file EOF"
        self.pending = None
        self.markers += 1
        return {"state": state, "read": call, "bytes": len(data), "sha256": chunk_hash}

    def closed(self, handle: int, result: int) -> None:
        require(
            self.live is not None and handle == self.live["handle"] and self.pending is None,
            "Content close differs from live owner or precedes read marker",
        )
        assert self.live is not None and self.host is not None
        if result:
            self.failed = "Original file close failed; owner retained"
            return
        if self.pass_number == 1:
            self.host.flush()
            os.fsync(self.host.fileno())
        self.host.close()
        self.host = None
        live = self.live
        complete = live["eof"] and not live["status"] and live["offset"] == live["size"]
        if not complete:
            self.failed = "Original file closed without complete content and independent EOF"
        else:
            row = {
                "identity": live["identity"],
                "path": live["path"],
                "bytes": live["size"],
                "sha256": self.hash.hexdigest(),
                "read_calls": live["reads"],
                "original_close": 0,
            }
            if self.pass_number == 1:
                self.files.append(row)
            else:
                expected = self.files[self.closed_files]
                require(
                    row["sha256"] == expected["sha256"] and row["bytes"] == expected["bytes"],
                    "Second pass content digest or byte count differs",
                )
            self.closed_files += 1
            self.total_bytes += live["size"]
        self.live = None

    def finish_pass(self, directory: dict[str, Any]) -> None:
        require(
            self.live is None
            and self.host is None
            and self.pending is None
            and self.failed is None,
            "Content pass still owns a file or has failed",
        )
        require(
            directory["raw_directory_eof_proven"]
            and directory["raw_entry_to_slot_proven"]
            and self.closed_files == directory["selected_entries"] > 0,
            "Content pass lacks complete raw directory EOF and all closed files",
        )
        row = {
            "pass": self.pass_number,
            "files": self.closed_files,
            "bytes": self.total_bytes,
            "directory": directory,
        }
        if self.pass_number == 2:
            previous = self.finished[0]
            require(
                row["files"] == previous["files"]
                and row["bytes"] == previous["bytes"]
                and directory["indexed_slot_stream_sha256"]
                == previous["directory"]["indexed_slot_stream_sha256"],
                "Second pass directory stream or total differs",
            )
        require(len(self.finished) == self.pass_number - 1, "Content pass finished twice")
        self.finished.append(row)
        atomic_json(self.out / "capture.json", self.summary())
        descriptor = os.open(self.out, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def summary(self) -> dict[str, Any]:
        return {
            "schema": "aspex.finalizer.readonly-content.v1",
            "files": self.files,
            "passes": self.finished,
            "actual_read_calls": self.reads,
            "content_markers": self.markers,
            "retained_file": self.live,
            "pending_read": self.pending,
            "failure": self.failed,
            "content_two_pass_proven": len(self.finished) == 2
            and self.failed is None
            and self.live is None
            and self.pending is None
            and self.reads == self.markers,
            "global_writer_exclusion_proven": False,
            "conversion_authorized": False,
            "physical_device_test": False,
        }

    def finalize(self) -> None:
        if not self.finalized:
            if self.host is not None:
                if self.pass_number == 1:
                    self.host.flush()
                    os.fsync(self.host.fileno())
                self.host.close()
                self.host = None
            atomic_json(self.out / "capture.json", self.summary())
            self.finalized = True
