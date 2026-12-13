"""Four-level output reference for synthetic public-API rendering fixtures.

This models quantization in the current Rev19148 packed interface. It is not
an LCD capture. Real adapter tests separately verify all packed positions.
"""

from collections.abc import Iterable


def logical_code(shade: int) -> int:
    assert 0 <= shade <= 7
    return (0, 0, 2, 2, 4, 4, 7, 7)[shade]


def gray8_code(value: int) -> int:
    assert 0 <= value <= 255
    return (0, 2, 4, 7)[(value * 3 + 127) // 255]


def gray8_raster(codes: Iterable[int]) -> bytes:
    levels = {0: 255, 2: 170, 4: 85, 7: 0}
    return bytes(levels[code] for code in codes)
