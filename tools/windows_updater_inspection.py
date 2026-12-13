"""Save actual original-updater system images using the existing read-only session.

No write transport, write admission or provenance construction is imported here.
Differences are observations for independent review, never repair instructions.
"""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Callable
from dataclasses import asdict

from firmware.compatibility import check
from firmware.sb_gate import inspect
from tools.windows_updater import SECTOR, Drive, WindowsReadOnly, sha

MAX_IMAGE_BYTES = 32 * 1024 * 1024


def declared_extent(header: bytes, capacity: int) -> int:
    if (
        len(header) != SECTOR
        or header[20:26] != b"STMP\x01\x01"
        or hashlib.sha1(header[20:96]).digest() != header[:20]
    ):
        raise ValueError("No integrity-checked plaintext SB 1.1 header")
    size = int(struct.unpack_from("<I", header, 28)[0]) * 16
    if not 128 <= size <= min(capacity, MAX_IMAGE_BYTES):
        raise ValueError("Declared SB extent exceeds the bounded system drive")
    return size


def capture(
    session: WindowsReadOnly,
    original: bytes,
    revision: int,
    publish: Callable[[str, bytes], None],
    guard: Callable[[], None],
) -> dict[str, object]:
    """One bounded pass of each actual SB; no identity-equality assumption."""
    metadata = session.metadata()
    publish("logical-table.bin", metadata.table)
    publish("storage-identity.bin", session._identity)
    records: list[dict[str, object]] = []
    for drive in metadata.systems():
        name = f"system-{drive.tag:02x}"
        data = bytearray()

        def read(start: int, count: int, selected_drive: Drive = drive) -> bytes:
            guard()
            cdb = (
                bytes((0xC0, 0x13, selected_drive.number))
                + struct.pack(">QI", start, count)
                + b"\0"
            )
            return session._read(cdb, count * SECTOR)

        try:
            data.extend(read(0, 1))
            publish(name + "-header.bin", bytes(data))
            record: dict[str, object] = {**asdict(drive), "complete": False}
            try:
                size = declared_extent(bytes(data), drive.capacity)
            except ValueError as error:
                records.append({**record, "error": str(error), "header_sha256": sha(bytes(data))})
                continue
            sectors = (size + SECTOR - 1) // SECTOR
            for start in range(1, sectors, 4):
                data.extend(read(start, min(4, sectors - start)))
            image = bytes(data[:size])
            publish(name + ".bin", bytes(data))
            publish(name + ".sb", image)
            record.update(
                complete=True,
                image_bytes=size,
                image_sha256=sha(image),
                readback_bytes=len(data),
                readback_sha256=sha(bytes(data)),
                padding_ff=bytes(data[size:]) == b"\xff" * (len(data) - size),
                matches_original=image == original,
                sb_file=name + ".sb",
                readback_file=name + ".bin",
            )
            gate: dict[str, object] = {}
            try:
                inspect(image, gate)
                record["sb_gate_valid"] = True
            except ValueError as error:
                record.update(sb_gate_valid=False, sb_gate_error=str(error))
            record["sb_gate"] = gate
            try:
                record["profile"] = dict(check(image, revision=revision))
                record["profile_valid"] = True
            except ValueError as error:
                record.update(profile_valid=False, profile_error=str(error))
            records.append(record)
        except BaseException:
            if data:
                publish(name + "-partial.bin", bytes(data))
            raise
    guard()
    if session.metadata() != metadata:
        raise OSError("Logical metadata changed during inspection; no retry")
    complete = all(record["complete"] is True for record in records)
    return {
        "schema": "aspex.windows.original-updater-inspection.v1",
        "endpoint": asdict(session._endpoint),
        "storage_identity_sha256": sha(session._identity),
        "logical_table_hex": metadata.table.hex(),
        "sectors": [list(pair) for pair in metadata.sectors],
        "systems": records,
        "complete": complete,
        "all_match_original": complete and all(r.get("matches_original") is True for r in records),
        "all_sb_profile_checks_valid": complete
        and all(r.get("sb_gate_valid") is True and r.get("profile_valid") is True for r in records),
        "host_media_write_commands": 0,
        "physical_device_acceptance": False,
        "write_permission": False,
        "full_nand_backup": False,
        "updater_initialization_media_writes_excluded": False,
        "updater_exit_verified": False,
        "normal_stock_restart_verified": False,
        "safe_to_disconnect_established": False,
        "sb_gate_scope": "Existing model reset-key format consistency, not physical acceptance",
        "next_step": "Host reading has finished. Keep the calculator connected and preserve all files for the reviewed return procedure. This result does not establish updater exit or safe disconnection. / 主机读取已结束。请保持计算器连接并保留全部文件，等待审定的返回流程；此结果不证明已经退出 updater 或可以安全拔线。",
    }
