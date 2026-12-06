"""Exact Rev 19148 application-class table extension, consumed by the builder."""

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
        0x140EA8,
        "1f0c1400",
        "ax_catalog_delete_confirm",
        "original Apps Delete confirmation callback",
    ),
    (
        0x140EB4,
        "a50c1400",
        "ax_catalog_clear_confirm",
        "original Apps Clear All confirmation callback",
    ),
    (
        0x425768,
        "25121400",
        "ax_catalog_draw_row",
        "original Apps native metadata row drawing callback",
    ),
)
ENTRY_HOOK_PROFILE = (
    (
        0x10C2D2,
        "10b5041ca36e58680302",
        "ax_catalog_is_builtin",
        0x10C2DC,
        "native class is never a stock built-in; replay other classes' prologue",
    ),
    (
        0x13F412,
        "f0b589b0071c0c1c0892",
        "ax_catalog_send_entry",
        0x13F41C,
        "native SEND/F8 reconstructs code; replay original sender for other objects",
    ),
    (
        0x141476,
        "9d20ff30e3f685ff041c",
        "ax_catalog_view_allocate_entry",
        0x141480,
        "Apps widget owns a trailing Runtime availability cache",
    ),
    (
        0x1401A6,
        "f0b5a2b0041c0d1c844e",
        "ax_catalog_receive_entry",
        0x1401B0,
        "native F7 validates packages and preserves same-ID receiving workspaces",
    ),
)


def catalog_build_hooks(symbols: dict[str, int]) -> list[dict[str, object]]:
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
        for address_, before, after, role in CATALOG_HOOK_PROFILE
    ]
    for address_, before, symbol, role in UI_CALLBACK_HOOK_PROFILE:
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
    for address_, before, symbol, resume, role in ENTRY_HOOK_PROFILE:
        if address_ & 3 != 2 or len(bytes.fromhex(before)) != 10:
            raise ValueError("unexpected Thumb entry veneer layout")
        patches.append(
            {
                "virtual_address": address_,
                "before_hex": before,
                "after_hex": (
                    # SEND and RECEIVE have live fourth arguments. Save R3
                    # before using it to reach their permanent entry shims.
                    (
                        b"\x08\xb4\x00\x4b\x18\x47"
                        if symbol in ("ax_catalog_send_entry", "ax_catalog_receive_entry")
                        else b"\x01\x4b\x18\x47\xc0\x46"
                    )
                    + struct.pack("<I", int(symbols[symbol]) | 1)
                ).hex(),
                "role": role,
                "replacement_symbol": symbol,
                "replacement_thumb": True,
                "stock_continuation": resume,
            }
        )
    return patches


def verify_catalog_profile(hvmi: bytes, base: int = 0xE8000) -> None:
    for address, before, _, role in CATALOG_HOOK_PROFILE:
        expected = bytes.fromhex(before)
        if hvmi[address - base : address - base + len(expected)] != expected:
            raise ValueError(f"stock instruction mismatch at {address:#x}: {role}")
    for address, before, _, role in UI_CALLBACK_HOOK_PROFILE:
        expected = bytes.fromhex(before)
        if hvmi[address - base : address - base + len(expected)] != expected:
            raise ValueError(f"stock UI callback mismatch at {address:#x}: {role}")
    for address, before, _, _, role in ENTRY_HOOK_PROFILE:
        expected = bytes.fromhex(before)
        if hvmi[address - base : address - base + len(expected)] != expected:
            raise ValueError(f"stock entry mismatch at {address:#x}: {role}")
    # This deliberate non-patch keeps exactly the original 15 built-ins.
    if hvmi[0x10A504 - base : 0x10A504 - base + 2] != bytes.fromhex("0f2d"):
        raise ValueError("stock built-in initialization loop differs")
