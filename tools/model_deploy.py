#!/usr/bin/env python3
"""Deploy a compatible bootstrap SB with original C123 sector writes in EmuGII.

All three complete base images are read and matched before any write. Only
actual differing sectors are written, secondary replicas first; each complete
target is then read back. Use a stopped NAND copy. This never opens a physical
USB device. Removing the Bootstrap requires a complete validated model migration
receipt bound to the exact file archives, stopped NAND and image pair.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import time
from pathlib import Path
from typing import NotRequired, TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from firmware.delta_image import SECTOR_BYTES, DeltaPlan, SectorRange, plan, ranges
from migration.receipt import validate_model_receipt
from tools.json_data import load_object, object_value
from tools.model_checkpoint import digest
from tools.model_install import main as install
from tools.model_protocol import RSPProtocol
from tools.usb_updater import Host

ROOT = Path(__file__).resolve().parents[1]


class DeltaTransfer(TypedDict):
    tag: str
    drive: int
    capacity_bytes: int
    sector_size: int
    preflight_reads: int
    base_matches_input: bool
    base_original_sha256: str
    base_actual_span_sha256: str
    base_actual_tail_sha256: str
    changed_sectors: int
    changed_runs: list[SectorRange]
    writes: int
    reads: int
    original_bytes_sha256: NotRequired[str]
    padded_sha256: NotRequired[str]
    matches_input: NotRequired[bool]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_removal_inputs(
    *,
    removes_bootstrap: bool,
    receipt: Path | None,
    archive: Path | None,
    before_capture: Path | None,
    after_capture: Path | None,
    seed: Path,
    base: Path,
    target: Path,
) -> dict[str, object] | None:
    """Fail closed unless an exact-stock model removal has all its evidence."""
    evidence = (receipt, archive, before_capture, after_capture)
    if not removes_bootstrap:
        if any(path is not None for path in evidence):
            raise ValueError("Migration evidence is only used for exact-stock Bootstrap removal")
        return None
    if receipt is None or archive is None or before_capture is None or after_capture is None:
        raise ValueError(
            "Removing the compatibility shim requires user-object migration; provide "
            "--migration-receipt, --migration-archive, --migration-before and --migration-after "
            "for this exact stopped --seed and image pair"
        )
    return validate_model_receipt(
        receipt,
        archive=archive,
        before_capture=before_capture,
        after_capture=after_capture,
        stopped_nand=seed,
        base_image=base,
        target_image=target,
    )


def validate_copied_removal_seed(out: Path, evidence: dict[str, object]) -> None:
    """Check the model installer's actual copy before any system-sector write.

    model_install hashes its copy and checks source stability before launching
    the original updater. Binding that record again prevents a changed source
    between our receipt validation and its copy from using a stale receipt.
    """
    report = load_object(out / "run.json")
    nand = object_value(report["nand"], "working NAND")
    if (
        report["seed_sha256"] != evidence["stopped_nand_sha256"]
        or nand["before_sha256"] != evidence["stopped_nand_sha256"]
        or nand["bytes"] != evidence["stopped_nand_bytes"]
        or report["candidate_sha256"] != evidence["target_image_sha256"]
    ):
        raise ValueError("The installer's copied NAND or target differs from the migration receipt")


def read_sectors(host: Host, drive: int, count: int) -> bytes:
    data = bytearray()
    for start in range(0, count, 4):
        take = min(4, count - start)
        cdb = bytes([0xC0, 0x13, drive]) + struct.pack(">QI", start, take) + b"\0"
        event = host.scsi(cdb, take * SECTOR_BYTES)
        if event["csw"]["residue"] or len(host.last_response) != take * SECTOR_BYTES:
            raise RuntimeError("Incomplete original system-drive read")
        data.extend(host.last_response)
    return bytes(data)


def transfer(host: Host, base: bytes, target: bytes, proposed: DeltaPlan) -> None:
    started = time.monotonic()
    host.compact = True
    host.delay = 0.001
    host.log["write_input"] = {"sha256": sha(target), "bytes": len(target)}
    host.log["delta_plan"] = proposed
    host.log["preflight_complete_before_writes"] = False
    transfers: list[DeltaTransfer] = []
    host.log["firmware_transfers"] = transfers
    host.scsi(bytes.fromhex("c00500").ljust(16, b"\0"), 2)
    count = int.from_bytes(host.last_response, "big")
    if not 0 < count <= 8:
        raise RuntimeError("Invalid original logical-drive table count")
    host.scsi(bytes([0xC0, 5, count]).ljust(16, b"\0"), 2 + 11 * count)
    table = host.last_response
    if len(table) != 2 + 11 * count or int.from_bytes(table[:2], "big") != count:
        raise RuntimeError("Incomplete original logical-drive table")
    host.log["logical_table_hex"] = table.hex()
    entries = [struct.unpack_from(">BBBQ", table, 2 + 11 * i) for i in range(count)]
    sectors = proposed["span_sectors"]
    desired = target.ljust(sectors * SECTOR_BYTES, b"\xff")
    media: dict[int, tuple[int, list[int], DeltaTransfer]] = {}
    for tag in (0x50, 0x60, 0x70):
        matches = [item for item in entries if item[1] == 1 and item[2] == tag]
        if len(matches) != 1:
            raise RuntimeError(f"No unique original system drive for tag {tag:x}")
        drive, _, _, capacity = matches[0]
        host.scsi(bytes([0xC0, 0x12, drive, 0]).ljust(16, b"\0"), 4)
        if int.from_bytes(host.last_response, "big") != SECTOR_BYTES or capacity < len(desired):
            raise RuntimeError("Unsupported actual system-drive geometry")
        observed = read_sectors(host, drive, sectors)
        if observed[: len(base)] != base:
            raise RuntimeError(f"Base mismatch in tag {tag:x}; no sectors were written")
        changed = [
            i
            for i in range(sectors)
            if observed[i * SECTOR_BYTES : (i + 1) * SECTOR_BYTES]
            != desired[i * SECTOR_BYTES : (i + 1) * SECTOR_BYTES]
        ]
        record: DeltaTransfer = {
            "tag": hex(tag),
            "drive": drive,
            "capacity_bytes": capacity,
            "sector_size": SECTOR_BYTES,
            "preflight_reads": sectors,
            "base_matches_input": True,
            "base_original_sha256": sha(observed[: len(base)]),
            "base_actual_span_sha256": sha(observed),
            "base_actual_tail_sha256": sha(observed[len(base) :]),
            "changed_sectors": len(changed),
            "changed_runs": ranges(changed),
            "writes": 0,
            "reads": 0,
        }
        media[tag] = (drive, changed, record)
        transfers.append(record)
        host.save(force=True)
        print(
            json.dumps(
                {
                    "preflight_tag": hex(tag),
                    "base_matches": True,
                    "changed_sectors": len(changed),
                    "elapsed": time.monotonic() - started,
                }
            ),
            flush=True,
        )
    host.log["preflight_complete_before_writes"] = True
    host.save(force=True)
    for tag in (0x70, 0x60, 0x50):
        drive, changed, record = media[tag]
        for run in ranges(changed, maximum=4):
            start, count = run["start"], run["count"]
            payload = desired[start * SECTOR_BYTES : (start + count) * SECTOR_BYTES]
            cdb = bytes([0xC1, 0x23, drive]) + struct.pack(">QI", start, count) + b"\0"
            event = host.scsi(cdb, len(payload), data=payload)
            if event["csw"]["residue"]:
                raise RuntimeError("Original sector write returned a nonzero residue")
            record["writes"] += count
        got = read_sectors(host, drive, sectors)
        if got != desired:
            raise RuntimeError(f"Complete target readback mismatch in tag {tag:x}")
        record.update(
            {
                "reads": sectors,
                "original_bytes_sha256": sha(got[: len(target)]),
                "padded_sha256": sha(got),
                "matches_input": sha(got[: len(target)]) == sha(target),
            }
        )
        host.save(force=True)
        print(
            json.dumps(
                {
                    "completed_tag": hex(tag),
                    "writes": record["writes"],
                    "reads": record["reads"],
                    "matches_input": True,
                    "elapsed": time.monotonic() - started,
                }
            ),
            flush=True,
        )
    host.log["completed_operation"] = (
        "three complete base replicas preflighted; differing sectors written and complete targets read back"
    )
    host.log["user_data_drive_writes"] = False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--target", type=Path, required=True)
    parser.add_argument("--updater", type=Path, required=True)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--binary-receipt", type=Path)
    parser.add_argument("--library-path", type=Path)
    parser.add_argument("--seed", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--migration-receipt", type=Path, help="Validated model-only removal receipt"
    )
    parser.add_argument("--migration-archive", type=Path, help="Exact file-level recovery archive")
    parser.add_argument("--migration-before", type=Path, help="Complete pre-migration file capture")
    parser.add_argument("--migration-after", type=Path, help="Complete post-migration file capture")
    args = parser.parse_args()
    base, target = args.base.read_bytes(), args.target.read_bytes()
    proposed = plan(base, target)
    try:
        migration = validate_removal_inputs(
            removes_bootstrap=(
                proposed["target"]["exact_original_image"]
                and not proposed["base"]["exact_original_image"]
            ),
            receipt=args.migration_receipt,
            archive=args.migration_archive,
            before_capture=args.migration_before,
            after_capture=args.migration_after,
            seed=args.seed,
            base=args.base,
            target=args.target,
        )
        if migration and (
            sha(base) != migration["base_image_sha256"]
            or sha(target) != migration["target_image_sha256"]
        ):
            raise ValueError("An image changed while validating its migration receipt")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    if base[20:28] != target[20:28] or base[32:96] != target[32:96]:
        parser.error(
            "Different SB policy/version/header profile; use a separately reviewed deployment path"
        )

    def session(
        rsp: RSPProtocol, out: Path, operation: str, firmware_path: Path
    ) -> dict[str, object]:
        if operation != "write-firmware":
            raise ValueError("Delta deployment is a write operation")
        h = Host(rsp, out)
        try:
            if migration is not None:
                validate_copied_removal_seed(out, migration)
                h.log["bootstrap_removal_migration"] = migration
            h.log["gdb_physical_memory_mode"] = rsp.command("Qqemu.PhyMemMode:1")
            if h.log["gdb_physical_memory_mode"] != "OK":
                raise RuntimeError("Physical host model access unavailable")
            h.enumerate()
            h.scsi(bytes.fromhex("120000002400"), 36)
            transfer(h, base, target, proposed)
            h.log["first_failure"] = None
        except (OSError, RuntimeError, ValueError, struct.error) as error:
            h.log["first_failure"] = repr(error)
            try:
                h.log["failure_state"] = h.state(full=True)
            except (OSError, RuntimeError, ValueError) as state_error:
                h.log["failure_state_error"] = repr(state_error)
        finally:
            try:
                h.log["gdb_physical_memory_mode_restored"] = rsp.command("Qqemu.PhyMemMode:0")
            except (OSError, RuntimeError, ValueError, struct.error) as error:
                h.log["gdb_physical_memory_mode_restore_error"] = repr(error)
                if h.log.get("first_failure") is None:
                    h.log["first_failure"] = repr(error)
            h.save(force=True)
        return h.log

    argv = [
        "--firmware",
        str(args.target),
        "--updater",
        str(args.updater),
        "--binary",
        str(args.binary),
        "--seed",
        str(args.seed),
        "--out",
        str(args.out),
    ]
    for flag in ("binary_receipt", "library_path"):
        value = getattr(args, flag)
        if value:
            argv.extend(["--" + flag.replace("_", "-"), str(value)])
    metadata: dict[str, object] = {
        "mode": "compatible-system-sector-delta",
        "offline_plan": proposed,
        "original_data_volume_formatted": False,
        "physical_device_write": False,
        "sources": {
            str(path.relative_to(ROOT)): digest(path)
            for path in [
                Path(__file__),
                ROOT / "firmware/delta_image.py",
                ROOT / "firmware/compatibility.py",
                ROOT / "firmware/host_load.py",
                ROOT / "firmware/profiles/rev19148.json",
            ]
        },
    }
    if migration is not None:
        metadata["bootstrap_removal_migration"] = migration
        metadata["migration_sources"] = {
            str(path.relative_to(ROOT)): digest(path)
            for path in sorted((ROOT / "migration").glob("*.py"))
        }
    return install(argv, session_runner=session, report_metadata=metadata)


if __name__ == "__main__":
    raise SystemExit(main())
