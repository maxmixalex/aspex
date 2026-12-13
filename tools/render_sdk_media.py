"""Render the audited SDK math gallery using unchanged original-model LCD pixels."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image
from render_model_gallery import render as render_gallery
from render_model_media import CROP, ROOT, sha, text

MEDIA = ROOT / "docs/media/3.1-sdk"


def render(source: Path, manifest: Path, output: Path) -> None:
    document = json.loads(manifest.read_text())
    if (
        len(document["groups"]) != 1
        or document["groups"][0]["name"] != "sdk-math"
        or len(document["groups"][0]["frames"]) != 13
        or document["runs"]["sdk-math-stock-run"]["contains_cas_engine"] is not False
    ):
        raise ValueError("Expected the frozen thirteen-state MIT SDK example")
    # This shared renderer validates every source hash, successful audit,
    # exact integer scaling and reopened GIF RGB pixel/hold-time equality.
    render_gallery(source, manifest, output)
    overview = Image.new("RGB", (1096, 652), (248, 248, 245))
    text(overview, (24, 14), "Aspex 3.1 SDK", 28)
    text(overview, (682, 26), "ORIGINAL-OS MODEL / MIT EXAMPLE", 14)
    titles = (
        "FRACTION / Original Unicode font",
        "ROOT / Structured template",
        "MATRIX / Select an exact source span",
        "REUSE / Edit 1/2 to 1/21",
    )
    rows = document["groups"][0]["frames"]
    for slot, (index, title) in enumerate(zip((0, 2, 9, 11), titles, strict=True)):
        with Image.open(source / rows[index]["file"]) as opened:
            crop = opened.crop(CROP)
        x, y = 24 + (slot % 2) * 536, 62 + (slot // 2) * 292
        text(overview, (x, y), title, 16)
        overview.paste(crop, (x, y + 24))
    overview.save(output / "overview.png", optimize=False)
    receipt_path = output / "render.json"
    receipt = json.loads(receipt_path.read_text())
    receipt["sdk_renderer_sha256"] = sha(Path(__file__))
    receipt["overview_source_frame_indices"] = [0, 2, 9, 11]
    receipt["overview_labels_outside_lcd"] = True
    receipt["artifacts"]["overview.png"] = {
        "bytes": (output / "overview.png").stat().st_size,
        "sha256": sha(output / "overview.png"),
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
