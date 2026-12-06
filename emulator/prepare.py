#!/usr/bin/env python3
"""Reconstruct the supported model from pinned upstream commits and patches.

No original HP firmware or full third-party source is stored in this repository.
Existing local upstream repositories may be supplied as offline object caches;
git archive reads the pinned commit, never their mutable working directories.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from emulator.model_sources import load_source_lock


def digest(path: str | Path) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def archive(repository: Path, revision: str, output: Path) -> None:
    output.mkdir(parents=True, exist_ok=False)
    process = subprocess.Popen(
        ["git", "-C", str(repository), "archive", revision], stdout=subprocess.PIPE
    )
    assert process.stdout is not None
    try:
        with tarfile.open(fileobj=process.stdout, mode="r|") as source:
            source.extractall(output, filter="data")
    finally:
        process.stdout.close()
    if process.wait():
        raise RuntimeError("git archive failed: " + str(repository))


def prepare(
    out: Path, cache: Path, emugii: Path | None = None, qemu: Path | None = None
) -> dict[str, object]:
    lock = load_source_lock(HERE / "sources.lock.json")
    cache.mkdir(parents=True, exist_ok=True)
    out.mkdir(parents=True, exist_ok=False)
    paths = {}
    for name, local in (("EmuGII", emugii), ("QEMU", qemu)):
        revision = lock["source_pins"][name]
        repository = Path(local).resolve() if local else cache / name
        if not local:
            if not repository.exists():
                subprocess.run(
                    ["git", "init", "--bare", str(repository)], check=True, capture_output=True
                )
            available = (
                subprocess.run(
                    ["git", "-C", str(repository), "cat-file", "-e", revision + "^{commit}"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                ).returncode
                == 0
            )
            if not available:
                subprocess.run(
                    [
                        "git",
                        "-C",
                        str(repository),
                        "fetch",
                        "--depth=1",
                        lock["repositories"][name],
                        revision,
                    ],
                    check=True,
                )
        resolved = subprocess.check_output(
            ["git", "-C", str(repository), "rev-parse", revision + "^{commit}"], text=True
        ).strip()
        if resolved != revision:
            raise ValueError("upstream pin mismatch: " + name)
        paths[name] = out / name.lower()
        archive(repository, revision, paths[name])
    source = paths["QEMU"]
    applied = []
    for row in lock["upstream_patch_order"]:
        patch = paths["EmuGII"] / row["path"]
        if digest(patch) != row["sha256"]:
            raise ValueError("upstream patch checksum: " + row["path"])
        subprocess.run(
            ["patch", "--batch", "--forward", "-p1", "-i", str(patch)],
            cwd=source,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        applied.append(row)
    for name in lock["overlay_files"]:
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(paths["EmuGII"] / "src" / name, target)
    for row in lock["aspex_patch_order"]:
        patch = HERE / row["path"]
        if digest(patch) != row["sha256"]:
            raise ValueError("Aspex patch checksum: " + row["path"])
        subprocess.run(
            ["patch", "--batch", "--forward", "-p1", "-i", str(patch)],
            cwd=source,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        applied.append(row)
    for row in lock["critical_model_files"]:
        if digest(source / row["path"]) != row["sha256"]:
            raise ValueError("prepared model source mismatch: " + row["path"])
    receipt: dict[str, object] = {
        "schema": "aspex.emulator.prepared.v1",
        "source_lock_sha256": digest(HERE / "sources.lock.json"),
        "source_pins": lock["source_pins"],
        "model_revision": lock["model_revision"],
        "patches_applied": len(applied),
        "model_files_verified": len(lock["critical_model_files"]),
        "source": "qemu",
        "build_performed": False,
    }
    (out / "prepare.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=HERE.parent / ".cache/emulator")
    parser.add_argument("--emugii-source", type=Path)
    parser.add_argument("--qemu-source", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            prepare(args.out.resolve(), args.cache.resolve(), args.emugii_source, args.qemu_source),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
