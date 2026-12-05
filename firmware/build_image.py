#!/usr/bin/env python3
"""Integrate an independently built Aspex Runtime into the Rev19148 image.

The original image is supplied by its owner. The existing pager provides the
Runtime's read-only pages, while applications remain separate AXF files.
"""

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

from elftools.elf.elffile import ELFFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sb_gate import inspect, aes, crc_mpeg
from compatibility import PROFILE, check as check_compatibility

ORIGINAL_SHA = "1eed3bed373d8721d7ba79aa9d217a18fe40e475dff5395ccf532e0d15b26cc5"
BASE, ADDON_VA, OLD_PAGE_END, MAX_PAGE_END = 0xE8000, 0x6B85B0, 0x6B9000, 0x700000
BOUND_LITERALS = (0xEC060, 0xEE6B8)


def sha(b):
    return hashlib.sha256(b).hexdigest()


def align(n, a):
    return (n + a - 1) & ~(a - 1)


def checked_patch(target, offset, before, after, role, log, **extra):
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


def checksum_command(command):
    command[0] = (0x5A + sum(command[1:16])) & 255
    return command


def build(original, build_dir, out, source_root=ROOT, layout="auto"):
    if not __debug__:
        raise RuntimeError("Run without Python -O: image consistency assertions are required")
    out.mkdir(parents=True, exist_ok=False)
    report = dict(
        schema="aspex.runtime.stock-image.v1",
        executed=False,
        physical_device_acceptance_verified=False,
        output_dir=str(out),
        status="started",
    )
    report_path = out / "candidate.json"

    def save():
        report_path.write_text(json.dumps(report, indent=2) + "\n")

    save()
    try:
        data = original.read_bytes()
        assert sha(data) == ORIGINAL_SHA, "Only pinned Rev19148 original is supported"
        old_gate = {}
        old = inspect(data, old_gate)
        original_compatibility = check_compatibility(data)
        profile = json.loads(PROFILE.read_text())
        assert all(
            item["variant"] == "original"
            for item in original_compatibility["verified_integration_variants"]
        ), "The builder requires original integration instructions"
        headers = old_gate["sections"]
        assert [s["name"] for s in headers] == ["host", "hvmi", "rsrc"]
        h_host, h_hv, h_rsrc = headers
        assert BASE + len(old["hvmi"]) == ADDON_VA
        assert h_host["file_offset"] == 0xC0 and h_hv["file_offset"] == 0x23000
        manifest = json.loads((build_dir / "build.json").read_text())
        addon = (build_dir / "addon.bin").read_bytes()
        assert addon and sha(addon) == manifest["binary_sha256"]
        assert sha((build_dir / "addon.elf").read_bytes()) == manifest["elf_sha256"]
        for rel, digest in manifest.get("sources", {}).items():
            path = (source_root / rel).resolve()
            assert path.is_relative_to(source_root.resolve()), ("source outside project", rel)
            assert sha(path.read_bytes()) == digest, ("changed source", rel)
        allocated = []
        with (build_dir / "addon.elf").open("rb") as f:
            elf = ELFFile(f)
            assert elf.header["e_machine"] == "EM_ARM" and elf.elfclass == 32 and elf.little_endian
            assert elf.header["e_entry"] == ADDON_VA
            for section in elf.iter_sections():
                if section["sh_flags"] & 2 and section["sh_size"]:
                    assert not section["sh_flags"] & 1, ("writable static section", section.name)
                    assert section["sh_type"] != "SHT_NOBITS"
                    assert (
                        ADDON_VA
                        <= section["sh_addr"]
                        < section["sh_addr"] + section["sh_size"]
                        <= ADDON_VA + len(addon)
                    )
                    begin = section["sh_addr"] - ADDON_VA
                    assert addon[begin : begin + section["sh_size"]] == section.data()
                    allocated.append(
                        dict(
                            name=section.name, address=section["sh_addr"], bytes=section["sh_size"]
                        )
                    )
                assert section["sh_type"] not in ("SHT_REL", "SHT_RELA") or section["sh_size"] == 0
        page_end = align(ADDON_VA + len(addon), 0x1000)
        assert OLD_PAGE_END <= page_end <= MAX_PAGE_END, (
            "Core exceeds existing paged coarse-table extent"
        )
        # 0xEC462 rounds the paged VA range to 1 MiB; six tables remain sufficient.
        old_tables = align(OLD_PAGE_END - 0x100000, 0x100000) // 0x100000
        new_tables = align(page_end - 0x100000, 0x100000) // 0x100000
        assert old_tables == new_tables == 6
        # The existing last hvmi page includes 0xA40 bytes of file padding and
        # a 16-byte SB tag before rsrc. A small bootstrap can use that padding
        # without shifting rsrc or changing the encrypted host's IV. Keep the
        # tag outside the code extent; do not mistake the 0xA50 virtual-page
        # remainder for entirely usable file space.
        gap_bytes = h_rsrc["file_offset"] - 16 - (h_hv["file_offset"] + len(old["hvmi"]))
        assert gap_bytes == 0xA40
        if layout not in ("auto", "preserve", "expand"):
            raise ValueError("Unknown image layout")
        preserve_layout = layout == "preserve" or (layout == "auto" and len(addon) <= gap_bytes)
        if preserve_layout:
            assert align(len(addon), 16) <= gap_bytes, "Bootstrap exceeds original 0xA40 file gap"
            new_hv_len = align(len(old["hvmi"]) + len(addon), 16)
            new_rsrc_offset, new_image_size = h_rsrc["file_offset"], len(data)
            assert page_end == OLD_PAGE_END
        else:
            new_hv_len = page_end - BASE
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
        changes = []
        hvmi = bytearray(old["hvmi"])
        # The resident host overlay wins over corresponding hvmi bytes, so both
        # copies of each bound must change. No blind global integer replacement.
        host_extent = h_hv["file_offset"] - 16 - h_host["file_offset"]
        host = bytearray(
            aes(data[h_host["file_offset"] : h_host["file_offset"] + host_extent], dek, old_iv)
        )
        load14 = old_gate["commands"][14]
        assert load14["opcode"] == "LOAD" and load14["args"][:2] == ["0xe8000", "0xf76e"]
        command_off = load14["file_offset"] - h_host["file_offset"]
        payload_off = command_off + 16
        for va in BOUND_LITERALS:
            before, after = struct.pack("<I", OLD_PAGE_END), struct.pack("<I", page_end)
            checked_patch(
                hvmi,
                va - BASE,
                before,
                after,
                "original MMU/pager upper bound",
                changes,
                section="hvmi",
                virtual_address=va,
            )
            checked_patch(
                host,
                payload_off + va - BASE,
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
        entries = manifest["entry_points"]
        for key in ("aspex_identifier_entry", "aspex_rebind_entry"):
            assert ADDON_VA <= entries[key] < ADDON_VA + len(addon)
        veneers = [
            (
                0x12F418,
                bytes.fromhex("30b5051c1e4c2168"),
                bytes.fromhex("004b1847") + struct.pack("<I", entries["aspex_identifier_entry"]),
            ),
            (
                0x12F446,
                bytes.fromhex("30b5051c144c21680b88"),
                bytes.fromhex("014b1847c046") + struct.pack("<I", entries["aspex_rebind_entry"]),
            ),
        ]
        for va, before, after in veneers:
            checked_patch(
                hvmi,
                va - BASE,
                before,
                after,
                "C03 identifier/rebind entry with replayed stock prologue",
                changes,
                section="hvmi",
                virtual_address=va,
            )
        catalog_patches = manifest.get("stock_patches", [])
        if catalog_patches:
            sys.path.insert(0, str(source_root / "catalog/tools"))
            from build_hooks import catalog_build_hooks, verify_catalog_profile

            verify_catalog_profile(old["hvmi"], BASE)
            assert catalog_patches == catalog_build_hooks(manifest["symbols"]), (
                "Catalog patch specification changed"
            )
            for patch in catalog_patches:
                va = patch["virtual_address"]
                before, after = (
                    bytes.fromhex(patch["before_hex"]),
                    bytes.fromhex(patch["after_hex"]),
                )
                checked_patch(
                    hvmi,
                    va - BASE,
                    before,
                    after,
                    patch["role"],
                    changes,
                    section="hvmi",
                    virtual_address=va,
                )
        integration_patches = profile.get("integration_patches", [])
        for patch in integration_patches:
            assert patch["section"] == "hvmi"
            va = patch["virtual_address"]
            checked_patch(
                hvmi,
                va - BASE,
                bytes.fromhex(patch["before_hex"]),
                bytes.fromhex(patch["after_hex"]),
                patch["role"],
                changes,
                section="hvmi",
                virtual_address=va,
            )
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
        for offset, tag in zip(offsets, tags):
            result[offset - 16 : offset] = aes(bytes(tag), dek, new_iv, True)
        result[-32:] = aes(hashlib.sha1(result[:-32]).digest() + tail_clear[20:], dek, new_iv, True)
        new_gate = {}
        new = inspect(bytes(result), new_gate)
        assert new["rsrc"] == old["rsrc"]
        # The complete rebind descriptor table is 341 entries plus its empty
        # name sentinel. Older image receipts checked only a 327-entry prefix.
        table_off, table_len = 0x3E01DC - BASE, 342 * 36
        assert (
            new["hvmi"][table_off : table_off + table_len]
            == old["hvmi"][table_off : table_off + table_len]
        )
        allowed_hv = {va - BASE + i for va, before, after in veneers for i in range(len(after))}
        allowed_hv.update(va - BASE + i for va in BOUND_LITERALS for i in range(4))
        allowed_hv.update(
            p["virtual_address"] - BASE + i
            for p in catalog_patches
            for i in range(len(bytes.fromhex(p["after_hex"])))
        )
        allowed_hv.update(
            p["virtual_address"] - BASE + i
            for p in integration_patches
            for i in range(len(bytes.fromhex(p["after_hex"])))
        )
        hv_diffs = [i for i, (a, b) in enumerate(zip(old["hvmi"], new["hvmi"])) if a != b]
        assert set(hv_diffs) <= allowed_hv
        host_diffs = [i for i, (a, b) in enumerate(zip(old["host"], new["host"])) if a != b]
        allowed_host = {payload_off + va - BASE + i for va in BOUND_LITERALS for i in range(4)}
        allowed_host.update({command_off, *range(command_off + 12, command_off + 16)})
        assert set(host_diffs) <= allowed_host
        assert len(new_gate["commands"]) == len(old_gate["commands"])
        for i, (before, after) in enumerate(zip(old_gate["commands"], new_gate["commands"])):
            if i != 14:
                assert before == after
            else:
                assert all(
                    before[k] == after[k] for k in ("section", "file_offset", "opcode", "flags")
                )
                assert before["args"][:2] == after["args"][:2]
        for before, after in zip(headers, new_gate["sections"]):
            assert all(before[k] == after[k] for k in ("id", "name", "flags"))
        assert new_gate["sections"][0] == headers[0]
        for i, section in enumerate(new_gate["sections"]):
            tag = aes(result[section["file_offset"] - 16 : section["file_offset"]], dek, new_iv)
            assert tag[0] == (0x5A + sum(tag[1:])) & 255
            end = offsets[i + 1] - 16 if i < 2 else len(result) - 32
            assert section["file_offset"] + struct.unpack_from("<I", tag, 8)[0] * 16 == end
        image = out / "aspex-runtime-rev19148.sb"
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
            appended_va=ADDON_VA,
            addon_end=ADDON_VA + len(addon),
            page_end=page_end,
            maximum_page_end=MAX_PAGE_END,
            maximum_addon_bytes=MAX_PAGE_END - ADDON_VA,
            original_gap_budget=0xA40,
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
        assert sha(original.read_bytes()) == ORIGINAL_SHA
        return report
    except Exception as exc:
        report.update(status="failed", failure=repr(exc))
        save()
        raise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--original",
        type=Path,
        required=True,
        help="Original HP Rev19148 firmware.sb (SHA-256 is checked)",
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
