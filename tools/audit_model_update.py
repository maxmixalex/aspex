#!/usr/bin/env python3
"""Check a model installer receipt against its original USB transaction log."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.json_data import (
    bool_value,
    decode_object,
    list_value,
    load_object,
    object_value,
    str_value,
)


def audit(directory: Path) -> dict[str, object]:
    report = load_object(directory / "run.json")
    log = object_value(report["usb_log"], "USB log")
    log_path = directory / str_value(log["path"], "USB log path")
    compressed = log_path.read_bytes()
    if hashlib.sha256(compressed).hexdigest() != log["gzip_sha256"]:
        raise ValueError("USB log compressed hash mismatch")
    raw = gzip.decompress(compressed)
    if hashlib.sha256(raw).hexdigest() != log["raw_sha256"]:
        raise ValueError("USB log raw hash mismatch")
    usb = decode_object(raw, "USB session")
    table = bytes.fromhex(str_value(usb["logical_table_hex"], "logical_table_hex"))
    count = int.from_bytes(table[:2], "big")
    if len(table) != 2 + 11 * count:
        raise ValueError("Invalid original logical drive table")
    entries = [struct.unpack_from(">BBBQ", table, 2 + 11 * index) for index in range(count)]
    system = {drive for drive, kind, tag, _ in entries if kind == 1 and tag in (0x50, 0x60, 0x70)}
    data = {drive for drive, kind, _, _ in entries if kind == 0}
    if len(system) != 3 or len(data) != 1 or system & data:
        raise ValueError("Unexpected original logical drive identities")
    operations: dict[str, int] = {}
    write_counts: dict[str, int] = {}
    metadata_counts: dict[str, int] = {}
    for value in list_value(usb["transactions"], "USB transactions"):
        event = object_value(value, "USB transaction")
        if event["kind"] != "BOT/SCSI":
            continue
        cdb = bytes.fromhex(str_value(event["cdb_hex"], "cdb_hex"))
        operation = cdb[:2].hex()
        operations[operation] = operations.get(operation, 0) + 1
        csw = object_value(event["csw"], "CSW")
        if csw["status"] or csw["residue"]:
            raise ValueError("Original updater reported a failure or incomplete transfer")
        if event["direction"] == "OUT":
            if cdb[:2] not in (b"\xc1\x23", b"\xc1\x20") or cdb[2] not in system:
                raise ValueError(
                    "An updater write targeted a non-system drive or unsupported operation"
                )
            counters = write_counts if cdb[:2] == b"\xc1\x23" else metadata_counts
            counters[str(cdb[2])] = counters.get(str(cdb[2]), 0) + 1
    transfers = [
        object_value(value, "firmware transfer")
        for value in list_value(usb["firmware_transfers"], "firmware_transfers")
    ]
    if len(transfers) != 3 or any(
        not bool_value(item["matches_input"], "matches_input")
        or item["original_bytes_sha256"] != report["candidate_sha256"]
        for item in transfers
    ):
        raise ValueError("The three full firmware readbacks did not match")
    if any(
        not bool_value(
            object_value(value, "DMA staging")["restored_before_cpu_resume"],
            "restored_before_cpu_resume",
        )
        for value in list_value(usb["staging"], "staging")
    ):
        raise ValueError("Temporary host DMA staging was not restored")
    if report.get("error") or usb["first_failure"] or not report["seed_unchanged"]:
        raise ValueError("Installation failed or changed its input seed")
    return {
        "schema": "aspex.model-update-audit.v1",
        "run_sha256": hashlib.sha256((directory / "run.json").read_bytes()).hexdigest(),
        "qemu_sha256": report["qemu_sha256"],
        "qemu_model": report.get("qemu_model"),
        "updater_sha256": report["updater_sha256"],
        "seed_sha256": report["seed_sha256"],
        "usb_log_raw_sha256": log["raw_sha256"],
        "usb_log_gzip_sha256": log["gzip_sha256"],
        "rsp_log_gzip_sha256": hashlib.sha256(
            (directory / "rsp-wire.jsonl.gz").read_bytes()
        ).hexdigest(),
        "candidate_sha256": report["candidate_sha256"],
        "system_drive_ids": sorted(system),
        "data_drive_ids": sorted(data),
        "command_counts": operations,
        "system_write_transactions": write_counts,
        "system_metadata_transactions": metadata_counts,
        "data_drive_write_transactions": 0,
        "media_erase_or_format_transactions": 0,
        "complete_replica_hashes": [item["original_bytes_sha256"] for item in transfers],
        "dma_staging_restored": True,
        "seed_unchanged": True,
        "status": "PASS",
        "scope": "original updater system-drive transfer; application retention is checked by subsequent OS execution",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    result = audit(args.run)
    text = json.dumps(result, indent=2) + "\n"
    if args.out:
        with args.out.open("x") as stream:
            stream.write(text)
    print(text, end="")


if __name__ == "__main__":
    main()
