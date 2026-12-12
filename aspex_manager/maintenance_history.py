"""Capture maintenance ownership before either intent slot is replaced.

The caller owns the explicit pre-update read permit, Windows session and output
directory. This module neither opens a device nor closes, returns or writes it.
"""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from finalizer.native_volume import Fat16Volume
from migration.maintenance import HELPER_NAMES, INTENT_NAMES, intent_record
from migration.maintenance_history import MAX_ARTIFACT, MAX_HELPER, SCHEMA, _decode
from migration.msc_format import canonical_json
from migration.msc_v2_records import short_alias
from tools.windows_data_volume import DataVolume
from tools.windows_updater import WindowsReadOnly

SOURCE_FILES = (
    "aspex_manager/maintenance_history.py",
    "migration/maintenance_history.py",
    "migration/maintenance.py",
    "migration/snapshot.py",
    "migration/msc_format.py",
    "migration/msc_v2_records.py",
    "finalizer/native_volume.py",
    "tools/windows_data_volume.py",
    "tools/windows_updater.py",
    "runtime/tools/axf.py",
)


def source_hashes() -> dict[str, str]:
    root = Path(__file__).resolve().parents[1]
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in SOURCE_FILES}


def source_identity(session: WindowsReadOnly) -> dict[str, object]:
    if not isinstance(session, WindowsReadOnly):
        raise TypeError("An existing admitted WindowsReadOnly session is required")
    session._check()
    return {
        "kind": "windows-original-updater",
        "port_sha256": session._endpoint.port_sha256,
        "storage_identity_sha256": hashlib.sha256(session._identity).hexdigest(),
    }


def _read_files(volume: Fat16Volume, revision: int) -> list[dict[str, object]]:
    slots = volume.directory()
    found = {}
    for slot in slots:
        raw = slot.raw
        if raw[0] in (0, 0xE5) or raw[11] == 15:
            continue
        alias = short_alias(raw).decode("utf-16le").casefold()
        name = next((v for v in (*INTENT_NAMES, *HELPER_NAMES) if v.casefold() == alias), None)
        if name is not None:
            if name in found or raw[11] != 0x20 or raw[20:22] != bytes(2):
                raise ValueError(
                    "Historical reserved name is duplicated or has unexpected attributes"
                )
            found[name] = slot
    if not all(name in found for name in INTENT_NAMES):
        raise ValueError("Capture both maintenance intents before replacing the helper")
    files: list[dict[str, object]] = []

    def read(name: str) -> bytes:
        slot = found[name]
        raw = slot.raw
        size = struct.unpack_from("<I", raw, 28)[0]
        if not 0 < size <= MAX_HELPER:
            raise ValueError("Historical resource exceeds its bounded extent")
        first = struct.unpack_from("<H", raw, 26)[0]
        links = volume.chain(first)
        content = b"".join(volume.chunks(first, size))
        if len(content) != size or b"".join(volume.chunks(first, size)) != content:
            raise ValueError("Independent historical payload reads differ")
        lfns = []
        for previous in reversed(slots[: slot.index]):
            if previous.raw[11] != 15 or previous.raw[0] in (0, 0xE5):
                break
            lfns.append(previous.raw.hex())
            if len(lfns) > 20:
                raise ValueError("Historical LFN exceeds its bound")
        files.append(
            {
                "name": name,
                "bytes": size,
                "sha256": hashlib.sha256(content).hexdigest(),
                "data_hex": content.hex(),
                "sfn_index": slot.index,
                "sfn_hex": raw.hex(),
                "lfn_hex": lfns,
                "links": [list(link) for link in links],
                "two_reads_equal": True,
            }
        )
        return content

    records = [intent_record(read(name), revision=revision) for name in INTENT_NAMES]
    for bank in sorted({int(record["helper_bank"]) for record in records}):
        name = HELPER_NAMES[bank]
        if name not in found:
            raise ValueError("Referenced historical helper is absent")
        read(name)
    if volume.directory() != slots:
        raise ValueError("Historical directory changed during capture")
    return files


def capture(session: WindowsReadOnly, revision: int) -> bytes:
    """Borrow the exact pre-update session; publish only after caller close/seal."""
    identity = source_identity(session)
    if type(revision) is not int or revision not in (17818, 19148):
        raise ValueError("Unsupported original firmware revision")
    data = DataVolume.from_windows(session)
    volume = Fat16Volume(
        data.read_sectors, sector_bytes=data.sector_bytes, capacity_bytes=data.capacity_bytes
    )
    files = _read_files(volume, revision)
    metadata = volume.finish()
    data.finish()
    if source_identity(session) != identity:
        raise ValueError("Historical Windows endpoint changed")
    wire = (
        canonical_json(
            {
                "schema": SCHEMA,
                "revision": revision,
                "source": identity,
                "producer_sources": source_hashes(),
                "metadata": metadata,
                "files": files,
                "data_metadata_recheck_equal": True,
                "device_writes_performed": False,
                "removal_authorized": False,
            }
        )
        + b"\n"
    )
    if len(wire) > MAX_ARTIFACT:
        raise ValueError("Historical evidence exceeds its bounded output")
    _decode(wire)
    return wire
