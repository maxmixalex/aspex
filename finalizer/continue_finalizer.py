"""Bind a verified stage7 external control proof into a cold model continuation."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from finalizer.admission import pack, parse
from migration.msc_format import sync_directory
from migration.terminal_receipt import verify_native_wire
from tools.json_data import load_object, object_value
from tools.model_checkpoint import NAND_BYTES, digest


def prepare(image: Path, run: Path, output: Path) -> str:
    before = parse((image / "admission.bin").read_bytes())
    candidate = load_object(image / "candidate.json")
    if before.control_proof is not None or candidate["admission_sha256"] != before.sha256:
        raise ValueError("Expected exact first-stage immutable image")
    component = Path(str(candidate["component_directory"]))
    report = load_object(run / "report.json")
    verify_native_wire(
        report, before, component / "purge-core.elf", run / "rsp-wire.jsonl.gz", precontrol=True
    )
    closed = object_value(report["closed"])
    nand = run / "nand-working.bin"
    if (
        closed.get("process_exit") != 0
        or closed.get("normal_save") is not False
        or closed["bytes"] != NAND_BYTES
        or nand.stat().st_size != NAND_BYTES
        or closed["nand_sha256"] != digest(nand)
        or report["candidate_sha256"] != candidate["candidate_sha256"]
    ):
        raise ValueError("Stage7 medium did not close without SAVE")
    proof_path = run / "control-proof.bin"
    with proof_path.open("rb") as stream:
        proof = stream.read(1025)
        os.fsync(stream.fileno())
    sync_directory(run)
    with proof_path.open("rb") as stream:
        if stream.read() != proof:
            raise ValueError("Independent reopened terminal proof differs")
    observed = object_value(report["control_proof_memory"])
    if proof.hex() != observed["raw_hex"]:
        raise ValueError("External proof differs from actual pre-unlink native bytes")
    data = pack(
        before.ready_record,
        before.segments,
        original_bytes=before.original_bytes,
        installed_bytes=before.installed_bytes,
        installed_sha256=before.installed_sha256,
        source_nand_sha256=before.source_nand_sha256,
        control_proof=proof,
    )
    with output.open("xb") as stream:
        if stream.write(data) != len(data):
            raise OSError("Short continuation package write")
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(output.parent)
    if output.read_bytes() != data:
        raise ValueError("Reopened continuation package differs")
    return digest(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("image", "run", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps({"admission_sha256": prepare(args.image, args.run, args.output)}))


if __name__ == "__main__":
    main()
