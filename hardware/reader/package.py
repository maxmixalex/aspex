"""Create a reviewable development kit with its complete host import closure."""

from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

from hardware.reader.image import load_checked
from tools.json_data import object_value, str_value

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def package(manifest: Path, output: Path) -> dict[str, object]:
    image, record = load_checked(manifest)
    if (
        record.get("protocol_version", 1) != 1
        or record.get("transport_profile", "libusb-feature-v1") != "libusb-feature-v1"
    ):
        raise ValueError("The legacy development kit requires the default v1 payload")
    source_hashes = object_value(record["source_sha256"])
    for name, expected in source_hashes.items():
        relative = Path(name)
        if relative.parent != Path("hardware/reader") or relative.name.startswith("."):
            raise ValueError("Unexpected reader build source path")
        if hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Reader source differs from the selected payload: {name}")
    entries = {
        str(path.relative_to(ROOT)): path.read_bytes()
        for path in HERE.iterdir()
        if path.is_file() and not path.name.startswith(".")
    }
    # Include the Windows/local-contract source closure. No generated EXE or
    # v2 SRAM image is added to this default-v1 development kit.
    source_suffixes = {
        ".cs",
        ".csproj",
        ".c",
        ".py",
        ".md",
        ".ps1",
        ".cmd",
        ".json",
        ".manifest",
        ".config",
    }
    for directory in ("csharp", "csharp-metadata-v2", "csharp-reader-v2", "v2"):
        for path in (HERE / directory).iterdir():
            if path.is_file() and not path.is_symlink() and path.suffix in source_suffixes:
                entries[str(path.relative_to(ROOT))] = path.read_bytes()
    for name in (
        "firmware/sb_gate.py",
        "tools/json_data.py",
        "tests/test_reader_host.py",
        "LICENSE",
    ):
        entries[name] = (ROOT / name).read_bytes()
    entries["README.md"] = (HERE / "HOST_GUIDE.md").read_bytes()
    entries["payload/build.json"] = manifest.read_bytes()
    entries["payload/aspex-nand-reader.sb"] = image
    for suffix in ("bin", "elf", "map"):
        name = f"aspex-nand-reader.{suffix}"
        data = (manifest.parent / name).read_bytes()
        field = "binary_sha256" if suffix == "bin" else "elf_sha256" if suffix == "elf" else None
        if field and hashlib.sha256(data).hexdigest() != record[field]:
            raise ValueError(f"Reader artifact differs from its build receipt: {name}")
        entries["payload/" + name] = data
    receipt: dict[str, object] = {
        "schema": "aspex.sram-reader-kit.v1",
        "status": "development-review-only",
        "physical_device_acceptance": False,
        "rom_policy_acceptance": False,
        "build_id": str_value(record["build_id"]),
        "sha256": {
            name: hashlib.sha256(data).hexdigest() for name, data in sorted(entries.items())
        },
    }
    entries["kit.json"] = (json.dumps(receipt, indent=2) + "\n").encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(entries.items()):
            member = zipfile.ZipInfo("aspex-reader-dev/" + name, date_time=(2026, 1, 1, 0, 0, 0))
            member.compress_type = zipfile.ZIP_DEFLATED
            member.external_attr = 0o100644 << 16
            archive.writestr(member, data)
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    print(json.dumps(package(options.manifest, options.out), indent=2))


if __name__ == "__main__":
    main()
