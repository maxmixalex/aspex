"""Read bounded captured AXURJNL2 slots; never open a device or authorize apply."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from migration.msc_format import open_regular
from migration.removal_protocol import RECORD_BYTES, Binding, classify_pair, decode


def read_slot(path: Path) -> tuple[bytes, tuple[int, ...]]:
    with open_regular(path) as stream:
        before = os.fstat(stream.fileno())
        data = stream.read(RECORD_BYTES + 1)
        after = os.fstat(stream.fileno())

    def identity(value: os.stat_result) -> tuple[int, ...]:
        return (
            value.st_dev,
            value.st_ino,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
        )

    if before.st_size > RECORD_BYTES or len(data) > RECORD_BYTES:
        raise ValueError("A journal slot cannot exceed 512 bytes")
    if identity(before) != identity(after) or len(data) != before.st_size:
        raise ValueError("Journal input changed or was short while reading")
    return data, identity(after)


def inspect_pair(first: Path | None, second: Path | None) -> dict[str, object]:
    """None is an explicit host-supplied absence claim, never an I/O fallback."""
    paths = (first, second)
    observed = tuple(read_slot(path) if path is not None else None for path in paths)
    repeated = tuple(read_slot(path) if path is not None else None for path in paths)
    if observed != repeated:
        raise ValueError("Journal pair changed between independent reopened reads")
    wires = tuple(row[0] if row is not None else None for row in observed)
    state, selected = classify_pair(*wires)
    slots: list[dict[str, object]] = []
    for index, (path, wire) in enumerate(zip(paths, wires, strict=True)):
        row: dict[str, object] = {"slot": index}
        if wire is None:
            row.update(state="supplied-absent", absence_proven_on_device=False)
        else:
            row.update(path=str(path), bytes=len(wire), sha256=hashlib.sha256(wire).hexdigest())
            try:
                record = decode(wire)
            except (ValueError, TypeError) as error:
                row.update(state="corrupt", error=str(error))
            else:
                row.update(
                    state="valid",
                    generation=record.generation,
                    phase=record.phase.name,
                    transaction_hex=record.transaction.hex(),
                    capture_sequence=record.capture_sequence,
                    boot_sequence=record.boot_sequence,
                    cursor=record.cursor,
                    total=record.total,
                    typed=record.typed,
                    status=record.status,
                    bindings={binding.name: record.hashes[binding].hex() for binding in Binding},
                )
        slots.append(row)
    return {
        "schema": "aspex.removal-journal-inspection.v1",
        "scope": "captured host files and explicitly supplied absence claims",
        "structural_state": state.name,
        "selected_slot": selected,
        "slots": slots,
        "present_file_rereads_match": True,
        "device_io_performed": False,
        "durability_barrier_verified": False,
        "external_bindings_verified": False,
        "startup_witness_verified": False,
        "apply_authorized": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for slot in range(2):
        choice = parser.add_mutually_exclusive_group(required=True)
        choice.add_argument(f"--slot{slot}", type=Path)
        choice.add_argument(f"--slot{slot}-absent", action="store_true")
    args = parser.parse_args()
    try:
        report = inspect_pair(args.slot0, args.slot1)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
