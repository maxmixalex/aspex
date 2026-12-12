"""Reproduce selected, audited original-OS LCD presentation media.

The source PNGs are unchanged model screenshots. Timing is an editorial hold
per recorded operation, never a real-time video or frame-rate measurement.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageSequence
from PIL import __version__ as pillow_version

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "docs/media/3.1"
CROP = (32, 156, 544, 410)
LCD = (256, 127)
SCALE = 2
HOLD_MS = 2500


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def text(image: Image.Image, point: tuple[int, int], value: str, size: int) -> None:
    """Draw a label outside the LCD using a binary mask and bundled Pillow font."""
    mask = Image.new("1", image.size)
    ImageDraw.Draw(mask).text(point, value, font=ImageFont.load_default(size=size), fill=1)
    image.paste((30, 34, 38), (0, 0), mask)


def rgb_pixels(frame: Image.Image) -> Iterator[tuple[int, int, int]]:
    data = frame.tobytes()
    return zip(data[0::3], data[1::3], data[2::3], strict=True)


def exact_palette(frames: list[Image.Image]) -> list[Image.Image]:
    """Use all original colors without GIF quantization or dithering."""
    colors = sorted({pixel for frame in frames for pixel in rgb_pixels(frame)})
    if len(colors) > 256:
        raise ValueError("GIF would lose source colors")
    palette = [channel for color in colors for channel in color]
    palette += [0] * (768 - len(palette))
    lookup = {color: index for index, color in enumerate(colors)}
    result = []
    for frame in frames:
        indexed = Image.frombytes(
            "P", frame.size, bytes(lookup[pixel] for pixel in rgb_pixels(frame))
        )
        indexed.putpalette(palette)
        result.append(indexed)
    return result


def render(source: Path, manifest: Path, output: Path, video: bool) -> None:
    document = json.loads(manifest.read_text())
    if (
        document["schema"] != "aspex.selected-model-media.v1"
        or document["audit"]["status"] != "PASS"
        or document["physical_device"] is not False
        or document["crop_xyxy"] != list(CROP)
    ):
        raise ValueError("Expected the pinned, audited model screenshot manifest")
    rows = document["frames"]
    if not isinstance(rows, list) or len(rows) != 8:
        raise ValueError("Expected the eight selected operation frames")
    output.mkdir(parents=True, exist_ok=False)
    lcds: list[Image.Image] = []
    frames: list[Image.Image] = []
    for number, row in enumerate(rows):
        filename = row["file"]
        if not isinstance(filename, str) or Path(filename).name != filename:
            raise ValueError("Expected a source PNG basename")
        path = source / filename
        if path.is_symlink() or sha(path) != row["sha256"]:
            raise ValueError(f"Source screenshot differs: {filename}")
        with Image.open(path) as opened:
            if opened.size != (576, 1152) or opened.mode != "RGB":
                raise ValueError("Unexpected model front-panel geometry or pixel format")
            crop = opened.crop(CROP)
        logical = crop.resize(LCD, Image.Resampling.NEAREST)
        scaled = logical.resize((LCD[0] * SCALE, LCD[1] * SCALE), Image.Resampling.NEAREST)
        if ImageChops.difference(crop, scaled).getbbox() is not None:
            raise ValueError("Source LCD is not exact 2x nearest-neighbor pixels")
        lcds.append(scaled)
        frame = Image.new("RGB", (512, 286), (248, 248, 245))
        frame.paste(scaled, (0, 0))
        text(frame, (9, 262), f"{number + 1}/8  {row['label']}", 16)
        frames.append(frame)

    overview = Image.new("RGB", (1096, 652), (248, 248, 245))
    text(overview, (24, 14), "Aspex 3.1", 28)
    text(overview, (676, 26), "ORIGINAL-OS MODEL / SELECTED LCD STATES", 14)
    titles = (
        "SHELL / Browse ordinary AXF files",
        "HELLO WORLD / Native C",
        "GRAPHPAD / Pixel sketch",
        "TALLY / Private and shared files",
    )
    for slot, (index, title) in enumerate(zip((0, 1, 3, 5), titles, strict=True)):
        x, y = 24 + (slot % 2) * 536, 62 + (slot // 2) * 292
        text(overview, (x, y), title, 16)
        overview.paste(lcds[index], (x, y + 24))
    overview.save(output / "overview.png", optimize=False)
    indexed = exact_palette(frames)
    indexed[0].save(
        output / "shell-tour.gif",
        save_all=True,
        append_images=indexed[1:],
        duration=HOLD_MS,
        loop=0,
        optimize=False,
        disposal=2,
    )
    # Reopen the public GIF and verify every displayed RGB pixel, not just hashes.
    with Image.open(output / "shell-tour.gif") as animation:
        decoded = [frame.convert("RGB") for frame in ImageSequence.Iterator(animation)]
        if len(decoded) != len(frames):
            raise ValueError("GIF lost operation frames")
        for observed, expected in zip(decoded, frames, strict=True):
            if ImageChops.difference(observed, expected).getbbox() is not None:
                raise ValueError("GIF changed source pixels")

    result: dict[str, object] = {
        "schema": "aspex.model-media-render.v1",
        "source_manifest_sha256": sha(manifest),
        "renderer_sha256": sha(Path(__file__)),
        "pillow_version": pillow_version,
        "lcd_pixels": list(LCD),
        "scale": SCALE,
        "sampling": "nearest-neighbor; no changes inside the LCD",
        "timing": "selected operation states, fixed 2500 ms holds; not capture timing",
        "gif_rgb_pixels_verified": True,
        "physical_device": False,
    }
    if video:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise ValueError("ffmpeg is required for --video")
        directory = output / "video-frames"
        directory.mkdir()
        for number, frame in enumerate(frames):
            frame.save(directory / f"{number:02}.png")
        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-n",
            "-framerate",
            "2/5",
            "-i",
            str(directory / "%02d.png"),
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-r",
            "10",
            "-movflags",
            "+faststart",
            str(output / "shell-tour.mp4"),
        ]
        subprocess.run(command, check=True)
        shutil.rmtree(directory)
        result["video"] = {
            "encoder": subprocess.check_output([ffmpeg, "-version"], text=True).splitlines()[0],
            "command": [argument.replace(str(output), "{output}") for argument in command[1:]],
            "scope": "compressed viewing copy; exact RGB pixels are in PNG/GIF",
        }
    result["artifacts"] = {
        path.name: {"bytes": path.stat().st_size, "sha256": sha(path)}
        for path in sorted(output.iterdir())
        if path.is_file()
    }
    (output / "render.json").write_text(json.dumps(result, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=MEDIA / "source")
    parser.add_argument("--manifest", type=Path, default=MEDIA / "sources.json")
    parser.add_argument("--out", type=Path, required=True, help="new presentation output directory")
    parser.add_argument("--video", action="store_true", help="also encode an MP4 with ffmpeg")
    args = parser.parse_args()
    render(args.source, args.manifest, args.out, args.video)


if __name__ == "__main__":
    main()
