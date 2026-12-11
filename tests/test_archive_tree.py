"""Cross-language tree records and complete native directory boundaries."""

from __future__ import annotations

import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from migration.msc_tree_records import DirectoryDigest, decode_tree_end, decode_tree_scope
from migration.msc_v2_records import decode_identity

ROOT = Path(__file__).resolve().parents[1]


def compile_command(output: Path, revision: int = 19148) -> list[str]:
    return [
        os.environ.get("CC", "cc"),
        "-std=c11",
        "-O1",
        "-g",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-fno-pie",
        "-no-pie",
        f"-DASPEX_STOCK_REVISION={revision}",
        "-I",
        str(ROOT / "migration/include"),
        "-I",
        str(ROOT / "bootstrap/include"),
        "-I",
        str(ROOT / "services/include"),
        str(ROOT / "migration/tests/archive_tree_test.c"),
        str(ROOT / "migration/src/archive_tree.c"),
        str(ROOT / "migration/src/archive_v2.c"),
        str(ROOT / "bootstrap/src/sha256.c"),
        "-o",
        str(output),
    ]


class TreeRecordsTests(unittest.TestCase):
    def test_native_codecs_and_independent_python_join(self) -> None:
        for revision in (19148, 17818):
            with self.subTest(revision=revision), tempfile.TemporaryDirectory() as tmp:
                executable = Path(tmp) / "tree"
                subprocess.run(compile_command(executable, revision), check=True)
                result = subprocess.run(
                    [str(executable)],
                    check=True,
                    capture_output=True,
                    text=True,
                    env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
                )
                records: dict[str, list[bytes]] = {}
                for line in result.stdout.splitlines():
                    name, encoded = line.split()
                    records.setdefault(name, []).append(bytes.fromhex(encoded))
                root = decode_tree_scope(records["root"][0], revision=revision)
                identity = decode_identity(records["identity"][0], directory=True)
                child = decode_tree_scope(
                    records["child"][0], revision=revision, parent=root, identity=identity
                )
                before, after = DirectoryDigest(child, revision), DirectoryDigest(child, revision)
                for data in records["raw"]:
                    before.add(data)
                    after.add(data)
                decode_tree_end(records["end"][0], child, 1, 2, before, after)
                self.assertEqual((child.scope_id, child.parent_id, child.depth), (1, 0, 1))
                self.assertEqual((before.members, before.count, before.ended), (1, 4, True))
                for at in (0, 8, 12, 16, 20, 24, 28, 32, 40, 72, 104, 128, 172, 268, 270, 316):
                    changed = bytearray(child.raw)
                    changed[at] ^= 0x80
                    with self.subTest(offset=at), self.assertRaises(ValueError):
                        decode_tree_scope(
                            bytes(changed), revision=revision, parent=root, identity=identity
                        )
                with self.assertRaises(ValueError):
                    decode_tree_scope(child.raw, revision=revision)
                with self.assertRaises(ValueError):
                    decode_tree_scope(
                        child.raw,
                        revision=19148 if revision == 17818 else 17818,
                        parent=root,
                        identity=identity,
                    )
                with self.assertRaises(ValueError):
                    before.add(records["raw"][-1])
                changed = bytearray(records["end"][0])
                struct.pack_into("<I", changed, 28, 1)
                with self.assertRaises(ValueError):
                    decode_tree_end(bytes(changed), child, 1, 2, before, after)
                unfinished = DirectoryDigest(child, revision)
                with self.assertRaises(ValueError):
                    unfinished.add(records["raw"][1])
                with self.assertRaises(ValueError):
                    unfinished.digest()


if __name__ == "__main__":
    unittest.main()
