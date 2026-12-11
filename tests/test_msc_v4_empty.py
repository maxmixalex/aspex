"""Both archive consumers reject incomplete/mixed empty proofs; no device authority."""

from __future__ import annotations

import ctypes
import hashlib
import io
import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.msc_format import decode_complete, scan_native
from migration.msc_v2_records import decode_identity, u32
from tests.test_msc_v2 import seal_record
from tests.test_msc_v4 import (
    begin_v4,
    compile_command,
    dot,
    ending,
    finish,
    frame,
    member,
    raw,
    scope,
)


def fixture(revision: int) -> list[bytes]:
    directory = member(0, 0, b"EMPTY", 0, 111, 100, directory=True)
    active = member(1, 1, b"ASPEXUSB.DAT", 69632, 120, 100, directory[112:144])
    parent = scope(revision, 2, 0)
    roots = [raw(0, 100, directory[112:144]), raw(1, 100, active[112:144]), raw(2, 100, bytes(32))]
    slots = [
        raw(0, 200, dot(0, 111)),
        raw(1, 200, dot(1, 0)),
        raw(2, 200, b"\xe5" + bytes(31)),
        raw(3, 200, bytes(32)),
    ]
    links = [(111, 173), (173, 0xF0305008)]
    digest = hashlib.sha256(
        b"AXDIRS01" + struct.pack("<3I", revision, 111, 0) + b"".join(slots) + struct.pack("<I", 3)
    ).digest()
    chain = hashlib.sha256(
        b"AXDCHAIN1"
        + struct.pack("<2I", revision, 111)
        + b"".join(struct.pack("<2I", *link) for link in links)
    ).digest()
    record = bytearray(384)
    record[:8] = b"AXEMPTY4"
    struct.pack_into("<10I", record, 8, 384, revision, 1, 0, 1, 111, 0, 3, 2, 2)
    record[48:80] = decode_identity(directory, directory=True).sha256
    record[80:112] = hashlib.sha256(parent).digest()
    struct.pack_into("<9I", record, 112, revision, 111, 0, 3, 2, 2, 0xA3C4, 0xA3C4, 1)
    record[148] = 1
    struct.pack_into("<I", record, 152, 111)
    for index in range(2):
        at = 192 + 48 * index
        struct.pack_into("<4I", record, at, index, 1, 200, index * 32)
        record[at + 16 : at + 48] = dot(index, 0 if index else 111)
    record[288:320] = record[320:352] = digest
    record[352:384] = chain
    end = bytearray(144)
    end[:8] = b"AXEEND04"
    struct.pack_into("<6I", end, 8, 144, 1, 0, 0, 2, 1)
    end[32:64] = hashlib.sha256(record).digest()
    end[64:96] = end[96:128] = digest
    struct.pack_into("<2I", end, 128, 4, 3)

    def census(kind: int, sid: int, values: list[bytes]) -> list[bytes]:
        return [frame(kind, sid, v, offset=u32(v, 0), attributes=0) for v in values]

    return [
        frame(6, 0, bytes(400), attributes=2),
        frame(7, 0, begin_v4(revision)[64:160], attributes=1),
        frame(15, 0, parent, attributes=1),
        *census(17, 0, roots),
        frame(14, 0, directory, total=0, attributes=0x10),
        frame(19, 1, bytes(record), attributes=1),
        *[
            frame(21, 1, struct.pack("<2I", *link), offset=i, attributes=0)
            for i, link in enumerate(links)
        ],
        *census(17, 1, slots),
        *census(18, 1, slots),
        frame(20, 1, bytes(end), attributes=0),
        frame(9, 1, active, total=69632),
        frame(8, 1, total=69632),
        frame(11, 1, seal_record(active, b"", excluded=True), total=69632),
        *census(18, 0, roots),
        frame(2, 0, ending(parent, roots, 2, 1, revision), attributes=0),
    ]


class EmptyTreeTests(unittest.TestCase):
    def test_complete_raw_chain_copy_and_both_consumer_rejections(self) -> None:
        for revision in (19148, 17818):
            with self.subTest(revision=revision), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                shared, exe = root / "writer.so", root / "writer"
                subprocess.run(
                    compile_command(shared, revision, shared=True), check=True, capture_output=True
                )
                subprocess.run(compile_command(exe, revision), check=True, capture_output=True)
                lib = ctypes.CDLL(str(shared))
                lib.ax_archive_tree_accept.argtypes = [ctypes.c_void_p] * 3
                lib.fixture_ended.argtypes = [ctypes.c_void_p]

                def accept(
                    packets: list[bytes], lib: ctypes.CDLL = lib, revision: int = revision
                ) -> bool:
                    state = ctypes.create_string_buffer(lib.fixture_writer_bytes())
                    for seq, packet in enumerate(packets):
                        data = bytearray(packet)
                        struct.pack_into("<I", data, 36, seq)
                        if not lib.ax_archive_tree_accept(state, begin_v4(revision), bytes(data)):
                            return False
                    return bool(lib.fixture_ended(state))

                packets = fixture(revision)
                self.assertTrue(accept(packets))
                stream, footer = finish(packets, revision, files=2)
                target = root / "copy"
                summary = scan_native(
                    io.BytesIO(stream), decode_complete(footer), destination=target
                )
                self.assertEqual(summary["original_directory_count"], 1)
                self.assertEqual(summary["archived_original_files"], 0)
                self.assertEqual(
                    scan_native(
                        io.BytesIO(stream), decode_complete(footer), verify_payloads=target
                    ),
                    summary,
                )
                row = json.loads((target / "manifest.jsonl").read_text().splitlines()[0])
                self.assertTrue(row["empty_directory"])
                self.assertEqual(row["directory_chain"], [[111, 173], [173, 0xF0305008]])
                source = root / "stream"
                source.write_bytes(stream)
                checked = subprocess.run(
                    [str(exe), str(source)],
                    check=False,
                    capture_output=True,
                    env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                )
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
                variants: list[list[bytes]] = [packets[:-1]]
                for kind, offset in [
                    (19, 48),
                    (19, 80),
                    (19, 144),
                    (19, 352),
                    (21, 4),
                    (17, 12),
                    (18, 12),
                    (20, 28),
                    (20, 132),
                ]:
                    at = next(
                        i for i, p in enumerate(packets) if u32(p, 4) == kind and u32(p, 8) == 1
                    )
                    changed = bytearray(packets[at])
                    changed[560 + offset] ^= 1
                    variants.append([*packets[:at], bytes(changed), *packets[at + 1 :]])
                for old, new in [(19, 15), (20, 16)]:
                    at = next(i for i, p in enumerate(packets) if u32(p, 4) == old)
                    changed = bytearray(packets[at])
                    struct.pack_into("<I", changed, 4, new)
                    variants.append([*packets[:at], bytes(changed), *packets[at + 1 :]])
                at = next(i for i, p in enumerate(packets) if u32(p, 4) == 21)
                variants.append([*packets[:at], *packets[at + 1 :]])
                for i, variant in enumerate(variants):
                    with self.subTest(case=i):
                        self.assertFalse(accept(variant))
                        bad, complete = finish(variant, revision, files=2)
                        with self.assertRaises(ValueError):
                            scan_native(io.BytesIO(bad), decode_complete(complete))


if __name__ == "__main__":
    unittest.main()
