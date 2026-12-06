"""Convert source images to the existing row-major, LSB-first AXF mono1 icon."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TypedDict

from tools.json_data import bool_value, int_value, object_value, str_value


class Icon(TypedDict):
    width: int
    height: int
    format: int
    data_hex: str


def icon_source(value: object, base_dir: Path | None) -> Path | None:
    """Resolve an image relative to its manifest, never the build directory."""
    if isinstance(value, str):
        filename = value
    else:
        spec = object_value(value, "icon")
        if "file" not in spec:
            return None
        if "data_hex" in spec:
            raise ValueError("An icon cannot specify both file and data_hex")
        filename = str_value(spec["file"], "icon.file")
    if not filename:
        raise ValueError("The icon filename must not be empty")
    path = Path(filename)
    if not path.is_absolute():
        if base_dir is None:
            raise ValueError("A relative icon file requires its manifest directory")
        path = base_dir / path
    return path.resolve()


def image_icon(source: Path, options: Mapping[str, object]) -> Icon:
    """Fit the image without distortion and composite transparency on white."""
    # Image conversion is build-only; archive parsing requires only the stdlib.
    from PIL import Image, ImageOps

    width = int_value(options.get("width", 16), "icon.width")
    height = int_value(options.get("height", 16), "icon.height")
    threshold = int_value(options.get("threshold", 128), "icon.threshold")
    invert = bool_value(options.get("invert", False), "icon.invert")
    if not 1 <= width <= 0xFFFF or not 1 <= height <= 0xFFFF:
        raise ValueError("Icon dimensions must fit the nonzero AXF u16 fields")
    if not 0 <= threshold <= 256:
        raise ValueError("Icon threshold must be between 0 and 256")
    if int_value(options.get("format", 1), "icon.format") != 1:
        raise ValueError("Image icons use the existing mono1 format")
    with Image.open(source) as opened:
        if getattr(opened, "n_frames", 1) != 1:
            raise ValueError("Choose a single still image for an application icon")
        original = ImageOps.exif_transpose(opened).convert("RGBA")
        fitted = ImageOps.contain(original, (width, height), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (width, height), (255, 255, 255, 255))
        canvas.alpha_composite(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2))
        luminance = canvas.convert("L").tobytes()
    stride = (width + 7) // 8
    packed = bytearray(stride * height)
    for y in range(height):
        for x in range(width):
            dark = luminance[y * width + x] < threshold
            if dark != invert:
                packed[y * stride + x // 8] |= 1 << (x % 8)
    return {"width": width, "height": height, "format": 1, "data_hex": packed.hex()}


def resolve_icon(value: object, base_dir: Path | None = None) -> Icon:
    source = icon_source(value, base_dir)
    if source is not None:
        options = {} if isinstance(value, str) else object_value(value, "icon")
        return image_icon(source, options)
    spec = object_value(value, "icon")
    return {
        "width": int_value(spec["width"], "icon.width"),
        "height": int_value(spec["height"], "icon.height"),
        "format": int_value(spec.get("format", 1), "icon.format"),
        "data_hex": str_value(spec["data_hex"], "icon.data_hex"),
    }
