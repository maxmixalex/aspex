#!/usr/bin/env python3
"""Read-only compatibility gate for the pinned EmuGII reset configuration.

This checks exactly the all-zero image key already hardcoded by that model.
It does not search keys, accept overrides, change authentication, or execute
guest code. No encrypted body is decrypted unless its dictionary MAC matches.
SB layout/checks follow the public ExistOS/Rockbox sbtools source pinned by the
project. A matching MAC is format consistency, not a vendor signature claim.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
import time
from pathlib import Path
from typing import NotRequired, TypedDict

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


class Section(TypedDict):
    id: str
    name: str
    file_offset: int
    bytes: int
    flags: int


class Command(TypedDict):
    section: str
    file_offset: int
    opcode: str
    flags: int
    args: list[str]
    payload_sha256: NotRequired[str]


class GateReport(TypedDict, total=False):
    header_sha1_valid: bool
    first_boot_tag_file_offset: str
    first_boot_section_id: str
    sections: list[Section]
    configuration: str
    dictionary_mac_stored: list[str]
    dictionary_mac_model: str
    dictionary_mac_matches_model_reset: bool
    image_sha1_valid: bool
    boot_tag: dict[str, str | int]
    commands: list[Command]
    body_decryption_performed: bool
    all_implemented_integrity_checks_valid: bool


def aes(data: bytes | bytearray, key: bytes, iv: bytes | bytearray, encrypt: bool = False) -> bytes:
    ctx = Cipher(algorithms.AES(key), modes.CBC(iv))
    op = ctx.encryptor() if encrypt else ctx.decryptor()
    return op.update(data) + op.finalize()


def crc_mpeg(data: bytes | bytearray) -> int:
    value = 0xFFFFFFFF
    for b in data:
        value ^= b << 24
        for _ in range(8):
            value = ((value << 1) ^ (0x04C11DB7 if value & 0x80000000 else 0)) & 0xFFFFFFFF
    return value


def inspect(data: bytes, report: dict[str, object] | GateReport) -> dict[str, bytes]:
    def need(ok: bool, reason: str) -> None:
        if not ok:
            raise ValueError(reason)

    need(len(data) >= 128 and len(data) % 16 == 0, "image size invalid")
    need(data[20:24] == b"STMP", "plaintext SB header absent; no speculative header decryption")
    need(data[24:26] == b"\x01\x01", "only observed SB 1.1 accepted")
    image_blocks, first_tag, first_id = struct.unpack_from("<III", data, 28)
    keys, keyoff, header_blocks, nsec, secsize = struct.unpack_from("<HHHHH", data, 40)
    need(image_blocks * 16 == len(data), "declared image size mismatch")
    need(
        header_blocks == 6 and secsize == 1 and 0 < nsec < 32, "header/section geometry unsupported"
    )
    need(keyoff == header_blocks + nsec and 0 < keys <= 32, "key dictionary geometry unsupported")
    need(
        (keyoff + 2 * keys) * 16 <= first_tag * 16 < len(data) - 32, "dictionary/tag bounds invalid"
    )
    need(hashlib.sha1(data[20:96]).digest() == data[:20], "header SHA1 mismatch")
    report["header_sha1_valid"] = True
    report["first_boot_tag_file_offset"] = hex(first_tag * 16)
    report["first_boot_section_id"] = hex(first_id)
    sections: list[Section] = []
    for i in range(nsec):
        ident, off, count, flags = struct.unpack_from("<IIII", data, 96 + 16 * i)
        need(first_tag < off and off * 16 + count * 16 <= len(data) - 32, "section bounds invalid")
        sections.append(
            {
                "id": hex(ident),
                "name": ident.to_bytes(4, "big").decode("ascii", "replace"),
                "file_offset": off * 16,
                "bytes": count * 16,
                "flags": flags,
            }
        )
    report["sections"] = sections
    # This is the exact model's reset configuration, not a list of guesses.
    model_key = bytes(16)
    mac = aes(data[: keyoff * 16], model_key, bytes(16), True)[-16:]
    expected = [data[keyoff * 16 + i * 32 : keyoff * 16 + i * 32 + 16] for i in range(keys)]
    report["configuration"] = "pinned EmuGII reset OCOTP (all zero); one configuration only"
    report["dictionary_mac_stored"] = [v.hex() for v in expected]
    report["dictionary_mac_model"] = mac.hex()
    matches = [i for i, x in enumerate(expected) if x == mac]
    report["dictionary_mac_matches_model_reset"] = bool(matches)
    need(
        len(matches) == 1,
        "current model reset configuration does not validate exactly one dictionary entry; stop before body decryption",
    )
    at = keyoff * 16 + matches[0] * 32 + 16
    dek = aes(data[at : at + 16], model_key, data[:16])
    tail = aes(data[-32:], dek, data[:16])
    report["image_sha1_valid"] = tail[:20] == hashlib.sha1(data[:-32]).digest()
    need(bool(report["image_sha1_valid"]), "whole-image SHA1 mismatch")
    commands: list[Command] = []
    validated: dict[str, bytes] = {}
    for section in sections:
        start, end = section["file_offset"], section["file_offset"] + section["bytes"]
        raw = data[start:end]
        clear = raw if section["flags"] & 2 else aes(raw, dek, data[:16])
        validated[section["name"]] = clear
        if not section["flags"] & 1:
            continue
        # Verify first boot TAG independently; subsequent section tags may be
        # separated by random alignment padding and are not guessed here.
        if int(section["id"], 16) == first_id:
            tag = aes(data[first_tag * 16 : first_tag * 16 + 16], dek, data[:16])
            need(
                tag[0] == (0x5A + sum(tag[1:])) & 255 and tag[1] == 1,
                "boot TAG checksum/type invalid",
            )
            tagid, tagcount, tagflags = struct.unpack_from("<III", tag, 4)
            need(
                tagid == first_id and tagcount >= section["bytes"] // 16,
                "boot TAG identity/size mismatch",
            )
            report["boot_tag"] = {"id": hex(tagid), "blocks": tagcount, "flags": tagflags}
        pos = 0
        while pos < len(clear):
            need(pos + 16 <= len(clear), "truncated command")
            chunk = clear[pos : pos + 16]
            need(
                chunk[0] == (0x5A + sum(chunk[1:])) & 255,
                f"command checksum mismatch at {start + pos:#x}",
            )
            op = chunk[1]
            flags = struct.unpack_from("<H", chunk, 2)[0]
            a, b, c = struct.unpack_from("<III", chunk, 4)
            names = {0: "NOP", 2: "LOAD", 3: "FILL", 4: "JUMP", 5: "CALL", 6: "MODE"}
            need(op in names, f"unsupported command {op:#x} at {start + pos:#x}")
            item: Command = {
                "section": section["name"],
                "file_offset": start + pos,
                "opcode": names[op],
                "flags": flags,
                "args": [hex(a), hex(b), hex(c)],
            }
            pos += 16
            if op == 2:
                padded = (b + 15) // 16 * 16
                need(pos + padded <= len(clear), "LOAD exceeds section")
                need(crc_mpeg(clear[pos : pos + padded]) == c, "LOAD CRC mismatch")
                item["payload_sha256"] = hashlib.sha256(clear[pos : pos + b]).hexdigest()
                pos += padded
            commands.append(item)
    report["commands"] = commands
    report["body_decryption_performed"] = True
    report["all_implemented_integrity_checks_valid"] = True
    return validated


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--extract-validated", type=Path)
    args = ap.parse_args()
    start = time.monotonic()
    data = args.input.read_bytes()
    report: dict[str, object] = {
        "input": str(args.input.resolve()),
        "input_sha256": hashlib.sha256(data).hexdigest(),
        "command": [sys.executable, *sys.argv],
        "evidence_level": "offline format/configuration check, no guest execution",
        "body_decryption_performed": False,
        "all_implemented_integrity_checks_valid": False,
        "stock_os_booted": False,
        "timeout_seconds": None,
    }
    result = 2
    try:
        sections = inspect(data, report)
        if args.extract_validated:
            args.extract_validated.mkdir(parents=True, exist_ok=False)
            for name, body in sections.items():
                filename = (
                    name
                    if len(name) == 4 and all(c.isascii() and c.isalnum() for c in name)
                    else "section-" + name.encode("ascii").hex()
                )
                (args.extract_validated / (filename + ".bin")).write_bytes(body)
        report["first_failure"] = None
        result = 0
    except ValueError as exc:
        report["first_failure"] = str(exc)
    report["exit_code"] = result
    report["elapsed_seconds"] = time.monotonic() - start
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return result


if __name__ == "__main__":
    sys.exit(main())
