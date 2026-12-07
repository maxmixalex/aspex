"""Render selected long-run LCD states and a separately identified Shell screenshot."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops
from render_model_gallery import render as render_gallery
from render_model_media import CROP, LCD, ROOT, sha, text

MEDIA = ROOT / "docs/media/3.1-long-sequence"


def render(source: Path, manifest: Path, output: Path) -> None:
    document = json.loads(manifest.read_text())
    if (
        len(document["groups"]) != 1
        or document["groups"][0]["name"] != "sequence"
        or len(document["groups"][0]["frames"]) != 7
        or len(document["context_frames"]) != 1
    ):
        raise ValueError("Expected seven audited AXF states and one Shell context screenshot")
    render_gallery(source, manifest, output)
    context = document["context_frames"][0]
    path = source / context["file"]
    if (
        Path(context["file"]).name != context["file"]
        or path.is_symlink()
        or sha(path) != context["sha256"]
        or context["g0_comparison_performed"] is not False
    ):
        raise ValueError("Shell screenshot identity or evidence classification changed")
    with Image.open(path) as opened:
        if opened.mode != "RGB" or opened.size != (576, 1152):
            raise ValueError("Unexpected Shell screenshot geometry")
        shell = opened.crop(CROP)
    nearest = shell.resize(LCD, Image.Resampling.NEAREST).resize(
        (LCD[0] * 2, LCD[1] * 2), Image.Resampling.NEAREST
    )
    if ImageChops.difference(shell, nearest).getbbox() is not None:
        raise ValueError("Shell context is not exact integer-scaled pixels")
    shell.save(output / "shell-after-usb.png", optimize=False)
    overview = Image.new("RGB", (1096, 652), (248, 248, 245))
    text(overview, (24, 14), "Aspex 3.1 / 104 returns", 28)
    text(overview, (742, 26), "ORIGINAL-OS MODEL", 14)
    rows = document["groups"][0]["frames"]
    titles = (
        "HELLO / launch 1",
        "GRAPHPAD / saved edit",
        "TALLY / saved count",
        "STANDARD C / counter 64",
    )
    for slot, (index, title) in enumerate(zip((0, 1, 2, 6), titles, strict=True)):
        with Image.open(source / rows[index]["file"]) as opened:
            crop = opened.crop(CROP)
        x, y = 24 + (slot % 2) * 536, 62 + (slot // 2) * 292
        text(overview, (x, y), title, 16)
        overview.paste(crop, (x, y + 24))
    overview.save(output / "overview.png", optimize=False)
    receipt_path = output / "render.json"
    receipt = json.loads(receipt_path.read_text())
    receipt["long_sequence_renderer_sha256"] = sha(Path(__file__))
    receipt["overview_source_frame_indices"] = [0, 1, 2, 6]
    receipt["overview_labels_outside_lcd"] = True
    receipt["context_frame"] = {
        "file": context["file"],
        "sha256": context["sha256"],
        "g0_comparison_performed": False,
        "source_pixels_preserved": True,
    }
    for name in ("overview.png", "shell-after-usb.png"):
        receipt["artifacts"][name] = {
            "bytes": (output / name).stat().st_size,
            "sha256": sha(output / name),
        }
    receipt_path.write_text(json.dumps(receipt, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=MEDIA / "source")
    parser.add_argument("--manifest", type=Path, default=MEDIA / "sources.json")
    parser.add_argument("--out", type=Path, required=True, help="new presentation directory")
    args = parser.parse_args()
    render(args.source, args.manifest, args.out)


if __name__ == "__main__":
    main()
