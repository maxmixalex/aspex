"""Pinned Rev19148 profile for the isolated diagnostic fence.

These targets are private original-OS ABI entry points, not SDK services.
The complete original SB digest is mandatory before producing an image.
"""

ORIGINAL_SHA = "1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5"
STAGE = "readonly-content-capture-fence-v5"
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
