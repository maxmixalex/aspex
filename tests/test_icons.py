"""Image sources preserve the published mono1 layout and manifest-relative paths."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from runtime.tools.axf import decode_metadata, encode_metadata
from runtime.tools.icons import icon_source, image_icon


class ImageIcons(unittest.TestCase):
    def test_transparency_bit_order_and_row_padding(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "icon.png"
            picture = Image.new("RGBA", (9, 2), (255, 255, 255, 255))
            for xy in ((0, 0), (7, 0), (8, 0), (1, 1)):
                picture.putpixel(xy, (0, 0, 0, 255))
            picture.putpixel((3, 1), (0, 0, 0, 0))
            picture.save(path)
            icon = image_icon(path, {"width": 9, "height": 2})
            self.assertEqual(icon["data_hex"], "81010200")
            self.assertEqual(
                image_icon(path, {"width": 9, "height": 2, "invert": True})["data_hex"], "7e00fd01"
            )

    def test_image_fits_without_stretching(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "wide.png"
            Image.new("L", (4, 2), 0).save(path)
            icon = image_icon(path, {"width": 4, "height": 4})
            self.assertEqual(icon["data_hex"], "000f0f00")

    def test_relative_image_encodes_the_same_existing_tlv(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            Image.new("L", (16, 16), 0).save(base / "icon.png")
            rendered = encode_metadata({"name": "Hello", "icon": "icon.png"}, base_dir=base)
            legacy = encode_metadata(
                {
                    "name": "Hello",
                    "icon": {"width": 16, "height": 16, "format": 1, "data_hex": "ff" * 32},
                }
            )
            self.assertEqual(rendered, legacy)
            self.assertEqual(
                decode_metadata(rendered)[3],
                {"width": 16, "height": 16, "format": 1, "data_hex": "ff" * 32},
            )

    def test_invalid_image_options_are_explicit(self) -> None:
        with self.assertRaisesRegex(ValueError, "manifest directory"):
            icon_source("icon.png", None)
        with self.assertRaisesRegex(ValueError, "both file and data_hex"):
            icon_source({"file": "icon.png", "data_hex": "00"}, Path.cwd())
        with self.assertRaisesRegex(ValueError, "threshold"):
            image_icon(Path("unused.png"), {"threshold": 257})
        with self.assertRaisesRegex(ValueError, "dimensions"):
            image_icon(Path("unused.png"), {"width": 0})


if __name__ == "__main__":
    unittest.main()
