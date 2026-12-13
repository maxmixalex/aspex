#!/usr/bin/env python3
"""Deploy a compatible bootstrap SB with original C123 sector writes in EmuGII.

All three complete base images are read and matched before any write. Only
actual differing sectors are written, secondary replicas first; each complete
target is then read back. Use a stopped NAND copy. This never opens a physical
USB device. Removing the Bootstrap requires a complete validated model migration
receipt or terminal USB proof bound to the exact archive, stopped NAND and image pair.
Opt-in journal V1 supports bounded model-only continuation for non-stock targets;
it refuses exact-stock/Bootstrap-removal jobs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import sys
import time
from pathlib import Path
from typing import NotRequired, TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from firmware.compatibility import profile_path
from firmware.delta_image import SECTOR_BYTES, DeltaPlan, SectorRange, plan, ranges
from migration.receipt import validate_model_receipt
from migration.terminal_receipt import SCHEMA as TERMINAL_SCHEMA
from migration.terminal_receipt import validate_model_receipt as validate_terminal_receipt
from tools.json_data import int_value, load_object, object_value, str_value
from tools.model_checkpoint import digest
from tools.model_deploy_journal import (
    Directory,
    Journal,
    TargetProof,
    canonical,
    create_and_execute,
    execute,
    validate_target_proof,
)
from tools.model_install import main as install
from tools.model_protocol import RSPProtocol
from tools.stock_restore import PROOF_SCHEMA as STOCK_RESTORE_SCHEMA
from tools.stock_restore import validate_model_source as validate_stock_restore_source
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
    base_preimage_path: str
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
    finalizer_receipt: Path | None = None,
    stock_restore_proof: Path | None = None,
    stock_restore_evidence: Path | None = None,
    stock_restore_run: Path | None = None,
    stock_restore_backup: Path | None = None,
    model: Path | None = None,
) -> dict[str, object] | None:
    """Fail closed unless an exact-stock model removal has all its evidence."""
    evidence = (receipt, archive, before_capture, after_capture, finalizer_receipt)
    stock = (stock_restore_proof, stock_restore_evidence, stock_restore_run, stock_restore_backup)
    if not removes_bootstrap:
        if any(path is not None for path in (*evidence, *stock)):
            raise ValueError("Migration evidence is only used for exact-stock Bootstrap removal")
        return None
    if any(path is not None for path in stock):
        if any(path is not None for path in evidence):
            raise ValueError("Use one complete legacy or USB stock-restoration evidence set")
        if (
            stock_restore_proof is None
            or stock_restore_evidence is None
            or stock_restore_run is None
            or stock_restore_backup is None
            or model is None
        ):
            raise ValueError("Complete USB stock proof, evidence, terminal run and backup required")
        return validate_stock_restore_source(
            base=base,
            target=target,
            proof=stock_restore_proof,
            evidence=stock_restore_evidence,
            run=stock_restore_run,
            backup=stock_restore_backup,
            seed=seed,
            model=model,
        )
    if finalizer_receipt is not None:
        if any(path is not None for path in evidence[:4]):
            raise ValueError("Use one complete v1 migration or v2 native finalizer evidence set")
        return validate_terminal_receipt(
            finalizer_receipt, stopped_nand=seed, base_image=base, target_image=target
        )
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
        preimage = host.out / f"base-preimage-{drive}.bin"
        with preimage.open("xb") as output:
            if output.write(observed) != len(observed):
                raise OSError("Short baseline preimage write")
            output.flush()
            os.fsync(output.fileno())
        if digest(preimage) != sha(observed):
            raise ValueError("Baseline preimage readback differs from the original drive")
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
            "base_preimage_path": preimage.name,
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
    parser.add_argument(
        "--finalizer-receipt",
        type=Path,
        help="Verified native v2 terminal receipt for exact-stock model restoration",
    )
    for name in ("proof", "evidence", "run", "backup"):
        parser.add_argument(
            "--stock-restore-" + name,
            type=Path,
            help="Exact stage-nine USB stock-restoration " + name + " (all four required)",
        )
    journal_modes = parser.add_mutually_exclusive_group()
    journal_modes.add_argument("--journal-create", type=Path, help="New private model-only journal")
    journal_modes.add_argument(
        "--journal-resume", type=Path, help="Existing private model-only journal"
    )
    parser.add_argument("--journal-sha256", help="Exact immutable job SHA256 required for resume")
    parser.add_argument(
        "--journal-target-receipt",
        type=Path,
        help="Target candidate.json from the recognized image builder (create only)",
    )
    parser.add_argument(
        "--journal-bootstrap-receipt",
        type=Path,
        help="Matching bootstrap/build.py build.json (create only)",
    )
    parser.add_argument(
        "--nand-profile",
        choices=("k9f1g08u0d-cs0", "h27u1g8f2b-cs0"),
        default="k9f1g08u0d-cs0",
    )
    parser.add_argument(
        "--chip-id",
        type=lambda value: int(value, 0),
        choices=(0x37B00000, 0x37B00001, 0x37B00002),
    )
    args = parser.parse_args()
    hardware = {"nand_profile": args.nand_profile, "chip_id": args.chip_id}
    journal_path = args.journal_create or args.journal_resume
    if bool(args.journal_resume) != bool(args.journal_sha256):
        parser.error("--journal-resume requires --journal-sha256, which is only valid with resume")
    base, target = args.base.read_bytes(), args.target.read_bytes()
    proposed = plan(base, target)
    if journal_path and proposed["target"]["exact_original_image"]:
        parser.error("Journal V1 refuses exact-stock targets and Bootstrap removal")
    proof: TargetProof | None = None
    proof_paths = (args.journal_target_receipt, args.journal_bootstrap_receipt)
    if args.journal_create:
        if any(path is None for path in proof_paths):
            parser.error("--journal-create requires both target image and Bootstrap build receipts")
        proof = TargetProof(
            args.journal_target_receipt.read_bytes(), args.journal_bootstrap_receipt.read_bytes()
        )
        try:
            validate_target_proof(target, proposed["target"], proof)
        except (OSError, ValueError, KeyError, TypeError) as error:
            parser.error(str(error))
    elif any(path is not None for path in proof_paths):
        parser.error("Target build receipt options are only valid with --journal-create")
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
            finalizer_receipt=args.finalizer_receipt,
            stock_restore_proof=args.stock_restore_proof,
            stock_restore_evidence=args.stock_restore_evidence,
            stock_restore_run=args.stock_restore_run,
            stock_restore_backup=args.stock_restore_backup,
            model=args.binary,
        )
        if migration and (
            sha(base) != migration["base_image_sha256"]
            or sha(target) != migration["target_image_sha256"]
        ):
            raise ValueError("An image changed while validating its migration receipt")
        if migration and migration["schema"] in (TERMINAL_SCHEMA, STOCK_RESTORE_SCHEMA):
            span = int_value(migration["terminal_span_sectors"])
            if span < proposed["span_sectors"]:
                raise ValueError("Terminal restoration does not cover the installed image extent")
            proposed["span_sectors"] = span
            proposed["execution_requirement"] += (
                "; include the full earlier installed extent and independently verify its 0xff tail"
            )
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    if base[20:28] != target[20:28] or base[32:96] != target[32:96]:
        parser.error(
            "Different SB policy/version/header profile; use a separately reviewed deployment path"
        )

    source_paths = [
        ROOT / "tools/model_deploy.py",
        ROOT / "tools/model_deploy_journal.py",
        ROOT / "tools/model_install.py",
        ROOT / "tools/usb_updater.py",
        ROOT / "tools/usb_journal.py",
        ROOT / "tools/model_protocol.py",
        ROOT / "tools/model_identity.py",
        ROOT / "tools/model_checkpoint.py",
        ROOT / "tools/json_data.py",
        ROOT / "tools/run_resources.py",
        ROOT / "firmware/delta_image.py",
        ROOT / "firmware/build_image.py",
        ROOT / "bootstrap/build.py",
        ROOT / "catalog/tools/build_hooks.py",
        ROOT / "firmware/compatibility.py",
        ROOT / "firmware/host_load.py",
        ROOT / "firmware/sb_gate.py",
        profile_path(proposed["target"]["revision"]),
        ROOT / "firmware/updater_metadata.json",
        ROOT / "emulator/sources.lock.json",
    ]

    def current_bindings() -> dict[str, str]:
        result = {str(path.relative_to(ROOT)): digest(path) for path in source_paths}
        result.update(
            updater=digest(args.updater),
            model=digest(args.binary),
            model_hardware=sha(canonical(hardware)),
        )
        if args.binary_receipt:
            result["model_receipt"] = digest(args.binary_receipt)
        return result

    bindings = current_bindings() if journal_path else {}
    directory: Directory | None = None
    journal: Journal | None = None

    def session(
        rsp: RSPProtocol, out: Path, operation: str, firmware_path: Path
    ) -> dict[str, object]:
        if operation != "write-firmware":
            raise ValueError("Delta deployment is a write operation")
        nonlocal journal
        h = Host(rsp, out, incremental=True)
        try:
            if directory is not None:
                report = load_object(out / "run.json")
                if (
                    current_bindings() != bindings
                    or report["updater_sha256"] != bindings["updater"]
                    or report["qemu_sha256"] != bindings["model"]
                    or report.get("model_hardware") != hardware
                    or report["candidate_sha256"] != sha(target)
                    or digest(args.base) != sha(base)
                ):
                    raise ValueError("Frozen model/source/image identities changed before transfer")
            if migration is not None:
                validate_copied_removal_seed(out, migration)
                h.log["bootstrap_removal_migration"] = migration
            h.log["gdb_physical_memory_mode"] = rsp.command("Qqemu.PhyMemMode:1")
            if h.log["gdb_physical_memory_mode"] != "OK":
                raise RuntimeError("Physical host model access unavailable")
            h.enumerate()
            h.scsi(bytes.fromhex("120000002400"), 36)
            # Initial journal inventory is a full three-replica read too.
            # Use the same bounded trace and transfer pacing as execution.
            h.compact = True
            h.delay = 0.001
            if directory is not None:
                if journal is None:
                    if (
                        proof is None
                        or args.journal_target_receipt.read_bytes() != proof.image_receipt
                        or args.journal_bootstrap_receipt.read_bytes() != proof.bootstrap_receipt
                    ):
                        raise ValueError("Target proof inputs changed before initial publication")
                    report = load_object(out / "run.json")
                    nand = object_value(report["nand"], "working NAND")
                    journal = create_and_execute(
                        h,
                        directory,
                        base,
                        target,
                        bindings,
                        {
                            "source_sha256": str_value(report["seed_sha256"]),
                            "copied_nand_sha256": str_value(nand["before_sha256"]),
                        },
                        proof,
                    )
                else:
                    print(json.dumps({"journal_job_sha256": journal.job.digest}), flush=True)
                    execute(h, journal)
            else:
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
            h.finish_log()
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
    argv.extend(["--nand-profile", args.nand_profile])
    if args.chip_id is not None:
        argv.extend(["--chip-id", hex(args.chip_id)])
    for flag in ("binary_receipt", "library_path"):
        value = getattr(args, flag)
        if value:
            argv.extend(["--" + flag.replace("_", "-"), str(value)])
    metadata: dict[str, object] = {
        "mode": "compatible-system-sector-delta",
        "offline_plan": proposed,
        "original_data_volume_formatted": False,
        "physical_device_write": False,
        "model_hardware": hardware,
        "sources": {
            str(path.relative_to(ROOT)): digest(path)
            for path in [
                Path(__file__),
                ROOT / "firmware/delta_image.py",
                ROOT / "firmware/build_image.py",
                ROOT / "bootstrap/build.py",
                ROOT / "catalog/tools/build_hooks.py",
                ROOT / "firmware/compatibility.py",
                ROOT / "firmware/host_load.py",
                profile_path(proposed["target"]["revision"]),
            ]
        },
    }
    if migration is not None:
        metadata["bootstrap_removal_migration"] = migration
        metadata["migration_sources"] = {
            str(path.relative_to(ROOT)): digest(path)
            for path in sorted((ROOT / "migration").glob("*.py"))
        }
    if migration is not None and migration["schema"] == STOCK_RESTORE_SCHEMA:
        metadata["stock_restore_sources"] = {
            name: digest(ROOT / name)
            for name in (
                "tools/stock_restore.py",
                "finalizer/output_host.py",
                "finalizer/admission.py",
                "finalizer/immutable_image.py",
            )
        }
    if journal_path:
        metadata["mode"] = "compatible-system-sector-journal-v1"
        metadata["journal_path"] = str(journal_path.absolute())
        metadata["journal_sources"] = bindings
    try:
        if journal_path:
            directory = Directory(journal_path, create=bool(args.journal_create))
            if args.journal_resume:
                journal = Journal.load(directory, base, target, bindings, args.journal_sha256)
                metadata["journal_job_sha256"] = journal.job.digest
        return install(argv, session_runner=session, report_metadata=metadata)
    finally:
        if directory is not None:
            directory.close()


if __name__ == "__main__":
    raise SystemExit(main())
