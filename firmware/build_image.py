#!/usr/bin/env python3
"""Integrate a revision-bound Aspex Bootstrap into its exact original image.

The original image is supplied by its owner. The existing pager provides the
Bootstrap's read-only pages. Replaceable Runtime and AXF images use ordinary
allocations; appending Bootstrap does not give those files transparent paging.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bootstrap.build import verify_embedded_scope
from catalog.tools.build_hooks import catalog_build_hooks, verify_catalog_profile
from firmware.compatibility import check as check_compatibility
from firmware.compatibility import load_profile
from firmware.host_load import HostLoad, find_host_load
from firmware.layout import image_layout
from firmware.sb_gate import GateReport, aes, crc_mpeg, inspect
from tools.json_data import int_value, list_value, load_object, object_value, str_value

ROOT = Path(__file__).resolve().parents[1]

ORIGINAL_SHA = "1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5"
BASE, ADDON_VA, OLD_PAGE_END, MAX_PAGE_END = 0xE8000, 0x6B85B0, 0x6B9000, 0x700000
BOUND_LITERALS = (0xEC060, 0xEE6B8)


def sha(b: bytes | bytearray) -> str:
    return hashlib.sha256(b).hexdigest()


def align(n: int, a: int) -> int:
    return (n + a - 1) & ~(a - 1)


def checked_patch(
    target: bytearray,
    offset: int,
    before: bytes | bytearray,
    after: bytes | bytearray,
    role: str,
    log: list[dict[str, object]],
    **extra: object,
) -> None:
    assert len(before) == len(after)
    assert bytes(target[offset : offset + len(before)]) == before, (role, hex(offset))
    target[offset : offset + len(after)] = after
    log.append(
        dict(
            offset=offset,
            bytes=len(after),
            before_hex=before.hex(),
            after_hex=after.hex(),
            role=role,
            **extra,
        )
    )


def checksum_command(command: bytearray) -> bytearray:
    command[0] = (0x5A + sum(command[1:16])) & 255
    return command


def build(
    original: Path, build_dir: Path, out: Path, source_root: Path = ROOT, layout: str = "auto"
) -> dict[str, object]:
    if not __debug__:
        raise RuntimeError("Run without Python -O: image consistency assertions are required")
    out.mkdir(parents=True, exist_ok=False)
    report: dict[str, object] = {
        "schema": "aspex.runtime.stock-image.v1",
        "executed": False,
        "physical_device_acceptance_verified": False,
        "output_dir": str(out),
        "status": "started",
    }
    report_path = out / "candidate.json"

    def save() -> None:
        report_path.write_text(json.dumps(report, indent=2) + "\n")

    save()
    try:
        data = original.read_bytes()
        old_gate: GateReport = {}
        old = inspect(data, old_gate)
        original_compatibility = check_compatibility(data)
        revision = original_compatibility["revision"]
        profile = load_profile(revision)
        binding = image_layout(revision)
        assert sha(data) == binding.original_sha256, "The exact original firmware input is required"
        base = binding.hvmi_base
        addon_va = binding.addon_address
        old_page_end = binding.original_page_end
        maximum_page_end = binding.maximum_page_end
        bound_literals = binding.bound_literals
        assert all(
            item["variant"] == "original"
            for item in original_compatibility["verified_integration_variants"]
        ), "The builder requires original integration instructions"
        headers = old_gate["sections"]
        assert [s["name"] for s in headers] == ["host", "hvmi", "rsrc"]
        h_host, h_hv, h_rsrc = headers
        assert base + len(old["hvmi"]) == addon_va
        assert h_host["file_offset"] == 0xC0 and h_hv["file_offset"] == 0x23000
        manifest = load_object(build_dir / "build.json")
        assert int_value(manifest.get("stock_revision", 19148)) == revision, (
            "Bootstrap and original firmware revisions differ"
        )
        assert manifest["original_firmware_sha256"] == binding.original_sha256
        if revision != 19148:
            assert (
                manifest.get("compatibility_profile_sha256")
                == original_compatibility["profile_sha256"]
            ), "Bootstrap must bind the complete selected firmware profile"
        addon = (build_dir / "addon.bin").read_bytes()
        assert addon and sha(addon) == manifest["binary_sha256"]
        assert sha((build_dir / "addon.elf").read_bytes()) == manifest["elf_sha256"]
        report.update(verify_embedded_scope(build_dir, manifest, addon, revision))
        for rel, digest in object_value(manifest.get("sources", {}), "build sources").items():
            path = (source_root / rel).resolve()
            assert path.is_relative_to(source_root.resolve()), ("source outside project", rel)
            assert sha(path.read_bytes()) == digest, ("changed source", rel)
        allocated = []
        with (build_dir / "addon.elf").open("rb") as f:
            elf = ELFFile(f)
            assert elf.header["e_machine"] == "EM_ARM" and elf.elfclass == 32 and elf.little_endian
            assert elf.header["e_entry"] == addon_va
            for elf_section in elf.iter_sections():
                if elf_section["sh_flags"] & 2 and elf_section["sh_size"]:
                    assert not elf_section["sh_flags"] & 1, (
                        "writable static section",
                        elf_section.name,
                    )
                    assert elf_section["sh_type"] != "SHT_NOBITS"
                    assert (
                        addon_va
                        <= elf_section["sh_addr"]
                        < elf_section["sh_addr"] + elf_section["sh_size"]
                        <= addon_va + len(addon)
                    )
                    begin = elf_section["sh_addr"] - addon_va
                    assert addon[begin : begin + elf_section["sh_size"]] == elf_section.data()
                    allocated.append(
                        {
                            "name": elf_section.name,
                            "address": elf_section["sh_addr"],
                            "bytes": elf_section["sh_size"],
                        }
                    )
                assert (
                    elf_section["sh_type"] not in ("SHT_REL", "SHT_RELA")
                    or elf_section["sh_size"] == 0
                )
        page_end = align(addon_va + len(addon), 0x1000)
        assert old_page_end <= page_end <= maximum_page_end, (
            "Core exceeds existing paged coarse-table extent"
        )
        # 0xEC462 rounds the paged VA range to 1 MiB; six tables remain sufficient.
        old_tables = align(old_page_end - 0x100000, 0x100000) // 0x100000
        new_tables = align(page_end - 0x100000, 0x100000) // 0x100000
        assert old_tables == new_tables == 6
        # The existing last hvmi page includes 0xA40 bytes of file padding and
        # a 16-byte SB tag before rsrc. A small bootstrap can use that padding
        # without shifting rsrc or changing the encrypted host's IV. Keep the
        # tag outside the code extent; do not mistake the 0xA50 virtual-page
        # remainder for entirely usable file space.
        gap_bytes = h_rsrc["file_offset"] - 16 - (h_hv["file_offset"] + len(old["hvmi"]))
        assert gap_bytes == binding.original_gap_bytes
        if layout not in ("auto", "preserve", "expand"):
            raise ValueError("Unknown image layout")
        preserve_layout = layout == "preserve" or (layout == "auto" and len(addon) <= gap_bytes)
        if preserve_layout:
            assert align(len(addon), 16) <= gap_bytes, (
                "Bootstrap exceeds the original image file gap"
            )
            new_hv_len = align(len(old["hvmi"]) + len(addon), 16)
            new_rsrc_offset, new_image_size = h_rsrc["file_offset"], len(data)
            assert page_end == old_page_end
        else:
            new_hv_len = page_end - base
            new_rsrc_offset = align(h_hv["file_offset"] + new_hv_len + 16, 0x1000)
            new_image_size = new_rsrc_offset + len(old["rsrc"]) + 32
        keys, keyoff = struct.unpack_from("<HH", data, 40)
        assert keys == 1
        model_key = bytes(16)
        old_iv = data[:16]
        dek = aes(data[keyoff * 16 + 16 : keyoff * 16 + 32], model_key, old_iv)
        tail_clear = aes(data[-32:], dek, old_iv)
        tags = []
        for i, section in enumerate(headers):
            tag = bytearray(
                aes(data[section["file_offset"] - 16 : section["file_offset"]], dek, old_iv)
            )
            assert tag[0] == (0x5A + sum(tag[1:])) & 255 and tag[1] == 1
            ident, blocks, flags = struct.unpack_from("<III", tag, 4)
            assert ident == int(section["id"], 16) and flags == section["flags"]
            end = headers[i + 1]["file_offset"] - 16 if i + 1 < len(headers) else len(data) - 32
            assert section["file_offset"] + blocks * 16 == end
            tags.append(tag)
        changes: list[dict[str, object]] = []
        hvmi = bytearray(old["hvmi"])
        # The resident host overlay wins over corresponding hvmi bytes, so both
        # copies of each bound must change. No blind global integer replacement.
        host_extent = h_hv["file_offset"] - 16 - h_host["file_offset"]
        host = bytearray(
            aes(data[h_host["file_offset"] : h_host["file_offset"] + host_extent], dek, old_iv)
        )
        load14 = old_gate["commands"][14]
        assert load14["opcode"] == "LOAD" and load14["args"][:2] == [
            hex(base),
            hex(binding.resident_load_bytes),
        ]
        command_off = load14["file_offset"] - h_host["file_offset"]
        payload_off = command_off + 16
        for va in bound_literals:
            before, after = struct.pack("<I", old_page_end), struct.pack("<I", page_end)
            checked_patch(
                hvmi,
                va - base,
                before,
                after,
                "original MMU/pager upper bound",
                changes,
                section="hvmi",
                virtual_address=va,
            )
            checked_patch(
                host,
                payload_off + va - base,
                before,
                after,
                "same bound in resident LOAD14 overlay",
                changes,
                section="host-clear",
                virtual_address=va,
            )
        command = bytearray(host[command_off : command_off + 16])
        payload_padded = align(int(load14["args"][1], 16), 16)
        struct.pack_into(
            "<I", command, 12, crc_mpeg(host[payload_off : payload_off + payload_padded])
        )
        checksum_command(command)
        checked_patch(
            host,
            command_off,
            old["host"][command_off : command_off + 16],
            command,
            "LOAD14 normal CRC and command checksum",
            changes,
            section="host-clear",
        )
        entries = {
            name: int_value(value, "entry point")
            for name, value in object_value(manifest["entry_points"], "entry_points").items()
        }
        for key in ("aspex_identifier_entry", "aspex_rebind_entry"):
            assert addon_va <= entries[key] < addon_va + len(addon)
        veneers = [
            (
                binding.identifier_entry,
                bytes.fromhex("30b5051c1e4c2168"),
                bytes.fromhex("004b1847") + struct.pack("<I", entries["aspex_identifier_entry"]),
            ),
            (
                binding.rebind_entry,
                bytes.fromhex("30b5051c144c21680b88"),
                bytes.fromhex("014b1847c046") + struct.pack("<I", entries["aspex_rebind_entry"]),
            ),
        ]
        for va, before, after in veneers:
            checked_patch(
                hvmi,
                va - base,
                before,
                after,
                "C03 identifier/rebind entry with replayed stock prologue",
                changes,
                section="hvmi",
                virtual_address=va,
            )
        catalog_patches = [
            object_value(value, "Catalog patch")
            for value in list_value(manifest.get("stock_patches", []), "stock_patches")
        ]
        if catalog_patches:
            verify_catalog_profile(old["hvmi"], base, revision=revision)
            assert catalog_patches == catalog_build_hooks(
                {
                    name: int_value(value, "symbol")
                    for name, value in object_value(manifest["symbols"], "symbols").items()
                },
                revision=revision,
            ), "Catalog patch specification changed"
            for patch in catalog_patches:
                va = int_value(patch["virtual_address"], "virtual_address")
                before, after = (
                    bytes.fromhex(str_value(patch["before_hex"], "before_hex")),
                    bytes.fromhex(str_value(patch["after_hex"], "after_hex")),
                )
                checked_patch(
                    hvmi,
                    va - base,
                    before,
                    after,
                    str_value(patch["role"], "role"),
                    changes,
                    section="hvmi",
                    virtual_address=va,
                )
        integration_patches = profile["integration_patches"]
        resident_loads: dict[int, HostLoad] = {}
        resident_allowed: set[int] = set()
        for integration_patch in integration_patches:
            va = integration_patch["virtual_address"]
            before = bytes.fromhex(integration_patch["before_hex"])
            after = bytes.fromhex(integration_patch["after_hex"])
            if integration_patch["section"] == "hvmi":
                target, offset, patch_section = hvmi, va - base, "hvmi"
            elif integration_patch["section"] == "host":
                load = find_host_load(old_gate, va, len(before))
                target, offset, patch_section = host, load.offset(va, len(before)), "host-clear"
                resident_loads[load.command_index] = load
                resident_allowed.update(range(offset, offset + len(before)))
            else:
                raise ValueError("Unsupported integration patch section")
            checked_patch(
                target,
                offset,
                before,
                after,
                integration_patch["role"],
                changes,
                section=patch_section,
                virtual_address=va,
            )
        for load in resident_loads.values():
            before_command = host[load.command_offset : load.command_offset + 16]
            updated_command = bytearray(before_command)
            struct.pack_into(
                "<I",
                updated_command,
                12,
                crc_mpeg(host[load.payload_offset : load.payload_offset + load.padded_bytes]),
            )
            checksum_command(updated_command)
            checked_patch(
                host,
                load.command_offset,
                before_command,
                updated_command,
                "Resident LOAD normal CRC and command checksum",
                changes,
                section="host-clear",
                command_index=load.command_index,
            )
            resident_allowed.add(load.command_offset)
            resident_allowed.update(range(load.command_offset + 12, load.command_offset + 16))
        hvmi.extend(addon)
        hvmi.extend(bytes(new_hv_len - len(hvmi)))
        result = bytearray(new_image_size)
        result[: h_host["file_offset"]] = data[: h_host["file_offset"]]
        struct.pack_into("<I", result, 28, new_image_size // 16)
        struct.pack_into("<I", result, 120, new_hv_len // 16)
        struct.pack_into("<I", result, 132, new_rsrc_offset // 16)
        result[:20] = hashlib.sha1(result[20:96]).digest()
        assert result[20:28] == data[20:28] and result[32:96] == data[32:96]
        new_iv = result[:16]
        # Session key, policy, encryption flags and key count do not change. IV
        # follows header SHA1, so encrypted host/tags/key block are re-encoded.
        result[keyoff * 16 : keyoff * 16 + 16] = aes(
            bytes(result[: keyoff * 16]), model_key, bytes(16), True
        )[-16:]
        result[keyoff * 16 + 16 : keyoff * 16 + 32] = aes(dek, model_key, new_iv, True)
        result[h_host["file_offset"] : h_host["file_offset"] + host_extent] = aes(
            bytes(host), dek, new_iv, True
        )
        result[h_hv["file_offset"] : h_hv["file_offset"] + new_hv_len] = hvmi
        result[new_rsrc_offset : new_rsrc_offset + len(old["rsrc"])] = old["rsrc"]
        struct.pack_into("<I", tags[1], 8, (new_rsrc_offset - 16 - h_hv["file_offset"]) // 16)
        checksum_command(tags[1])
        offsets = [h_host["file_offset"], h_hv["file_offset"], new_rsrc_offset]
        for offset, tag in zip(offsets, tags, strict=True):
            result[offset - 16 : offset] = aes(bytes(tag), dek, new_iv, True)
        result[-32:] = aes(hashlib.sha1(result[:-32]).digest() + tail_clear[20:], dek, new_iv, True)
        new_gate: GateReport = {}
        new = inspect(bytes(result), new_gate)
        assert new["rsrc"] == old["rsrc"]
        # The complete rebind descriptor table is 341 entries plus its empty
        # name sentinel. Older image receipts checked only a 327-entry prefix.
        table_off, table_len = binding.descriptor_address - base, 342 * 36
        assert (
            new["hvmi"][table_off : table_off + table_len]
            == old["hvmi"][table_off : table_off + table_len]
        )
        allowed_hv = {va - base + i for va, before, after in veneers for i in range(len(after))}
        allowed_hv.update(va - base + i for va in bound_literals for i in range(4))
        allowed_hv.update(
            int_value(p["virtual_address"], "virtual_address") - base + i
            for p in catalog_patches
            for i in range(len(bytes.fromhex(str_value(p["after_hex"], "after_hex"))))
        )
        allowed_hv.update(
            p["virtual_address"] - base + i
            for p in integration_patches
            if p["section"] == "hvmi"
            for i in range(len(bytes.fromhex(p["after_hex"])))
        )
        hv_diffs = [
            i for i, (a, b) in enumerate(zip(old["hvmi"], new["hvmi"], strict=False)) if a != b
        ]
        assert set(hv_diffs) <= allowed_hv
        host_diffs = [
            i for i, (a, b) in enumerate(zip(old["host"], new["host"], strict=True)) if a != b
        ]
        allowed_host = {payload_off + va - base + i for va in bound_literals for i in range(4)}
        allowed_host.update({command_off, *range(command_off + 12, command_off + 16)})
        allowed_host.update(resident_allowed)
        assert set(host_diffs) <= allowed_host
        assert len(new_gate["commands"]) == len(old_gate["commands"])
        for i, (previous, candidate) in enumerate(
            zip(old_gate["commands"], new_gate["commands"], strict=True)
        ):
            if i not in {14, *resident_loads}:
                assert previous == candidate
            else:
                assert all(
                    previous.get(k) == candidate.get(k)
                    for k in ("section", "file_offset", "opcode", "flags")
                )
                assert previous["args"][:2] == candidate["args"][:2]
        for previous_header, candidate_header in zip(headers, new_gate["sections"], strict=True):
            assert all(
                previous_header.get(k) == candidate_header.get(k) for k in ("id", "name", "flags")
            )
        assert new_gate["sections"][0] == headers[0]
        for i, section in enumerate(new_gate["sections"]):
            checked_tag = aes(
                result[section["file_offset"] - 16 : section["file_offset"]], dek, new_iv
            )
            assert checked_tag[0] == (0x5A + sum(checked_tag[1:])) & 255
            end = offsets[i + 1] - 16 if i < 2 else len(result) - 32
            assert section["file_offset"] + struct.unpack_from("<I", checked_tag, 8)[0] * 16 == end
        image = out / f"aspex-runtime-rev{revision}.sb"
        image.write_bytes(result)
        candidate_compatibility = check_compatibility(bytes(result))
        assert all(
            item["variant"] == "aspex"
            for item in candidate_compatibility["verified_integration_variants"]
        )
        report.update(
            status="built-and-verified",
            original_sha256=sha(data),
            candidate_path=str(image),
            candidate_sha256=sha(result),
            bytes=len(result),
            builder_sha256=sha(Path(__file__).read_bytes()),
            build_receipt_sha256=sha((build_dir / "build.json").read_bytes()),
            gate_sha256=sha((Path(__file__).resolve().parent / "sb_gate.py").read_bytes()),
            host_load_resolver_sha256=sha(
                (Path(__file__).resolve().parent / "host_load.py").read_bytes()
            ),
            compatibility_checker_sha256=sha(
                (Path(__file__).resolve().parent / "compatibility.py").read_bytes()
            ),
            addon_sha256=sha(addon),
            addon_bytes=len(addon),
            allocated_elf_sections=allocated,
            image_layout="preserved-original-gap" if preserve_layout else "expanded-paged-image",
            original_image_bytes=len(data),
            original_rsrc_offset=h_rsrc["file_offset"],
            resource_offset_preserved=new_rsrc_offset == h_rsrc["file_offset"],
            whole_image_size_preserved=len(result) == len(data),
            stock_patches=catalog_patches,
            firmware_integration_patches=integration_patches,
            compatibility_profile_sha256=original_compatibility["profile_sha256"],
            original_compatibility=original_compatibility,
            candidate_compatibility=candidate_compatibility,
            appended_va=addon_va,
            addon_end=addon_va + len(addon),
            page_end=page_end,
            maximum_page_end=maximum_page_end,
            maximum_addon_bytes=maximum_page_end - addon_va,
            original_gap_budget=binding.original_gap_bytes,
            stock_revision=revision,
            paged_coarse_tables_before=old_tables,
            paged_coarse_tables_after=new_tables,
            original_hvmi_changed_offsets=hv_diffs,
            original_host_clear_changed_offsets=host_diffs,
            original_341_descriptors_and_sentinel_preserved=True,
            original_handler_pointer_table_sha256=sha(
                old["hvmi"][table_off : table_off + table_len]
            ),
            original_rsrc_preserved=True,
            host_load_destinations_lengths_and_entry_unchanged=True,
            key_count_flags_and_session_key_preserved=True,
            no_authentication_checks_disabled=True,
            original_gate=old_gate,
            candidate_gate=new_gate,
            changes=changes,
            limits=[
                "Offline controlled-image result, not physical installation evidence.",
                "Native entry/OS/loader behavior requires the separate normal-updater and UI run.",
                "Core has no writable static data/BSS. App RAM is separately stock-allocated.",
                "Only the existing six paged coarse-table regions are supported.",
            ],
        )
        save()
        assert sha(original.read_bytes()) == binding.original_sha256
        return report
    except Exception as exc:
        report.update(status="failed", failure=repr(exc))
        save()
        raise


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--original",
        type=Path,
        required=True,
        help="Exact supported original HP firmware.sb (revision and SHA-256 are checked)",
    )
    p.add_argument("--build-dir", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument(
        "--source-root",
        type=Path,
        default=ROOT,
        help="Root for the Core build receipt source hashes",
    )
    p.add_argument(
        "--layout",
        choices=("auto", "preserve", "expand"),
        default="auto",
        help="Use original 0xA40 padding for a small bootstrap, or expand the paged image",
    )
    a = p.parse_args()
    r = build(
        a.original.resolve(),
        a.build_dir.resolve(),
        a.out.resolve(),
        a.source_root.resolve(),
        a.layout,
    )
    print(
        json.dumps(
            {
                k: r[k]
                for k in (
                    "candidate_path",
                    "candidate_sha256",
                    "bytes",
                    "addon_bytes",
                    "page_end",
                    "paged_coarse_tables_after",
                )
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
