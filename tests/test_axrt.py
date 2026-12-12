"""Reject damaged Runtime packages before they become installer Programs."""

from __future__ import annotations

import re
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from apps.tools.make_installer import make_chunk_source, make_stream_sources
from integration.build_runtime import maintenance_resource_source
from tools.axrt import HEADER, MAGIC, SHELL_MODULE_ABI, pack, parse


def package(
    *,
    image: bytes | None = None,
    bss: int = 0,
    sites: tuple[int, ...] = (),
    module_version: int = 0x20100,
    shell: bytes | bytearray | None = None,
    revision: int = 19148,
) -> bytearray:
    image = bytes.fromhex("1eff2fe1") if image is None else image
    n = 64 + len(image) + 4 * len(sites) + (len(shell) if shell is not None else 0)
    data = bytearray(
        HEADER.pack(
            MAGIC,
            2 if shell is not None else 1,
            64,
            revision,
            module_version,
            len(image),
            bss,
            0,
            len(sites),
            n,
            0,
            0,
            len(shell) if shell is not None else 0,
            struct.unpack_from("<I", shell, 40)[0] if shell is not None else 0,
            SHELL_MODULE_ABI if shell is not None else 0,
            0,
        )
        + image
        + struct.pack(f"<{len(sites)}I", *sites)
        + (shell or b"")
    )
    struct.pack_into("<I", data, 40, zlib.crc32(data))
    return data


class RuntimeContainer(unittest.TestCase):
    def test_pack_and_embedded_resource_keep_the_selected_revision(self) -> None:
        image = {"payload": bytes.fromhex("1eff2fe1"), "relocations": [], "bss": 0, "entry": 0}
        with (
            tempfile.TemporaryDirectory() as directory,
            patch("tools.axrt.read_arm_image", return_value=image),
        ):
            root = Path(directory)
            output = root / "phase.axrt"
            for revision, other in ((19148, 17818), (17818, 19148)):
                metadata = pack(root / "phase.elf", output, 0x30101, revision=revision)
                self.assertEqual(metadata["firmware_revision"], revision)
                self.assertIn(
                    "ax_maintenance_package", maintenance_resource_source(output, 0x30101, revision)
                )
                with self.assertRaisesRegex(ValueError, "maintenance resource identity"):
                    maintenance_resource_source(output, 0x30101, other)
                with self.assertRaisesRegex(ValueError, "Core/Shell identity mismatch"):
                    pack(
                        root / "core.elf",
                        root / "pair.axrt",
                        0x30101,
                        shell=output.read_bytes(),
                        revision=other,
                    )
                self.assertFalse((root / "pair.axrt").exists())
            with self.assertRaisesRegex(ValueError, "unsupported AXRT firmware revision"):
                pack(root / "phase.elf", root / "unknown.axrt", 0x30101, revision=0)
            self.assertFalse((root / "unknown.axrt").exists())

    def test_revision_is_exact_for_every_member_of_a_pair(self) -> None:
        for revision, other in ((19148, 17818), (17818, 19148)):
            child = package(revision=revision)
            metadata = parse(package(revision=revision, shell=child))
            self.assertEqual(metadata["firmware_revision"], revision)
            self.assertEqual(metadata["shell"]["firmware_revision"], revision)
            with self.assertRaisesRegex(ValueError, "Core/Shell identity mismatch"):
                parse(package(revision=other, shell=child))
        for revision in (0, 1, 17819, 19149, 0xFFFFFFFF):
            with self.subTest(revision=revision), self.assertRaisesRegex(ValueError, "identity"):
                parse(package(revision=revision))

    def test_pair_covers_both_modules_and_binds_their_identity(self) -> None:
        child = package(image=bytes.fromhex("1eff2fe100000000"), bss=8, sites=(4,))
        data = package(shell=child)
        metadata = parse(data)
        self.assertEqual(metadata["format"], 2)
        self.assertEqual(metadata["shell"], parse(child))
        for child_data in (package(module_version=0x20101), package(shell=child)):
            with self.assertRaises(ValueError):
                parse(package(shell=child_data))
        for offset in (4, 40, 64, len(child) - 1):
            changed = bytearray(data)
            changed[68 + offset] ^= 1
            struct.pack_into("<I", changed, 40, 0)
            struct.pack_into("<I", changed, 40, zlib.crc32(changed))
            with self.subTest(child_offset=offset), self.assertRaises(ValueError):
                parse(changed)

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
