#!/usr/bin/env python3
"""Read-only Rev19148 ARM image/profile check. This is not a hardware unlock.

The immutable fingerprints identify the supported original service layout in a
stock or generated Aspex image. They do not authenticate third-party code or
prove acceptance by a physical calculator's ROM and OTP configuration.
"""

from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import struct
from sb_gate import inspect

PROFILE = Path(__file__).resolve().parent / "profiles/rev19148.json"


def check(data: bytes):
    profile = json.loads(PROFILE.read_text())
    gate = {}
    sections = inspect(data, gate)
    if set(sections) != {"host", "hvmi", "rsrc"}:
        raise ValueError("Not a supported ARM system image")
    base = profile["hvmi_virtual_base"]
    revision_offset = 0x3E433C - base
    if len(sections["hvmi"]) < revision_offset + 4:
        raise ValueError("ARM firmware revision location is absent")
    revision = struct.unpack_from("<I", sections["hvmi"], revision_offset)[0]
    if revision != profile["revision"]:
        raise ValueError(
            f"Rev19148 profile mismatch: its revision location contains {revision:#x}; this does not identify the revision of an unknown image"
        )
    verified = []
    for item in profile["fingerprints"]:
        offset = item["virtual_address"] - base
        chunk = sections[item["section"]][offset : offset + item["bytes"]]
        if len(chunk) != item["bytes"] or hashlib.sha256(chunk).hexdigest() != item["sha256"]:
            raise ValueError("Unsupported original service layout: " + item["role"])
        verified.append(item["role"])
    integration_variants = []
    for item in profile.get("integration_patches", []):
        before = bytes.fromhex(item["before_hex"])
        after = bytes.fromhex(item["after_hex"])
        if not before or len(before) != len(after):
            raise ValueError("Invalid integration patch profile: " + item["role"])
        offset = item["virtual_address"] - base
        chunk = sections[item["section"]][offset : offset + len(before)]
        if chunk == before:
            variant = "original"
        elif chunk == after:
            variant = "aspex"
        else:
            raise ValueError("Unsupported integration instruction: " + item["role"])
        integration_variants.append(
            dict(
                role=item["role"],
                virtual_address=item["virtual_address"],
                bytes=len(before),
                variant=variant,
            )
        )
    digest = hashlib.sha256(data).hexdigest()
    return {
        "profile": profile["name"],
        "revision": revision,
        "profile_sha256": hashlib.sha256(PROFILE.read_bytes()).hexdigest(),
        "image_sha256": digest,
        "image_bytes": len(data),
        "exact_original_image": digest == profile["original_sb_sha256"],
        "verified_immutable_fingerprints": verified,
        "verified_integration_variants": integration_variants,
        "sb_integrity_checks_valid": gate["all_implemented_integrity_checks_valid"],
        "physical_device_acceptance_proven": False,
        "security_scope": "layout compatibility and reset-key model integrity only",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = check(args.image.read_bytes())
    except (ValueError, KeyError, AssertionError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
