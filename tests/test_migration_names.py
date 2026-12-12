"""Exact original long-name bindings never infer identity from contents."""

import struct
import unittest

from migration.names import lfn_name


def directory(name: bytes) -> tuple[bytes, int]:
    short = bytearray(b"PRIVATE BIN" + bytes(21))
    short[11] = 0x20
    checksum = 0
    for byte in short[:11]:
        checksum = (((checksum & 1) << 7) + (checksum >> 1) + byte) & 255
    units = [*struct.unpack("<" + "H" * (len(name) // 2), name), 0]
    units += [0xFFFF] * (-len(units) % 13)
    entries: list[bytes] = []
    for ordinal in range(len(units) // 13):
        entry = bytearray(32)
        entry[0] = ordinal + 1 | (0x40 if ordinal == len(units) // 13 - 1 else 0)
        entry[11] = 0x0F
        entry[13] = checksum
        text = struct.pack("<13H", *units[ordinal * 13 : (ordinal + 1) * 13])
        entry[1:11], entry[14:26], entry[28:32] = text[:10], text[10:22], text[22:]
        entries.insert(0, bytes(entry))
    return b"".join(entries) + short, len(entries) * 32


class OriginalNameBindingTests(unittest.TestCase):
    def test_embedded_ffff_surrogate_and_multientry_name_are_retained(self) -> None:
        name = "private_\uffff_用户_\ud800_and_more.bin".encode("utf-16le", "surrogatepass")
        data, offset = directory(name)
        self.assertEqual(lfn_name(data, offset), name)
        changed_text = bytearray(data)
        changed_text[1] ^= 1
        self.assertNotEqual(lfn_name(bytes(changed_text), offset), name)
        for changed_offset in (0, 13, offset - 32):
            changed = bytearray(data)
            changed[changed_offset] ^= 1
            with self.assertRaises(ValueError):
                lfn_name(bytes(changed), offset)
        with self.assertRaises(ValueError):
            lfn_name(data[32:], offset - 32)


if __name__ == "__main__":
    unittest.main()
