"""Bind verified stage-seven evidence into an immutable cold continuation.

Creating this package does not authorize a device write. Model wire evidence
and replayed USB evidence remain separate inputs with separate validators.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from finalizer.admission import Admission, pack, parse
from finalizer.output_host import verify_output
from migration.msc_format import sync_directory
from migration.terminal_receipt import verify_native_wire
from tools.json_data import load_object, object_value, str_value
from tools.model_checkpoint import NAND_BYTES, digest


def first_stage(image: Path) -> tuple[Admission, dict[str, object]]:
    before = parse((image / "admission.bin").read_bytes())
    candidate = load_object(image / "candidate.json")
    if before.control_proof is not None or candidate["admission_sha256"] != before.sha256:
        raise ValueError("Expected exact first-stage immutable image")
    return before, candidate


def publish(before: Admission, proof: bytes, output: Path) -> str:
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


def prepare(image: Path, run: Path, output: Path) -> str:
    """Retain the existing exact model execution and stopped-NAND checks."""
    before, candidate = first_stage(image)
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
    return publish(before, proof, output)


def prepare_usb(image: Path, usb_output: Path, output: Path) -> str:
    """Prepare bytes from two complete USB reads, never from a host status flag.

    The USB receipt proves the exported immutable native terminal bytes. It
    does not prove controller detachment, physical compatibility, backup
    admission, or permission to install the resulting continuation image.
    Those checks belong to the separate device deployment gate.
    """
    before, _ = first_stage(image)
    verified = verify_output(usb_output, before)
    proof_path = usb_output / "control-proof.bin"
    proof = proof_path.read_bytes()
    expected = object_value(object_value(verified["files"])["control-proof.bin"])
    if len(proof) != 1024 or hashlib.sha256(proof).hexdigest() != str_value(expected["sha256"]):
        raise ValueError("USB control proof changed after independent verification")
    # pack revalidates the actual proof and all unchanged admission segments.
    return publish(before, proof, output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("image", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    evidence = parser.add_mutually_exclusive_group(required=True)
    evidence.add_argument(
        "--run", type=Path, help="Closed model run with independently checked RSP wire"
    )
    evidence.add_argument(
        "--usb-output", type=Path, help="Complete independently reopened USB output directory"
    )
    args = parser.parse_args()
    value = (
        prepare_usb(args.image, args.usb_output, args.output)
        if args.usb_output
        else prepare(args.image, args.run, args.output)
    )
    print(json.dumps({"admission_sha256": value}))


if __name__ == "__main__":
    main()
