"""Record actual Manager/EmuGII frames with their observed wall-clock timing.

No screen content is synthesized. Encoding optionally crops the maintained
front panel's exact 256x128 LCD viewport, rendered by EmuGII at 2x scale.
The source PNGs and SHA-256/timing manifest remain available for verification.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import TypedDict
from urllib.parse import urlsplit


class Frame(TypedDict):
    file: str
    requested_seconds: float
    received_seconds: float
    sha256: str


def record(address: str, output: Path, seconds: float, fps: float) -> Path:
    parsed = urlsplit(address)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.port is None:
        raise ValueError("Use the local Manager's printed http://127.0.0.1:PORT/ address")
    if not 0 < fps <= 30 or not 0 < seconds <= 3600:
        raise ValueError("Choose 0–30 frames/second and 0–3600 seconds, both positive")
    output.mkdir(parents=True, exist_ok=False)
    frames: list[Frame] = []
    started = time.monotonic()
    deadline = started + seconds
    next_frame = started
    try:
        while time.monotonic() < deadline:
            delay = min(next_frame, deadline) - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            if time.monotonic() >= deadline:
                break
            requested = time.monotonic() - started
            try:
                with urllib.request.urlopen(
                    address.rstrip("/") + "/frame.png", timeout=5
                ) as response:
                    data = response.read()
            except (urllib.error.URLError, TimeoutError):
                data = b""
            if data.startswith(b"\x89PNG\r\n\x1a\n"):
                path = output / f"frame-{len(frames):06d}.png"
                path.write_bytes(data)
                frames.append(
                    {
                        "file": path.name,
                        "requested_seconds": requested,
                        "received_seconds": time.monotonic() - started,
                        "sha256": hashlib.sha256(data).hexdigest(),
                    }
                )
            next_frame = max(next_frame + 1 / fps, time.monotonic())
    except KeyboardInterrupt:
        pass
    ended_seconds = time.monotonic() - started
    manifest = output / "recording.json"
    manifest.write_text(
        json.dumps(
            {
                "schema": "aspex.actual-screen-recording.v1",
                "source": "live original OS in EmuGII through Aspex Manager",
                "physical_device": False,
                "requested_fps": fps,
                "elapsed_seconds": ended_seconds,
                "frames": frames,
                "lcd_crop_xywh": [32, 156, 512, 256],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    if not frames:
        raise RuntimeError("No actual emulator frames were received")
    # The concat demuxer preserves time between real observations. Holding a
    # previously received frame is ordinary video sampling, not a fake action.
    concat = ["ffconcat version 1.0"]
    for index, row in enumerate(frames):
        timestamp = float(row["received_seconds"])
        until = (
            float(frames[index + 1]["received_seconds"])
            if index + 1 < len(frames)
            else ended_seconds
        )
        concat.extend(
            [
                f"file '{row['file']}'",
                "option framerate 1000",
                f"duration {max(0.001, until - timestamp):.6f}",
            ]
        )
    concat.append(f"file '{frames[-1]['file']}'")
    concat.append("option framerate 1000")
    (output / "frames.ffconcat").write_text("\n".join(concat) + "\n", encoding="ascii")
    return manifest


def encode(output: Path, *, lcd: bool) -> None:
    common = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-n",
        "-f",
        "concat",
        "-safe",
        # The generated file list uses fixed local frame names. Concat's
        # per-image time-base option requires safe=0; a millisecond time base
        # avoids accumulating the PNG demuxer's default 40 ms rounding.
        "0",
        "-i",
        "frames.ffconcat",
    ]
    video_filter = "crop=512:256:32:156,scale=1024:512:flags=neighbor" if lcd else "null"
    subprocess.run(
        [
            *common,
            "-vf",
            video_filter,
            "-fps_mode",
            "vfr",
            "-c:v",
            "libx264",
            "-bf",
            "0",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "recording.mp4",
        ],
        cwd=output,
        check=True,
    )
    subprocess.run(
        [
            *common,
            "-vf",
            video_filter,
            "-fps_mode",
            "vfr",
            "-c:v",
            "libwebp_anim",
            "-lossless",
            "1",
            "-loop",
            "0",
            "recording.webp",
        ],
        cwd=output,
        check=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manager", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--seconds", type=float, default=60)
    parser.add_argument("--fps", type=float, default=5)
    parser.add_argument("--encode", action="store_true", help="requires ffmpeg")
    parser.add_argument("--lcd", action="store_true", help="encode the exact LCD area only")
    args = parser.parse_args()
    print(record(args.manager, args.out, args.seconds, args.fps))
    if args.encode:
        encode(args.out, lcd=args.lcd)


if __name__ == "__main__":
    main()
