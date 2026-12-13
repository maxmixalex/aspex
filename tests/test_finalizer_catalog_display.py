"""A delayed real frame may converge; partial, late or absent frames never pass."""

from __future__ import annotations

import io
import unittest

from PIL import Image

from finalizer.catalog_display import HEIGHT, STRIDE, compare, palette, wait_exact


class CatalogDisplay(unittest.TestCase):
    def test_one_missing_lcd_pixel_is_not_a_complete_frame(self) -> None:
        raw = bytes([0xE0]) + bytes(STRIDE * HEIGHT - 1)
        image = Image.new("RGB", (576, 1152), palette(255))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        self.assertEqual(compare(raw, buffer.getvalue())["lcd_pixels_different_from_g0"], 1)
        image.putpixel((32, 156), palette(0))
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
        self.assertEqual(compare(raw, buffer.getvalue())["lcd_pixels_different_from_g0"], 0)

    def test_wait_keeps_the_first_partial_frame_and_actual_cost(self) -> None:
        now = 0
        advances = []

        def advance(duration: int) -> None:
            nonlocal now
            advances.append(duration)
            now += duration

        result = wait_exact(
            lambda attempt: {"lcd_pixels_different_from_g0": 909 if attempt == 0 else 0},
            advance,
            lambda: now,
            lambda report: None,
        )
        self.assertTrue(result["completed"])
        self.assertEqual(advances, [200000])
        self.assertEqual(result["samples"][0]["lcd_pixels_different_from_g0"], 909)
        self.assertEqual(result["samples"][1]["elapsed_guest_us"], 200000)

    def test_nonconvergent_and_late_frames_do_not_change_the_bound(self) -> None:
        now = 0
        published = []

        def advance(duration: int) -> None:
            nonlocal now
            now += duration

        with self.assertRaisesRegex(ValueError, "did not converge"):
            wait_exact(
                lambda attempt: {"lcd_pixels_different_from_g0": 1},
                advance,
                lambda: now,
                lambda report: published.append(dict(report)),
            )
        self.assertEqual(now, 6000000)
        self.assertEqual(len(published[-1]["samples"]), 31)
        self.assertFalse(published[-1]["completed"])
        now = 0

        def late(duration: int) -> None:
            nonlocal now
            now = 6000001

        with self.assertRaisesRegex(ValueError, "virtual bound"):
            wait_exact(
                lambda attempt: {"lcd_pixels_different_from_g0": int(attempt == 0)},
                late,
                lambda: now,
                lambda report: None,
            )


if __name__ == "__main__":
    unittest.main()
