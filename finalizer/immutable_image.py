"""Assemble an explicitly separate early immutable component model image.

The original input is exact and the only original-code changes are the early
fence, verified original media corrections and consistent pager bounds. The
caller owns its separate stage/schema; this does not extend F5/F6 admission.
"""

from __future__ import annotations

import hashlib
import struct
from typing import Any

from finalizer.profile import MEDIA_PATCH_ROLES, immutable_profile
from firmware.build_image import align, checked_patch, checksum_command, sha
from firmware.compatibility import check as check_compatibility
from firmware.compatibility import load_profile, profile_bytes
from firmware.host_load import find_host_load
from firmware.sb_gate import GateReport, aes, crc_mpeg, inspect


def assemble(data: bytes, addon: bytes, *, revision: int = 19148) -> tuple[bytes, dict[str, Any]]:
    if not __debug__:
        raise RuntimeError("Image consistency assertions require Python without -O")
    profile = immutable_profile(revision)
    layout = profile.layout
    base, entry = layout.hvmi_base, layout.addon_address
    old_page_end = layout.original_page_end
    assert sha(data) == layout.original_sha256
    original_gate: GateReport = {}
    old = inspect(data, original_gate)
    check_compatibility(data)
    assert addon and len(addon) <= layout.maximum_page_end - entry
    headers = original_gate["sections"]
    assert [header["name"] for header in headers] == ["host", "hvmi", "rsrc"]
    host_header, hv_header, resource_header = headers
    assert base + len(old["hvmi"]) == entry
    assert host_header["file_offset"] == 0xC0 and hv_header["file_offset"] == 0x23000
    gap = resource_header["file_offset"] - 16 - hv_header["file_offset"] - len(old["hvmi"])
    assert gap == layout.original_gap_bytes
    page_end = align(entry + len(addon), 0x1000)
    assert old_page_end <= page_end <= layout.maximum_page_end
    old_tables = align(old_page_end - 0x100000, 0x100000) // 0x100000
    new_tables = align(page_end - 0x100000, 0x100000) // 0x100000
    assert old_tables == new_tables == 6
    preserve = align(len(addon), 16) <= gap
    if preserve:
        assert page_end == old_page_end
        new_hv_len = align(len(old["hvmi"]) + len(addon), 16)
        resource_offset, image_bytes = resource_header["file_offset"], len(data)
    else:
        assert page_end > old_page_end
        new_hv_len = page_end - base
        resource_offset = align(hv_header["file_offset"] + new_hv_len + 16, 0x1000)
        image_bytes = resource_offset + len(old["rsrc"]) + 32
    keys, key_offset = struct.unpack_from("<HH", data, 40)
    assert keys == 1
    old_iv = data[:16]
    key = aes(data[key_offset * 16 + 16 : key_offset * 16 + 32], bytes(16), old_iv)
    tail = aes(data[-32:], key, old_iv)
    host_extent = hv_header["file_offset"] - 16 - host_header["file_offset"]
    host = bytearray(aes(data[0xC0 : 0xC0 + host_extent], key, old_iv))
    # The boot TAG covers alignment bytes after the named host section.
    # Preserve and validate that whole encrypted extent, not only the
    # command section returned by inspect().
    old_host_extent = bytes(host)
    assert host[: len(old["host"])] == old["host"]
    tags: list[bytearray] = []
    for index, header in enumerate(headers):
        offset = header["file_offset"]
        tag = aes(data[offset - 16 : offset], key, old_iv)
        assert tag[0] == (0x5A + sum(tag[1:])) & 255 and tag[1] == 1
        identity, blocks, flags = struct.unpack_from("<III", tag, 4)
        assert identity == int(header["id"], 16) and flags == header["flags"]
        end = headers[index + 1]["file_offset"] - 16 if index < 2 else len(data) - 32
        assert offset + blocks * 16 == end
        tags.append(bytearray(tag))
    hvmi = bytearray(old["hvmi"])
    changes: list[dict[str, object]] = []
    after = bytes.fromhex("004b1847") + struct.pack("<I", entry)
    hook_offset = profile.entry_hook - base
    checked_patch(hvmi, hook_offset, profile.entry_before, after, "immutable early fence", changes)
    allowed_hv = set(range(hook_offset, hook_offset + len(after)))
    allowed_host: set[int] = set()
    patches = load_profile(revision=revision)["integration_patches"]
    assert tuple(patch["role"] for patch in patches) == MEDIA_PATCH_ROLES
    changed_commands: set[int] = set()

    def patch_host(address: int, before: bytes, after: bytes, role: str) -> None:
        load = find_host_load(original_gate, address, len(before))
        offset = load.offset(address, len(before))
        checked_patch(host, offset, before, after, role, changes)
        allowed_host.update(range(offset, offset + len(after)))
        previous = host[load.command_offset : load.command_offset + 16]
        command = bytearray(previous)
        struct.pack_into(
            "<I",
            command,
            12,
            crc_mpeg(host[load.payload_offset : load.payload_offset + load.padded_bytes]),
        )
        checksum_command(command)
        checked_patch(
            host, load.command_offset, previous, command, "resident LOAD checksum", changes
        )
        allowed_host.update(
            {load.command_offset, *range(load.command_offset + 12, load.command_offset + 16)}
        )
        changed_commands.add(load.command_index)

    if not preserve:
        for address in layout.bound_literals:
            before, after = struct.pack("<I", old_page_end), struct.pack("<I", page_end)
            checked_patch(
                hvmi, address - base, before, after, "original pager upper bound", changes
            )
            allowed_hv.update(range(address - base, address - base + 4))
            assert find_host_load(original_gate, address, 4).command_index == 14
            patch_host(address, before, after, "same pager bound in resident LOAD14")
    for patch in patches:
        address = patch["virtual_address"]
        before, after = bytes.fromhex(patch["before_hex"]), bytes.fromhex(patch["after_hex"])
        if patch["section"] == "hvmi":
            offset = address - base
            checked_patch(hvmi, offset, before, after, patch["role"], changes)
            allowed_hv.update(range(offset, offset + len(after)))
        else:
            assert patch["section"] == "host"
            patch_host(address, before, after, patch["role"])
    hvmi.extend(addon)
    hvmi.extend(bytes(new_hv_len - len(hvmi)))
    result = bytearray(data) if preserve else bytearray(image_bytes)
    result[: host_header["file_offset"]] = data[: host_header["file_offset"]]
    struct.pack_into("<I", result, 28, image_bytes // 16)
    struct.pack_into("<I", result, 120, len(hvmi) // 16)
    struct.pack_into("<I", result, 132, resource_offset // 16)
    result[:20] = hashlib.sha1(result[20:96]).digest()
    header_differences = {
        i
        for i, (a, b) in enumerate(
            zip(data[: key_offset * 16], result[: key_offset * 16], strict=True)
        )
        if a != b
    }
    assert header_differences <= {
        *range(20),
        *range(28, 32),
        *range(120, 124),
        *range(132, 136),
    }
    new_iv = result[:16]
    result[key_offset * 16 : key_offset * 16 + 16] = aes(
        bytes(result[: key_offset * 16]), bytes(16), bytes(16), True
    )[-16:]
    result[key_offset * 16 + 16 : key_offset * 16 + 32] = aes(key, bytes(16), new_iv, True)
    result[0xC0 : 0xC0 + host_extent] = aes(bytes(host), key, new_iv, True)
    result[hv_header["file_offset"] : hv_header["file_offset"] + len(hvmi)] = hvmi
    result[resource_offset : resource_offset + len(old["rsrc"])] = old["rsrc"]
    struct.pack_into("<I", tags[1], 8, (resource_offset - 16 - hv_header["file_offset"]) // 16)
    checksum_command(tags[1])
    offsets = [host_header["file_offset"], hv_header["file_offset"], resource_offset]
    for offset, clear_tag in zip(offsets, tags, strict=True):
        result[offset - 16 : offset] = aes(bytes(clear_tag), key, new_iv, True)
    result[-32:] = aes(hashlib.sha1(result[:-32]).digest() + tail[20:], key, new_iv, True)
    candidate_gate: GateReport = {}
    new = inspect(bytes(result), candidate_gate)
    assert new["rsrc"] == old["rsrc"] and len(result) == image_bytes
    assert new["hvmi"] == bytes(hvmi)
    assert all(
        all(a[key] == b[key] for key in ("id", "name", "flags"))
        for a, b in zip(headers, candidate_gate["sections"], strict=True)
    )
    assert [header["file_offset"] for header in candidate_gate["sections"]] == offsets
    assert candidate_gate["sections"][0] == host_header
    hv_differences = {
        i for i, (a, b) in enumerate(zip(old["hvmi"], new["hvmi"], strict=False)) if a != b
    }
    host_differences = {
        i for i, (a, b) in enumerate(zip(old["host"], new["host"], strict=True)) if a != b
    }
    assert hv_differences <= allowed_hv and host_differences <= allowed_host
    new_host_extent = aes(result[0xC0 : 0xC0 + host_extent], key, new_iv)
    assert {
        i for i, (a, b) in enumerate(zip(old_host_extent, new_host_extent, strict=True)) if a != b
    } <= allowed_host
    assert new_host_extent == bytes(host)
    for index, (offset, final_tag) in enumerate(zip(offsets, tags, strict=True)):
        assert aes(result[offset - 16 : offset], key, new_iv) == bytes(final_tag)
        end = offsets[index + 1] - 16 if index < 2 else len(result) - 32
        assert offset + struct.unpack_from("<I", final_tag, 8)[0] * 16 == end
    for address in layout.bound_literals:
        assert struct.unpack_from("<I", new["hvmi"], address - base)[0] == page_end
        assert profile_bytes(new, candidate_gate, base, "host", address, 4) == struct.pack(
            "<I", page_end
        )
    for i, (a, b) in enumerate(
        zip(original_gate["commands"], candidate_gate["commands"], strict=True)
    ):
        if i not in changed_commands:
            assert a == b
        else:
            assert all(
                a.get(name) == b.get(name) for name in ("section", "file_offset", "opcode", "flags")
            )
            assert a["args"][:2] == b["args"][:2]

    return bytes(result), {
        "original_sha256": sha(data),
        "candidate_sha256": sha(result),
        "addon_sha256": sha(addon),
        "addon_bytes": len(addon),
        "pager_page_end_before": old_page_end,
        "pager_page_end_after": page_end,
        "original_hvmi_changed_offsets": sorted(hv_differences),
        "original_host_changed_offsets": sorted(host_differences),
        "original_rsrc_preserved": True,
        "changes": changes,
        "original_gate": original_gate,
        "candidate_gate": candidate_gate,
    }
