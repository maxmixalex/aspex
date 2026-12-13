"""Render three audited C++ LCD observations with captions outside the LCD."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageSequence
from PIL import __version__ as pillow_version
from render_model_media import CROP, HOLD_MS, LCD, ROOT, SCALE, exact_palette, sha, text

MEDIA = ROOT / "docs/media/3.1-cpp"


def render(source: Path, manifest: Path, output: Path) -> None:
    document = json.loads(manifest.read_text())
    rows = document["frames"]
    if (
        document["schema"] != "aspex.selected-cpp-model-media.v1"
        or document["physical_device"] is not False
        or document["crop_xyxy"] != list(CROP)
        or len(rows) != 3
        or [row["command"] for row in rows] != [16, 28, 37]
        or document["runs"]["cold"]["status"] != "PASS"
        or document["runs"]["cold"]["original_save_successful"] is not True
    ):
        raise ValueError("Expected the three audited Runtime 30106 C++ observations")
    output.mkdir(parents=True, exist_ok=False)
    lcds: list[Image.Image] = []
    frames: list[Image.Image] = []
    for number, row in enumerate(rows, 1):
        filename = row["file"]
        proof = row["lcd_check"]
        if not isinstance(filename, str) or Path(filename).name != filename:
            raise ValueError("Expected a source PNG basename")
        path = source / filename
        if (
            path.is_symlink()
            or sha(path) != row["sha256"]
            or row["sha256"] != proof["frame_sha256"]
            or proof["scaled_pixels_verified"] != 130048
            or proof["mismatches"] != 0
            or not proof["wire_seq_before"]
            < proof["exact_command_raw_read_end"]
            < proof["wire_seq_after"]
        ):
            raise ValueError("Source PNG or command-bound LCD proof changed")
        with Image.open(path) as opened:
            if opened.mode != "RGB" or opened.size != (576, 1152):
                raise ValueError("Unexpected original model screenshot geometry")
            crop = opened.crop(CROP)
        scaled = crop.resize(LCD, Image.Resampling.NEAREST).resize(
            (LCD[0] * SCALE, LCD[1] * SCALE), Image.Resampling.NEAREST
        )
        if ImageChops.difference(crop, scaled).getbbox() is not None:
            raise ValueError("LCD pixels are not exact integer nearest-neighbor pixels")
        lcds.append(scaled)
        scaled.save(output / f"{number:02}-lcd.png", optimize=False)
        frame = Image.new("RGB", (512, 286), (248, 248, 245))
        frame.paste(scaled, (0, 0))
        text(frame, (9, 262), f"{number}/3  {row['label']}", 16)
        frames.append(frame)
    indexed = exact_palette(frames)
    destination = output / "cpp-sequence.gif"
    indexed[0].save(
        destination,
        save_all=True,
        append_images=indexed[1:],
        duration=HOLD_MS,
        loop=0,
        optimize=False,
        disposal=2,
    )
    with Image.open(destination) as animation:
        decoded = []
        for frame in ImageSequence.Iterator(animation):
            if frame.info["duration"] != HOLD_MS:
                raise ValueError("GIF changed the fixed observation hold")
            decoded.append(frame.convert("RGB"))
        if len(decoded) != len(frames):
            raise ValueError("GIF lost an independently observed launch")
        for observed, expected in zip(decoded, frames, strict=True):
            if ImageChops.difference(observed, expected).getbbox() is not None:
                raise ValueError("GIF changed the screenshot pixels")
    overview = Image.new("RGB", (1632, 344), (248, 248, 245))
    text(overview, (24, 13), "Aspex C++17 / two ordinary launches", 26)
    text(overview, (1190, 24), "RUNTIME 30106 / ORIGINAL-OS MODEL", 14)
    for number, (lcd, row) in enumerate(zip(lcds, rows, strict=True)):
        x = 24 + number * 536
        text(overview, (x, 58), row["label"], 16)
        overview.paste(lcd, (x, 82))
    overview.save(output / "overview.png", optimize=False)
    receipt = {
        "schema": "aspex.cpp-model-media-render.v1",
        "source_manifest_sha256": sha(manifest),
        "renderer_sha256": sha(Path(__file__)),
        "shared_renderer_sha256": sha(Path(__file__).with_name("render_model_media.py")),
        "pillow_version": pillow_version,
        "lcd_pixels": list(LCD),
        "scale": SCALE,
        "sampling": "nearest-neighbor; captions outside LCD; original LCD pixels unchanged",
        "timing": "three selected observations held 2500ms each; not elapsed execution or frame rate",
        "identical_launch_pixels_are_separate_observations": True,
        "gif_rgb_pixels_verified": True,
        "physical_device": False,
        "artifacts": {
            path.name: {"bytes": path.stat().st_size, "sha256": sha(path)}
            for path in sorted(output.iterdir())
            if path.is_file()
        },
    }
    (output / "render.json").write_text(json.dumps(receipt, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=MEDIA / "source")
    parser.add_argument("--manifest", type=Path, default=MEDIA / "sources.json")
    parser.add_argument("--out", type=Path, required=True, help="new presentation directory")
    args = parser.parse_args()
    render(args.source, args.manifest, args.out)


if __name__ == "__main__":
    main()
