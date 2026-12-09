"""Revalidate F5 wire bytes and prepare the existing reversible converter plan.

All output is private host data. The converter archive keeps its existing
format, but the capture receipt retains F5 provenance and grants no old AXUN
permission. No plan, write callback, deletion or firmware restoration is sent
to a model or physical device by this command.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

from finalizer.verify_capture import Audit
from migration.archive import read_archive, write_archive
from migration.plan import StockProfile, make_plan
from migration.snapshot import FileRecord, validate_inventory
from migration.uninstall import removal_plan, write_json_new
from tools.model_checkpoint import digest


def captured_files(run: Path, capture: dict[str, Any]) -> tuple[FileRecord, ...]:
    """Keep exact UTF16 units and ordinal-only host paths; never infer a name."""
    files: list[FileRecord] = []
    for ordinal, row in enumerate(capture["files"], 1):
        identity = row["identity"]
        name = identity["name"]
        if (
            identity["ordinal"] != ordinal
            or row["path"] != f"{ordinal:06d}.dat"
            or name["kind"] not in ("sfn-only", "valid-lfn", "opaque-utf16-sfn-open-only")
            or not name["name_utf16_hex"]
        ):
            raise ValueError("File lacks one preserved raw name and ordinal identity")
        raw_name = bytes.fromhex(name["name_utf16_hex"])
        raw = bytes.fromhex(identity["raw_slot_hex"])
        data = (run / "content-capture" / row["path"]).read_bytes()
        if (
            len(raw) != 32
            or len(data) != row["bytes"]
            or len(data) != int.from_bytes(raw[28:32], "little")
            or hashlib.sha256(data).hexdigest() != row["sha256"]
        ):
            raise ValueError("Content changed after independent wire verification")
        decoded = raw_name.decode("utf-16le", "surrogatepass")
        if decoded.encode("utf-16le", "surrogatepass") != raw_name:
            raise ValueError("Original name code units did not round-trip")
        files.append(FileRecord(decoded, data, raw[11]))
    result = tuple(files)
    validate_inventory(result)
    return result


def prepare(run: Path, image: Path, stock: Path, out: Path) -> dict[str, object]:
    if out.exists():
        raise FileExistsError("Choose a new offline plan output directory")
    # Reconstruct the original reads first. A supplied success flag alone is
    # deliberately not accepted as a substitute for this independent pass.
    audit = Audit(run, image)
    verified = audit.verify()
    files = captured_files(run, audit.capture)
    profile = StockProfile.from_image(stock.read_bytes())
    plan = make_plan(files, profile, "uninstall", remove_platform=True)
    receipt = {
        "schema": "aspex.finalizer.capture-for-offline-plan.v1",
        "verification": verified,
        "raw_file_identities": [row["identity"] for row in audit.capture["files"]],
        "report_sha256": digest(run / "report.json"),
        "wire_gzip_sha256": digest(run / "rsp-wire.jsonl.gz"),
        "events_gzip_sha256": digest(run / "fence-events.jsonl.gz"),
        "global_writer_exclusion_proven": False,
        "conversion_authorized": False,
        "source_mutation_authorized": False,
        "old_mutable_axun_authorized": False,
    }
    out.mkdir(parents=True, exist_ok=False)
    write_json_new(out / "independent-verification.json", verified)
    archive = out / "reversible-converter-input.zip"
    write_archive(archive, plan, receipt)
    reopened, reopened_receipt = read_archive(archive)
    if reopened.summary() != plan.summary() or reopened_receipt != receipt:
        raise ValueError("Reopened private converter archive differs")
    removal = removal_plan(archive)
    write_json_new(out / "typed-removal-plan.json", removal)
    result: dict[str, object] = {
        "schema": "aspex.finalizer.offline-converter-preparation.v1",
        "archive_sha256": digest(archive),
        "verification_sha256": digest(out / "independent-verification.json"),
        "removal_plan_sha256": digest(out / "typed-removal-plan.json"),
        "summary": plan.summary(),
        "all_original_bytes_in_reopened_archive": True,
        "source_writes_performed": False,
        "apply_authorized": False,
        "remaining_contracts": [
            "Independently validated exclusion of original writers at the early fence",
            "Transaction-bound fresh boot witness and device-side action authorization",
            "Pinned source-slot/SFN revalidation before every original filesystem mutation",
            "Original-filesystem adapter for AXURJNL2 durable pending intent, sync and reopen",
            "Exact redo bytes, bounded write/close/readback and restart recovery",
            "Verified complete post-transform inventory and separately selected resource purges",
            "Externally retained terminal capsule and accepted original-updater continuation",
            "Pure original firmware cold boot, retained content, HID, SAVE/OFF and second cold boot",
        ],
    }
    write_json_new(out / "preparation.json", result)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--stock-image", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.run, args.candidate_dir, args.stock_image, args.out)))


if __name__ == "__main__":
    main()
