#!/usr/bin/env python3
"""Format maintained source without touching patches, caches or build outputs."""

import argparse
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DIRECTORIES = (
    "apps",
    "bootstrap",
    "catalog",
    "integration",
    "runtime",
    "sdk",
    "services",
    "firmware",
    "tools",
    "emulator",
    "toolchain",
    "tests",
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    python = list(ROOT.glob("*.py"))
    c = []
    excluded = {"patches", "licenses", "__pycache__", "packages", "sysroot"}
    for name in DIRECTORIES:
        for path in (ROOT / name).rglob("*"):
            if any(part in excluded for part in path.relative_to(ROOT).parts):
                continue
            if path.suffix == ".py":
                python.append(path)
            elif path.suffix in (".c", ".h"):
                c.append(path)
    subprocess.run(
        ["ruff", "format", *([] if args.write else ["--check"]), *map(str, sorted(python))],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [
            "clang-format",
            *(["-i"] if args.write else ["--dry-run", "--Werror"]),
            *map(str, sorted(c)),
        ],
        cwd=ROOT,
        check=True,
    )


if __name__ == "__main__":
    main()
