"""Evidence-only association of an actual read-only handle with one raw SFN.

Names and file content never establish ownership. The original constructor's
directory position, its cluster argument and the final handle must all agree.
"""

from __future__ import annotations

import hashlib
import struct
from typing import Any

from finalizer.raw_directory import RawSlot, require


def position(record: bytes, offset: int) -> tuple[int, int]:
    require(len(record) == 44 and record[0] == 1, "Original handle is not active")
    sector, within = struct.unpack_from("<II", record, offset)
    drive = struct.unpack_from("<b", record, 1)[0]
    require(drive >= 0 and within < 4096, "Original handle directory position bound")
    return sector, (drive << 12) | within


class FileIdentityEvidence:
    def __init__(self, open_mode: str = "r") -> None:
        require(open_mode in ("r", "r+"), "Unsupported diagnostic open mode")
        self.open_mode = open_mode
        self.mode_bytes = open_mode.encode("ascii") + b"\0"
        self.current: dict[str, Any] | None = None
        self.attempt: dict[str, Any] | None = None
        self.constructor: dict[str, Any] | None = None
        self.live: dict[str, Any] | None = None
        self.selected = self.opens = self.bound = self.closed = self.failures = 0
        self.hash = hashlib.sha256()

    def select(self, slot: RawSlot, entry: bytes, ordinal: int) -> None:
        require(ordinal == self.selected + 1 and len(entry) == 40, "File selection order")
        self.selected = ordinal
        cluster = (int.from_bytes(slot.raw[20:22], "little") << 16) | int.from_bytes(
            slot.raw[26:28], "little"
        )
        self.current = {
            "ordinal": ordinal,
            "slot_index": slot.index,
            "token": list(slot.token),
            "first_cluster": cluster,
            "entry_hex": entry.hex(),
            "raw_slot_hex": slot.raw.hex(),
            "directory": slot.directory,
            "slot_buffer_read_wire_seq": slot.buffer_read_wire_seq,
        }

    def begin_open(self, name: bytes, mode: bytes, sequence: int) -> dict[str, Any]:
        require(
            self.current is not None and self.live is None and self.attempt is None,
            "Open lacks an exclusive selected file",
        )
        assert self.current is not None
        alias = bytes.fromhex(self.current["entry_hex"])[16:32].split(b"\0", 1)[0]
        require(
            0 < len(alias) <= 12 and all(0x21 <= byte <= 0x7E for byte in alias),
            "File alias is outside strict ASCII SFN scope",
        )
        expected = b"".join(struct.pack("<H", byte) for byte in alias) + b"\0\0"
        require(
            len(name) == 26 and name[: len(expected)] == expected and mode == self.mode_bytes,
            "Actual original open differs from selected SFN or pinned open mode",
        )
        self.opens += 1
        self.attempt = dict(
            self.current, open_entry_wire_seq=sequence, utf16_argument_hex=name.hex()
        )
        self.constructor = None
        return self.attempt

    def construct(
        self, handle: int, cluster: int, record: bytes, sequence: int, parent_sequence: int
    ) -> dict[str, Any]:
        require(
            self.attempt is not None and self.constructor is None and self.live is None,
            "Constructor lacks one open owner",
        )
        assert self.attempt is not None
        require(
            parent_sequence == self.attempt["open_entry_wire_seq"]
            and 0 <= handle < 4096
            and handle != self.attempt["directory"],
            "Constructor belongs to another open",
        )
        require(
            position(record, 16) == tuple(self.attempt["token"]),
            "Constructor directory position differs from raw SFN slot",
        )
        require(cluster == self.attempt["first_cluster"], "Constructor first cluster differs")
        self.constructor = {
            "handle": handle,
            "cluster": cluster,
            "entry_wire_seq": sequence,
            "before_hex": record.hex(),
            "copy_observed": False,
            "returned": False,
        }
        return self.constructor

    def copy_boundary(self, record: bytes, cluster: int) -> None:
        require(
            self.constructor is not None
            and record.hex() == self.constructor["before_hex"]
            and cluster == self.constructor["cluster"],
            "Constructor copy source changed",
        )
        assert self.constructor is not None
        self.constructor["copy_observed"] = True

    def constructed(self, handle: int, result: int, record: bytes) -> None:
        require(self.constructor is not None and self.attempt is not None, "No pending constructor")
        assert self.constructor is not None and self.attempt is not None
        require(
            handle == self.constructor["handle"]
            and result == 0
            and self.constructor["copy_observed"],
            "Constructor did not complete its observed copy",
        )
        self.check_constructed(record)
        self.constructor.update(returned=True, after_hex=record.hex())

    def check_constructed(self, record: bytes) -> None:
        assert self.attempt is not None
        require(
            position(record, 28) == tuple(self.attempt["token"]),
            "Opened handle saved a different directory slot",
        )
        require(
            struct.unpack_from("<I", record, 4)[0]
            == struct.unpack_from("<I", record, 12)[0]
            == self.attempt["first_cluster"],
            "Opened handle first cluster differs",
        )
        require(
            struct.unpack_from("<I", record, 8)[0] == struct.unpack_from("<I", record, 20)[0] == 0,
            "Opened handle is not at initial position",
        )
        require(
            struct.unpack_from("<I", record, 40)[0]
            == struct.unpack_from("<I", bytes.fromhex(self.attempt["entry_hex"]), 4)[0],
            "Opened handle file length differs from the selected raw entry",
        )

    def opened(self, result: int, record: bytes | None) -> dict[str, Any]:
        require(self.attempt is not None, "Open return has no observed entry")
        assert self.attempt is not None
        if result & 0x80000000:
            self.failures += 1
            failed = dict(self.attempt, open_result=result, identity_proven=False)
            if self.open_mode == "r+":
                self.live = dict(failed, unknown_original_owner=True, handle=None)
            self.attempt = None
            return failed
        # A positive original open owns a descriptor even if later identity
        # checks fail. Keep it visible; never turn a mismatch into no owner.
        self.live = dict(
            self.attempt,
            handle=result,
            identity_proven=False,
            handle_hex=record.hex() if record is not None else None,
        )
        require(
            self.constructor is not None
            and self.constructor["returned"]
            and result == self.constructor["handle"]
            and record is not None,
            "Open return lacks its natural constructor",
        )
        assert record is not None
        self.check_constructed(record)
        require(
            record[2] == (1 if self.open_mode == "r" else 3),
            "Opened file differs from pinned original handle mode",
        )
        self.live = dict(
            self.attempt,
            handle=result,
            handle_hex=record.hex(),
            constructor=self.constructor,
            identity_proven=True,
        )
        self.bound += 1
        self.hash.update(
            struct.pack("<II", self.bound, result)
            + record
            + bytes.fromhex(self.attempt["raw_slot_hex"])
        )
        self.attempt = None
        return self.live

    def close(self, handle: int, result: int) -> None:
        require(
            self.live is not None and handle == self.live["handle"],
            "Close has a different file owner",
        )
        if result:
            self.failures += 1
        else:
            self.closed += 1
            self.live = None

    def summary(self, expected: int) -> dict[str, Any]:
        proven = (
            self.selected == self.opens == self.bound == self.closed == expected > 0
            and not self.failures
            and self.live is None
            and self.attempt is None
        )
        return {
            "selected_entries": self.selected,
            "file_open_mode": self.open_mode,
            "original_open_calls": self.opens,
            "constructor_bound_handles": self.bound,
            "successfully_closed": self.closed,
            "failures": self.failures,
            "retained_file_owner": self.live,
            "handle_binding_stream_sha256": self.hash.hexdigest(),
            "opened_file_handle_to_slot_proven": proven,
            "file_contents_read": False,
            "lfn_names_resolved": False,
            "conversion_authorized": False,
        }
