#!/usr/bin/env python3
"""Check a retained emulator ELF or an explicit source-bound rebuild receipt.

This is a local provenance check, not a signature, a rebuild, or dynamic model
acceptance. It never executes the supplied binary. Retained execution evidence
continues to identify the exact ELF that produced it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.json_data import list_value, load_object, str_value

ROOT = Path(__file__).resolve().parents[1]
BASELINE_QEMU = "9cc26a734325592e6d1075307f34fa79b2c179bcf644c5a64e481e814dcc56cf"
USB_QEMU = "0a375a1bae7f00d076c39489b2dd314e18f38ec7e6922c54d15be0c24201a7f6"
SUPPORTED_QEMU = {
    BASELINE_QEMU: "historical Rev19148 UART-fixed model",
    USB_QEMU: "Rev19148 USB physical-input model",
}
VENDOR = ROOT / "emulator/sources.lock.json"


def digest(path: Path) -> str:
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def check_model(
    binary: Path, receipt: Path | None = None, *, require_usb_inputs: bool = False
) -> dict[str, object]:
    """Return auditable identity metadata; reject unsupported/mismatched input.

    With no receipt only the two retained ELF hashes are accepted. The USB
    importer additionally requires the physical-input model. An explicit new
    receipt must describe a complete build of the current pinned sources and
    configuration, even when the supplied ELF also matches a retained hash.
    Old absolute build paths are provenance, never files to open or execute.
    """
    binary = Path(binary).resolve(strict=True)
    binary_sha = digest(binary)
    with binary.open("rb") as source:
        header = source.read(20)
    require(
        len(header) == 20
        and header[:6] == b"\x7fELF\x02\x01"
        and int.from_bytes(header[18:20], "little") == 62,
        "--binary must be the Linux x86-64 QEMU ELF, not a launcher or another architecture",
    )
    if require_usb_inputs:
        require(
            binary_sha != BASELINE_QEMU,
            "main-OS USB import requires the external physical-input model",
        )
    vendor = load_object(VENDOR)
    require(
        vendor.get("schema") == "aspex.emulator.sources.v1"
        and vendor.get("model_revision")
        in (
            "external-physical-inputs-v1",
            "external-physical-inputs-rtc-v2",
            "external-physical-inputs-usb-setup-v3",
            "explicit-chip-nand-profiles-v4",
            "nand-program-bits-v5",
        )
        and vendor.get("reference_binary_sha256") == USB_QEMU,
        "the source lock is not the supported physical-input model",
    )
    result: dict[str, object] = {
        "schema": "aspex.model-identity.v1",
        "binary_sha256": binary_sha,
        "validator_sha256": digest(Path(__file__)),
        "vendor_manifest_sha256": digest(VENDOR),
        "retained_binary_hash": binary_sha in SUPPORTED_QEMU,
        "dynamic_acceptance_performed": False,
        "physical_inputs_required": require_usb_inputs,
    }
    if receipt is None:
        require(
            binary_sha in SUPPORTED_QEMU,
            "unknown EmuGII ELF; supply --binary-receipt from the current emulator/rebuild.py",
        )
        result.update(
            classification="retained-binary",
            model_name=SUPPORTED_QEMU[binary_sha],
            acceptance_basis="exact retained ELF SHA-256",
            receipt=None,
        )
        return result

    receipt = Path(receipt).resolve(strict=True)
    receipt_sha = digest(receipt)
    record = load_object(receipt)
    require(isinstance(record, dict), "binary receipt must be a JSON object")
    require(
        record.get("binary_sha256") == binary_sha,
        "binary receipt SHA-256 does not match the supplied ELF",
    )
    configure = record.get("configure")
    configure_ok = (
        isinstance(configure, list)
        and bool(configure)
        and all(isinstance(x, str) for x in configure)
        and Path(configure[0]).name == "configure"
        and configure[1:] == vendor["configure_flags"]
    )
    build = record.get("build")
    build_ok = (
        isinstance(build, list)
        and len(build) == 5
        and all(isinstance(x, str) for x in build)
        and build[:2] == ["ninja", "-C"]
        and bool(build[2])
        and re.fullmatch(r"-j[1-9][0-9]*", build[3]) is not None
        and 1 <= int(build[3][2:]) <= 128
        and build[4] == "qemu-system-arm"
    )
    checks = {
        "actual_binary_hash": True,
        "current_configure_flags": configure_ok,
        "current_source_lock": record.get("source_lock_sha256") == digest(VENDOR),
        "current_source_pins": record.get("source_pins") == vendor["source_pins"],
        "current_model_revision": record.get("model_revision") == vendor["model_revision"],
        "all_current_model_files_verified": record.get("model_files_verified")
        == len(list_value(vendor["critical_model_files"], "critical_model_files")),
        "fresh_objects": record.get("fresh_objects") is True,
        "completed_build": record.get("completed") is True,
        "expected_build_target": build_ok,
    }
    classification = "source-bound-rebuild"
    basis = (
        "explicit local build receipt bound to pinned upstream commits, patches and configuration"
    )
    name = str_value(vendor["model_revision"], "model_revision") + " source-bound rebuild"
    require(
        all(checks.values()),
        "binary receipt failed: " + ", ".join(k for k, v in checks.items() if not v),
    )
    result.update(
        classification=classification,
        model_name=name,
        acceptance_basis=basis,
        source_lock_sha256=digest(VENDOR),
        model_revision=vendor["model_revision"],
        receipt={"path": str(receipt), "sha256": receipt_sha},
        checks=checks,
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--binary-receipt", type=Path)
    parser.add_argument("--require-usb-inputs", action="store_true")
    args = parser.parse_args()
    try:
        result = check_model(
            args.binary, args.binary_receipt, require_usb_inputs=args.require_usb_inputs
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
