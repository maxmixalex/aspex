"""Pinned original profiles for immutable early entry.

These targets are private original-OS ABI entry points, not SDK services.
The complete original SB digest is mandatory before producing an image.
"""

from __future__ import annotations

from dataclasses import dataclass

from firmware.layout import ImageLayout, image_layout


@dataclass(frozen=True)
class ImmutableProfile:
    layout: ImageLayout
    entry_hook: int
    entry_before: bytes


def immutable_profile(revision: int = 19148) -> ImmutableProfile:
    """Select an exact early-Main hook; this grants no native/physical admission.

    Both sites immediately precede the original cwd call and follow its checked
    filesystem initialization. Native calls and passive diagnostic observers
    remain separately bound; the legacy constants below describe Rev19148.
    """
    layout = image_layout(revision)
    hooks = {
        19148: (0x13B160, bytes.fromhex("98a075f291fe6421")),
        17818: (0x13B128, bytes.fromhex("98a075f295fe6421")),
    }
    address, before = hooks[revision]
    return ImmutableProfile(layout, address, before)


ORIGINAL_SHA = "1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5"
STAGE = "readonly-content-capture-fence-v5"
UPDATE_STAGE = "existing-update-open-probe-fence-v6"
STAGE_OPEN_MODES = {STAGE: "r", UPDATE_STAGE: "r+"}
BASE = 0xE8000
ENTRY = 0x6B85B0
OLD_PAGE_END = 0x6B9000
MAX_PAGE_END = OLD_PAGE_END + 0x1000
BOUND_LITERALS = (0xEC060, 0xEE6B8)
ENTRY_HOOK_VA = 0x13B160
ENTRY_BEFORE = bytes.fromhex("98a075f291fe6421")
MEDIA_PATCH_ROLES = (
    "mapper_empty_zone_map_uses_reserved_data_start",
    "nand_copy_spare_flag_store_remains_resident",
)
EXTERNAL_CALLS = {
    "allocate_status": 0xEF4C1,
    "allocation_guard": 0xEF3D1,
    "release_raw": 0xEF50F,
    "find_first": 0x3B0D59,
    "find_next": 0x3B0BA9,
    "open_readonly": 0x3B0945,
    "read_original": 0x29001,
    "close": 0x28F59,
    "cwd": 0x3B0E89,
    "display_setup": 0x13A4B1,
    "timer_allocate": 0x2DCD7,
    "queue_create": 0xE83D5,
    "scanner_start": 0x2D8C9,
    "boot_reason": 0x26CE7,
    "key_wait": 0x13A7BF,
    "pixel": 0x1A3B27,
}
FIXED_DATA = {
    "allocation_count": 0x1939C,
    "root_pixel_buffer": 0x1168C,
    "keyboard_timer_handle": 0xA374,
    "keyboard_queue_storage": 0xA37C,
    "keyboard_queue": 0xA38C,
}

# Read-only observer points inside the exact original directory implementation.
# They add no code or call to the guest. The return is reached by the original
# find-next BL at 0x3B0BE4; the zero branch follows the actual first-byte read.
RAW_DIRECTORY_POINTS = {
    "raw_directory_slot": (0x108D34, "f0b581b0041c0092"),
    "raw_directory_slot_return": (0x3B0BE8, "0190029100228242"),
    "raw_directory_zero_branch": (0x3B0C14, "73d0e529dbd00529"),
}

FILE_IDENTITY_POINTS = {
    "file_constructor": (0x3B119C, "30b5002803db0e4a"),
    "file_constructor_copy": (0x3B11B8, "536913621369d361"),
    "file_constructor_return": (0x3B0B66, "052d01d0062d01d1"),
}
UPDATE_CONSTRUCTOR_RETURN = (0x3B0A88, "201c032100f0d2fa")
# Original instructions only. These are passive model observations, never
# service entry points exported to a transaction module or physical reader.
UPDATE_IO_POINTS = {
    "update_open_slot": (0x3B0A4C, "1c2108a87df448fd"),
    "update_close_slot": (0x3B320C, "011c30682b18186a"),
    "update_close_equal": (0x3B322E, "1bd0381c002155f5"),
    "io_file_write": (0x28F76, "f0b581b0061c0f1c"),
    "io_directory_write": (0x108270, "f0b587b0051c0c1c"),
    "io_sector_write": (0x2ECE0, "f0b582b000910192"),
    "io_sector_dispatch": (0x2ED44, "b8473060636b5b6a"),
    "io_drive_flush": (0x2ED7C, "f0b51d4f1d4cf6f7"),
    "io_close_update": (0x3B319C, "f0b585b0071c0023"),
    "io_cache_flush": (0x1083E0, "f0b587b0041c0d1c"),
    "io_fs_take": (0x29038, "10b5064ce36a002b"),
    "io_fs_give": (0x29078, "00b503490868fff7"),
    "io_nand_take": (0x261F4, "00b50022d1431048"),
    "io_nand_give": (0x26202, "00b50d4802f057f8"),
    "io_truncate": (0x3B14FC, "f0b590b0041c0d1c"),
    "io_data_abort": (0x24550, "0f002de90c339fe5"),
    "io_prefetch_abort": (0x246DC, "0f002de980319fe5"),
}
PAGER_POINTS = {
    "pager_sector_read": (0x2AE54, "faf7f8fa00280ad0"),
    "pager_sector_return": (0x2AE58, "00280ad008e0c046"),
    "pager_page_complete": (0x2AEB2, "059803f07aecfdf7"),
    "data_abort_entry": (0x24550, "0f002de90c339fe5"),
    "prefetch_abort_entry": (0x246DC, "0f002de980319fe5"),
    "nand_take": (0x261F4, "00b50022d1431048"),
    "nand_take_return": (0x26200, "00bd00b50d4802f0"),
    "nand_give": (0x26202, "00b50d4802f057f8"),
    "nand_give_return": (0x2620A, "00bd0b49c86a0006"),
}
# Passive source bindings for mutex count +8 / owner +12 and current thread.
PAGER_LAYOUT_BINDINGS = {
    "mutex_take_fields": (0x28418, "0123b3602c4a1168"),
    "mutex_take_thread_literal": (0x284D0, "90bb0100dd840200"),
    "mutex_give_count": (0x282C0, "a968002900d192e0"),
    "nand_mutex_literal": (0x2623C, "5020020004a40100"),
}

# Passive first/nested exception points and one actually observed FS-held
# prefetch instruction. None is an exported callable service or patch point.
LOCK_FAULT_PC = 0x1022A4
LOCK_FAULT_POINTS = {
    "data_entry": (0x24550, "0f002de90c339fe5"),
    "data_nested_spsr": (0x24574, "01542de9f0032de9"),
    "data_first_spsr": (0x245A4, "04542de9f0032de9"),
    "data_nested_return": (0x24600, "0ef0b0e160129fe5"),
    "data_first_return": (0x24644, "0ef0b0e1f003bde8"),
    "data_defer": (0x246C4, "d30d00ea00300fe1"),
    "data_defer_without_thread": (0x246D8, "ce0d00ea0f002de9"),
    "prefetch_entry": (0x246DC, "0f002de980319fe5"),
    "prefetch_nested_spsr": (0x24700, "01542de9f0032de9"),
    "prefetch_first_spsr": (0x24730, "04542de9f0032de9"),
    "prefetch_nested_return": (0x2478C, "0ef0b0e1d4109fe5"),
    "prefetch_first_return": (0x247D0, "0ef0b0e1f003bde8"),
    "prefetch_defer": (0x24850, "700d00ea00300fe1"),
    "prefetch_defer_without_thread": (0x24864, "6b0d00eab8550000"),
    "fault_resume": (LOCK_FAULT_PC, "feb50c1c089d6946"),
}
STOCK_TASK_BINDINGS = {
    "created_head_read": (0xE8688, "0768201c8c30002f"),
    "created_insert_previous": (0xE8692, "3e1c943632683460"),
    "created_insert_next": (0xE86A6, "0c60446084601749"),
    "created_magic_head": (0xE8704, "4452485494bb0100"),
    "created_head_count": (0xE8708, "94bb01007cbb0100"),
    "created_delete_links": (0xE8746, "e86d864201d10020"),
    "created_delete_head": (0xE875E, "1368b34202d1e86d"),
    "created_delete_count": (0xE876A, "07480368013b0360"),
    "created_delete_literals": (0xE8784, "94bb01007cbb0100"),
}
