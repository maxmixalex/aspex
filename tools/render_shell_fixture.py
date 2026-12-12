"""Render production Shell layout fixtures, never original-OS acceptance images."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.test_shell import shell_compile_command


def compile_command(binary: Path) -> list[str]:
    return [
        value.replace("runtime/tests/test_shell.c", "runtime/tests/render_shell.c")
        for value in shell_compile_command(binary)
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/shell-fixtures")
    args = parser.parse_args()
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="aspex-shell-render-") as temporary:
        work = Path(temporary)
        binary = work / "render-shell"
        command = compile_command(binary)
        subprocess.run(command, check=True)
        subprocess.run(
            [str(binary), str(work)],
            env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            check=True,
        )
        from PIL import Image, ImageDraw

        frames = sorted(work.glob("*.pgm"))
        gallery = Image.new("RGB", (1056, 276 * ((len(frames) + 1) // 2)), "#e8e8e8")
        for index, frame in enumerate(frames):
            with Image.open(frame) as source:
                image = source.convert("RGB")
            image.save(output / (frame.stem + ".png"))
            x, y = 8 + index % 2 * 528, 8 + index // 2 * 276
            gallery.paste(image.resize((512, 254), Image.Resampling.NEAREST), (x, y))
            ImageDraw.Draw(gallery).text(
                (x, y + 256), frame.stem + " | host ASCII layout fixture", fill="black"
            )
        gallery.save(output / "gallery.png")
        (output / "evidence.json").write_text(
            json.dumps(
                {
                    "kind": "production-shell-host-renderer-fixture",
                    "font": "SDK ASCII fallback",
                    "palette": "ST7586S legal packed codes 0/2/4/7; four output levels",
                    "synthetic_data": True,
                    "original_os_acceptance": False,
                    "frames": [frame.stem + ".png" for frame in frames],
                },
                indent=2,
            )
            + "\n"
        )


if __name__ == "__main__":
    main()
