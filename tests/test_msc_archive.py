"""Disk-format and host backup contracts using synthetic local files, not hardware."""

from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import struct
import tempfile
import unittest
import zlib
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from migration.msc_archive import (
    copy_backup,
    copy_file,
    file_identity,
    scan_tree,
    separate_destination,
    verify_backup,
    walk_tree,
)
from migration.msc_format import decode_begin, decode_complete, scan_native, sync_directory


class DirectorySyncTests(unittest.TestCase):
    def test_windows_cached_directory_metadata_does_not_replace_real_file_identity(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "payload.dat"
            source.write_bytes(b"retained payload")
            actual = source.stat()
            cached = SimpleNamespace(
                st_mode=actual.st_mode,
                st_dev=0,
                st_ino=0,
                st_nlink=0,
                st_size=actual.st_size,
                st_mtime_ns=actual.st_mtime_ns,
            )
            entry = SimpleNamespace(name=source.name, stat=lambda **_: cached)
            with patch("migration.msc_archive.os.scandir", return_value=nullcontext([entry])):
                rows = list(walk_tree(root))
            self.assertEqual(len(rows), 1)
            _, path, expected = rows[0]
            self.assertEqual(file_identity(expected), file_identity(actual))
            self.assertEqual(
                copy_file(path, None, expected),
                (len(b"retained payload"), hashlib.sha256(b"retained payload").hexdigest()),
            )
            # An equal-size replacement with the same mtime must still fail
            # the retained device/inode identity check after enumeration.
            source.rename(root / "previous.dat")
            source.write_bytes(b"different bytes!")
            self.assertEqual(source.stat().st_size, actual.st_size)
            os.utime(source, ns=(actual.st_atime_ns, actual.st_mtime_ns))
            with self.assertRaisesRegex(ValueError, "after directory enumeration"):
                copy_file(source, None, expected)

    def test_posix_sync_retains_directory_flag_and_closes_on_failure(self) -> None:
        directory = Path("backup")
        for failure in (None, OSError("flush failed")):
            with (
                self.subTest(failure=failure),
                patch("migration.msc_format.os.name", "posix"),
                patch("migration.msc_format.os.O_DIRECTORY", 0x10000, create=True),
                patch("migration.msc_format.os.O_RDONLY", 0),
                patch("migration.msc_format.os.open", return_value=17) as opened,
                patch("migration.msc_format.os.fsync", side_effect=failure) as synced,
                patch("migration.msc_format.os.close") as closed,
            ):
                if failure is None:
                    sync_directory(directory)
                else:
                    with self.assertRaisesRegex(OSError, "flush failed"):
                        sync_directory(directory)
                opened.assert_called_once_with(directory, 0x10000)
                synced.assert_called_once_with(17)
                closed.assert_called_once_with(17)

    def test_missing_posix_directory_flag_fails_before_open(self) -> None:
        directory = Path("backup")
        with (
            patch("migration.msc_format.os.name", "posix"),
            patch("migration.msc_format.os.O_DIRECTORY", None, create=True),
            patch("migration.msc_format.os.open") as opened,
            self.assertRaisesRegex(OSError, "directory-open support"),
        ):
            sync_directory(directory)
        opened.assert_not_called()

    def test_windows_keeps_existing_no_directory_descriptor_behavior(self) -> None:
        directory = Path("backup")
        with (
            patch("migration.msc_format.os.name", "nt"),
            patch("migration.msc_format.os.O_DIRECTORY", None, create=True),
            patch("migration.msc_format.os.open") as opened,
            patch("migration.msc_format.os.fsync") as synced,
        ):
            sync_directory(directory)
        opened.assert_not_called()
        synced.assert_not_called()


def context() -> bytes:
    data = struct.pack("<10I", 0x314D4341, 96, 1, 1, 1, 7, 13, 0, 3664, 0x30000)
    return data + bytes(range(1, 17)) + bytes(range(1, 33)) + struct.pack("<2I", 3, 0)


def begin() -> bytes:
    data = bytearray(256)
    data[:8] = b"AXMSCAP1"
    name = "ASPEXUSB.DAT".encode("utf-16le")
    struct.pack_into(
        "<14I", data, 8, 1, 256, 560, 4096, 1, 19148, 69632, 128, 4, 0, 0, 1, len(name), 0
    )
    data[64:160] = context()
    data[160 : 160 + len(name)] = name
    struct.pack_into("<I", data, 252, zlib.crc32(data[:252]))
    return bytes(data)


def frame(
    kind: int,
    index: int,
    *,
    data: bytes = b"",
    name: str = "",
    total: int | None = None,
    offset: int = 0,
    attributes: int = 0x20,
) -> bytes:
    raw_name = name.encode("utf-16le", "surrogatepass")
    header = struct.pack(
        "<8IiI",
        0x31434D41,
        kind,
        index,
        len(data) if total is None else total,
        offset,
        len(data),
        attributes,
        len(raw_name),
        0,
        0,
    )
    return header + raw_name.ljust(520, b"\0") + data


def finish(frames: list[bytes], count: int, header: bytes | None = None) -> tuple[bytes, bytes]:
    numbered = []
    for index, item in enumerate(frames):
        numbered.append(item[:36] + struct.pack("<I", index) + item[40:])
    stream = (begin() if header is None else header) + b"".join(numbered)
    complete = bytearray(96)
    complete[:8] = b"AXMSEND1"
    struct.pack_into("<6I", complete, 8, 1, 96, len(stream), len(frames), count, 1)
    complete[32:64] = hashlib.sha256(stream).digest()
    struct.pack_into("<I", complete, 64, 13)
    complete[68:84] = bytes(range(1, 17))
    struct.pack_into("<I", complete, 92, zlib.crc32(complete[:92]))
    return stream, bytes(complete)


def fixture(*, alias: bool = False) -> tuple[bytes, bytes, list[bytes]]:
    payload = bytes(range(256)) * 20 + b"x"
    frames = [
        frame(6, 0, data=bytes(400), attributes=2),
        frame(7, 0, data=context(), attributes=1),
        frame(1, 0, name="CON.hpnote", data=payload[:4096], total=len(payload)),
        frame(1, 0, name="CON.hpnote", data=payload[4096:], total=len(payload), offset=4096),
        frame(8, 1, name="ASPEXUSB.DAT", total=69632),
        frame(1, 2, name="空🙂.dat"),
    ]
    if alias:
        frames += [
            frame(4, 3, name="prefix", data="PREFIX~1.DAT".encode("utf-16le"), total=4),
            frame(1, 3, name="prefix", data=b"keep"),
        ]
    count = 4 if alias else 3
    frames.append(frame(2, count, attributes=0))
    stream, complete = finish(frames, count)
    return stream, complete, frames


def mounted_fixture(root: Path, *, alias: bool = False) -> tuple[Path, Path]:
    mount = root / "mounted"
    capture = Path("System/Maintenance") / decode_begin(begin()).directory
    directory = mount / capture
    directory.mkdir(parents=True)
    stream, complete, _ = fixture(alias=alias)
    (directory / "native.axs").write_bytes(stream)
    (directory / "complete.axc").write_bytes(complete)
    (mount / "Documents/empty").mkdir(parents=True)
    (mount / "Documents/阅读.txt").write_bytes(b"ordinary shared bytes")
    (mount / ".hidden").write_bytes(b"hidden bytes are included")
    return mount, capture


class MSCFormatTests(unittest.TestCase):
    def test_headers_bind_capacity_context_and_zero_padding(self) -> None:
        original = begin()
        parsed = decode_begin(original)
        self.assertEqual(parsed.backing_bytes, 4096 + 512 * parsed.sectors)
        self.assertEqual(parsed.directory, "0000000d-0102030405060708090a0b0c0d0e0f10")
        grown = bytearray(original)
        struct.pack_into("<I", grown, 32, parsed.backing_bytes + 512)
        struct.pack_into("<I", grown, 252, zlib.crc32(grown[:252]))
        self.assertEqual(decode_begin(bytes(grown)).backing_bytes, parsed.backing_bytes + 512)
        for offset, value in (
            (32, 65536),
            (32, 69633),
            (36, 0xFFFFFFFF),
            (48, 1),
            (52, 2),
            (56, 25),
            (60, 1),
            (224, 1),
        ):
            changed = bytearray(original)
            struct.pack_into("<I", changed, offset, value)
            struct.pack_into("<I", changed, 252, zlib.crc32(changed[:252]))
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                decode_begin(bytes(changed))
        for count in range(256):
            with self.assertRaises(ValueError):
                decode_begin(original[:count])

    def test_chunked_files_empty_files_and_windows_names_use_indexed_payloads(self) -> None:
        stream, completed, _ = fixture()
        with tempfile.TemporaryDirectory() as temporary:
            out = Path(temporary) / "native"
            result = scan_native(io.BytesIO(stream), decode_complete(completed), destination=out)
            self.assertEqual(result["archived_original_files"], 2)
            self.assertEqual(result["native_name_proof"], "original-api-no-alias")
            self.assertFalse(result["conversion_authorized"])
            self.assertEqual((out / "00000000.dat").read_bytes(), bytes(range(256)) * 20 + b"x")
            self.assertEqual((out / "00000002.dat").read_bytes(), b"")
            self.assertEqual(
                scan_native(io.BytesIO(stream), decode_complete(completed), verify_payloads=out),
                result,
            )
            self.assertFalse((out / "CON.hpnote").exists())
            (out / "00000002.dat").write_bytes(b"corrupted")
            with self.assertRaisesRegex(ValueError, "readback"):
                scan_native(io.BytesIO(stream), decode_complete(completed), verify_payloads=out)

    def test_decoder_accepts_bounded_partial_host_reads(self) -> None:
        class Partial(io.BytesIO):
            def read(self, size: int | None = -1) -> bytes:
                return super().read(7 if size is None or size < 0 else min(size, 7))

        stream, completed, _ = fixture()
        self.assertEqual(
            scan_native(Partial(stream), decode_complete(completed)),
            scan_native(io.BytesIO(stream), decode_complete(completed)),
        )

    def test_alias_is_preserved_as_unresolved_not_a_conversion_grant(self) -> None:
        stream, completed, _ = fixture(alias=True)
        result = scan_native(io.BytesIO(stream), decode_complete(completed))
        self.assertEqual(result["native_name_proof"], "alias-unresolved")
        self.assertEqual(result["alias_observations"], 1)
        self.assertFalse(result["conversion_authorized"])

    def test_missing_repeated_or_changed_exclusion_and_payload_extents_fail(self) -> None:
        _, _, original = fixture()
        variants = [original[:4] + original[5:], [*original[:5], original[4], *original[5:]]]
        for index, offset, value in (
            (4, 12, 69633),
            (4, 8, 0),
            (3, 16, 4095),
            (2, 20, 4097),
            (2, 24, 0x10),
            (2, 28, 519),
        ):
            modified = list(original)
            value_frame = bytearray(modified[index])
            struct.pack_into("<I", value_frame, offset, value)
            modified[index] = bytes(value_frame)
            variants.append(modified)
        variants.append([*original[:-1], frame(1, 3, name="con.hpnote"), frame(2, 4, attributes=0)])
        for frames in variants:
            stream, completed = finish(frames, 3)
            with self.subTest(frames=len(frames)), self.assertRaises(ValueError):
                scan_native(io.BytesIO(stream), decode_complete(completed))

    def test_complete_record_and_exact_stream_are_both_required(self) -> None:
        stream, completed, _ = fixture()
        for count in range(96):
            with self.assertRaises(ValueError):
                decode_complete(completed[:count])
        for data in (stream[:-1], stream + b"x", stream[:900] + b"x" + stream[901:]):
            with self.assertRaises(ValueError):
                scan_native(io.BytesIO(data), decode_complete(completed))
        changed = bytearray(completed)
        struct.pack_into("<I", changed, 64, 14)
        struct.pack_into("<I", changed, 92, zlib.crc32(changed[:92]))
        with self.assertRaisesRegex(ValueError, "another startup"):
            scan_native(io.BytesIO(stream), decode_complete(bytes(changed)))


class MSCBackupTests(unittest.TestCase):
    def test_two_pass_external_backup_and_independent_verify(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mount, capture = mounted_fixture(root)
            output = root / "backup"
            with patch("migration.msc_archive.separate_destination"):
                result = copy_backup(mount, capture, output)
            self.assertEqual(verify_backup(output, str(result["receipt_sha256"])), result)
            with (
                patch("migration.msc_format.os.fsync", side_effect=OSError("cached flush failure")),
                self.assertRaises(OSError),
            ):
                verify_backup(output, str(result["receipt_sha256"]))
            self.assertEqual(verify_backup(output, str(result["receipt_sha256"])), result)
            receipt = json.loads((output / "receipt.json").read_text())
            self.assertFalse(receipt["conversion_authorized"])
            self.assertFalse(receipt["native"]["context"]["device_identity_authenticated"])
            self.assertEqual(receipt["guarantee_level"], "logical-tree")
            rows = [
                json.loads(line)
                for line in (output / "fat-manifest.jsonl").read_text().splitlines()
            ]
            self.assertIn(".hidden", {row["path"] for row in rows})
            self.assertIn("Documents/empty", {row["path"] for row in rows})
            self.assertEqual(
                {path.name for path in (mount / capture).iterdir()},
                {"native.axs", "complete.axc"},
            )
            victim = next(row for row in rows if row["path"] == "Documents/阅读.txt")
            (output / "fat" / victim["payload"]).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "payload differs"):
                verify_backup(output, str(result["receipt_sha256"]))

    def test_alias_backup_remains_unapproved_and_receipt_changes_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mount, capture = mounted_fixture(root, alias=True)
            output = root / "backup"
            with patch("migration.msc_archive.separate_destination"):
                result = copy_backup(mount, capture, output)
            receipt = json.loads((output / "receipt.json").read_text())
            self.assertEqual(receipt["native_name_proof"], "alias-unresolved")
            receipt["conversion_authorized"] = True
            (output / "receipt.json").write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, "SHA-256 changed"):
                verify_backup(output, str(result["receipt_sha256"]))
            with self.assertRaisesRegex(ValueError, "overstated"):
                verify_backup(output)

    def test_changed_source_or_completion_retains_partial_without_receipt(self) -> None:
        for change_complete in (False, True):
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                mount, capture = mounted_fixture(root)
                output = root / "backup"

                def changing_scan(
                    source: Path,
                    selected: str,
                    destination: Path | None = None,
                    *,
                    source_mount: Path = mount,
                    source_capture: Path = capture,
                    modify_complete: bool = change_complete,
                ) -> dict[str, object]:
                    value = scan_tree(source, selected, destination)
                    if destination:
                        target = (
                            source_mount / source_capture / "complete.axc"
                            if modify_complete
                            else source_mount / "Documents/阅读.txt"
                        )
                        target.write_bytes(target.read_bytes() + b"changed")
                    return value

                with (
                    patch("migration.msc_archive.separate_destination"),
                    patch("migration.msc_archive.scan_tree", side_effect=changing_scan),
                    self.assertRaises(ValueError),
                ):
                    copy_backup(mount, capture, output)
                self.assertTrue((output / "native").is_dir())
                self.assertFalse((output / "receipt.json").exists())

    def test_symlinks_output_reuse_same_device_and_write_failure_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mount, capture = mounted_fixture(root)
            with self.assertRaisesRegex(ValueError, "distinct"):
                separate_destination(mount, root / "backup")
            with self.assertRaises(ValueError):
                separate_destination(mount, mount / "backup")
            with self.assertRaises(FileExistsError):
                separate_destination(mount, mount)
            (mount / "Documents/unsafe").symlink_to(root / "outside")
            with (
                patch("migration.msc_archive.separate_destination"),
                self.assertRaisesRegex(ValueError, "symlinks"),
            ):
                copy_backup(mount, capture, root / "links")
            (mount / "Documents/unsafe").unlink()
            with (
                patch("migration.msc_archive.separate_destination"),
                patch("migration.msc_archive.copy_file", side_effect=OSError(errno.ENOSPC, "full")),
                self.assertRaises(OSError),
            ):
                copy_backup(mount, capture, root / "full")
            self.assertFalse((root / "full/receipt.json").exists())
            self.assertEqual((mount / "Documents/阅读.txt").read_bytes(), b"ordinary shared bytes")
            with (
                patch("migration.msc_archive.separate_destination"),
                patch("migration.msc_format.os.fsync", side_effect=OSError("flush failed")),
                self.assertRaises(OSError),
            ):
                copy_backup(mount, capture, root / "flush")
            self.assertFalse((root / "flush/receipt.json").exists())


if __name__ == "__main__":
    unittest.main()
