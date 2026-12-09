"""Build a separate immutable diagnostic image from the owner's pinned firmware.

This offline target does not install firmware, restore objects, modify user
files, or implement complete removal. It has no normal Aspex entry or Runtime.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path

from elftools.elf.elffile import ELFFile

from finalizer.build import DEPENDENCIES
from finalizer.profile import (
    BASE,
    ENTRY,
    ENTRY_BEFORE,
    ENTRY_HOOK_VA,
    MEDIA_PATCH_ROLES,
    OLD_PAGE_END,
    ORIGINAL_SHA,
    STAGE,
)
from firmware.build_image import align, checked_patch, checksum_command, sha
from firmware.compatibility import check as check_compatibility
from firmware.compatibility import load_profile, profile_bytes
from firmware.host_load import find_host_load
from firmware.sb_gate import GateReport, aes, crc_mpeg, inspect
from tools.json_data import int_value, load_object, object_value

ROOT = Path(__file__).resolve().parents[1]


def build(original: Path, fence: Path, output: Path) -> dict[str, object]:
    if not __debug__:
        raise RuntimeError("Run without Python -O: firmware consistency assertions are required")
    output.mkdir(parents=True, exist_ok=False)
    report: dict[str, object] = {
        "schema": "aspex.finalizer.diagnostic-image.v2",
        "stage": STAGE,
        "status": "started",
        "executed": False,
        "physical_device_acceptance_verified": False,
    }

    def save() -> None:
        (output / "candidate.json").write_text(json.dumps(report, indent=2) + "\n")

    save()
    try:
        data = original.read_bytes()
        assert sha(data) == ORIGINAL_SHA, "Only the exact original Rev19148 input is accepted"
        original_gate: GateReport = {}
        old = inspect(data, original_gate)
        original_compatibility = check_compatibility(data)
        manifest = load_object(fence / "build.json")
        assert manifest["schema"] == "aspex.finalizer.diagnostic-build.v1"
        assert manifest["status"] == "built-and-verified" and manifest["stage"] == STAGE
        assert manifest["original_firmware_sha256"] == ORIGINAL_SHA
        assert manifest["runtime_linked"] is False and manifest["journal_linked"] is False
        assert manifest["storage_apply_linked"] is False and manifest["applications_linked"] == []
        sources = object_value(manifest["sources"])
        assert set(sources) == set(DEPENDENCIES)
        for name, digest in sources.items():
            assert sha((ROOT / name).read_bytes()) == digest, ("Changed fence source", name)
        addon = (fence / "fence.bin").read_bytes()
        assert addon and sha(addon) == manifest["binary_sha256"]
        assert sha((fence / "fence.elf").read_bytes()) == manifest["elf_sha256"]
        with (fence / "fence.elf").open("rb") as stream:
            elf = ELFFile(stream)
            assert elf.elfclass == 32 and elf.little_endian
            assert elf.header["e_machine"] == "EM_ARM" and elf.header["e_entry"] == ENTRY
            for section in elf.iter_sections():
                if section["sh_flags"] & 2 and section["sh_size"]:
                    assert not section["sh_flags"] & 1 and section["sh_type"] != "SHT_NOBITS"
                    start, size = int(section["sh_addr"]), int(section["sh_size"])
                    assert ENTRY <= start < start + size <= ENTRY + len(addon)
                    assert addon[start - ENTRY : start - ENTRY + size] == section.data()
                assert section["sh_type"] not in ("SHT_REL", "SHT_RELA") or not section["sh_size"]
        headers = original_gate["sections"]
        assert [header["name"] for header in headers] == ["host", "hvmi", "rsrc"]
        host_header, hv_header, resource_header = headers
        assert BASE + len(old["hvmi"]) == ENTRY
        assert host_header["file_offset"] == 0xC0 and hv_header["file_offset"] == 0x23000
        gap = resource_header["file_offset"] - 16 - hv_header["file_offset"] - len(old["hvmi"])
        assert gap == 0xA40 and align(len(addon), 16) <= gap
        assert align(ENTRY + len(addon), 0x1000) == OLD_PAGE_END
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
        tags: list[bytes] = []
        for index, header in enumerate(headers):
            offset = header["file_offset"]
            tag = aes(data[offset - 16 : offset], key, old_iv)
            assert tag[0] == (0x5A + sum(tag[1:])) & 255 and tag[1] == 1
            identity, blocks, flags = struct.unpack_from("<III", tag, 4)
            assert identity == int(header["id"], 16) and flags == header["flags"]
            end = headers[index + 1]["file_offset"] - 16 if index < 2 else len(data) - 32
            assert offset + blocks * 16 == end
            tags.append(tag)
        hvmi = bytearray(old["hvmi"])
        changes: list[dict[str, object]] = []
        after = bytes.fromhex("004b1847") + struct.pack("<I", ENTRY)
        checked_patch(
            hvmi, ENTRY_HOOK_VA - BASE, ENTRY_BEFORE, after, "immutable early fence", changes
        )
        allowed_hv = set(range(ENTRY_HOOK_VA - BASE, ENTRY_HOOK_VA - BASE + len(after)))
        allowed_host: set[int] = set()
        patches = load_profile()["integration_patches"]
        assert tuple(patch["role"] for patch in patches) == MEDIA_PATCH_ROLES
        changed_commands: set[int] = set()
        for patch in patches:
            address = patch["virtual_address"]
            before, after = bytes.fromhex(patch["before_hex"]), bytes.fromhex(patch["after_hex"])
            if patch["section"] == "hvmi":
                offset = address - BASE
                checked_patch(hvmi, offset, before, after, patch["role"], changes)
                allowed_hv.update(range(offset, offset + len(after)))
            else:
                assert patch["section"] == "host"
                load = find_host_load(original_gate, address, len(before))
                offset = load.offset(address, len(before))
                checked_patch(host, offset, before, after, patch["role"], changes)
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
                    {
                        load.command_offset,
                        *range(load.command_offset + 12, load.command_offset + 16),
                    }
                )
                changed_commands.add(load.command_index)
        hvmi.extend(addon)
        hvmi.extend(bytes(align(len(hvmi), 16) - len(hvmi)))
        result = bytearray(data)
        struct.pack_into("<I", result, 120, len(hvmi) // 16)
        result[:20] = hashlib.sha1(result[20:96]).digest()
        new_iv = result[:16]
        result[key_offset * 16 : key_offset * 16 + 16] = aes(
            bytes(result[: key_offset * 16]), bytes(16), bytes(16), True
        )[-16:]
        result[key_offset * 16 + 16 : key_offset * 16 + 32] = aes(key, bytes(16), new_iv, True)
        result[0xC0 : 0xC0 + host_extent] = aes(bytes(host), key, new_iv, True)
        result[hv_header["file_offset"] : hv_header["file_offset"] + len(hvmi)] = hvmi
        for header, clear_tag in zip(headers, tags, strict=True):
            offset = header["file_offset"]
            result[offset - 16 : offset] = aes(clear_tag, key, new_iv, True)
        result[-32:] = aes(hashlib.sha1(result[:-32]).digest() + tail[20:], key, new_iv, True)
        candidate_gate: GateReport = {}
        new = inspect(bytes(result), candidate_gate)
        assert new["rsrc"] == old["rsrc"] and len(result) == len(data)
        assert all(
            a["file_offset"] == b["file_offset"] and a["flags"] == b["flags"]
            for a, b in zip(headers, candidate_gate["sections"], strict=True)
        )
        hv_differences = {
            i for i, (a, b) in enumerate(zip(old["hvmi"], new["hvmi"], strict=False)) if a != b
        }
        host_differences = {
            i for i, (a, b) in enumerate(zip(old["host"], new["host"], strict=True)) if a != b
        }
        assert hv_differences <= allowed_hv and host_differences <= allowed_host
        new_host_extent = aes(result[0xC0 : 0xC0 + host_extent], key, new_iv)
        assert {
            i
            for i, (a, b) in enumerate(zip(old_host_extent, new_host_extent, strict=True))
            if a != b
        } <= allowed_host
        for header, tag in zip(headers, tags, strict=True):
            offset = header["file_offset"]
            assert aes(result[offset - 16 : offset], key, new_iv) == tag
        for i, (a, b) in enumerate(
            zip(original_gate["commands"], candidate_gate["commands"], strict=True)
        ):
            if i not in changed_commands:
                assert a == b
            else:
                assert all(
                    a.get(name) == b.get(name)
                    for name in ("section", "file_offset", "opcode", "flags")
                )
                assert a["args"][:2] == b["args"][:2]
        target = output / "aspex-finalizer-diagnostic-rev19148.sb"
        target.write_bytes(result)
        # An observer consumes only these exact source/image-bound addresses.
        # Capturing a marker is evidence of natural execution, never permission
        # to jump into one, call an original service or replace its result.
        symbols = object_value(manifest["symbols"])
        points = {}
        for name in (
            "ax_fence_entry",
            "ax_fence_allocate",
            "ax_fence_run",
            "ax_fence_probe_record",
            "ax_fence_released",
            "ax_fence_park",
        ):
            address = int_value(symbols[name]) & ~1
            points[name] = {
                "address": address,
                "bytes_hex": bytes(hvmi[address - BASE : address - BASE + 8]).hex(),
            }
        for name, raw_address in object_value(manifest["external_calls"]).items():
            address = int_value(raw_address) & ~1
            section_name = "host" if address < 0x100000 else "hvmi"
            points[name] = {
                "address": address,
                "bytes_hex": profile_bytes(
                    new, candidate_gate, BASE, section_name, address, 8
                ).hex(),
            }
        points["forbidden_original_resume"] = {
            "address": ENTRY_HOOK_VA + 8,
            "bytes_hex": bytes(hvmi[ENTRY_HOOK_VA + 8 - BASE : ENTRY_HOOK_VA + 16 - BASE]).hex(),
        }
        observation = {
            "schema": "aspex.finalizer.observation-bindings.v1",
            "stage": STAGE,
            "candidate_sha256": sha(result),
            "binary_sha256": sha(addon),
            "elf_sha256": manifest["elf_sha256"],
            "points": points,
            "arena_bytes": 20480,
            "stack_bytes": 16384,
            "prefix_bytes": 4096,
            "physical_device_acceptance": False,
            "model_execution_observed": False,
        }
        (output / "observation-bindings.json").write_text(json.dumps(observation, indent=2) + "\n")
        report.update(
            status="built-and-verified",
            original_sha256=sha(data),
            candidate_sha256=sha(result),
            candidate_path=str(target),
            bytes=len(result),
            addon_bytes=len(addon),
            addon_sha256=sha(addon),
            original_compatibility=original_compatibility,
            original_gate=original_gate,
            candidate_gate=candidate_gate,
            changes=changes,
            original_hvmi_changed_offsets=sorted(hv_differences),
            original_host_clear_changed_offsets=sorted(host_differences),
            build_receipt_sha256=sha((fence / "build.json").read_bytes()),
            builder_sha256=sha(Path(__file__).read_bytes()),
            original_rsrc_preserved=True,
            image_layout="preserved-original-gap",
            pager_bounds_unchanged=True,
            normal_aspex_hooks_installed=False,
            runtime_linked=False,
            applications_linked=[],
            journal_linked=False,
            uninstall_apply_available=False,
            observation_bindings_sha256=sha((output / "observation-bindings.json").read_bytes()),
            limits=[
                "Offline image only; no installation, original-OS execution or physical acceptance.",
                "This immutable diagnostic fence has no backup transport, journal or deletion path.",
                "No user-data mutation or original-firmware restoration is authorized by this image.",
            ],
        )
        save()
        assert sha(original.read_bytes()) == ORIGINAL_SHA
        return report
    except Exception as error:
        report.update(status="failed", failure=repr(error))
        save()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, required=True)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build(args.original.resolve(), args.build_dir.resolve(), args.output.resolve())
    print(json.dumps({name: report[name] for name in ("candidate_sha256", "bytes", "addon_bytes")}))


if __name__ == "__main__":
    main()
