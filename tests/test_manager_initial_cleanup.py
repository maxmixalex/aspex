"""First-stage preparation binds real codecs without claiming a device execution."""

from __future__ import annotations

import hashlib
import struct
import unittest
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

from aspex_manager.initial_cleanup import _maintenance_completion, _ready
from finalizer.admission import SEGMENTS, pack, parse
from finalizer.backup_inventory import VerifiedBackup
from finalizer.inventory_plan import actions, capsule
from finalizer.inventory_plan import encode as inventory_encode
from firmware.layout import image_layout
from migration.msc_format import context_record
from migration.removal_protocol import Binding, Phase, chain, decode, encode
from migration.snapshot import FileRecord
from tests.test_axrt import package
from tests.test_finalizer_inventory_plan import member
from tests.test_maintenance_inventory import helper, intent


def evidence() -> tuple[dict[Binding, bytes], tuple[bytes, ...]]:
    members = (
        member("AX3MIG0.DAT", b"AX3MIG0 DAT", 0),
        member("KEEP.TXT", b"KEEP    TXT", 1),
        member("ASPEXUSB.DAT", b"ASPEXUSBDAT", 2),
    )
    parts = {binding: bytes([binding + 1]) * 32 for binding in SEGMENTS}
    del parts[Binding.EXPECTED_CAPSULE]
    parts[Binding.FINALIZER_IMAGE] = bytes(package(revision=17818))
    parts[Binding.PLAN] = inventory_encode(members)
    return parts, actions(members)


def archive(phase: int = 3, sequence: int = 8) -> tuple[VerifiedBackup, tuple[FileRecord, ...]]:
    bank = helper()
    context = (
        struct.pack("<10I", 0x314D4341, 96, 1, 1, 1, 7, 8, 0, len(bank), 0x30000)
        + bytes(range(1, 17))
        + hashlib.sha256(bank).digest()
        + struct.pack("<2I", 3, 0)
    )
    backup = VerifiedBackup(
        Path("synthetic-backup"),
        "a" * 64,
        {
            "native": {
                "context": context_record(context),
                "complete_sha256": "b" * 64,
                "stream_sha256": "c" * 64,
            }
        },
        17818,
        (),
        {},
        {},
    )
    files = (
        FileRecord("AXMI0.dat", intent(bank, sequence=sequence - 1, phase=1, revision=17818)),
        FileRecord("AXMI1.dat", intent(bank, sequence=sequence, phase=phase, revision=17818)),
    )
    return backup, files


class InitialCleanup(unittest.TestCase):
    def test_preparation_chain_capsule_and_package_preserve_the_real_plan(self) -> None:
        segments, wires = evidence()
        ready, prefix = _ready(
            segments,
            wires,
            original_sha256=image_layout(17818).original_sha256,
            transaction=bytes(range(1, 17)),
            capture_sequence=8,
            boot_sequence=2,
        )
        self.assertEqual(
            [decode(raw).phase for raw in prefix],
            [
                Phase.PREPARING,
                Phase.PREPARING,
                Phase.CAPTURED,
                Phase.BACKUP_VERIFIED,
                Phase.AUTHORIZED,
                Phase.DATA_VERIFIED,
                Phase.FINAL_PURGE_READY,
            ],
        )
        for before, after in pairwise(prefix):
            chain(decode(before), decode(after))
            self.assertEqual(
                decode(after).hashes[Binding.PREVIOUS_RECORD], hashlib.sha256(before).digest()
            )
        self.assertEqual([decode(raw).generation for raw in prefix], list(range(1, 8)))
        first, second = (decode(raw) for raw in prefix[:2])
        self.assertEqual((first.capture_sequence, first.total), (0, 0))
        self.assertEqual((second.capture_sequence, second.total), (0, 0))
        self.assertEqual(first.hashes[:11], second.hashes[:11])
        self.assertEqual(ready.generation, 7)
        self.assertEqual((ready.cursor, ready.typed, ready.total), (0, 0, 2))
        self.assertEqual(ready.hashes[Binding.TERMINAL_INVENTORY], wires[-1][160:192])
        self.assertEqual(segments[Binding.EXPECTED_CAPSULE], capsule(ready, wires))
        raw = pack(
            ready,
            segments,
            original_bytes=2048,
            installed_bytes=4096,
            installed_sha256="d" * 64,
            source_nand_sha256="e" * 64,
        )
        admitted = parse(raw)
        self.assertEqual(admitted.ready_record, ready)
        self.assertIsNone(admitted.control_proof)
        self.assertEqual(admitted.segments[Binding.PLAN], segments[Binding.PLAN])
        changed = bytearray(raw)
        changed[-1] ^= 1
        with self.assertRaises(ValueError):
            parse(bytes(changed))

    def test_generation_six_is_rejected_without_changing_bound_evidence(self) -> None:
        segments, wires = evidence()
        ready, _ = _ready(
            segments,
            wires,
            original_sha256=image_layout(17818).original_sha256,
            transaction=bytes(range(1, 17)),
            capture_sequence=8,
            boot_sequence=2,
        )
        original = pack(
            ready,
            segments,
            original_bytes=2048,
            installed_bytes=4096,
            installed_sha256="d" * 64,
            source_nand_sha256="e" * 64,
        )
        # Re-encode a structurally valid record, including its CRC. Only its
        # generation differs; all evidence, extents and binding hashes remain.
        wrong = replace(ready, generation=6)
        encoded = encode(wrong)
        self.assertEqual(decode(encoded).hashes, ready.hashes)
        changed = original[:128] + encoded + original[640:]
        self.assertEqual(changed[:128], original[:128])
        self.assertEqual(changed[640:], original[640:])
        with self.assertRaisesRegex(ValueError, "READY"):
            parse(changed)
        with self.assertRaisesRegex(ValueError, "READY"):
            pack(
                wrong,
                segments,
                original_bytes=2048,
                installed_bytes=4096,
                installed_sha256="d" * 64,
                source_nand_sha256="e" * 64,
            )

    def test_invalid_identity_counts_and_record_links_remain_rejected(self) -> None:
        for transaction, capture, boot, empty in (
            (bytes(16), 8, 2, False),
            (b"x" * 16, 0, 2, False),
            (b"x" * 16, 8, 0, False),
            (b"x" * 16, 8, 2, True),
        ):
            with self.subTest(transaction=transaction, capture=capture, boot=boot, empty=empty):
                segments, wires = evidence()
                with self.assertRaises(ValueError):
                    _ready(
                        segments,
                        () if empty else wires,
                        original_sha256=image_layout(17818).original_sha256,
                        transaction=transaction,
                        capture_sequence=capture,
                        boot_sequence=boot,
                    )
        segments, wires = evidence()
        _, prefix = _ready(
            segments,
            wires,
            original_sha256=image_layout(17818).original_sha256,
            transaction=b"x" * 16,
            capture_sequence=8,
            boot_sequence=2,
        )
        final = decode(prefix[-1])
        hashes = list(final.hashes)
        hashes[Binding.PREVIOUS_RECORD] = b"z" * 32
        with self.assertRaises(ValueError):
            chain(decode(prefix[-2]), decode(encode(replace(final, hashes=tuple(hashes)))))

    def test_complete_archive_does_not_relabel_entered_as_native_terminal(self) -> None:
        for phase, sequence, terminal in ((3, 8, False), (4, 9, True)):
            backup, files = archive(phase, sequence)
            result = _maintenance_completion(backup, files)
            self.assertEqual(result["native_terminal_record"], terminal)
            self.assertTrue(result["complete_archive_verified"])
            self.assertFalse(result["normal_save_verified"])
            self.assertFalse(result["resident_writer_exclusion_verified"])
        for phase, sequence in ((1, 8), (2, 9), (3, 9), (4, 8), (5, 9), (6, 8)):
            with self.subTest(phase=phase, sequence=sequence):
                backup, files = archive(phase, sequence)
                with self.assertRaises(ValueError):
                    _maintenance_completion(backup, files)

    def test_other_helper_nonce_target_or_context_cannot_satisfy_completion(self) -> None:
        for change in ("helper", "nonce", "revision", "context", "missing"):
            with self.subTest(change=change):
                backup, files = archive()
                latest = bytearray(files[-1].data)
                if change == "missing":
                    files = files[:1]
                elif change == "context":
                    backup.receipt["native"] = {
                        "context": {"raw_context_hex": bytes(96).hex()},
                    }
                else:
                    import zlib

                    if change == "helper":
                        latest[64] ^= 1
                    elif change == "nonce":
                        latest[48] ^= 1
                    else:
                        struct.pack_into("<I", latest, 24, 19148)
                    struct.pack_into("<I", latest, 156, zlib.crc32(latest[:156]))
                    files = (files[0], FileRecord("AXMI1.dat", bytes(latest)))
                with self.assertRaises(ValueError):
                    _maintenance_completion(backup, files)
