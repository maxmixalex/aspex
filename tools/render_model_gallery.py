"""Reproduce selected, audited diagnostic LCD states without changing their pixels."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageSequence
from PIL import __version__ as pillow_version
from render_model_media import CROP, HOLD_MS, LCD, ROOT, SCALE, exact_palette, sha

MEDIA = ROOT / "docs/media/3.1-diagnostics"


def render(source: Path, manifest: Path, output: Path) -> None:
    document = json.loads(manifest.read_text())
    if (
        document["schema"] != "aspex.selected-model-gallery.v1"
        or document["physical_device"] is not False
        or document["crop_xyxy"] != list(CROP)
    ):
        raise ValueError("Expected an audited model screenshot gallery")
    output.mkdir(parents=True, exist_ok=False)
    counts = {}
    for group in document["groups"]:
        name = group["name"]
        if not isinstance(name, str) or not name or Path(name).name != name:
            raise ValueError("Expected a group basename")
        audit = document["runs"][group["run"]]
        if (
            audit["status"] != "PASS"
            or audit["physical_device"] is not False
            or audit["original_save_successful"] is not True
            or audit["post_observation_guest_writes"] != 0
        ):
            raise ValueError("Source run did not pass the required audit")
        frames = []
        for row in group["frames"]:
            relative = Path(row["file"])
            if relative.is_absolute() or ".." in relative.parts:
                raise ValueError("Expected a relative source path")
            path = source / relative
            proof = row["lcd_check"]
            if (
                path.is_symlink()
                or sha(path) != row["sha256"]
                or row["sha256"] != proof["frame_sha256"]
                or proof["verified_pixels"] != LCD[0] * LCD[1]
                or proof["mismatches"] != 0
            ):
                raise ValueError(f"Source screenshot or LCD check differs: {relative}")
            with Image.open(path) as opened:
                if opened.mode != "RGB" or opened.size != (576, 1152):
                    raise ValueError("Unexpected source geometry or pixel format")
                crop = opened.crop(CROP)
            logical = crop.resize(LCD, Image.Resampling.NEAREST)
            scaled = logical.resize((LCD[0] * SCALE, LCD[1] * SCALE), Image.Resampling.NEAREST)
            if ImageChops.difference(crop, scaled).getbbox() is not None:
                raise ValueError("Source LCD is not exact 2x nearest-neighbor pixels")
            frames.append(scaled)
        if not frames:
            raise ValueError("An operation group must contain source frames")
        frames[0].save(output / f"{name}.png", optimize=False)
        indexed = exact_palette(frames)
        destination = output / f"{name}.gif"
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
                    raise ValueError("GIF changed the operation hold time")
                decoded.append(frame.convert("RGB"))
            if len(decoded) != len(frames):
                raise ValueError("GIF lost selected operation states")
            for observed, expected in zip(decoded, frames, strict=True):
                if ImageChops.difference(observed, expected).getbbox() is not None:
                    raise ValueError("GIF changed source pixels")
        counts[name] = len(frames)
    result = {
        "schema": "aspex.model-gallery-render.v1",
        "source_manifest_sha256": sha(manifest),
        "renderer_sha256": sha(Path(__file__)),
        "shared_renderer_sha256": sha(Path(__file__).with_name("render_model_media.py")),
        "pillow_version": pillow_version,
        "lcd_pixels": list(LCD),
        "scale": SCALE,
        "sampling": "nearest-neighbor; no changes inside the LCD",
        "timing": "selected operation states, fixed 2500 ms holds; not capture timing",
        "gif_rgb_pixels_verified": True,
        "physical_device": False,
        "frames_per_group": counts,
        "artifacts": {
            path.name: {"bytes": path.stat().st_size, "sha256": sha(path)}
            for path in sorted(output.iterdir())
            if path.is_file()
        },
    }
    (output / "render.json").write_text(json.dumps(result, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=MEDIA / "source")
    parser.add_argument("--manifest", type=Path, default=MEDIA / "sources.json")
    parser.add_argument("--out", type=Path, required=True, help="new presentation output directory")
    args = parser.parse_args()
    render(args.source, args.manifest, args.out)


if __name__ == "__main__":
    main()
