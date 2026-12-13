"""Observe an original Catalog refresh without bypassing passive stop owners."""

from __future__ import annotations

import hashlib
import io
import struct
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image

from emulator.contracts import ObserverRSP
from finalizer.raw_directory import require
from tools.run_resources import atomic_json

WIDTH, HEIGHT, STRIDE = 256, 127, 86
VIRTUAL_BUDGET_US, INTERVAL_US, HOST_BUDGET_SECONDS = 6000000, 200000, 120


def decode(raw: bytes) -> bytes:
    require(len(raw) == STRIDE * HEIGHT, "Original G0 byte extent differs")
    levels = {7: 0, 4: 85, 2: 170, 0: 255}
    result = bytearray()
    for y in range(HEIGHT):
        row: list[int] = []
        for value in raw[y * STRIDE : (y + 1) * STRIDE]:
            row.extend(
                (
                    levels.get((value >> 5) & 7, 255),
                    levels.get((value >> 2) & 7, 255),
                    255 - (value & 3) * 85,
                )
            )
        result.extend(row[:WIDTH])
    return bytes(result)


def palette(value: int) -> tuple[int, ...]:
    # Exact pinned front-panel unsigned C blend and rgb_to_pixel32 OR,
    # including high-bit carry. This is the existing archive pixel oracle.
    channels = [
        light + (((dark - light) * (255 - value)) & 0xFFFFFFFF) // 255
        for dark, light in ((35, 195), (40, 201), (46, 179))
    ]
    pixel = (channels[0] << 16) | (channels[1] << 8) | channels[2]
    return tuple((pixel >> shift) & 255 for shift in (16, 8, 0))


def compare(raw: bytes, screenshot: bytes) -> dict[str, Any]:
    gray = decode(raw)
    shot = Image.open(io.BytesIO(screenshot)).convert("RGB")
    require(shot.size == (576, 1152), "Pinned original front-panel geometry differs")
    colors = {value: palette(value) for value in (0, 85, 170, 255)}
    different = sum(
        shot.getpixel((32 + x * 2, 156 + y * 2)) != colors[gray[y * WIDTH + x]]
        for y in range(HEIGHT)
        for x in range(WIDTH)
    )
    return {
        "lcd_pixels_different_from_g0": different,
        "compared_pixels": WIDTH * HEIGHT,
        "packed_sha256": hashlib.sha256(raw).hexdigest(),
        "decoded_gray_sha256": hashlib.sha256(gray).hexdigest(),
        "lcd_frame_sha256": hashlib.sha256(screenshot).hexdigest(),
    }


def wait_exact(
    sample: Callable[[int], dict[str, Any]],
    advance: Callable[[int], Any],
    guest_clock: Callable[[], int],
    publish: Callable[[dict[str, Any]], None],
) -> dict[str, Any]:
    """The existing six-second UI bound; every unsuccessful sample is retained."""
    initial, host = guest_clock(), time.monotonic()
    report: dict[str, Any] = {
        "schema": "aspex.finalizer.original-catalog-display-wait.v1",
        "virtual_budget_us": VIRTUAL_BUDGET_US,
        "host_budget_seconds": HOST_BUDGET_SECONDS,
        "interval_us": INTERVAL_US,
        "samples": [],
        "completed": False,
        "guest_register_or_memory_writes": False,
    }
    try:
        for attempt in range(31):
            require(time.monotonic() - host < HOST_BUDGET_SECONDS, "Catalog refresh host bound")
            row = sample(attempt)
            elapsed = (guest_clock() - initial) & 0xFFFFFFFF
            row.update(elapsed_guest_us=elapsed, elapsed_host_seconds=time.monotonic() - host)
            report["samples"].append(row)
            publish(report)
            require(elapsed <= VIRTUAL_BUDGET_US, "Catalog refresh virtual bound")
            if row["lcd_pixels_different_from_g0"] == 0:
                report["completed"] = True
                publish(report)
                return report
            require(
                elapsed < VIRTUAL_BUDGET_US and attempt < 30, "Catalog refresh did not converge"
            )
            advance(min(INTERVAL_US, VIRTUAL_BUDGET_US - elapsed))
        raise AssertionError("Unreachable bounded Catalog refresh")
    except BaseException as error:
        report["error"] = repr(error)
        publish(report)
        raise


def wait_for_frame(
    reader: ObserverRSP,
    screenshot: Callable[[], bytes],
    advance: Callable[[int], Any],
    out: Path,
    label: str,
) -> dict[str, Any]:
    def sample(attempt: int) -> dict[str, Any]:
        address = reader.word(0x91A8)
        raw_surface = reader.read(address, 48)
        words = struct.unpack("<12I", raw_surface)
        require(
            words[2:5] == (WIDTH, HEIGHT, 0x1168C) and words[9] == STRIDE,
            "Original fixed G0 geometry differs",
        )
        raw = reader.read(words[4], STRIDE * HEIGHT)
        frame = screenshot()
        pixels_path, frame_path = (
            out / f"{label}-{attempt:02d}.bin",
            out / f"{label}-{attempt:02d}.png",
        )
        pixels_path.write_bytes(raw)
        frame_path.write_bytes(frame)
        return {
            **compare(raw, frame),
            "attempt": attempt,
            "g0_address": address,
            "g0_surface_hex": raw_surface.hex(),
            "packed_file": str(pixels_path),
            "lcd_frame": str(frame_path),
            "pc": reader.reg(15),
            "wire_seq": reader.seq,
        }

    return wait_exact(
        sample,
        advance,
        lambda: reader.word(0x8001C0C0),
        lambda report: atomic_json(out / f"{label}.json", report),
    )
