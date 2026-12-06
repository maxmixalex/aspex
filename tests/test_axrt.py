"""Reject damaged Runtime packages before they become installer Programs."""

from __future__ import annotations

import re
import struct
import unittest
import zlib

from apps.tools.make_installer import make_chunk_source, make_stream_sources
from tools.axrt import HEADER, MAGIC, parse


def package(
    *,
    image: bytes | None = None,
    bss: int = 0,
    sites: tuple[int, ...] = (),
    module_version: int = 0x20100,
) -> bytearray:
    image = bytes.fromhex("1eff2fe1") if image is None else image
    n = 64 + len(image) + 4 * len(sites)
    data = bytearray(
        HEADER.pack(
            MAGIC, 1, 64, 19148, module_version, len(image), bss, 0, len(sites), n, 0, 0, 0, 0, 0, 0
        )
        + image
        + struct.pack(f"<{len(sites)}I", *sites)
    )
    struct.pack_into("<I", data, 40, zlib.crc32(data))
    return data


class RuntimeContainer(unittest.TestCase):
    def test_format_parser_can_inspect_pre_workspace_runtime(self) -> None:
        # The execution floor belongs to Bootstrap. Inspection and migration
        # tools must still identify an otherwise valid earlier AXRT container.
        self.assertEqual(parse(package(module_version=0x20003))["module_version"], 0x20003)

    def test_crc_covers_header_image_and_relocations(self) -> None:
        original = package(image=bytes.fromhex("1eff2fe100000000"), sites=(4,))
        self.assertEqual(parse(original)["reloc_count"], 1)
        for index in (16, 64, 72):
            with self.subTest(offset=index):
                changed = bytearray(original)
                changed[index] ^= 1
                with self.assertRaises(ValueError):
                    parse(changed)

    def test_reject_truncation_and_extra_bytes(self) -> None:
        original = package()
        for changed in (original[:63], original[:-1], original + bytes(1)):
            with self.assertRaises(ValueError):
                parse(changed)

    def test_reject_external_or_aliased_relocation(self) -> None:
        cases = (
            package(image=bytes.fromhex("1eff2fe1ff000000"), sites=(4,)),
            package(image=bytes.fromhex("1eff2fe100000000"), sites=(4, 4)),
            package(image=bytes.fromhex("1eff2fe100000000"), sites=(8,)),
        )
        for changed in cases:
            with self.assertRaises(ValueError):
                parse(changed)

    def test_runtime_program_uses_bootstrap_management(self) -> None:
        blob = package(image=bytes.fromhex("1eff2fe1") * 200)
        source = make_chunk_source(blob, "AXRTNEW", runtime=True)
        self.assertIn("ASPEXRT(1,0,0)", source)
        self.assertIn("ASPEXRT(2,768,", source)
        self.assertIn("RETURN(ASPEXRT(3,0,0))", source)
        self.assertNotIn("ASPEXPUT", source)

    def test_stream_uses_one_carrier_and_publishes_only_at_the_end(self) -> None:
        blob = package(image=bytes(range(256)) * 19)
        parts = make_stream_sources(blob, "AXCHUNK", runtime=True)
        self.assertGreater(len(parts), 1)
        self.assertEqual({row["name"] for row in parts}, {"AXCHUNK"})
        decoded = bytearray()
        for row in parts:
            self.assertNotIn("IF ", row["text"])
            for offset, data in re.findall(r'ASPEXRT\(2,(\d+),"([0-9A-F]+)"\)', row["text"]):
                self.assertEqual(int(offset), len(decoded))
                decoded.extend(bytes.fromhex(data))
            if row is not parts[-1]:
                self.assertEqual(row["expected_result"], len(decoded))
                self.assertNotIn("ASPEXRT(3,", row["text"])
        self.assertEqual(decoded, blob)
        self.assertEqual(parts[0]["expected_calls"][0]["operation"], 1)
        self.assertEqual(parts[-1]["expected_result"], 0x20100)
        self.assertEqual(parts[-1]["expected_calls"][-1]["operation"], 3)


if __name__ == "__main__":
    unittest.main()
