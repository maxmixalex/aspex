"""Read the existing original USB binding gate at the first natural F entry.

No callback, controller, monitor, allocator or original worker is invoked. A
matching snapshot is only the admission prerequisite for a later RAM transport
experiment; it does not prove early initialization, DMA or detach behavior.
"""

from __future__ import annotations

import hashlib
import struct
from collections.abc import Callable
from typing import Any, Protocol

from finalizer import usb_environment

EXPECTED_TABLE = (
    0x2A,
    0x105571,
    0x28,
    0x3B6883,
    0x12,
    0x3B722D,
    0x25,
    0x3B6F35,
    0x23,
    0x3B6E61,
    0xA8,
    0x3B688D,
    0x88,
    0x3B6897,
    0x0A,
    0x105567,
    0xAA,
    0x10557B,
    0x8A,
    0x105585,
    0x03,
    0x3B6DB1,
    0x00,
    0x3B6CB1,
    0x1A,
    0x3B7061,
    0x5A,
    0x3B7133,
    0x1B,
    0x3B6D39,
    0x1E,
    0x3B703D,
    0x00,
    0x3B6CB1,
    0x2F,
    0x3B6C8D,
    0x00FFFFFF,
    0,
)
REGIONS = {
    "usb_flags": (0x1ABC0, 20),
    "connection_mode": (0x11488, 4),
    "monitor": (0x1150C, 44),
    "msc_task_readiness": (0x193A8, 4),
    "workers": (0x1C3AC, 8),
    "scsi_table": (0x5CF8, 152),
    "msc_state_prefix": (0x34250, 64),
    **usb_environment.REGIONS,
}


class Reader(Protocol):
    seq: int

    def read(self, address: int, size: int) -> bytes: ...


class AdmissionCaptured(Exception):  # noqa: N818 -- expected host stop, not a guest error
    """Expected host stop BEFORE F executes its first instruction."""


def assess(regions: dict[str, bytes]) -> dict[str, Any]:
    if set(regions) != set(REGIONS) or any(
        len(regions[name]) != extent for name, (_, extent) in REGIONS.items()
    ):
        raise ValueError("Incomplete early USB RAM snapshot")
    flags = regions["usb_flags"]
    mode = int.from_bytes(regions["connection_mode"], "little")
    monitor = struct.unpack("<11I", regions["monitor"])
    readiness = int.from_bytes(regions["msc_task_readiness"], "little")
    workers, queue0 = struct.unpack("<2I", regions["workers"])
    environment = usb_environment.assess(regions, queue0)
    platform = int.from_bytes(flags[12:16], "little")
    initialized, stop, disconnected = flags[16], flags[1], flags[0]
    checks = {
        "original_platform": platform == 0x44AC,
        "all_38_original_callback_words": regions["scsi_table"]
        == struct.pack("<38I", *EXPECTED_TABLE),
        "no_stop_pending": stop == 0,
        "monitor_magic_period_callback_remaining_ticks": monitor[0] == 0x4154494D
        and monitor[3] == 100
        and monitor[4] == 0x13AD49
        and monitor[2] != 0,
        "monitor_active_list_head_pointer_present": monitor[8] != 0,
        "msc_task_readiness_published": readiness == 1,
        "original_worker_count_and_queue0_present": 1 <= workers <= 3 and queue0 != 0,
        "original_worker0_queue_and_task_structure": environment["worker_structure_matches"],
        "supported_connection_mode": mode in (0, 2),
        "initialized_has_device_mode": initialized == 0 or (initialized == 1 and mode == 2),
        "lifecycle_bytes_are_boolean": initialized <= 1 and stop <= 1 and disconnected <= 1,
    }
    return {
        "checks": checks,
        "binding_prerequisites_match": all(checks.values()),
        "environment": environment,
        "observed": {
            "platform": platform,
            "initialized": initialized,
            "stop_pending": stop,
            "disconnect": disconnected,
            "connection_mode": mode,
            "monitor_words": list(monitor),
            "monitor_fields": dict(
                zip(
                    (
                        "magic",
                        "name_pointer",
                        "remaining_ticks",
                        "period_ticks",
                        "callback",
                        "callback_input",
                        "active_next",
                        "active_previous",
                        "active_list_head_pointer",
                        "created_next",
                        "created_previous",
                    ),
                    monitor,
                    strict=True,
                )
            ),
            "worker_count": workers,
            "worker0_queue_pointer": queue0,
            "msc_task_readiness_word": readiness,
            "msc_phase_byte": regions["msc_state_prefix"][30],
        },
        "early_usb_initialization_executed": False,
        "media_initialization_success_proven": False,
        "timer_created_list_membership_verified": False,
        "timer_wheel_membership_verified": False,
        "timer_callback_retirement_verified": False,
        "worker_queue_object_layout_verified": False,
        "dma_transfer_or_length_verified": False,
        "callback_publication_or_detach_verified": False,
        "global_writer_exclusion_proven": False,
        "journal_or_filesystem_write_authorized": False,
    }


def collect(reader: Reader, emit: Callable[[str, dict[str, Any]], None]) -> dict[str, Any]:
    passes: list[dict[str, bytes]] = []
    for number in (1, 2):
        observed = {}
        for name, (address, extent) in REGIONS.items():
            before = reader.seq
            raw = reader.read(address, extent)
            if len(raw) != extent:
                raise ValueError("Short early USB RAM read")
            observed[name] = raw
            emit(
                "early_usb_ram",
                {
                    "pass": number,
                    "name": name,
                    "address": address,
                    "bytes": extent,
                    "raw_hex": raw.hex(),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "wire_before": before,
                    "wire_after": reader.seq,
                },
            )
        passes.append(observed)
    if passes[0] != passes[1]:
        raise ValueError("Early USB RAM changed while CPU was stopped")
    result = assess(passes[0])
    result["identical_stopped_passes"] = 2
    result["wire_seq"] = reader.seq
    emit("early_usb_admission", result)
    return result
