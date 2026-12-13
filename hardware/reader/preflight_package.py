"""Package only the Windows descriptor-inspection tool; no reader payload."""

from __future__ import annotations

import argparse
import hashlib
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def package(output: Path) -> dict[str, object]:
    entries = {
        "preflight.py": (HERE / "preflight.py").read_bytes(),
        "README.md": (HERE / "PREFLIGHT_GUIDE.md").read_bytes(),
        "run-preflight.cmd": (HERE / "run-preflight.cmd")
        .read_bytes()
        .replace(b"\r\n", b"\n")
        .replace(b"\n", b"\r\n"),
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
    }
    receipt: dict[str, object] = {
        "schema": "aspex.hid-preflight-kit.v1",
        "purpose": "windows-hid-descriptor-inspection-only",
        "dependencies": "CPython >=3.12 standard library; no third-party packages",
        "native_windows_tested": False,
        "physical_device_tested": False,
        "firmware_payload_included": False,
        "rom_commands_implemented": False,
        "sha256": {
            name: hashlib.sha256(data).hexdigest() for name, data in sorted(entries.items())
        },
    }
    entries["kit.json"] = (json.dumps(receipt, indent=2) + "\n").encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(entries.items()):
            member = zipfile.ZipInfo(
                "aspex-windows-hid-preflight/" + name, date_time=(2026, 1, 1, 0, 0, 0)
            )
            member.compress_type = zipfile.ZIP_DEFLATED
            member.external_attr = 0o100644 << 16
            archive.writestr(member, data)
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(package(args.out), indent=2))


if __name__ == "__main__":
    main()
