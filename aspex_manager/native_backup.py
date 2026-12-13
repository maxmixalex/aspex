"""Complete an admitted logical-volume backup without owning a device lifecycle.

The caller retains its already admitted updater session and all archive/device
owners. This module never opens, closes, returns, resets or writes the device.
A successful result is recovery evidence, not installation or removal admission.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from finalizer import backup_inventory, container_backup
from finalizer.backup_inventory import CapturedInventory, VerifiedBackup
from finalizer.native_volume import Fat16Volume
from migration.msc_format import canonical_json, hash_file, open_regular, sync_directory
from tools.windows_data_volume import DataVolume
from tools.windows_updater import WindowsReadOnly

if TYPE_CHECKING:
    from tools.usb_updater import Host


@dataclass(frozen=True)
class NativeBackup:
    backup: VerifiedBackup
    census: CapturedInventory
    container: dict[str, object]
    summary: dict[str, object]


def capture(session: WindowsReadOnly | Host, backup: VerifiedBackup, output: Path) -> NativeBackup:
    """Borrow one admitted session and publish one completed recovery result.

    Census/export failures preserve partial files without a completed result.
    The caller remains responsible for the session's fault/unknown-exit handling and for a
    separately admitted return to the original OS. Neither a successful census
    nor these output files authorize a later physical deployment.
    """
    if not isinstance(session, WindowsReadOnly):
        from tools.usb_updater import Host

        if not isinstance(session, Host):
            raise TypeError(
                "An existing admitted WindowsReadOnly or original model Host is required"
            )
    if output.exists() or output.is_symlink():
        raise FileExistsError("Choose a new complete native-backup directory")
    destination = output.resolve()
    original = backup.root.resolve(strict=True)
    if destination.is_relative_to(original) or original.is_relative_to(destination):
        raise ValueError("Keep independent recovery output separate from the verified archive")
    output.mkdir(parents=True, exist_ok=False)
    windows = isinstance(session, WindowsReadOnly)
    if isinstance(session, WindowsReadOnly):
        data = DataVolume.from_windows(session)
    else:
        data = DataVolume.from_model(session)
    volume = Fat16Volume(
        data.read_sectors, sector_bytes=data.sector_bytes, capacity_bytes=data.capacity_bytes
    )
    maintenance_source = None
    if isinstance(session, WindowsReadOnly):
        from aspex_manager.maintenance_history import source_identity

        maintenance_source = source_identity(session)
    census = backup_inventory.capture(
        volume, backup, output / "census", maintenance_source=maintenance_source
    )
    # No final recovery result may precede the same-session C005/C012 recheck.
    data.finish()
    container = container_backup.prepare(backup, census, output / "container-recovery.zip")
    files: list[dict[str, object]] = []
    for name in (
        "census/active-container.dat",
        "census/inventory.bin",
        "census/census.json",
        "container-recovery.zip",
    ):
        size, digest = hash_file(output / name)
        files.append({"path": name, "bytes": size, "sha256": digest})
    transport: dict[str, object] = {
        "kind": "windows-original-updater" if windows else "original-updater-model",
        "data_drive": asdict(data.metadata.drive),
        "sector_bytes": data.sector_bytes,
        "capacity_bytes": data.capacity_bytes,
        "logical_table_sha256": hashlib.sha256(data.metadata.table).hexdigest(),
        "metadata_recheck_equal": True,
        "commands": ["C005", "C012", "C013"],
        "maximum_read_sectors": 4,
        "session_borrowed": True,
        "session_closed": False,
        "updater_exit_verified": False,
    }
    if isinstance(session, WindowsReadOnly):
        transport.update(
            endpoint=asdict(session._endpoint),
            storage_identity_sha256=hashlib.sha256(session._identity).hexdigest(),
        )
    summary: dict[str, object] = {
        "schema": "aspex.manager.native-backup.v1",
        "status": "complete-independent-recovery-backup",
        "backup_directory": str(original),
        "backup_receipt_sha256": backup.receipt_sha256,
        "revision": backup.revision,
        "transport": transport,
        "census": census.summary,
        "container": container,
        "files": files,
        "device_writes_performed": False,
        "stock_updater_may_maintain_nand": True,
        "physical_device_acceptance": False,
        "deployment_authorized": False,
        "removal_authorized": False,
    }
    wire = canonical_json(summary) + b"\n"
    result_path = output / "result.json"
    with result_path.open("xb") as stream:
        if stream.write(wire) != len(wire):
            raise OSError("Short complete native-backup result write")
        stream.flush()
        os.fsync(stream.fileno())
    sync_directory(output)
    with open_regular(result_path) as stream:
        if stream.read(len(wire) + 1) != wire:
            raise ValueError("Complete native-backup result changed during reopening")
    return NativeBackup(backup, census, container, summary)


def prepare(
    session: WindowsReadOnly | Host,
    backup: Path,
    receipt_sha256: str,
    output: Path,
) -> NativeBackup:
    """Verify the complete v4 backup once, then use the same capture pipeline."""
    saved = backup_inventory.load_backup(backup, receipt_sha256)
    return capture(session, saved, output)
