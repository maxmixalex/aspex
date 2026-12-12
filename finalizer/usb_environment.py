"""Decode bounded original RAM for a future early USB lifecycle experiment.

The complete original Rev19148 source binding is supplied by the enclosing F
observer. All addresses are fixed primary RAM. No pointer in the captured
bytes is followed, and no snapshot admits a controller call or proves drain.
"""

from __future__ import annotations

import struct
from typing import Any

REGIONS = {
    "worker0_object": (0x189FC, 212),  # Queue 56 bytes, then original TCB 156 bytes.
    "worker0_storage": (0x18AD0, 64),
    "task_globals": (0x1BB7C, 28),
    "usb_event_state": (0x1FCA0, 52),
    "usb_completion_slots": (0x1FCD4, 108),
    "usb_irq_flags": (0x1C3C7, 2),
    "usb_irq_slots": (0x1C454, 16),
    "msc_task_object": (0x1AFE0, 156),
    "msc_task_pointer": (0x1ABD4, 4),
    "secondary_usb_timer": (0x114E0, 44),
    "typed_manager_pointer": (0x91A4, 4),
    "usb_power_state": (0x1B0B8, 8),
    "power_driver_pointers": (0x22494, 8),
}


def assess(regions: dict[str, bytes], worker0_queue_pointer: int) -> dict[str, Any]:
    if any(
        name not in regions or len(regions[name]) != size for name, (_, size) in REGIONS.items()
    ):
        raise ValueError("Incomplete early USB environment snapshot")
    queue = struct.unpack("<14I", regions["worker0_object"][:56])
    task = struct.unpack("<39I", regions["worker0_object"][56:])
    start, end, read, write = queue[6:10]
    shape = {
        "worker0_pointer_is_original_fixed_object": worker0_queue_pointer == 0x189FC,
        "queue_magic_message_size_capacity": queue[0] == 0x51554555
        and queue[2] == 2
        and queue[3] == 8,
        "queue_counts_bounded_and_complementary": queue[4] <= 8
        and queue[5] <= 8
        and queue[4] + queue[5] == 8,
        "queue_storage_and_positions": start == 0x18AD0
        and end == 0x18B10
        and start <= read < end
        and start <= write < end
        and (read - start) % 8 == 0
        and (write - start) % 8 == 0
        and (read - start + queue[4] * 8) % 64 == write - start,
        "task_magic_entry_input": task[0] == 0x54485244
        and task[18] == 0x26ED1
        and task[19] == 0x189FC,
        "task_original_stack_priority_threshold": task[3:6] == (0x18B10, 0x18F0F, 1024)
        and task[12] == 15
        and task[16] == 15,
    }
    entries = []
    if all(shape.values()):
        for index in range(queue[4]):
            offset = (read - start + index * 8) % 64
            callback, argument = struct.unpack_from("<2I", regions["worker0_storage"], offset)
            entries.append(
                {"slot_address": start + offset, "callback": callback, "argument": argument}
            )
    globals_ = struct.unpack("<7I", regions["task_globals"])
    slots = struct.unpack("<27I", regions["usb_completion_slots"])
    irq = struct.unpack("<4I", regions["usb_irq_slots"])
    driver, drivers = struct.unpack("<2I", regions["power_driver_pointers"])
    return {
        "schema": "aspex.finalizer.early-usb-environment.v1",
        "worker_structure_checks": shape,
        "worker_structure_matches": all(shape.values()),
        "worker": {
            "queue_words": list(queue),
            "task_words": list(task),
            "queued_count": queue[4],
            "available_count": queue[5],
            "suspended_list_pointer": queue[10],
            "suspended_count": queue[11],
            "state": task[13],
            "suspending": task[15],
            "queued_entries": entries,
            "queued_entries_decoded": all(shape.values()),
        },
        "created_task_count": globals_[0],
        "execute_task": globals_[4],
        "current_task": globals_[5],
        "created_task_head": globals_[6],
        "usb_event_words": list(struct.unpack("<13I", regions["usb_event_state"])),
        "completion_slots": list(slots),
        "msc_in3_callback": slots[3],
        "msc_out4_callback": slots[4],
        "irq11": {"flags": regions["usb_irq_flags"][0], "callback": irq[0], "argument": irq[1]},
        "irq12": {"flags": regions["usb_irq_flags"][1], "callback": irq[2], "argument": irq[3]},
        "msc_task_pointer": int.from_bytes(regions["msc_task_pointer"], "little"),
        "msc_task_words": list(struct.unpack("<39I", regions["msc_task_object"])),
        "secondary_usb_timer_words": list(struct.unpack("<11I", regions["secondary_usb_timer"])),
        "typed_manager_pointer": int.from_bytes(regions["typed_manager_pointer"], "little"),
        "usb_power_state_hex": regions["usb_power_state"].hex(),
        "power_driver_pointer": driver,
        "power_driver_list_pointer": drivers,
        "driver_pointers_followed": False,
        "created_task_membership_verified": False,
        "queue_drained_or_callbacks_retired": False,
        "physical_event_dependency_closure_verified": False,
        "controller_call_admitted": False,
        "journal_or_filesystem_write_authorized": False,
    }
