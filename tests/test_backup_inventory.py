"""Real v4 stream/backup joined to sparse original-logical-volume reads."""

from __future__ import annotations

import hashlib
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from finalizer.backup_inventory import ACTIVE_NAME, capture, load_backup
from finalizer.inventory_plan import EOF_CLUSTER, decode
from migration.msc_archive import copy_backup
from migration.msc_format import decode_begin
from migration.msc_v2_records import decode_identity, u32
from tests.test_msc_v2 import open_record, seal_record
from tests.test_msc_v3 import binding_record
from tests.test_msc_v4 import begin_v4, dot, ending, finish, frame, member, raw, scope
from tests.test_native_volume import CLUSTER_BYTES, PARTITION, ROOT, SECTOR, SparseVolume
from tools.json_data import object_value

REVISION = 17818
PAYLOAD = b"Original Program and Note bytes stay exact.\n"
ACTIVE = (bytes(range(256)) * 272)[:69632]


def fixture(base: Path) -> tuple[SparseVolume, Path, str]:
    """Independent actual stream codecs; no fabricated verified-success object."""
    outer = member(0, 0, b"BACKUP", 0, 2, ROOT, directory=True)
    root = scope(REVISION, 2, 0)
    child = scope(REVISION, 3, 2, root, outer, 65)
    file = member(1, 2, b"USER.TXT", len(PAYLOAD), 3, 65, dot(1, 0))
    active = member(2, 1, b"ASPEXUSB.DAT", len(ACTIVE), 4, ROOT, outer[112:144])
    root_slots = [
        raw(0, ROOT, outer[112:144]),
        raw(1, ROOT, active[112:144]),
        raw(2, ROOT, bytes(32)),
    ]
    child_slots = [
        raw(0, 65, dot(0, 2)),
        raw(1, 65, dot(1, 0)),
        raw(2, 65, file[112:144]),
        raw(3, 65, bytes(32)),
    ]

    def census(kind: int, sid: int, slots: list[bytes]) -> list[bytes]:
        return [frame(kind, sid, row, offset=u32(row, 0), attributes=0) for row in slots]

    opened = bytearray(open_record(file))
    struct.pack_into("<i", opened, 52, 4)
    bound = bytearray(binding_record(file, bytes(opened), 3))
    bound[:8] = b"AXHNDL02"
    struct.pack_into("<I", bound, 12, 2)
    struct.pack_into("<I", bound, 16, REVISION)
    preceding = decode_identity(file).slots[1]
    bound[113] = preceding.token_high >> 12
    struct.pack_into("<2I", bound, 140, preceding.token_low, preceding.token_high & 4095)
    frames = [
        frame(6, 0, bytes(400), attributes=2),
        frame(7, 0, begin_v4(REVISION)[64:160], attributes=1),
        frame(15, 0, root, attributes=1),
        *census(17, 0, root_slots),
        frame(14, 0, outer, total=0, attributes=0x10),
        frame(15, 1, child, attributes=1),
        *census(17, 1, child_slots),
        frame(9, 1, file, total=len(PAYLOAD)),
        frame(10, 1, bytes(opened), total=len(PAYLOAD)),
        frame(13, 1, bytes(bound), total=len(PAYLOAD)),
        frame(1, 1, PAYLOAD, total=len(PAYLOAD)),
        frame(11, 1, seal_record(file, PAYLOAD), total=len(PAYLOAD), offset=len(PAYLOAD)),
        *census(18, 1, child_slots),
        frame(16, 1, ending(child, child_slots, 1, 2, REVISION), attributes=0),
        frame(9, 2, active, total=len(ACTIVE)),
        frame(8, 2, total=len(ACTIVE)),
        frame(11, 2, seal_record(active, b"", excluded=True), total=len(ACTIVE)),
        *census(18, 0, root_slots),
        frame(2, 0, ending(root, root_slots, 2, 1, REVISION), attributes=0),
    ]
    data, complete = finish(frames, REVISION, files=3)
    mounted = base / "mounted"
    relative = Path("System") / "Maintenance" / decode_begin(data[:256]).directory
    directory = mounted / relative
    directory.mkdir(parents=True)
    (directory / "native.axs").write_bytes(data)
    (directory / "complete.axc").write_bytes(complete)
    (mounted / "User.txt").write_bytes(b"FAT user file also retained")
    backup = base / "backup"
    # A unit test has no physical MSC mount. Only the distinct-filesystem probe
    # is replaced; both full source passes and independent backup parsing run.
    with patch("migration.msc_archive.separate_destination"):
        receipt = copy_backup(mounted, relative, backup)

    source = SparseVolume()
    source.link(2, 0xFFFF)
    source.link(3, 0xFFF8)
    chain = (4, 6, 8, 10, 12)
    for at, cluster in enumerate(chain):
        source.link(cluster, chain[at + 1] if at + 1 < len(chain) else 0xFFFF)
        chunk = ACTIVE[at * CLUSTER_BYTES : (at + 1) * CLUSTER_BYTES]
        for index in range(0, len(chunk), SECTOR):
            source.sectors[source.cluster_start(cluster) + index // SECTOR] = chunk[
                index : index + SECTOR
            ].ljust(SECTOR, b"S")
    source.secondary[:] = source.fat
    source.sectors[PARTITION + ROOT] = b"".join(row[12:] for row in root_slots).ljust(SECTOR, b"\0")
    source.sectors[source.cluster_start(2)] = b"".join(row[12:] for row in child_slots).ljust(
        SECTOR, b"\0"
    )
    source.sectors[source.cluster_start(3)] = PAYLOAD.ljust(SECTOR, b"S")
    return source, backup, str(receipt["receipt_sha256"])


class BackupInventory(unittest.TestCase):
    def test_native_tree_and_fragmented_active_file_join_without_guest_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source, path, receipt = fixture(base)
            backup = load_backup(path, receipt)
            # The real stream emits the directory only after its child file.
            # The loader reconstructs parents first from sealed global ordinals.
            self.assertEqual([m.identity.ordinal for m in backup.members], [0, 1, 2])
            result = capture(source.open(), backup, base / "current")
            roots, tree = decode(result.inventory)
            self.assertEqual((roots, tree), (result.roots, result.tree))
            self.assertEqual(len(roots), 1)
            self.assertEqual(roots[0].name, ACTIVE_NAME)
            self.assertEqual(roots[0].links, ((4, 6), (6, 8), (8, 10), (10, 12), (12, EOF_CLUSTER)))
            self.assertEqual(result.active_container.read_bytes(), ACTIVE)
            self.assertEqual(len(tree), 2)
            self.assertTrue(tree[0].directory)
            self.assertEqual(tree[1].parent_index, 0)
            self.assertEqual(tree[1].member.sha256, hashlib.sha256(PAYLOAD).digest())
            self.assertEqual(tree[0].dot.token, (65, 0))
            self.assertEqual(tree[0].dotdot.token, (65, 32))
            self.assertFalse(result.summary["device_writes_performed"])
            self.assertFalse(result.summary["removal_authorized"])
            self.assertEqual(result.summary["original_payload_bytes_matched"], len(PAYLOAD))

    def test_changed_original_content_never_publishes_inventory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source, path, receipt = fixture(base)
            address = source.cluster_start(3)
            source.sectors[address] = b"!" + source.sectors[address][1:]
            output = base / "changed"
            with self.assertRaisesRegex(ValueError, "content differs"):
                capture(source.open(), load_backup(path, receipt), output)
            self.assertFalse((output / "inventory.bin").exists())
            self.assertFalse((output / "census.json").exists())

    def test_changed_live_slot_stops_before_payload_or_container_copy(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source, path, receipt = fixture(base)
            address = source.cluster_start(2)
            data = bytearray(source.sectors[address])
            data[2 * 32 + 22] ^= 1  # Actual SFN timestamp, not the displayed name.
            source.sectors[address] = bytes(data)
            output = base / "changed"
            with self.assertRaisesRegex(ValueError, "identity differs"):
                capture(source.open(), load_backup(path, receipt), output)
            self.assertFalse((output / "active-container.dat").exists())
            self.assertFalse(any(start == source.cluster_start(3) for start, _ in source.calls))

    def test_inherited_mirror_difference_is_preserved_without_repair(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source, path, receipt = fixture(base)
            source.secondary[1000] = 7
            original = bytes(source.secondary)
            result = capture(source.open(), load_backup(path, receipt), base / "current")
            self.assertEqual(source.secondary, original)
            metadata = object_value(result.summary["logical_volume"])
            self.assertEqual(metadata["fat_copy_difference_bytes"], 1)

    def test_reused_output_and_unverified_archive_cannot_start_a_new_capture(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            source, path, receipt = fixture(base)
            backup = load_backup(path, receipt)
            output = base / "existing"
            output.mkdir()
            volume = source.open()
            count = len(source.calls)
            with self.assertRaises(FileExistsError):
                capture(volume, backup, output)
            self.assertEqual(len(source.calls), count)
            with self.assertRaisesRegex(ValueError, "receipt SHA-256"):
                load_backup(path, "0" * 64)


if __name__ == "__main__":
    unittest.main()
