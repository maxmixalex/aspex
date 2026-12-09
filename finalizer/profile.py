"""Pinned Rev19148 profile for the isolated diagnostic fence.

These targets are private original-OS ABI entry points, not SDK services.
The complete original SB digest is mandatory before producing an image.
"""

ORIGINAL_SHA = "1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5"
STAGE = "readonly-inventory-fence-v3"
BASE = 0xE8000
ENTRY = 0x6B85B0
OLD_PAGE_END = 0x6B9000
MAX_PAGE_END = OLD_PAGE_END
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
