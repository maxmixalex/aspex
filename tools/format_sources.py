#!/usr/bin/env python3
"""Format maintained source without touching patches, caches or build outputs."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    subprocess.run(
        ["ruff", "format", *([] if args.write else ["--check"]), "."],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/project.py"),
            "cpp-format",
            *([] if args.write else ["--check"]),
        ],
        cwd=ROOT,
        check=True,
    )


if __name__ == "__main__":
    main()
