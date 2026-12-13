"""Canonical code identity survives compact resident storage and hostile snapshots."""

from __future__ import annotations

import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from dataclasses import replace
from pathlib import Path

from finalizer.admission import (
    MAX_RESIDENT,
    compact_package,
    pack,
    parse,
    reconstruct_package,
    relocated_image,
    resident_layout,
)
from finalizer.build_finalizer import validate_immutable_component
from migration.removal_protocol import Binding
from tests.test_finalizer_program_qualification import continued
from tests.test_finalizer_template import transaction
from tools.arm_image import read_arm_image
from tools.axrt import pack as pack_axrt

ROOT = Path(__file__).resolve().parents[1]


def package_with_code(revision: int, image_bytes: int = 16, bss: int = 64) -> bytes:
    original = parse(transaction(revision, 1))
    image = bytearray(b"\xfe\xff\xff\xea" * (image_bytes // 4))
    struct.pack_into("<2I", image, 4, 5, image_bytes + 4)
    relocations = struct.pack("<2I", 4, 8)
    code = bytearray(
        struct.pack(
            "<16I",
            0x54525841,
            1,
            64,
            revision,
            0x30137,
            image_bytes,
            bss,
            0,
            2,
            64 + image_bytes + len(relocations),
            0,
            0,
            0,
            0,
            0,
            0,
        )
        + image
        + relocations
    )
    struct.pack_into("<I", code, 40, zlib.crc32(code))
    segments = {**original.segments, Binding.FINALIZER_IMAGE: bytes(code)}
    hashes = list(original.ready_record.hashes)
    hashes[Binding.FINALIZER_IMAGE] = hashlib.sha256(code).digest()
    return pack(
        replace(original.ready_record, hashes=tuple(hashes)),
        segments,
        original_bytes=original.original_bytes,
        installed_bytes=original.installed_bytes,
        installed_sha256=original.installed_sha256,
        source_nand_sha256=original.source_nand_sha256,
    )


class ResidentWitnessTests(unittest.TestCase):
    def test_exact_canonical_identity_at_realistic_bases_and_both_stages(self) -> None:
        for revision in (17818, 19148):
            first = package_with_code(revision)
            for canonical in (first, continued(first)):
                admission = parse(canonical)
                layout = resident_layout(admission, len(canonical))
                stored = compact_package(canonical)
                self.assertEqual(len(stored), len(canonical) - admission.code["image_bytes"])
                self.assertEqual(stored[:1024], canonical[:1024])
                self.assertEqual(layout.stored_bytes, len(stored))
                self.assertEqual(
                    layout.resident_bytes, layout.live_bytes + ((len(stored) + 7) & ~7)
                )
                for base in (0x20000, 0x41000, 0x50000):
                    with self.subTest(
                        revision=revision, continued=bool(admission.control_proof), base=base
                    ):
                        live = relocated_image(admission, base)
                        self.assertEqual(struct.unpack_from("<I", live, 4)[0], base + 5)
                        self.assertEqual(struct.unpack_from("<I", live, 8)[0], base + 20)
                        self.assertEqual(reconstruct_package(stored, live, base), canonical)

    def test_corrupted_code_relocations_and_independent_evidence_fail(self) -> None:
        canonical = package_with_code(17818)
        admission = parse(canonical)
        layout = resident_layout(admission, len(canonical))
        stored = compact_package(canonical)
        base = 0x20000
        live = relocated_image(admission, base)
        for offset in (
            0,
            128,
            1024,
            layout.image_offset - 24,
            layout.image_offset,
            len(stored) - 1,
        ):
            with self.subTest(stored_offset=offset):
                bad = bytearray(stored)
                bad[offset] ^= 1
                with self.assertRaises(ValueError):
                    reconstruct_package(bytes(bad), live, base)
        for offset in (0, 4, 8, 12):
            with self.subTest(code_offset=offset):
                bad = bytearray(live)
                bad[offset] ^= 1
                with self.assertRaises(ValueError):
                    reconstruct_package(stored, bytes(bad), base)
        for value in (base - 1, base + layout.live_bytes):
            bad = bytearray(live)
            struct.pack_into("<I", bad, 4, value)
            with self.assertRaises(ValueError):
                reconstruct_package(stored, bytes(bad), base)
        duplicate = bytearray(stored)
        struct.pack_into("<I", duplicate, layout.image_offset + 4, 4)
        with self.assertRaises(ValueError):
            reconstruct_package(bytes(duplicate), live, base)

    def test_lengths_alignment_and_legacy_full_copy_are_not_ambiguous(self) -> None:
        canonical = package_with_code(17818)
        admission = parse(canonical)
        stored = compact_package(canonical)
        live = relocated_image(admission, 0x20000)
        for value in (stored[:-1], stored + b"\0", canonical, b""):
            with self.assertRaises(ValueError):
                reconstruct_package(value, live, 0x20000)
        for base in (0, 4, 0xFFFFFFF8):
            with self.assertRaises(ValueError):
                reconstruct_package(stored, live, base)
        with self.assertRaises(ValueError):
            reconstruct_package(stored, live + bytes(admission.code["bss_bytes"]), 0x20000)

    def test_real_residency_counts_each_image_once_without_increasing_the_limit(self) -> None:
        canonical = package_with_code(17818, 131072, 65536)
        admission = parse(canonical)
        layout = resident_layout(admission, len(canonical))
        self.assertGreater(layout.live_bytes + len(canonical), MAX_RESIDENT)
        self.assertLess(layout.resident_bytes, MAX_RESIDENT)
        self.assertEqual(
            reconstruct_package(
                compact_package(canonical), relocated_image(admission, 0x20000), 0x20000
            ),
            canonical,
        )
        with self.assertRaises(ValueError):
            package_with_code(17818, 131072, 262144)


class FinalizerImmutableElfTests(unittest.TestCase):
    def test_real_writable_elf_is_rejected_even_when_receipt_claims_zero_data(self) -> None:
        compiler = os.environ.get("ASPEX_ARM_CC") or shutil.which("arm-none-eabi-gcc")
        if compiler is None:
            self.skipTest("ARM GCC is required for the real ELF immutability gate")
        source_text = """
.syntax unified
.cpu arm926ej-s
.arm
.section .text.ax_runtime_dispatch,"ax",%progbits
.global ax_runtime_dispatch
.type ax_runtime_dispatch,%function
ax_runtime_dispatch:
  ldr r0, value_pointer
  bx lr
value_pointer: .word value
.size ax_runtime_dispatch,.-ax_runtime_dispatch
VALUE_SECTION
.p2align 3
value: .word 7
.section .bss,"aw",%nobits
.p2align 3
.space 8
"""
        with tempfile.TemporaryDirectory(prefix="aspex-finalizer-data-gate-") as temporary:
            root = Path(temporary)
            for writable in (False, True):
                with self.subTest(writable=writable):
                    directory = root / ("mutable" if writable else "immutable")
                    directory.mkdir()
                    source = directory / "fixture.S"
                    section = (
                        '.section .data,"aw",%progbits'
                        if writable
                        else ('.section .rodata,"a",%progbits')
                    )
                    source.write_text(source_text.replace("VALUE_SECTION", section))
                    elf = directory / "purge-core.elf"
                    subprocess.run(
                        [
                            compiler,
                            "-mcpu=arm926ej-s",
                            "-marm",
                            "-mfloat-abi=soft",
                            "-nostdlib",
                            "-Wl,--build-id=none,--emit-relocs",
                            "-Wl,-T," + str(ROOT / "integration/module.ld"),
                            str(source),
                            "-o",
                            str(elf),
                        ],
                        check=True,
                        capture_output=True,
                        text=True,
                    )
                    metadata = pack_axrt(elf, directory / "purge-core.axrt", 0x30137)
                    image = read_arm_image(elf, entry_symbol="ax_runtime_dispatch")
                    self.assertEqual(image["data"], 8 if writable else 0)
                    receipt = {"data_bytes": 0, "instruction_set": "arm"}
                    if writable:
                        with self.assertRaisesRegex(ValueError, "exact immutable ELF"):
                            validate_immutable_component(directory, receipt, metadata)
                    else:
                        validate_immutable_component(directory, receipt, metadata)
                        with self.assertRaisesRegex(ValueError, "exact immutable ELF"):
                            validate_immutable_component(
                                directory, {**receipt, "data_bytes": 8}, metadata
                            )


if __name__ == "__main__":
    unittest.main()
