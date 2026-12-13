"""An image must satisfy one complete revision binding, including service bytes."""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from unittest.mock import patch

import pytest

from firmware import compatibility
from firmware.layout import image_layout


def _profile(revision: int, revision_address: int, service_address: int) -> dict[str, object]:
    return {
        "name": f"test-rev{revision}",
        "revision": revision,
        "hvmi_virtual_base": 0x1000,
        "original_sb_sha256": "0" * 64,
        "integration_patches": [],
        "fingerprints": [
            {
                "role": "stock_revision_word",
                "section": "hvmi",
                "virtual_address": revision_address,
                "bytes": 4,
                "sha256": hashlib.sha256(struct.pack("<I", revision)).hexdigest(),
            },
            {
                "role": "required_service",
                "section": "hvmi",
                "virtual_address": service_address,
                "bytes": 4,
                "sha256": hashlib.sha256(b"FUNC").hexdigest(),
            },
        ],
    }


def _check(tmp_path: Path, hvmi: bytes, *, revision: int | None = None) -> dict[str, object]:
    profiles = {19148: _profile(19148, 0x1000, 0x1008), 17818: _profile(17818, 0x1004, 0x100C)}
    paths = {}
    for value, profile in profiles.items():
        path = tmp_path / f"rev{value}.json"
        path.write_text(json.dumps(profile))
        paths[value] = path

    def inspect(_data: bytes, gate: dict[str, object]) -> dict[str, bytes]:
        gate["all_implemented_integrity_checks_valid"] = True
        return {"host": b"", "hvmi": hvmi, "rsrc": b""}

    with (
        patch.object(compatibility, "PROFILES", paths),
        patch.object(compatibility, "inspect", inspect),
    ):
        return dict(compatibility.check(b"synthetic-integrity-checked-image", revision=revision))


@pytest.mark.parametrize("revision,offset", [(19148, 0), (17818, 4)])
def test_complete_profile_selects_its_own_revision_address(
    tmp_path: Path, revision: int, offset: int
) -> None:
    data = bytearray(16)
    struct.pack_into("<I", data, offset, revision)
    data[offset + 8 : offset + 12] = b"FUNC"
    result = _check(tmp_path, bytes(data))
    assert result["revision"] == revision
    assert result["physical_device_acceptance_proven"] is False


def test_matching_revision_word_does_not_admit_wrong_service(tmp_path: Path) -> None:
    data = struct.pack("<II", 19148, 0) + b"BAD!" + bytes(4)
    with pytest.raises(ValueError, match="complete supported firmware profile"):
        _check(tmp_path, data)


def test_explicit_revision_never_falls_back_to_another_profile(tmp_path: Path) -> None:
    data = struct.pack("<II", 0, 17818) + bytes(4) + b"FUNC"
    with pytest.raises(ValueError, match="Rev19148 profile mismatch"):
        _check(tmp_path, data, revision=19148)


def test_ambiguous_complete_layout_is_rejected(tmp_path: Path) -> None:
    data = struct.pack("<II", 19148, 17818) + b"FUNCFUNC"
    with pytest.raises(ValueError, match="uniquely match"):
        _check(tmp_path, data)


def test_unknown_revision_has_no_default_layout() -> None:
    with pytest.raises(ValueError, match="Unsupported original firmware revision"):
        image_layout(19149)
    with pytest.raises(ValueError, match="Unsupported original firmware revision"):
        compatibility.load_profile(17819)


def test_image_gap_and_resident_load_are_revision_specific() -> None:
    original = image_layout(19148)
    physical = image_layout(17818)
    assert (original.addon_address, original.original_gap_bytes, original.resident_load_bytes) == (
        0x6B85B0,
        0xA40,
        0xF76E,
    )
    assert (physical.addon_address, physical.original_gap_bytes, physical.resident_load_bytes) == (
        0x6B7EF0,
        0x100,
        0xF772,
    )
    assert physical.bound_literals != original.bound_literals
