"""Real Journal transitions with a fake native boundary; optional actual NTFS smoke."""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
import unittest
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import Mock, patch

from tests.test_model_deploy_journal import BINDINGS, PROOF, SEED, fixture_bytes, synthetic_plan
from tools import model_deploy_journal as journal
from tools.windows_transaction_directory import (
    DIRECTORY,
    REPARSE,
    FileInfo,
    Identity,
    IoStatus,
    Native,
    ObjectAttributes,
    RenameInfo,
    UnicodeString,
    UnknownCloseError,
    WindowsDirectory,
    components,
)


@dataclass
class Node:
    index: int
    name: str
    directory: bool
    content: bytes = b""
    links: int = 1
    private: bool = True
    extra_attributes: int = 0


class Boundary:
    def __init__(self) -> None:
        self.nodes = {1: Node(1, "C:\\", True)}
        self.entries: dict[tuple[int, str], int] = {}
        self.handles: dict[int, int] = {}
        self.next_handle = 10
        self.next_node = 2
        self.events: list[str] = []
        self.fail: Callable[[str], None] = lambda event: None
        self.closes: list[int] = []

    def event(self, value: str) -> None:
        self.events.append(value)
        self.fail(value)

    def handle(self, node: int) -> int:
        self.next_handle += 1
        self.handles[self.next_handle] = node
        return self.next_handle

    def node(self, handle: int) -> Node:
        return self.nodes[self.handles[handle]]

    def make(self, parent: int, name: str, directory: bool) -> int:
        key = (self.handles[parent], name)
        if key in self.entries:
            raise FileExistsError(name)
        index = self.next_node
        self.next_node += 1
        self.nodes[index] = Node(index, name, directory)
        self.entries[key] = index
        return self.handle(index)

    def open_root(self, path: str) -> int:
        self.event("root")
        return self.handle(1)

    def open_directory(self, parent: int, name: str) -> int:
        self.event("open-directory")
        return self.handle(self.entries[self.handles[parent], name])

    def create_directory(self, parent: int, parent_path: str, name: str) -> int:
        self.event("create-directory-write-through")
        return self.make(parent, name, True)

    def open_file(self, parent: int, name: str, mode: str) -> int:
        self.event("open-" + mode)
        key = self.handles[parent], name
        if mode == "create" or (mode == "lock" and key not in self.entries):
            return self.make(parent, name, False)
        index = self.entries[key]
        if mode == "lock" and index in self.handles.values():
            raise OSError("exclusive lock is held")
        return self.handle(index)

    def identity(self, handle: int) -> Identity:
        node = self.node(handle)
        return Identity(
            1,
            node.index,
            (DIRECTORY if node.directory else 0) | node.extra_attributes,
            node.links,
            len(node.content),
        )

    def private(self, handle: int) -> None:
        if not self.node(handle).private:
            raise OSError("private DACL changed")

    def names(self, handle: int) -> tuple[str, ...]:
        self.event("names")
        index = self.handles[handle]
        return tuple(name for (parent, name) in self.entries if parent == index)

    def read(self, handle: int, length: int) -> bytes:
        self.event("read")
        return self.node(handle).content

    def write(self, handle: int, data: bytes) -> None:
        self.event("write")
        self.node(handle).content = data

    def flush(self, handle: int) -> None:
        self.event("flush-lock" if self.node(handle).name == ".lock" else "flush-file")

    def rename(self, handle: int, parent: int, name: str) -> None:
        self.event("rename-no-replace")
        key = self.handles[parent], name
        if key in self.entries:
            raise FileExistsError(name)
        node = self.node(handle)
        del self.entries[self.handles[parent], node.name]
        self.entries[key] = node.index
        node.name = name

    def close(self, handle: int) -> None:
        self.closes.append(handle)
        self.event("close")
        del self.handles[handle]


class DirectoryTests(unittest.TestCase):
    def test_fixed_width_native_layouts_and_path_rejection(self) -> None:
        wide = ctypes.sizeof(ctypes.c_void_p) == 8
        self.assertEqual(ctypes.sizeof(FileInfo), 52)
        self.assertEqual(ctypes.sizeof(ObjectAttributes), 48 if wide else 24)
        self.assertEqual(ctypes.sizeof(UnicodeString), 16 if wide else 8)
        self.assertEqual(ctypes.sizeof(IoStatus), 16 if wide else 8)
        self.assertEqual(RenameInfo.name.offset, 20 if wide else 12)
        self.assertEqual(components(Path(r"C:\文档\aspex")), ("C:\\", "文档", "aspex"))
        for path in (
            "relative",
            "C:relative",
            "C:\\",
            r"\\server\share\a",
            r"\\?\C:\a",
            r"C:\a\..\b",
            r"C:\a.\b",
            r"C:\a\x:ads",
            r"C:\NUL.txt",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                components(Path(path))

    def test_native_rename_encodes_parent_handle_and_no_replace(self) -> None:
        native = Native.__new__(Native)
        setter = Mock(return_value=0)
        with patch.object(native, "setter", setter, create=True):
            native.rename(123, 456, "state-00000001.json")
        setter.assert_called_once()
        assert setter.call_args is not None
        handle, _status, buffer, size, kind = setter.call_args.args
        info = RenameInfo.from_buffer(buffer)
        self.assertEqual((handle, kind, info.replace, info.root), (123, 10, 0, 456))
        self.assertEqual(size, len(buffer))
        self.assertEqual(
            buffer.raw[RenameInfo.name.offset : RenameInfo.name.offset + info.name_bytes],
            "state-00000001.json".encode("utf-16-le"),
        )

    def test_native_rename_failure_preserves_ntstatus_and_does_not_retry(self) -> None:
        native = Native.__new__(Native)
        setter = Mock(return_value=-1073741771)  # STATUS_OBJECT_NAME_COLLISION
        translate = Mock(return_value=183)
        with (
            patch.object(native, "setter", setter, create=True),
            patch.object(native, "nt_error", translate, create=True),
            self.assertRaisesRegex(OSError, "NTSTATUS c0000035") as raised,
        ):
            native.rename(123, 456, "state-00000001.json")
        self.assertEqual(raised.exception.errno, 183)
        setter.assert_called_once()
        translate.assert_called_once_with(-1073741771)

    def test_native_close_failure_is_distinguished_from_known_io_failure(self) -> None:
        native = Native.__new__(Native)
        with (
            patch.object(native, "close_handle", Mock(return_value=0), create=True),
            patch.object(native, "error_code", Mock(return_value=6), create=True),
            self.assertRaises(UnknownCloseError),
        ):
            native.close(123)

    def test_publish_order_and_lock_exclusion(self) -> None:
        api = Boundary()
        with WindowsDirectory(Path(r"C:\journal"), create=True, api=api) as directory:
            api.events.clear()
            directory.publish("state-00000000.json", b"exact\n")
            self.assertEqual(
                api.events[:4], ["open-create", "write", "flush-file", "rename-no-replace"]
            )
            self.assertEqual(api.events[4], "flush-file")
            self.assertEqual(directory.read("state-00000000.json"), b"exact\n")
            with self.assertRaises(OSError):
                WindowsDirectory(Path(r"C:\journal"), create=False, api=api)
        self.assertEqual(api.handles, {})

    def test_no_replace_and_failure_permanently_faults_owner(self) -> None:
        api = Boundary()
        directory = WindowsDirectory(Path(r"C:\journal"), create=True, api=api)
        directory.publish("state.json", b"first")
        with self.assertRaises(FileExistsError):
            directory.publish("state.json", b"second")
        with self.assertRaises(OSError):
            directory.read("state.json")
        directory.close()
        with WindowsDirectory(Path(r"C:\journal"), create=False, api=api) as reopened:
            self.assertEqual(reopened.read("state.json"), b"first")

    def test_hardlink_reparse_and_acl_changes_are_rejected(self) -> None:
        for kind in ("link", "reparse", "acl", "ancestor"):
            with self.subTest(kind=kind):
                api = Boundary()
                directory = WindowsDirectory(Path(r"C:\journal"), create=True, api=api)
                directory.publish("state.json", b"original")
                index = next(i for i, n in api.nodes.items() if n.name == "state.json")
                if kind == "link":
                    api.nodes[index].links = 2
                elif kind == "reparse":
                    api.nodes[index].extra_attributes = REPARSE
                elif kind == "acl":
                    api.nodes[index].private = False
                else:
                    api.nodes[1].extra_attributes = REPARSE
                with self.assertRaises(OSError):
                    directory.read("state.json")
                directory.close()

    def test_every_publication_failure_prevents_success_and_retains_partial(self) -> None:
        for event, occurrence in (
            ("write", 1),
            ("flush-file", 1),
            ("rename-no-replace", 1),
            ("flush-file", 2),
            ("open-verify", 1),
            ("read", 1),
        ):
            with self.subTest(event=event, occurrence=occurrence):
                api = Boundary()
                directory = WindowsDirectory(Path(r"C:\journal"), create=True, api=api)
                count = 0

                def fail(value: str, expected: str = event, at: int = occurrence) -> None:
                    nonlocal count
                    if value == expected:
                        count += 1
                        if count == at:
                            raise OSError("injected publication boundary")

                api.fail = fail
                with self.assertRaises(OSError):
                    directory.publish("state.json", b"pending")
                self.assertTrue(
                    any(not n.directory and n.name != ".lock" for n in api.nodes.values())
                )
                with self.assertRaises(OSError):
                    directory.publish("later.json", b"forbidden")
                api.fail = lambda value: None
                directory.close()

    def test_unknown_close_keeps_lock_and_does_not_repeat_handle_close(self) -> None:
        api = Boundary()
        directory = WindowsDirectory(Path(r"C:\journal"), create=True, api=api)
        directory.publish("state.json", b"original")
        api.fail = lambda value: (
            (_ for _ in ()).throw(OSError("unknown close")) if value == "close" else None
        )
        with self.assertRaises(OSError):
            directory.read("state.json")
        attempts = len(api.closes)
        with self.assertRaises(OSError):
            directory.close()
        self.assertEqual(len(api.closes), attempts)
        self.assertTrue(any(api.node(h).name == ".lock" for h in api.handles))

    def test_unknown_close_during_directory_creation_retains_parent(self) -> None:
        api = Boundary()

        def fail(value: str) -> None:
            if value == "create-directory-write-through":
                raise UnknownCloseError("temporary directory close is uncertain")

        api.fail = fail
        with self.assertRaises(UnknownCloseError):
            WindowsDirectory(Path(r"C:\journal"), create=True, api=api)
        self.assertEqual(api.closes, [])
        self.assertEqual(len(api.handles), 1)

    def test_existing_journal_state_machine_reopens_pending_and_commits(self) -> None:
        api = Boundary()
        base, target, table, before = fixture_bytes()
        with (
            patch.object(journal, "plan", synthetic_plan),
            patch.object(journal, "validate_target_proof", return_value=None),
        ):
            with WindowsDirectory(Path(r"C:\journal"), create=True, api=api) as directory:
                original = journal.Journal.create(
                    directory, base, target, table, before, BINDINGS, SEED, PROOF
                )
                digest = original.job.digest
                original.append("intent")
            with WindowsDirectory(Path(r"C:\journal"), create=False, api=api) as directory:
                loaded = journal.Journal.load(directory, base, target, BINDINGS, digest)
                self.assertTrue(loaded.state.pending)
                self.assertEqual(loaded.state.cursor, 0)
                loaded.append("verified")
                self.assertFalse(loaded.state.pending)
                self.assertEqual(loaded.state.cursor, 1)


@unittest.skipUnless(
    sys.platform == "win32", "Requires actual Windows NTFS; never a Linux substitute"
)
class NativeNTFSTests(unittest.TestCase):
    def test_actual_native_publish_reopen_lock_and_hardlink_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "private-journal"
            with WindowsDirectory(path, create=True) as directory:
                directory.publish("state-00000000.json", b"persistent generation\n")
                self.assertEqual(directory.read("state-00000000.json"), b"persistent generation\n")
                with self.assertRaises(OSError):
                    WindowsDirectory(path, create=False)
                with self.assertRaises(OSError):
                    path.rename(path.with_name("changed"))
            with WindowsDirectory(path, create=False) as directory:
                self.assertIn("state-00000000.json", directory.names())
                self.assertEqual(directory.read("state-00000000.json"), b"persistent generation\n")
                os.link(path / "state-00000000.json", path / "extra-link.json")
                with self.assertRaises(OSError):
                    directory.read("state-00000000.json")


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(sys.platform == "win32", "Requires actual Windows NTFS")
class NativeChunkTests(unittest.TestCase):
    def test_exact_stream_chunks_do_not_consume_the_next_byte(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with WindowsDirectory(Path(temporary) / "chunks", create=True) as owner:
                owner.publish("bytes.bin", b"0123456789")
                api = owner._api
                assert isinstance(api, Native)
                handle = api.open_file(owner._check(), "bytes.bin", "read")
                try:
                    self.assertEqual(api.read_chunk(handle, 4), b"0123")
                    self.assertEqual(api.read_chunk(handle, 6), b"456789")
                    with self.assertRaises(OSError):
                        api.read_chunk(handle, 1)
                finally:
                    api.close(handle)
