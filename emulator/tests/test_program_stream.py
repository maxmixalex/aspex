"""Small host checks for explicit carrier authorization and return matching."""

from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "emulator"), str(ROOT / "tools")]
from program_stream import source_calls, StreamObserver


class CarrierTests(unittest.TestCase):
    def test_program_name_stops_at_utf16_terminator(self):
        # Real third replacement retained invalid UTF-16 heap bytes after
        # AXCHUNK's terminator. They are not part of the original name.
        class Memory:
            seq = 1
            data = bytearray(8192)

            def read(self, address, size):
                return bytes(self.data[address : address + size])

            def word(self, address):
                if address == 0x91A4:
                    return 0x100
                if address == 0x91A8:
                    return 0x200
                return int.from_bytes(self.read(address, 4), "little")

            def put(self, address, value):
                struct.pack_into("<I", self.data, address, value)

        memory = Memory()
        for address, value in [
            (0x25C, 0x300),
            (0x348, 0x1986A9),
            (0x3C0, 0x19825F),
            (0x9D8, 1),
            (0x9DC, 0x400),
            (0x364, 1),
            (0x400, 0x500),
            (0x510, 0x1700),
            (0x514, 0x1000),
        ]:
            memory.put(address, value)
        name = "AXCHUNK".encode("utf-16le") + b"\0\0\0\xd8"
        memory.data[0x518 : 0x518 + len(name)] = name
        source = "EXPORT AXCHUNK() BEGIN RETURN(1); END;"
        encoded = source.encode("utf-16le") + b"\0\0"
        memory.data[0x1000 : 0x1000 + len(encoded)] = encoded
        observer = StreamObserver.__new__(StreamObserver)
        observer.r = memory
        selected = observer.program_selection("AXCHUNK", source)
        self.assertEqual(selected["selected_row"], 1)
        self.assertTrue(selected["source_in_memory_matches"])

    def test_straight_line_commands(self):
        source = 'EXPORT\nAXCHUNK()\nBEGIN\nASPEXRT(1,0,0);\nRETURN(ASPEXRT(2,0,"0102"));\nEND;\n'
        self.assertEqual(
            source_calls(source, "AXCHUNK"),
            [("ASPEXRT", [1, 0, 0]), ("ASPEXRT", [2, 0, b"\x01\x02"])],
        )

    def test_extra_program_or_expression_is_not_authorized(self):
        candidates = [
            'ASPEXPUT(0,"01");\nDELETE("note");\nRETURN(ASPEXPUT(1,"02"));',
            'RETURN(ASPEXPUT(0,EXPR("x")));',
            'RETURN(ASPEXPUT(0,"01"));\nASPEXPUT(1,"02");',
        ]
        for body in candidates:
            with self.subTest(body=body), self.assertRaises(ValueError):
                source_calls("EXPORT AXCHUNK()\nBEGIN\n" + body + "\nEND;\n", "AXCHUNK")

    def test_unexpected_real_result_stops_carrier(self):
        # This tests only return-matching logic; it supplies no guest input.
        observer = StreamObserver.__new__(StreamObserver)
        result = 256
        gateway = {
            "id": 1,
            "name": "aspex_command",
            "command_name": "ASPEXRT",
            "preserved": {"r4": True, "r13": True},
            "entry": {"wire_seq": 10},
            "return": {"wire_seq": 40},
            "result_object_hex": (b"\x01\x01\x00" + result.to_bytes(5, "little")).hex(),
        }
        management = {
            "id": 2,
            "name": "ax_boot_manage",
            "entry": {"wire_seq": 20, "registers": {"r0": 2, "r1": 0}},
            "return": {"wire_seq": 30},
            "return_signed": 0,
            "management_result_hex": struct.pack("<I", result).hex(),
        }
        observer.calls = [management, gateway]
        expected = [{"command": "ASPEXRT", "operation": 2, "offset": 0, "result": result}]
        self.assertEqual(observer.completed(0, expected)[0]["result"], result)
        management["return_signed"] = -15
        with self.assertRaisesRegex(RuntimeError, "failed"):
            observer.completed(0, expected)
        management["return_signed"] = 0
        expected[0]["result"] = 512
        with self.assertRaisesRegex(RuntimeError, "unexpected"):
            observer.completed(0, expected)


if __name__ == "__main__":
    unittest.main()
