"""Resident-profile address resolution using synthetic validated-gate records."""

from __future__ import annotations

import copy
import unittest

from firmware.host_load import find_host_load
from firmware.sb_gate import GateReport


def fixture() -> GateReport:
    return {
        "sections": [
            {"name": "host", "id": "0x686f7374", "file_offset": 192, "bytes": 128, "flags": 1}
        ],
        "commands": [
            {
                "section": "host",
                "file_offset": 192,
                "opcode": "LOAD",
                "flags": 0,
                "args": ["0x240c0", "0x21", "0x0"],
            },
            {
                "section": "host",
                "file_offset": 256,
                "opcode": "FILL",
                "flags": 0,
                "args": ["0x24100", "0x10", "0x0"],
            },
        ],
    }


class HostLoadTests(unittest.TestCase):
    def test_virtual_address_resolves_to_the_declared_payload(self) -> None:
        item = find_host_load(fixture(), 0x240C4, 4)
        self.assertEqual(item.command_index, 0)
        self.assertEqual(item.command_offset, 0)
        self.assertEqual(item.payload_offset, 16)
        self.assertEqual(item.padded_bytes, 48)
        self.assertEqual(item.offset(0x240C4, 4), 20)
        self.assertEqual(item.offset(0x240E0, 1), 48)
        for address, size in ((0x240C0, 0), (0x240BF, 1), (0x240E0, 2), (0x240E1, 1)):
            with self.subTest(address=address, size=size), self.assertRaises(ValueError):
                item.offset(address, size)

    def test_missing_partial_fill_and_duplicate_overlays_are_rejected(self) -> None:
        for address, size in ((0x240BF, 2), (0x240E0, 2), (0x24100, 1), (0x24200, 4)):
            with self.subTest(address=address), self.assertRaises(ValueError):
                find_host_load(fixture(), address, size)
        for kind, start, extent in (
            ("LOAD", "0x240c0", "0x21"),
            ("LOAD", "0x240c7", "0x1"),
            ("FILL", "0x240c4", "0x4"),
        ):
            gate = fixture()
            gate["commands"].append(
                {
                    "section": "host",
                    "file_offset": 272,
                    "opcode": kind,
                    "flags": 0,
                    "args": [start, extent, "0x0"],
                }
            )
            with self.subTest(kind=kind, start=start), self.assertRaises(ValueError):
                find_host_load(gate, 0x240C4, 4)

    def test_input_arithmetic_section_and_payload_bounds_fail_closed(self) -> None:
        for address, size in ((-1, 1), (0, 0), (0, -1), (0xFFFFFFFF, 2), (0x100000000, 1)):
            with self.subTest(address=address, size=size), self.assertRaises(ValueError):
                find_host_load(fixture(), address, size)
        original = fixture()
        variants = []
        gate = copy.deepcopy(original)
        gate["sections"] = []
        variants.append(gate)
        gate = copy.deepcopy(original)
        gate["sections"].append(copy.deepcopy(gate["sections"][0]))
        variants.append(gate)
        gate = copy.deepcopy(original)
        gate["sections"][0]["flags"] = 0
        variants.append(gate)
        gate = copy.deepcopy(original)
        gate["sections"][0]["bytes"] = 63
        variants.append(gate)
        for offset in (176, 193, 304):
            gate = copy.deepcopy(original)
            gate["commands"][0]["file_offset"] = offset
            variants.append(gate)
        for args in (("0x240c0", "0x0"), ("0xffffffff", "0x2")):
            gate = copy.deepcopy(original)
            gate["commands"][0]["args"] = [*args, "0x0"]
            variants.append(gate)
        for index, gate in enumerate(variants):
            with self.subTest(index=index), self.assertRaises(ValueError):
                find_host_load(gate, 0x240C4, 4)


if __name__ == "__main__":
    unittest.main()
