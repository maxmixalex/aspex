#!/usr/bin/env python3
"""Audit every delta read/write range against the complete external SB inputs.

The independently audited profile currently requires erased (0xff) padding
outside the base SB. model_deploy records the actual padding hash and never
assumes it when deciding what to write.
"""

from __future__ import annotations
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import struct
import sys
from audit_model_update import audit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "firmware"))
from delta_image import plan, SECTOR_BYTES


def sha(data):
    return hashlib.sha256(data).hexdigest()


def review(directory, base, target):
    summary = audit(directory)
    report = json.loads((directory / "run.json").read_text())
    if report.get("exit_code") != 0:
        raise ValueError("QEMU did not exit normally")
    expected = plan(base, target)
    if (
        report["deployment"]["mode"] != "compatible-system-sector-delta"
        or report["deployment"]["offline_plan"] != expected
    ):
        raise ValueError("Delta inputs do not match the executed plan")
    usb = json.loads(gzip.decompress((directory / report["usb_log"]["path"]).read_bytes()))
    if not usb["preflight_complete_before_writes"]:
        raise ValueError("Missing complete three-replica base preflight")
    records = {item["drive"]: item for item in usb["firmware_transfers"]}
    by_tag = {int(item["tag"], 16): drive for drive, item in records.items()}
    sectors = expected["span_sectors"]
    original = base.ljust(sectors * SECTOR_BYTES, b"\xff")
    desired = target.ljust(sectors * SECTOR_BYTES, b"\xff")
    for item in records.values():
        if item["base_actual_span_sha256"] != sha(original):
            raise ValueError("This audit requires separately supported non-0xff base padding")
    pre, post, written = ({drive: [] for drive in records} for _ in range(3))
    changed = [item["sector"] for item in expected["changes"]]
    first_write = False
    write_order = []
    for event in usb["transactions"]:
        if event["kind"] != "BOT/SCSI":
            continue
        cdb = bytes.fromhex(event["cdb_hex"])
        if cdb[:2] not in (b"\xc0\x13", b"\xc1\x23"):
            continue
        drive = cdb[2]
        if drive not in records:
            raise ValueError("Delta transfer reached a non-system drive")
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
            image = desired if after else original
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
    if changed and write_order != [by_tag[tag] for tag in (0x70, 0x60, 0x50)]:
        raise ValueError("Secondary-first replica update order changed")
    for drive, item in records.items():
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
                ROOT / "firmware/delta_image.py",
                ROOT / "firmware/compatibility.py",
                ROOT / "firmware/profiles/rev19148.json",
            ]
        },
        complete_base_preflight_before_writes=True,
        complete_read_responses_match_external_inputs=True,
        sector_bytes=SECTOR_BYTES,
        complete_sectors_per_replica=sectors,
        written_sectors_per_replica=len(changed),
        written_bytes_per_replica=len(changed) * SECTOR_BYTES,
        unchanged_sectors_written=0,
        write_order=write_order,
        base_sha256=sha(base),
        target_sha256=sha(target),
        exit_code=report["exit_code"],
        physical_device_test=False,
    )
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = review(args.run, args.base.read_bytes(), args.target.read_bytes())
    with args.out.open("x") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
