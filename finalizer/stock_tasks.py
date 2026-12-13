"""Read the pinned original created-task ring while the model CPU is stopped.

The current pointer is recorded separately and is never used as the ring
head. A complete created-object set does not cover interrupt handlers,
deferred callbacks or prove that no writer can run.
"""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Callable
from typing import Any, Protocol

from finalizer.raw_directory import require

TCB_BYTES = 156
TCB_MAGIC = 0x54485244


class Reader(Protocol):
    seq: int

    def read(self, address: int, size: int) -> bytes: ...
    def word(self, address: int) -> int: ...


def collect(reader: Reader, emit: Callable[[str, dict[str, Any]], None]) -> dict[str, Any]:
    head, count = reader.word(0x1BB94), reader.word(0x1BB7C)
    current, execute = reader.word(0x1BB90), reader.word(0x1BB8C)
    header = {
        "head": head,
        "count": count,
        "current": current,
        "execute": execute,
        "wire_seq": reader.seq,
    }
    emit("original_task_list_header", header)
    require(count <= 64 and bool(head) == bool(count), "Original created-task head/count bound")
    rows: dict[int, tuple[int, int]] = {}
    stream = hashlib.sha256()
    address = head
    for index in range(count):
        require(
            address % 4 == 0 and 0x1000 <= address <= 0x80000 - TCB_BYTES,
            "Original TCB outside pinned primary RAM",
        )
        require(address not in rows, "Original task ring repeated before exact count")
        raw = reader.read(address, TCB_BYTES)
        words = struct.unpack("<39I", raw)
        following, previous = words[36:38]
        emit(
            "original_task_list_node",
            {
                "index": index,
                "address": address,
                "raw_hex": raw.hex(),
                "next": following,
                "previous": previous,
                "stack_start": words[3],
                "stack_end": words[4],
                "stack_bytes": words[5],
                "saved_sp": words[2],
                "name_pointer": words[11],
                "entry": words[18],
                "input": words[19],
                "state": words[13],
                "suspending": words[15],
                "wire_seq": reader.seq,
            },
        )
        require(words[0] == TCB_MAGIC, "Original created-task object magic differs")
        rows[address] = (following, previous)
        stream.update(struct.pack("<I", address) + raw)
        address = following
    require(address == head, "Original task ring did not close at exact count")
    for address, (following, previous) in rows.items():
        require(
            following in rows
            and previous in rows
            and rows[following][1] == address
            and rows[previous][0] == address,
            "Original task ring links are not reciprocal",
        )
    require(
        reader.word(0x1BB94) == head and reader.word(0x1BB7C) == count,
        "Original task ring changed during stopped snapshot",
    )
    result = {
        **header,
        "wire_seq": reader.seq,
        "created_objects": len(rows),
        "address_and_record_stream_sha256": stream.hexdigest(),
        "current_is_created": current in rows,
        "execute_is_created": execute in rows,
        "complete_created_ring": True,
        "interrupts_and_deferred_callbacks_enumerated": False,
        "global_writer_exclusion_proven": False,
    }
    emit("original_task_list_complete", result)
    return result
