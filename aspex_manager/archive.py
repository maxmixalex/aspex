"""Manager entry points for the independent mounted-volume archive workflow."""

from __future__ import annotations

import re
from pathlib import Path

from migration.msc_archive import copy_backup, verify_backup


def copy_archive(mount: Path, capture: Path, output: Path) -> dict[str, object]:
    result = copy_backup(mount, capture, output)
    return {
        **result,
        "backup_directory": str(output.resolve(strict=True)),
        "device_writes_performed": False,
        "removal_authorized": False,
        "next_step": (
            "Keep the receipt SHA-256 with this backup. Run Verify with that exact hash "
            "before safely ejecting the calculator. This backup does not authorize removal."
        ),
    }


def verify_archive(backup: Path, receipt_sha256: str) -> dict[str, object]:
    if re.fullmatch(r"[0-9a-f]{64}", receipt_sha256) is None:
        raise ValueError("Enter the exact lowercase receipt SHA-256 reported by archive-copy")
    result = verify_backup(backup, receipt_sha256)
    return {
        **result,
        "backup_directory": str(backup.resolve(strict=True)),
        "independent_readback_verified": True,
        "device_writes_performed": False,
        "removal_authorized": False,
        "next_step": (
            "Independent backup readback completed. Keep the backup and receipt hash, "
            "then safely eject the calculator using the operating system."
        ),
    }
