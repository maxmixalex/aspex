"""Windows feature v2 payload contracts and C# cross-language vectors, no physical I/O."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from hardware.reader.build import INPUTS, build
from hardware.reader.check_arm import USB, Machine
from hardware.reader.v2 import rom_vectors
from tools.json_data import int_value, list_value

R = Path(__file__).resolve().parents[3]
H = R / "hardware/reader"
HERE = Path(__file__).parent
FEATURE = 2145


def compile_command(output: Path) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O2",
        "-g",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-DANR_WINDOWS_FEATURE_V2=1",
        *[str(H / n) for n in ("protocol.c", "gpmi.c", "usb.c", "test_driver.c")],
        "-o",
        str(output),
    ]


def request(op: int, seq: int, page: int = 0) -> bytes:
    head = struct.pack("<7I", 0x31524E41, 0x20000 | op, seq, page, 0, 2112 if op == 2 else 0, 0)
    return b"\1" + head + struct.pack("<I", zlib.crc32(head)) + bytes(FEATURE - 33)


def exchange(m: Machine, op: int, seq: int, page: int = 0) -> tuple[bytes, bytes]:
    req = request(op, seq, page)
    assert m.set_report(3, 1, req) == FEATURE
    res = m.get_report(3, 2, FEATURE)
    assert len(res) == FEATURE and res[0] == 2
    magic, operation, sequence, status, number, length, pcrc, hcrc = struct.unpack_from(
        "<IIIiIIII", res, 1
    )
    assert (magic, operation, sequence, number) == (0x31524E41, 0x20000 | op, seq, page)
    assert hcrc == zlib.crc32(res[1:29]) and length <= 2112 and -6 <= status <= 0
    assert pcrc == zlib.crc32(res[33 : 33 + length]) and not any(res[33 + length :])
    return req, res


def check(output: Path, compiler: str | None = None) -> dict[str, object]:
    output.mkdir(parents=True, exist_ok=False)
    command = compile_command(output / "driver-v2")
    subprocess.run(command, check=True)
    host = subprocess.run(
        [str(output / "driver-v2")],
        check=True,
        text=True,
        capture_output=True,
        env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
    )
    (output / "host.log").write_text(host.stdout + host.stderr)
    assert json.loads(host.stdout)["status"] == "pass"
    record = build(output / "payload", compiler, windows_feature_v2=True)
    m = Machine(output / "payload")
    vectors = []
    seq = 0

    def call(op: int, page: int = 0) -> bytes:
        nonlocal seq
        seq += 1
        req, res = exchange(m, op, seq, page)
        vectors.append(
            {
                "operation": op,
                "sequence": seq,
                "page": page,
                "request_hex": req.hex(),
                "response_hex": res.hex(),
            }
        )
        return res

    # Observe the linked descriptors, not a source-text assertion.
    m._setup(0x80, 6, 0x100, 18)
    dev = m._complete(1)
    m._complete(0, b"")
    assert dev == bytes((18, 1, 0, 2, 0, 0, 0, 64, 9, 18, 1, 0, 0, 2, 1, 2, 0, 1))
    m._setup(0x81, 6, 0x2200, 128)
    descriptor = m._complete(1)
    m._complete(0, b"")
    expected = bytes.fromhex(
        "0600ff0901a101150026ff00750885010901966008b10285020902966008b1028503090395018102c0"
    )
    assert descriptor == expected
    info = call(1)
    assert struct.unpack_from("<i", info, 13)[0] == 0
    assert info[65:81].hex() == record["build_id"]
    assert struct.unpack_from("<4I", info, 81) == (2112, 2145, 2, 0)
    pages = (0, 1, 63, 64, 32768, 65535)
    for page in pages:
        res = call(2, page)
        assert struct.unpack_from("<i", res, 13)[0] == 0
        assert res[33:] == bytes(
            (page * 17 + n * 3 + (91 if n >= 2048 else 0)) & 255 for n in range(2112)
        )
    before = list(m.commands)
    # Collection maximum length does not allow short logical reports or dirty tail.
    for n in (0, 1, 32, 33, 2144, 2146, 65535):
        try:
            m._setup(0x21, 9, 0x301, n)
        except OSError:
            pass
        else:
            raise AssertionError("Invalid feature length accepted")
    for offset in (33, 34, 1024, 2144):
        bad = bytearray(request(1, 900))
        bad[offset] = 1
        m._setup(0x21, 9, 0x301, FEATURE)
        m._complete(0, bytes(bad))
        assert m.registers[USB + 0x1C0] & 0x10001 == 0x10001
    assert m.commands == before
    stopped = call(3)
    assert struct.unpack_from("<i", stopped, 13)[0] == 0
    m.registers[USB + 0x144] = 1 << 6
    m._poll()
    m._configure()
    res = call(2, 0)
    assert struct.unpack_from("<i", res, 13)[0] == -6 and m.commands == before
    unknown = Machine(output / "payload", bytes.fromhex("adf1009540000000"))
    _, u = exchange(unknown, 1, 1)
    assert not any(u[41:57])
    _, u = exchange(unknown, 2, 2)
    assert struct.unpack_from("<i", u, 13)[0] == -4 and unknown.commands == [0xFF, 0x90]
    # Protocol v1 must not accidentally execute a v2 read.
    legacy = bytearray(request(2, 900))
    struct.pack_into("<I", legacy, 5, 0x10002)
    struct.pack_into("<I", legacy, 29, zlib.crc32(legacy[1:29]))
    unknown.set_report(3, 1, bytes(legacy))
    u = unknown.get_report(3, 2, FEATURE)
    assert struct.unpack_from("<i", u, 13)[0] == -1 and unknown.commands == [0xFF, 0x90]
    # The observed H27U1G8F2B signature uses the same reviewed read protocol.
    # These vectors execute the actual rebuilt ARM image, not a host-generated reply.
    lowest_stack = m.lowest_stack
    m = Machine(output / "payload", bytes.fromhex("adf1001dadf1001d"))
    info = call(1)
    assert info[33:41].hex() == "adf1001dadf1001d"
    assert struct.unpack_from("<4I", info, 41) == (2048, 64, 65536, 64)
    for page in pages:
        res = call(2, page)
        assert struct.unpack_from("<i", res, 13)[0] == 0
        assert res[33:] == bytes(
            (page * 17 + n * 3 + (91 if n >= 2048 else 0)) & 255 for n in range(2112)
        )
    before = list(m.commands)
    assert struct.unpack_from("<i", call(3), 13)[0] == 0
    m.registers[USB + 0x144] = 1 << 6
    m._poll()
    m._configure()
    assert struct.unpack_from("<i", call(2, 0), 13)[0] == -6 and m.commands == before
    lowest_stack = min(lowest_stack, m.lowest_stack)
    for index in range(8):
        changed = bytearray.fromhex("adf1001dadf1001d")
        changed[index] ^= 0x80 if index == 2 else 1
        rejected = Machine(output / "payload", bytes(changed))
        _, info = exchange(rejected, 1, 1)
        assert not any(info[41:57])
        _, response = exchange(rejected, 2, 2)
        assert struct.unpack_from("<i", response, 13)[0] == -4
        assert rejected.commands == [0xFF, 0x90]
    data = {
        "schema": "aspex.reader-v2.arm-contract-vectors.v1",
        "physical_device": False,
        "source": "actual linked ARM926 payload under bounded register fixture",
        "build_id": record["build_id"],
        "elf_sha256": record["elf_sha256"],
        "binary_sha256": record["binary_sha256"],
        "device_descriptor_hex": dev.hex(),
        "report_descriptor_hex": descriptor.hex(),
        "vectors": vectors,
        "nand_profiles": ["ecf1009540000000", "adf1001dadf1001d"],
    }
    vector_path = output / "arm-vectors.json"
    vector_path.write_text(json.dumps(data, indent=2) + "\n")
    rom_path = output / "rom-vectors.json"
    rom_vectors.write(rom_path)
    receipt = {
        "schema": "aspex.reader-v2.contract.v1",
        "status": "PASS",
        "physical_device_acceptance": False,
        "rom_policy_acceptance": False,
        "windows_wire_acceptance": False,
        "host": json.loads(host.stdout),
        "profile": "windows-feature-v2",
        "protocol_version": 2,
        "feature_bytes": FEATURE,
        "padding_bytes_host_checked": 2112,
        "arm_boundary_pages": list(pages),
        "arm_nand_profiles": ["ecf1009540000000", "adf1001dadf1001d"],
        "arm_hynix_id_mutations_refused": 8,
        "arm_invalid_lengths": 7,
        "arm_nonzero_padding_samples": 4,
        "nand_commands": sorted(set(m.commands)),
        "nand_program_erase_commands": 0,
        "stop_survives_usb_reset": True,
        "unknown_nand_refused": True,
        "legacy_protocol_refused": True,
        "stack_bytes": record["stack_bytes"],
        "stack_used": 0x20000 - lowest_stack,
        "binary_bytes": record["binary_bytes"],
        "bss_bytes": int_value(record["bss_end"]) - int_value(record["bss_start"]),
        "vectors_sha256": hashlib.sha256(vector_path.read_bytes()).hexdigest(),
        "rom_vectors_sha256": hashlib.sha256(rom_path.read_bytes()).hexdigest(),
        "commands": [command, *list_value(record["commands"])],
        "source_sha256": {
            str(p.relative_to(R)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (*INPUTS, H / "test_driver.c", H / "check_arm.py", Path(__file__))
        },
    }
    (output / "checks.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler")
    args = parser.parse_args()
    print(json.dumps(check(args.out, args.compiler), indent=2))
