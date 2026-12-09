"""Host disk admission and durable reports for original-OS model runs.

These checks concern the host environment. A refusal is never a guest failure,
and passing admission is not a reservation against other host processes.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from tools.model_checkpoint import NAND_BYTES

MIB = 1024 * 1024
HOST_RESERVE_BYTES = 128 * MIB
DEFAULT_EVIDENCE_BYTES = 128 * MIB


class HostSpaceError(OSError):
    """The host cannot retain the working medium and its observation evidence."""


def atomic_json(path: Path, value: object) -> None:
    """Publish a complete, flushed report without truncating its predecessor."""
    data = (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as output:
            if output.write(data) != len(data):
                raise OSError("Short evidence report write")
            output.flush()
            os.fsync(output.fileno())
        temporary_path.replace(path)
        if sys.platform != "win32":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        temporary_path.unlink(missing_ok=True)


def check_reserve(directory: Path, reserve_bytes: int = HOST_RESERVE_BYTES) -> int:
    if reserve_bytes < 0:
        raise ValueError("Host reserve cannot be negative")
    free = shutil.disk_usage(directory).free
    if free < reserve_bytes:
        raise HostSpaceError(
            f"Host evidence storage is below reserve: {free} bytes free, "
            f"{reserve_bytes} required at {directory}. "
            "The model run is incomplete; this is not a guest product failure."
        )
    return free


def admit_run(
    directory: Path,
    *,
    working_media: int = 1,
    checkpoint_media: int = 1,
    evidence_bytes: int = DEFAULT_EVIDENCE_BYTES,
    reserve_bytes: int = HOST_RESERVE_BYTES,
) -> dict[str, object]:
    """Budget raw NAND copies, a worst-case gzip checkpoint, evidence and reserve.

    The stopped seed already exists and is not counted as a new allocation.
    Incompressible gzip can slightly exceed its input; budget another MiB per
    checkpoint. Extra Linux-host disks or external backups belong in the
    caller's evidence budget or a separate admission on their filesystem.
    """
    if min(working_media, checkpoint_media, evidence_bytes, reserve_bytes) < 0:
        raise ValueError("Run resource budgets cannot be negative")
    planned = (
        working_media * NAND_BYTES
        + checkpoint_media * (NAND_BYTES + MIB)
        + evidence_bytes
        + reserve_bytes
    )
    free = shutil.disk_usage(directory).free
    report: dict[str, object] = {
        "schema": "aspex.host-run-budget.v1",
        "directory": str(directory.resolve()),
        "working_media": working_media,
        "checkpoint_media": checkpoint_media,
        "nand_bytes": NAND_BYTES,
        "evidence_bytes": evidence_bytes,
        "reserve_bytes": reserve_bytes,
        "required_free_bytes": planned,
        "observed_free_bytes": free,
        "admitted": free >= planned,
        "space_reserved": False,
        "guest_acceptance": False,
    }
    atomic_json(directory / "host-budget.json", report)
    if free < planned:
        raise HostSpaceError(
            f"Host disk admission refused before starting the model: "
            f"{free} bytes free, {planned} budgeted at {directory}."
        )
    return report
