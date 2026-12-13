"""Exact image-builder layouts for independently identified original images.

These constants describe image structure, not physical installation admission.
Native services and Catalog hooks have separate revision-specific bindings.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ImageLayout:
    revision: int
    original_sha256: str
    addon_address: int
    original_page_end: int
    bound_literals: tuple[int, int]
    resident_load_bytes: int
    descriptor_address: int
    identifier_entry: int
    rebind_entry: int
    original_gap_bytes: int
    hvmi_base: int = 0xE8000
    maximum_page_end: int = 0x700000


LAYOUTS = {
    19148: ImageLayout(
        19148,
        "1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5",
        0x6B85B0,
        0x6B9000,
        (0xEC060, 0xEE6B8),
        0xF76E,
        0x3E01DC,
        0x12F418,
        0x12F446,
        0xA40,
    ),
    17818: ImageLayout(
        17818,
        "a4173914004ca01b8104bda81a83042d4a3e4f8b036bc9384e23e040763bd934",
        0x6B7EF0,
        0x6B8000,
        (0xEC064, 0xEE6BC),
        0xF772,
        0x3E0194,
        0x12F3D8,
        0x12F406,
        0x100,
    ),
}


def image_layout(revision: int) -> ImageLayout:
    try:
        return LAYOUTS[revision]
    except KeyError as error:
        raise ValueError(f"Unsupported original firmware revision: {revision}") from error
