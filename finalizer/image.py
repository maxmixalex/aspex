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
    BOUND_LITERALS,
    ENTRY,
    ENTRY_BEFORE,
    ENTRY_HOOK_VA,
    LOCK_FAULT_POINTS,
    MAX_PAGE_END,
    MEDIA_PATCH_ROLES,
    OLD_PAGE_END,
    ORIGINAL_SHA,
    STAGE,
    STAGE_OPEN_MODES,
    STOCK_TASK_BINDINGS,
    UPDATE_IO_POINTS,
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
        assert manifest["status"] == "built-and-verified" and manifest["stage"] in STAGE_OPEN_MODES
        stage = str(manifest["stage"])
        mode = STAGE_OPEN_MODES[stage]
        assert manifest.get("file_open_mode", "r") == mode
        report.update(
            stage=stage, file_open_mode=mode, original_open_close_may_change_media=mode == "r+"
        )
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
        assert gap == 0xA40
        page_end = align(ENTRY + len(addon), 0x1000)
        assert OLD_PAGE_END <= page_end <= MAX_PAGE_END == OLD_PAGE_END + 0x1000
        old_tables = align(OLD_PAGE_END - 0x100000, 0x100000) // 0x100000
        new_tables = align(page_end - 0x100000, 0x100000) // 0x100000
        assert old_tables == new_tables == 6
        preserve = align(len(addon), 16) <= gap
        if preserve:
            assert page_end == OLD_PAGE_END
            new_hv_len = align(len(old["hvmi"]) + len(addon), 16)
            resource_offset, image_bytes = resource_header["file_offset"], len(data)
        else:
            assert page_end == MAX_PAGE_END, "F4 expansion must be exactly one virtual page"
            new_hv_len = page_end - BASE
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
        after = bytes.fromhex("004b1847") + struct.pack("<I", ENTRY)
        checked_patch(
            hvmi, ENTRY_HOOK_VA - BASE, ENTRY_BEFORE, after, "immutable early fence", changes
        )
        allowed_hv = set(range(ENTRY_HOOK_VA - BASE, ENTRY_HOOK_VA - BASE + len(after)))
        allowed_host: set[int] = set()
        patches = load_profile()["integration_patches"]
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
            for address in BOUND_LITERALS:
                before, after = struct.pack("<I", OLD_PAGE_END), struct.pack("<I", page_end)
                checked_patch(
                    hvmi, address - BASE, before, after, "original pager upper bound", changes
                )
                allowed_hv.update(range(address - BASE, address - BASE + 4))
                assert find_host_load(original_gate, address, 4).command_index == 14
                patch_host(address, before, after, "same pager bound in resident LOAD14")
        for patch in patches:
            address = patch["virtual_address"]
            before, after = bytes.fromhex(patch["before_hex"]), bytes.fromhex(patch["after_hex"])
            if patch["section"] == "hvmi":
                offset = address - BASE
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
            i
            for i, (a, b) in enumerate(zip(old_host_extent, new_host_extent, strict=True))
            if a != b
        } <= allowed_host
        assert new_host_extent == bytes(host)
        for index, (offset, final_tag) in enumerate(zip(offsets, tags, strict=True)):
            assert aes(result[offset - 16 : offset], key, new_iv) == bytes(final_tag)
            end = offsets[index + 1] - 16 if index < 2 else len(result) - 32
            assert offset + struct.unpack_from("<I", final_tag, 8)[0] * 16 == end
        for address in BOUND_LITERALS:
            assert struct.unpack_from("<I", new["hvmi"], address - BASE)[0] == page_end
            assert profile_bytes(new, candidate_gate, BASE, "host", address, 4) == struct.pack(
                "<I", page_end
            )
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
            "ax_fence_file_record",
            "ax_fence_content_record",
            "ax_fence_pass_record",
            "ax_fence_released",
            "ax_fence_park",
        ):
            if name == "ax_fence_content_record" and mode == "r+":
                continue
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
            "stage": stage,
            "file_open_mode": mode,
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
        if mode == "r+":
            io_points = {}
            for name, (address, expected) in UPDATE_IO_POINTS.items():
                actual = profile_bytes(
                    new, candidate_gate, BASE, "host" if address < 0x100000 else "hvmi", address, 8
                )
                assert actual.hex() == expected, ("Original I/O source differs", name)
                io_points[name] = {"address": address, "bytes_hex": expected}
            observation["original_io_points"] = io_points
            for binding_key, profile in (
                ("lock_fault_points", LOCK_FAULT_POINTS),
                ("stock_task_layout_bindings", STOCK_TASK_BINDINGS),
            ):
                bound = {}
                for name, (address, expected) in profile.items():
                    actual = profile_bytes(
                        new,
                        candidate_gate,
                        BASE,
                        "host" if address < 0x100000 else "hvmi",
                        address,
                        8,
                    )
                    assert actual.hex() == expected, ("Diagnostic source differs", name)
                    bound[name] = {"address": address, "bytes_hex": expected}
                observation[binding_key] = bound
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
            image_layout="preserved-original-gap" if preserve else "f4-single-page-expansion",
            pager_bounds_unchanged=preserve,
            pager_page_end_before=OLD_PAGE_END,
            pager_page_end_after=page_end,
            paged_coarse_tables_before=old_tables,
            paged_coarse_tables_after=new_tables,
            original_header_changed_offsets=sorted(header_differences),
            allocated_addon_sections=manifest["allocated_elf_sections"],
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
