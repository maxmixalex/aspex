#!/usr/bin/env python3
"""Read-only revision-specific ARM image/profile check. Not a hardware unlock.

The immutable fingerprints identify the supported original service layout in a
stock or generated Aspex image. They do not authenticate third-party code or
prove acceptance by a physical calculator's ROM and OTP configuration.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import TypedDict, cast

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from firmware.host_load import find_host_load
from firmware.sb_gate import GateReport, inspect
from tools.json_data import int_value, list_value, load_object, object_value, str_value

PROFILE = Path(__file__).resolve().parent / "profiles/rev19148.json"
PROFILES = {19148: PROFILE, 17818: PROFILE.with_name("rev17818.json")}


class Fingerprint(TypedDict):
    role: str
    section: str
    virtual_address: int
    bytes: int
    sha256: str


class IntegrationPatch(TypedDict):
    role: str
    section: str
    virtual_address: int
    before_hex: str
    after_hex: str


class Profile(TypedDict):
    name: str
    revision: int
    hvmi_virtual_base: int
    original_sb_sha256: str
    fingerprints: list[Fingerprint]
    integration_patches: list[IntegrationPatch]


class IntegrationVariant(TypedDict):
    role: str
    virtual_address: int
    bytes: int
    variant: str


class FirmwareIdentity(TypedDict):
    profile: str
    revision: int
    profile_sha256: str
    image_sha256: str
    image_bytes: int
    exact_original_image: bool
    verified_immutable_fingerprints: list[str]
    verified_integration_variants: list[IntegrationVariant]
    sb_integrity_checks_valid: bool
    physical_device_acceptance_proven: bool
    security_scope: str


def profile_path(revision: int = 19148) -> Path:
    try:
        return PROFILES[revision]
    except KeyError as error:
        raise ValueError(f"Unsupported original firmware revision: {revision}") from error


def load_profile(revision: int = 19148) -> Profile:
    """Validate fields consumed by the adapter while retaining descriptive fields."""
    profile = load_object(profile_path(revision))
    for key in ("name", "original_sb_sha256"):
        str_value(profile[key], key)
    for key in ("revision", "hvmi_virtual_base"):
        int_value(profile[key], key)
    if profile["revision"] != revision:
        raise ValueError("Profile filename and declared revision disagree")
    for value in list_value(profile["fingerprints"], "fingerprints"):
        item = object_value(value, "fingerprint")
        for key in ("role", "section", "sha256"):
            str_value(item[key], key)
        for key in ("virtual_address", "bytes"):
            int_value(item[key], key)
    profile.setdefault("integration_patches", [])
    for value in list_value(profile["integration_patches"], "integration_patches"):
        item = object_value(value, "integration patch")
        for key in ("role", "section", "before_hex", "after_hex"):
            str_value(item[key], key)
        int_value(item["virtual_address"], "virtual_address")
    return cast(Profile, profile)


def profile_bytes(
    sections: Mapping[str, bytes],
    gate: GateReport,
    base: int,
    section: str,
    address: int,
    size: int,
) -> bytes:
    """Resolve a profile's virtual range without treating host code as HVMI."""
    if section == "host":
        offset = find_host_load(gate, address, size).offset(address, size)
    elif section == "hvmi":
        if size <= 0 or not base <= address < address + size <= base + len(sections[section]):
            raise ValueError("Profile range lies outside HVMI")
        offset = address - base
    else:
        raise ValueError("Unsupported profile section")
    chunk = sections[section][offset : offset + size]
    if len(chunk) != size:
        raise ValueError("Profile range lies outside its declared section")
    return chunk


def _check_profile(
    data: bytes, sections: Mapping[str, bytes], gate: GateReport, profile: Profile
) -> FirmwareIdentity:
    base = profile["hvmi_virtual_base"]
    locations = [item for item in profile["fingerprints"] if item["role"] == "stock_revision_word"]
    if len(locations) != 1 or locations[0]["bytes"] != 4:
        raise ValueError("Profile must identify exactly one original revision word")
    location = locations[0]
    revision = struct.unpack(
        "<I",
        profile_bytes(sections, gate, base, location["section"], location["virtual_address"], 4),
    )[0]
    if revision != profile["revision"]:
        raise ValueError(
            f"Rev{profile['revision']} profile mismatch: its revision location contains "
            f"{revision:#x}; this does not identify the revision of an unknown image"
        )
    verified: list[str] = []
    for item in profile["fingerprints"]:
        chunk = profile_bytes(
            sections, gate, base, item["section"], item["virtual_address"], item["bytes"]
        )
        if hashlib.sha256(chunk).hexdigest() != item["sha256"]:
            raise ValueError("Unsupported original service layout: " + item["role"])
        verified.append(item["role"])
    integration_variants: list[IntegrationVariant] = []
    for patch in profile["integration_patches"]:
        before = bytes.fromhex(patch["before_hex"])
        after = bytes.fromhex(patch["after_hex"])
        if not before or len(before) != len(after):
            raise ValueError("Invalid integration patch profile: " + patch["role"])
        chunk = profile_bytes(
            sections, gate, base, patch["section"], patch["virtual_address"], len(before)
        )
        if chunk == before:
            variant = "original"
        elif chunk == after:
            variant = "aspex"
        else:
            raise ValueError("Unsupported integration instruction: " + patch["role"])
        integration_variants.append(
            {
                "role": patch["role"],
                "virtual_address": patch["virtual_address"],
                "bytes": len(before),
                "variant": variant,
            }
        )
    digest = hashlib.sha256(data).hexdigest()
    return {
        "profile": profile["name"],
        "revision": revision,
        "profile_sha256": hashlib.sha256(
            profile_path(profile["revision"]).read_bytes()
        ).hexdigest(),
        "image_sha256": digest,
        "image_bytes": len(data),
        "exact_original_image": digest == profile["original_sb_sha256"],
        "verified_immutable_fingerprints": verified,
        "verified_integration_variants": integration_variants,
        "sb_integrity_checks_valid": gate["all_implemented_integrity_checks_valid"],
        "physical_device_acceptance_proven": False,
        "security_scope": "layout compatibility and reset-key model integrity only",
    }


def check(data: bytes, *, revision: int | None = None) -> FirmwareIdentity:
    """Require a complete known profile; a matching revision word is not enough."""
    gate: GateReport = {}
    sections = inspect(data, gate)
    if set(sections) != {"host", "hvmi", "rsrc"}:
        raise ValueError("Not a supported ARM system image")
    if revision is not None:
        return _check_profile(data, sections, gate, load_profile(revision))
    digest = hashlib.sha256(data).hexdigest()
    profiles = [load_profile(value) for value in PROFILES if profile_path(value).is_file()]
    for profile in profiles:
        if profile["original_sb_sha256"] == digest:
            return _check_profile(data, sections, gate, profile)
    matches: list[FirmwareIdentity] = []
    for profile in profiles:
        try:
            matches.append(_check_profile(data, sections, gate, profile))
        except ValueError:
            continue
    if len(matches) != 1:
        raise ValueError("Image does not uniquely match a complete supported firmware profile")
    return matches[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--revision", type=int, choices=tuple(PROFILES))
    args = parser.parse_args()
    try:
        result = check(args.image.read_bytes(), revision=args.revision)
    except (ValueError, KeyError, AssertionError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
