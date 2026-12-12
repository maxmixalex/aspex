"""Only explicitly supported disk/helper pairs enter the archive parser."""

from __future__ import annotations

import hashlib
import io
import struct
import unittest
import zlib

from migration.msc_format import decode_begin, decode_complete, scan_native
from tests.test_msc_archive import begin as begin_v1
from tests.test_msc_archive import finish as finish_v1
from tests.test_msc_archive import fixture as fixture_v1
from tests.test_msc_v2 import begin_v2
from tests.test_msc_v2 import finish as finish_v2
from tests.test_msc_v2 import fixture as fixture_v2


def paired_stream(disk_version: int, helper_version: int) -> tuple[bytes, bytes]:
    if disk_version == 1:
        header = bytearray(begin_v1())
        _, _, frames = fixture_v1()
        finish = finish_v1
    else:
        header = bytearray(begin_v2())
        frames = fixture_v2()
        finish = finish_v2
    struct.pack_into("<I", header, 100, helper_version)
    struct.pack_into("<I", header, 252, zlib.crc32(header[:252]))
    # Keep both observed startup contexts equal, then independently recompute
    # all framing, stream SHA and completion CRC via the version's fixture.
    frames[1] = frames[1][:560] + bytes(header[64:160])
    return finish(frames, 3, bytes(header))


class ArchiveVersionPairTests(unittest.TestCase):
    def test_exact_supported_pairs_accept_complete_streams(self) -> None:
        for disk, helper in ((1, 0x30000), (2, 0x30001), (2, 0x30002)):
            with self.subTest(disk=disk, helper=helper):
                stream, completion = paired_stream(disk, helper)
                complete = decode_complete(completion)
                result = scan_native(io.BytesIO(stream), complete)
                self.assertEqual(result["schema"], f"aspex.msc-native-summary.v{disk}")
                self.assertEqual(decode_begin(stream[:256]).context["helper_version"], helper)
                self.assertFalse(result["conversion_authorized"])

    def test_crossed_versions_fail_even_with_matching_context_crc_and_sha(self) -> None:
        for disk, helper in ((1, 0x30001), (1, 0x30002), (2, 0x30000)):
            with self.subTest(disk=disk, helper=helper):
                stream, completion = paired_stream(disk, helper)
                complete = decode_complete(completion)
                self.assertEqual(complete.stream_sha256, hashlib.sha256(stream).hexdigest())
                self.assertEqual(zlib.crc32(stream[:252]), struct.unpack_from("<I", stream, 252)[0])
                self.assertEqual(stream[64:160], stream[1776:1872])
                with self.assertRaisesRegex(ValueError, "exact supported pair"):
                    decode_begin(stream[:256])
                with self.assertRaisesRegex(ValueError, "exact supported pair"):
                    scan_native(io.BytesIO(stream), complete)

    def test_unknown_helper_versions_fail_in_both_disk_versions(self) -> None:
        for disk in (1, 2):
            for helper in (0, 0x2FFFF, 0x30003, 0xFFFFFFFF):
                with self.subTest(disk=disk, helper=helper):
                    stream, completion = paired_stream(disk, helper)
                    complete = decode_complete(completion)
                    self.assertEqual(complete.stream_sha256, hashlib.sha256(stream).hexdigest())
                    with self.assertRaises(ValueError):
                        scan_native(io.BytesIO(stream), complete)


if __name__ == "__main__":
    unittest.main()
