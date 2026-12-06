#!/usr/bin/env python3
"""Compile a model reconstructed by prepare.py into a fresh build directory."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from emulator.model_sources import load_source_lock
from tools.json_data import load_object


def digest(path: str | Path) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="prepared QEMU source directory")
    parser.add_argument("--build-dir", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.jobs <= 128:
        parser.error("jobs must be 1..128")
    if not args.verify_only and args.build_dir is None:
        parser.error("--build-dir required for compilation")
    lock_path = HERE / "sources.lock.json"
    lock = load_source_lock(lock_path)
    source = args.source.resolve(strict=True)
    preparation = load_object(source.parent / "prepare.json")
    if preparation["source_lock_sha256"] != digest(lock_path):
        parser.error("source preparation receipt does not match this source lock")
    for row in lock["critical_model_files"]:
        if digest(source / row["path"]) != row["sha256"]:
            raise ValueError("model source checksum mismatch: " + row["path"])
    receipt: dict[str, object] = {
        "schema": "aspex.emulator.build.v1",
        "source_lock_sha256": digest(lock_path),
        "source_pins": lock["source_pins"],
        "model_revision": lock["model_revision"],
        "model_files_verified": len(lock["critical_model_files"]),
        "completed": False,
    }
    if args.verify_only:
        print(json.dumps(receipt, indent=2))
        return
    out = args.build_dir.resolve()
    out.mkdir(parents=True, exist_ok=False)
    configure = [str(source / "configure"), *lock["configure_flags"]]
    build = ["ninja", "-C", str(out), f"-j{args.jobs}", "qemu-system-arm"]
    receipt.update({"configure": configure, "build": build, "fresh_objects": True})
    started = time.monotonic()
    with (out / "build.log").open("w") as log:
        for command in (configure, build):
            log.write("$ " + repr(command) + "\n")
            log.flush()
            subprocess.run(command, cwd=out, stdout=log, stderr=subprocess.STDOUT, check=True)
    receipt.update(
        {
            "completed": True,
            "binary_sha256": digest(out / "qemu-system-arm"),
            "elapsed_seconds": time.monotonic() - started,
        }
    )
    (out / "build-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
