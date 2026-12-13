"""Prepare a private fixed-updater source closure, without running Windows or USB."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

from firmware.sb_gate import inspect

ROOT = Path(__file__).resolve().parents[3]
UPDATER_SHA = "471915a767d1cbe4f9c1f0f919fef84984862eeb3568094c3173d09280c062b2"
UPDATER_BYTES = 176992


def prepare(updater: Path, output: Path) -> dict[str, object]:
    raw = updater.read_bytes()
    if len(raw) != UPDATER_BYTES or hashlib.sha256(raw).hexdigest() != UPDATER_SHA:
        raise ValueError("Only the exact reviewed original updater may enter this private kit")
    gate: dict[str, object] = {}
    inspect(raw, gate)
    if output.exists():
        raise ValueError("Use a fresh private source directory")
    output.mkdir(parents=True)
    files = sorted((ROOT / "hardware/reader/csharp-reader-v2").glob("*.cs"))
    files += [
        ROOT / "hardware/reader/csharp-metadata-v2" / name
        for name in ("MetadataV2.cs", "ValueCaps.cs")
    ]
    files += sorted(Path(__file__).parent.glob("*.cs"))
    files += [ROOT / "hardware/reader/csharp-reader-v2/app.manifest"]
    if len({p.name for p in files}) != len(files):
        raise ValueError("Duplicate fixed-loader source name")
    sources = {}
    for path in files:
        shutil.copyfile(path, output / path.name)
        sources[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
    (output / "original-updater.sb").write_bytes(raw)
    shutil.copyfile(Path(__file__).with_name("build.cmd"), output / "build.cmd")
    report = {
        "schema": "aspex.fixed-stock-updater-source.v1",
        "private_original_firmware_included": True,
        "physical_device_acceptance": False,
        "sb_sha256": UPDATER_SHA,
        "sb_bytes": UPDATER_BYTES,
        "source_sha256": sources,
        "preparation_script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "build_script_sha256": hashlib.sha256((output / "build.cmd").read_bytes()).hexdigest(),
        "original_sb_gate": gate,
        "reader_sources_modified": False,
        "native_device_calls": 0,
        "target_framework": ".NETFramework,Version=v4.5.2",
    }
    (output / "source-manifest.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--updater", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = prepare(args.updater, args.out)
    print(
        json.dumps(
            {"output": str(args.out), "sb_sha256": report["sb_sha256"], "native_device_calls": 0}
        )
    )


if __name__ == "__main__":
    main()
