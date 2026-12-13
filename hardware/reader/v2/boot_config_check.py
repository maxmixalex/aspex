"""Exact linked ARM contracts for the separate fixed-register INFO-only image."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path

from hardware.reader.build import build
from hardware.reader.check_arm import ArmCPU, Machine
from hardware.reader.v2.check import exchange

REGISTERS = (0x8002C000, 0x8002C1B0, 0x8001C310)


class BootMachine(Machine):
    def __init__(self, directory: Path, values: tuple[int, int, int]) -> None:
        self.values = dict(zip(REGISTERS, values, strict=True))
        self.boot_reads: list[int] = []
        super().__init__(directory, bytes.fromhex("adf1001dadf1001d"))

    def _read(
        self, uc: ArmCPU, access: int, address: int, size: int, value: int, context: object
    ) -> None:
        if address in self.values:
            assert size == 4
            self.boot_reads.append(address)
            uc.mem_write(address, struct.pack("<I", self.values[address]))
            return
        super()._read(uc, access, address, size, value, context)


def check(output: Path, compiler: str) -> dict[str, object]:
    output.mkdir(parents=True, exist_ok=False)
    record = build(output / "payload", compiler, windows_feature_v2=True, boot_config_info=True)
    vectors: list[dict[str, object]] = []
    cases = ((0, 0, 0x37000001), (0x1000, 0x400, 0x37000002), (0x1100, 0xF00, 0x37000000))
    for values in cases:
        machine = BootMachine(output / "payload", values)
        assert "anr_nand_read_page" not in machine.symbols
        readable = values[0] & 0x1100 == 0x1000
        expected_reads = list(REGISTERS) if readable else [REGISTERS[0], REGISTERS[2]]
        assert machine.boot_reads == expected_reads
        request, response = exchange(machine, 1, 1)
        assert struct.unpack_from("<I", response, 21)[0] == 76
        assert response[33:41].hex() == "adf1001dadf1001d"
        assert struct.unpack_from("<6I", response, 41) == (2048, 64, 65536, 64, 1, 0)
        assert response[65:81].hex() == record["build_id"]
        assert struct.unpack_from("<4I", response, 81) == (2112, 2145, 2, 0)
        expected_values = (values[0], values[1] if readable else 0, values[2])
        assert struct.unpack_from("<3I", response, 97) == expected_values
        vectors.append(
            {
                "operation": 1,
                "sequence": 1,
                "ctrl": values[0],
                "shadow": expected_values[1],
                "chipid": values[2],
                "request_hex": request.hex(),
                "response_hex": response.hex(),
            }
        )
        commands = list(machine.commands)
        for operation, page in ((2, 0), (2, 65535), (4, 0), (0x23, 0)):
            _, rejected = exchange(machine, operation, 2, page)
            assert struct.unpack_from("<i", rejected, 13)[0] == -2
            assert struct.unpack_from("<I", rejected, 21)[0] == 0
            assert machine.commands == commands and machine.raw_reads == 0
        request, stopped = exchange(machine, 3, 3)
        assert struct.unpack_from("<i", stopped, 13)[0] == 0
        vectors.append(
            {
                "operation": 3,
                "sequence": 3,
                "request_hex": request.hex(),
                "response_hex": stopped.hex(),
            }
        )
        _, rejected = exchange(machine, 1, 4)
        assert struct.unpack_from("<i", rejected, 13)[0] == -6
        assert machine.commands == [0xFF, 0x90] and machine.raw_reads == 0
        assert machine.boot_reads == expected_reads
        assert not any(0x8002C000 <= address < 0x8002E000 for address in machine.writes)
        assert 0x8001C310 not in machine.writes
    vector = {
        "schema": "aspex.reader-v2.boot-info-vectors.v1",
        "physical_device": False,
        "build_id": record["build_id"],
        "vectors": vectors,
    }
    path = output / "arm-vectors.json"
    path.write_text(json.dumps(vector, indent=2) + "\n")
    result = {
        "status": "PASS",
        "physical_device_acceptance": False,
        "info_bytes": 76,
        "registers": list(REGISTERS),
        "register_cases": len(cases),
        "maximum_nand_page_reads": 0,
        "nand_program_erase_commands": 0,
        "otp_writes": 0,
        "otp_bank_opened": False,
        "closed_busy_shadow_read": False,
        "stop_acknowledged": True,
        "read_page_function_linked": False,
        "nand_commands": [0xFF, 0x90],
        "vectors_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "build_id": record["build_id"],
        "binary_sha256": record["binary_sha256"],
        "image_sha256": record["image_sha256"],
    }
    (output / "checks.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", required=True)
    args = parser.parse_args()
    print(json.dumps(check(args.out, args.compiler)))
