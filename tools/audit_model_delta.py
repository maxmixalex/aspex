#!/usr/bin/env python3
"""Audit every delta read/write range against the complete external SB inputs.

Each original replica's captured preimage binds padding outside the base SB.
Historical runs without retained preimages require erased (0xff) padding, or
explicit independently recovered preimages whose hashes match that run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from firmware.delta_image import SECTOR_BYTES, plan
from tools.audit_model_update import audit
from tools.json_data import (
    int_value,
    list_value,
    load_object,
    object_value,
    str_value,
)
from tools.usb_journal import events, load_session

ROOT = Path(__file__).resolve().parents[1]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def baseline(
    directory: Path,
    item: dict[str, object],
    base: bytes,
    sectors: int,
    recovered: Path | None,
) -> bytes:
    """Bind actual padding; a hash-matching file cannot substitute another base."""
    if recovered is not None:
        path = recovered / f"drive-{int_value(item['drive'], 'drive')}.bin"
    elif "base_preimage_path" in item:
        path = directory / str_value(item["base_preimage_path"], "base preimage path")
    else:
        path = None
    if path is None:
        observed = base.ljust(sectors * SECTOR_BYTES, b"\xff")
    else:
        if path.stat().st_size != sectors * SECTOR_BYTES:
            raise ValueError("Captured base preimage has the wrong size")
        observed = path.read_bytes()
    if (
        observed[: len(base)] != base
        or sha(observed) != item["base_actual_span_sha256"]
        or sha(observed[len(base) :]) != item["base_actual_tail_sha256"]
    ):
        raise ValueError(
            "Captured base preimage differs; non-0xff padding needs its exact evidence"
        )
    return observed


def review(
    directory: Path, base: bytes, target: bytes, recovered_preimages: Path | None = None
) -> dict[str, object]:
    summary = audit(directory)
    report = load_object(directory / "run.json")
    if report.get("exit_code") != 0:
        raise ValueError("QEMU did not exit normally")
    expected = plan(base, target)
    deployment = object_value(report["deployment"], "deployment")
    if (
        deployment["mode"] != "compatible-system-sector-delta"
        or deployment["offline_plan"] != expected
    ):
        raise ValueError("Delta inputs do not match the executed plan")
    log = object_value(report["usb_log"], "USB log")
    usb = load_session(directory, log)
    if not usb["preflight_complete_before_writes"]:
        raise ValueError("Missing complete three-replica base preflight")
    records = {
        int_value(item["drive"], "drive"): item
        for value in list_value(usb["firmware_transfers"], "firmware_transfers")
        for item in [object_value(value, "firmware transfer")]
    }
    by_tag = {int(str_value(item["tag"], "tag"), 16): drive for drive, item in records.items()}
    sectors = expected["span_sectors"]
    desired = target.ljust(sectors * SECTOR_BYTES, b"\xff")
    originals = {
        drive: baseline(directory, item, base, sectors, recovered_preimages)
        for drive, item in records.items()
    }
    pre: dict[int, list[int]] = {drive: [] for drive in records}
    post: dict[int, list[int]] = {drive: [] for drive in records}
    written: dict[int, list[int]] = {drive: [] for drive in records}
    changes = {
        drive: [
            i
            for i in range(sectors)
            if original[i * SECTOR_BYTES : (i + 1) * SECTOR_BYTES]
            != desired[i * SECTOR_BYTES : (i + 1) * SECTOR_BYTES]
        ]
        for drive, original in originals.items()
    }
    first_write = False
    write_order: list[int] = []
    for event in events(directory, usb, "transactions"):
        if event["kind"] != "BOT/SCSI":
            continue
        cdb = bytes.fromhex(str_value(event["cdb_hex"], "cdb_hex"))
        if cdb[:2] not in (b"\xc0\x13", b"\xc1\x23"):
            continue
        drive = cdb[2]
        if drive not in records:
            raise ValueError("Delta transfer reached a non-system drive")
        changed = changes[drive]
        start, count = struct.unpack_from(">QI", cdb, 3)
        if (
            not 0 < count <= 4
            or start + count > sectors
            or event["requested_bytes"] != count * SECTOR_BYTES
        ):
            raise ValueError("Unexpected delta transfer range")
        indices = list(range(start, start + count))
        if cdb[:2] == b"\xc1\x23":
            if not first_write:
                if any(pre[drive] != list(range(sectors)) for drive in records):
                    raise ValueError("A write preceded complete baseline verification")
                first_write = True
            if not write_order or write_order[-1] != drive:
                write_order.append(drive)
            if event["direction"] != "OUT" or any(i not in changed for i in indices):
                raise ValueError("Wrote an unchanged or unexpected sector")
            written[drive].extend(indices)
        else:
            after = first_write or (not changed and len(pre[drive]) == sectors)
            phase = post if after else pre
            image = desired if after else originals[drive]
            if after and written[drive] != changed:
                raise ValueError("Readback began before all expected delta writes for this drive")
            data = image[start * SECTOR_BYTES : (start + count) * SECTOR_BYTES]
            if (
                event["direction"] != "IN"
                or event["response_bytes"] != len(data)
                or event["response_sha256"] != sha(data)
            ):
                raise ValueError("Original read response differs from the exact SB input")
            phase[drive].extend(indices)
    expected_order = [by_tag[tag] for tag in (0x70, 0x60, 0x50) if changes[by_tag[tag]]]
    if write_order != expected_order:
        raise ValueError("Secondary-first replica update order changed")
    for drive, item in records.items():
        changed = changes[drive]
        if (
            pre[drive] != list(range(sectors))
            or post[drive] != list(range(sectors))
            or written[drive] != changed
        ):
            raise ValueError("Delta transfer has missing, duplicate or extra sectors")
        if (
            item["writes"] != len(changed)
            or item["reads"] != sectors
            or item["changed_sectors"] != len(changed)
        ):
            raise ValueError("Summary does not match the transaction ledger")
    summary.update(
        schema="aspex.model-delta-audit.v1",
        auditor_sources={
            str(path.relative_to(ROOT)): sha(path.read_bytes())
            for path in [
                Path(__file__),
                ROOT / "tools/audit_model_update.py",
                ROOT / "tools/usb_journal.py",
                ROOT / "firmware/delta_image.py",
                ROOT / "firmware/compatibility.py",
                ROOT / "firmware/host_load.py",
                ROOT / "firmware/profiles/rev19148.json",
            ]
        },
        complete_base_preflight_before_writes=True,
        complete_read_responses_match_external_inputs=True,
        sector_bytes=SECTOR_BYTES,
        complete_sectors_per_replica=sectors,
        written_sectors_by_drive={str(drive): len(changed) for drive, changed in changes.items()},
        written_bytes_by_drive={
            str(drive): len(changed) * SECTOR_BYTES for drive, changed in changes.items()
        },
        actual_preflight_sha256_by_drive={
            str(drive): sha(original) for drive, original in originals.items()
        },
        unchanged_sectors_written=0,
        write_order=write_order,
        base_sha256=sha(base),
        target_sha256=sha(target),
        exit_code=report["exit_code"],
        physical_device_test=False,
    )
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--recovered-preimages",
        type=Path,
        help="Historical run's independently recovered drive-ID.bin preimages; exact hashes required",
    )
    args = parser.parse_args()
    result = review(
        args.run, args.base.read_bytes(), args.target.read_bytes(), args.recovered_preimages
    )
    with args.out.open("x") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
