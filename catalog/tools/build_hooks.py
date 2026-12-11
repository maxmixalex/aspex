"""Exact original application-class table extensions, consumed by the builder."""

from __future__ import annotations

import struct

STOCK_HVMI_SHA256 = "7ffc5ddfa8990b8e282c660f5dd42f14eb00a956493e29a99a7d8493e0d0d602"
TABLE_SYMBOL = "ax_catalog_templates"
CATALOG_HOOK_PROFILE = (
    (0x10A848, "48b13d00", None, "application-manager class table"),
    (0x10C500, "48b13d00", None, "application constructor and body reader class table"),
    (0x10CBF0, "48b13d00", None, "application template-body lookup table"),
    (0x10C33C, "0f2b", "102b", "constructor accepts class 15"),
    (0x10C478, "0f2b", "102b", "body reader accepts class 15"),
    (0x10C4D6, "0f29", "1029", "body loader accepts class 15"),
    (0x10C968, "0f2b", "102b", "template lookup accepts class 15"),
)
UI_CALLBACK_HOOK_PROFILE = (
    (
        0x453C68,
        "5d141400",
        "ax_catalog_view_factory",
        "original Apps factory ensures platform entry before sorting",
    ),
    (
        0x425768,
        "25121400",
        "ax_catalog_draw_row",
        "original Apps platform metadata row drawing callback",
    ),
)
KEY_CALLBACK_HOOK_PROFILE = (
    (0x10ABE8, "d79c1000", "ax_platform_preprocess", "original UI modifier preprocessor"),
    (0x10A878, "199f1000", "ax_platform_event", "original UI final event handler"),
)
ENTRY_HOOK_PROFILE = (
    (
        0x13B20C,
        "296a6b4a10686cf0ccfb",
        "ax_boot_startup_entry",
        0x13B216,
        "primary restore before its first event dispatch; archive diagnostics only",
    ),
    (
        0x13B25E,
        "0020fff7adfa2e2802d0",
        "ax_boot_startup_ready_entry",
        0x13B268,
        "resume held startup maintenance after original OTG timer creation",
    ),
    (
        0x10C2D2,
        "10b5041ca36e58680302",
        "ax_catalog_is_builtin",
        0x10C2DC,
        "platform class is distinct from stock built-ins; replay other classes",
    ),
    (
        0x141476,
        "9d20ff30e3f685ff041c",
        "ax_catalog_view_allocate_entry",
        0x141480,
        "Apps factory allocates the platform availability cache",
    ),
)


ClassHooks = tuple[tuple[int, str, str | None, str], ...]
CallbackHooks = tuple[tuple[int, str, str, str], ...]
EntryHooks = tuple[tuple[int, str, str, int, str], ...]

# These are separately decoded Rev17818 instructions and references. In
# particular its constructor compares R0, and template lookup compares R1;
# applying the Rev19148 encodings at shifted addresses would be incorrect.
# Static hook identity does not admit the incomplete native Rev17818 adapter.
CATALOG_HOOK_PROFILE_17818: ClassHooks = (
    (0x10A848, "00b13d00", None, CATALOG_HOOK_PROFILE[0][3]),
    (0x10C4FC, "00b13d00", None, CATALOG_HOOK_PROFILE[1][3]),
    (0x10CBF0, "00b13d00", None, CATALOG_HOOK_PROFILE[2][3]),
    (0x10C33A, "0f28", "1028", CATALOG_HOOK_PROFILE[3][3]),
    (0x10C476, "0f2b", "102b", CATALOG_HOOK_PROFILE[4][3]),
    (0x10C4D4, "0f29", "1029", CATALOG_HOOK_PROFILE[5][3]),
    (0x10C966, "0f29", "1029", CATALOG_HOOK_PROFILE[6][3]),
)
UI_CALLBACK_HOOK_PROFILE_17818: CallbackHooks = (
    (0x453620, "3d141400", UI_CALLBACK_HOOK_PROFILE[0][2], UI_CALLBACK_HOOK_PROFILE[0][3]),
    (0x425120, "05121400", UI_CALLBACK_HOOK_PROFILE[1][2], UI_CALLBACK_HOOK_PROFILE[1][3]),
)
KEY_CALLBACK_HOOK_PROFILE_17818: CallbackHooks = (
    (0x10ABE8, "d79c1000", KEY_CALLBACK_HOOK_PROFILE[0][2], KEY_CALLBACK_HOOK_PROFILE[0][3]),
    (0x10A878, "199f1000", KEY_CALLBACK_HOOK_PROFILE[1][2], KEY_CALLBACK_HOOK_PROFILE[1][3]),
)
ENTRY_HOOK_PROFILE_17818: EntryHooks = (
    (
        0x13B1D4,
        "296a6b4a10686cf079fb",
        ENTRY_HOOK_PROFILE[0][2],
        0x13B1DE,
        ENTRY_HOOK_PROFILE[0][4],
    ),
    (
        0x13B226,
        "0020fff7adfa2e2802d0",
        ENTRY_HOOK_PROFILE[1][2],
        0x13B230,
        ENTRY_HOOK_PROFILE[1][4],
    ),
    (
        0x10C2D0,
        "10b5041ca36e58680302",
        ENTRY_HOOK_PROFILE[2][2],
        0x10C2DA,
        ENTRY_HOOK_PROFILE[2][4],
    ),
    (
        0x141456,
        "9d20ff30e3f695ff041c",
        ENTRY_HOOK_PROFILE[3][2],
        0x141460,
        ENTRY_HOOK_PROFILE[3][4],
    ),
)


def _catalog_profiles(revision: int) -> tuple[ClassHooks, CallbackHooks, CallbackHooks, EntryHooks]:
    if revision == 19148:
        return (
            CATALOG_HOOK_PROFILE,
            UI_CALLBACK_HOOK_PROFILE,
            KEY_CALLBACK_HOOK_PROFILE,
            ENTRY_HOOK_PROFILE,
        )
    if revision == 17818:
        return (
            CATALOG_HOOK_PROFILE_17818,
            UI_CALLBACK_HOOK_PROFILE_17818,
            KEY_CALLBACK_HOOK_PROFILE_17818,
            ENTRY_HOOK_PROFILE_17818,
        )
    raise ValueError(f"Rev{revision} Catalog hook profile has not been admitted")


def catalog_build_hooks(symbols: dict[str, int], revision: int = 19148) -> list[dict[str, object]]:
    classes, ui_callbacks, key_callbacks, entries = _catalog_profiles(revision)
    address = int(symbols[TABLE_SYMBOL])
    if address & 3:
        raise ValueError("permanent application-template table is not word aligned")
    patches: list[dict[str, object]] = [
        dict(
            virtual_address=address_,
            before_hex=before,
            after_hex=after if after is not None else struct.pack("<I", address).hex(),
            role=role,
            **({"replacement_symbol": TABLE_SYMBOL} if after is None else {}),
        )
        for address_, before, after, role in classes
    ]
    for address_, before, symbol, role in (*ui_callbacks, *key_callbacks):
        patches.append(
            {
                "virtual_address": address_,
                "before_hex": before,
                "after_hex": struct.pack("<I", int(symbols[symbol]) | 1).hex(),
                "role": role,
                "replacement_symbol": symbol,
                "replacement_thumb": True,
            }
        )
    for address_, before, symbol, resume, role in entries:
        if address_ & 1 or len(bytes.fromhex(before)) != 10:
            raise ValueError("unexpected Thumb entry veneer layout")
        target = struct.pack("<I", int(symbols[symbol]) | 1)
        if address_ & 3 == 0:
            # Keep the following original instruction available to other
            # branches, including the primary startup scheduler back edge.
            replacement = b"\x00\x4b\x18\x47" + target + b"\xc0\x46"
        elif symbol in ("ax_catalog_send_entry", "ax_catalog_receive_entry"):
            # Historical SEND / RECEIVE shims preserve their live fourth argument.
            replacement = b"\x08\xb4\x00\x4b\x18\x47" + target
        else:
            replacement = b"\x01\x4b\x18\x47\xc0\x46" + target
        patches.append(
            {
                "virtual_address": address_,
                "before_hex": before,
                "after_hex": replacement.hex(),
                "role": role,
                "replacement_symbol": symbol,
                "replacement_thumb": True,
                "stock_continuation": resume,
            }
        )
    return patches


def verify_catalog_profile(hvmi: bytes, base: int = 0xE8000, revision: int = 19148) -> None:
    classes, ui_callbacks, key_callbacks, entries = _catalog_profiles(revision)
    for address, before, _, role in classes:
        expected = bytes.fromhex(before)
        if hvmi[address - base : address - base + len(expected)] != expected:
            raise ValueError(f"stock instruction mismatch at {address:#x}: {role}")
    for address, before, _, role in (*ui_callbacks, *key_callbacks):
        expected = bytes.fromhex(before)
        if hvmi[address - base : address - base + len(expected)] != expected:
            raise ValueError(f"stock UI callback mismatch at {address:#x}: {role}")
    for address, before, _, _, role in entries:
        expected = bytes.fromhex(before)
        if hvmi[address - base : address - base + len(expected)] != expected:
            raise ValueError(f"stock entry mismatch at {address:#x}: {role}")
    # This deliberate non - patch keeps exactly the original 15 built - ins.
    if hvmi[0x10A504 - base : 0x10A504 - base + 2] != bytes.fromhex("0f2d"):
        raise ValueError("stock built-in initialization loop differs")
