"""Complete archive ownership with fake native handles and optional real NTFS."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_msc_v4 import begin_v4, finish, fixture
from tests.test_windows_transaction_directory import Boundary
from tools.windows_archive import ArchiveOwner
from tools.windows_transaction_directory import REPARSE


class Files(Boundary):
    def __init__(self) -> None:
        super().__init__()
        self.receipt = {"schema": "test fixture"}
        self.receipt_raw = json.dumps(self.receipt).encode()
        root = self.open_root("C:\\")
        backup = self.create_directory(root, "C:\\", "backup")
        for name, data in (("receipt.json", self.receipt_raw), ("fat-manifest.jsonl", b"manifest")):
            handle = self.open_file(backup, name, "create")
            self.write(handle, data)
            self.close(handle)
        for name in ("fat", "native"):
            directory = self.create_directory(backup, "C:\\backup", name)
            names = ["00000000.dat"] + (
                ["template.dat", "manifest.jsonl"] if name == "native" else []
            )
            for leaf in names:
                handle = self.open_file(directory, leaf, "create")
                self.write(handle, b"payload")
                self.close(handle)
            self.close(directory)
        self.close(backup)
        self.close(root)
        self.events.clear()
        self.closes.clear()

    def read_chunk(self, handle: int, length: int) -> bytes:
        return self.read(handle, length)

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.receipt_raw).hexdigest()


class ArchiveOwnerTests(unittest.TestCase):
    def test_flush_precedes_native_locks_and_read_only_revalidation_holds_every_file(self) -> None:
        api = Files()
        path = Path(r"C:\backup")

        def flush(_: Path, expected: str) -> dict[str, object]:
            self.assertEqual(expected, api.digest)
            self.assertEqual(api.handles, {})
            api.event("verified-and-flushed")
            return {"receipt_sha256": expected, "receipt": api.receipt}

        def reread(_: Path, receipt: dict[str, object]) -> None:
            self.assertEqual(receipt, api.receipt)
            held = {api.nodes[node].name for node in api.handles.values()}
            self.assertEqual(
                held,
                {
                    "C:\\",
                    "backup",
                    "fat",
                    "native",
                    "receipt.json",
                    "fat-manifest.jsonl",
                    "00000000.dat",
                    "template.dat",
                    "manifest.jsonl",
                },
            )
            self.assertEqual(api.events[0], "verified-and-flushed")
            self.assertEqual(api.events.count("open-read"), 6)
            self.assertFalse(
                any(event in ("open-create", "write", "flush-file") for event in api.events)
            )

        with (
            patch("tools.windows_archive.verify_backup", side_effect=flush),
            patch("tools.windows_archive.verify_components", side_effect=reread) as verify,
        ):
            with ArchiveOwner(path, api=api) as owner:
                with self.assertRaises(OSError):
                    owner.check()
                result = owner.verify(api.digest)
                self.assertEqual(result["receipt_sha256"], api.digest)
                owner.check()
                verify.assert_called_once()
                with self.assertRaisesRegex(OSError, "already attempted"):
                    owner.verify(api.digest)
        self.assertEqual(api.handles, {})

    def test_bad_first_verification_never_opens_native_backup_members(self) -> None:
        api = Files()
        with (
            ArchiveOwner(Path(r"C:\backup"), api=api) as owner,
            patch("tools.windows_archive.verify_backup", side_effect=ValueError("hash mismatch")),
        ):
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                owner.verify(api.digest)
        self.assertEqual(api.events, [])

    def test_receipt_change_links_reparse_and_extra_members_are_rejected(self) -> None:
        for failure in ("receipt", "hardlink", "reparse", "extra"):
            api = Files()

            def flush(
                _: Path, expected: str, api: Files = api, failure: str = failure
            ) -> dict[str, object]:
                if failure == "receipt":
                    next(
                        node for node in api.nodes.values() if node.name == "receipt.json"
                    ).content = b"{}"
                elif failure == "hardlink":
                    next(
                        node for node in api.nodes.values() if node.name == "00000000.dat"
                    ).links = 2
                elif failure == "reparse":
                    next(
                        node for node in api.nodes.values() if node.name == "fat"
                    ).extra_attributes = REPARSE
                else:
                    parent = next(node.index for node in api.nodes.values() if node.name == "fat")
                    api.entries[parent, "unexpected.txt"] = parent
                return {"receipt_sha256": expected, "receipt": api.receipt}

            with (
                self.subTest(failure=failure),
                ArchiveOwner(Path(r"C:\backup"), api=api) as owner,
                patch("tools.windows_archive.verify_backup", side_effect=flush),
                patch("tools.windows_archive.verify_components") as verify,
            ):
                with self.assertRaises((OSError, ValueError)):
                    owner.verify(api.digest)
                verify.assert_not_called()
            self.assertEqual(api.handles, {})

    def test_identity_and_directory_changes_are_checked_after_verification(self) -> None:
        for changed in ("member", "size"):
            api = Files()
            with (
                ArchiveOwner(Path(r"C:\backup"), api=api) as owner,
                patch("tools.windows_archive.verify_backup", return_value={"receipt": api.receipt}),
                patch("tools.windows_archive.verify_components"),
            ):
                owner.verify(api.digest)
                node = next(node for node in api.nodes.values() if node.name == "00000000.dat")
                if changed == "size":
                    node.content += b"changed"
                else:
                    parent = next(
                        key[0] for key, value in api.entries.items() if value == node.index
                    )
                    api.entries[parent, "00000001.dat"] = node.index
                with self.assertRaises(OSError):
                    owner.check()

    def test_large_archive_read_checks_do_not_rescan_but_completion_detects_new_members(
        self,
    ) -> None:
        api = Files()
        root = api.open_root("C:\\")
        backup = api.open_directory(root, "backup")
        native = api.open_directory(backup, "native")
        for index in range(1, 513):
            api.close(api.open_file(native, f"{index:08x}.dat", "create"))
        for handle in (native, backup, root):
            api.close(handle)
        with (
            ArchiveOwner(Path(r"C:\backup"), api=api) as owner,
            patch("tools.windows_archive.verify_backup", return_value={"receipt": api.receipt}),
            patch("tools.windows_archive.verify_components"),
        ):
            owner.verify(api.digest)
            with (
                patch.object(api, "identity", wraps=api.identity) as identity,
                patch.object(api, "names", wraps=api.names) as names,
            ):
                for _ in range(4096):
                    owner.check_retained()
                identity.assert_not_called()
                names.assert_not_called()
                owner.check()
                assert owner.retained is not None
                self.assertEqual(identity.call_count, len(owner.retained.handles))
                self.assertEqual(names.call_count, 3)
            parent = next(node.index for node in api.nodes.values() if node.name == "native")
            # NTFS permits additions to a held directory, so full boundary
            # enumeration remains necessary even with all existing files held.
            api.entries[parent, "unexpected.dat"] = parent
            owner.check_retained()
            with self.assertRaisesRegex(OSError, "members changed"):
                owner.check()
            with self.assertRaises(OSError):
                owner.check_retained()

    def test_retained_read_check_rejects_every_unavailable_owner_state(self) -> None:
        api = Files()
        with (
            ArchiveOwner(Path(r"C:\backup"), api=api) as owner,
            patch("tools.windows_archive.verify_backup", return_value={"receipt": api.receipt}),
            patch("tools.windows_archive.verify_components"),
        ):
            with self.assertRaises(OSError):
                owner.check_retained()
            owner.verify(api.digest)
            held = owner.retained
            assert held is not None
            cases: tuple[tuple[object, str, object], ...] = (
                (owner, "verified", False),
                (owner, "started", False),
                (owner, "failed", True),
                (owner, "owner", -1),
                (owner, "retained", None),
                (owner, "members", {}),
                (held, "failed", True),
                (held, "close_failed", True),
                (held, "owner", -1),
                (held, "handles", []),
                (held, "files", {}),
            )
            for target, field, value in cases:
                with (
                    self.subTest(target=type(target).__name__, field=field),
                    patch.object(target, field, value),
                    self.assertRaises(OSError),
                ):
                    owner.check_retained()
            owner.check_retained()
        with self.assertRaises(OSError):
            owner.check_retained()

    def test_uncertain_close_keeps_owner_and_never_repeats_native_close(self) -> None:
        api = Files()
        owner = ArchiveOwner(Path(r"C:\backup"), api=api)
        with (
            patch("tools.windows_archive.verify_backup", return_value={"receipt": api.receipt}),
            patch("tools.windows_archive.verify_components"),
        ):
            owner.verify(api.digest)

        def fail(event: str) -> None:
            if event == "close":
                raise OSError("uncertain native close")

        api.fail = fail
        with self.assertRaises(OSError):
            owner.close()
        count = len(api.closes)
        with self.assertRaises(OSError):
            owner.close()
        self.assertEqual(len(api.closes), count)
        self.assertIsNotNone(owner.retained)
        with self.assertRaises(OSError):
            owner.check_retained()

    @unittest.skipUnless(sys.platform == "win32", "Actual NTFS sharing is checked on Windows")
    def test_real_ntfs_archive_blocks_write_and_replacement_until_release(self) -> None:
        from migration.msc_archive import copy_backup
        from migration.msc_format import decode_begin

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mount = root / "mount"
            relative = Path("System/Maintenance") / decode_begin(begin_v4()).directory
            capture = mount / relative
            capture.mkdir(parents=True)
            stream, footer = finish(fixture())
            (capture / "native.axs").write_bytes(stream)
            (capture / "complete.axc").write_bytes(footer)
            output = root / "backup"
            with patch("migration.msc_archive.separate_destination"):
                saved = copy_backup(mount, relative, output)
            with ArchiveOwner(output) as owner:
                owner.verify(str(saved["receipt_sha256"]))
                payload = output / "native/00000002.dat"
                with self.assertRaises(OSError):
                    payload.write_bytes(b"changed")
                with self.assertRaises(OSError):
                    payload.rename(payload.with_name("replacement.dat"))
                owner.check()


if __name__ == "__main__":
    unittest.main()
