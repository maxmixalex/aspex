"""Execute format4 ARM producer with bounded original ABI fixtures, not a device."""

from __future__ import annotations

import io
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import ClassVar
from unittest import mock

from catalog.tests.check_alias_sync import REGS, create_arm_machine
from migration.build_helper import ROOT, build_helper
from migration.msc_format import decode_complete, scan_native
from migration.msc_v2_records import Identity, decode_identity, u32
from migration.tests import check_helper as original
from migration.tests.check_helper import CODE, CONTEXT, OUTPUT, SINK_EMIT, SINK_FINISH, words
from tests.test_archive_bound_producer_arm import GIVE, MAIN, TABLE, TAKE, BoundMachine
from tests.test_archive_producer_arm import CLOSE, END, FIRST, NEXT, OPEN, RAW_SLOT, READ
from tests.test_archive_ui_arm import OwnedMachine, compile_command, image, symbols
from tests.test_msc_v2 import finish
from tests.test_msc_v4 import fixture

CWD = 0x3B0E88
CACHE_DRIVE, CACHE_ACQUIRE, CACHE_RELEASE, FAT_NEXT = 0x24F76, 0x108364, 0x1083D8, 0x108720
CACHE_TABLE, CACHE_BUFFER, MEDIA = 0x40000, 0x50000, 0x1B000


class TreeMachine(BoundMachine):
    def __init__(
        self,
        payload: bytes,
        helper_symbols: dict[str, int],
        provider: bytes,
        provider_symbols: dict[str, int],
        artifact: bytes,
        fault: str,
        empty: bool = False,
    ) -> None:
        super().__init__(payload, helper_symbols, provider, provider_symbols, artifact, fault)
        header = bytearray(self.header)
        header[:8] = b"AXMSCAP4"
        struct.pack_into("<I", header, 8, 4)
        struct.pack_into("<I", header, 100, 0x30004)
        struct.pack_into("<I", header, 252, zlib.crc32(header[:252]))
        self.header = bytes(header)
        self.uc.mem_write(OUTPUT + 0x8500, self.header[64:160])
        self.uc.mem_write(OUTPUT + 0x8600, self.header)
        self.uc.mem_write(CONTEXT + 8, words(4))
        self.cwd = 0
        self.directories: dict[int, dict[int, bytes]] = {}
        self.members: dict[int, list[Identity]] = {}
        self.contents: dict[tuple[int, str], bytes] = {}
        stack: list[tuple[int, str]] = []
        self.paths = {"A:/": 0}
        pending: Identity | None = None
        for row in fixture(revision=19148, payload=b"desktop"):
            kind, data = u32(row, 4), row[560:]
            if kind == 15:
                first = u32(data, 32)
                parent_path = stack[-1][1] if stack else "A:/"
                path = (
                    parent_path.rstrip("/") + "/" + pending.alias_name.decode("utf-16le")
                    if pending
                    else parent_path
                )
                self.paths[path] = first
                stack.append((first, path))
                self.directories[first] = {}
                self.members[first] = []
                pending = None
            elif kind == 17:
                self.directories[stack[-1][0]][u32(data, 0)] = data
            elif kind in (9, 14):
                item = decode_identity(data, directory=bool(u32(row, 24) & 16))
                self.members[stack[-1][0]].append(item)
                if item.attributes & 16:
                    pending = item
                else:
                    self.contents[(stack[-1][0], item.alias_name.decode("utf-16le"))] = b"desktop"
            elif kind == 16:
                stack.pop()
        if empty:
            self.members[112] = []
            self.directories[112] = {
                **{i: self.directories[112][i] for i in (0, 1)},
                2: self.directories[112][2][:12] + bytes(32),
            }
        self.dir_handles: dict[int, list[int]] = {}
        self.file_handles: dict[int, tuple[bytes, int]] = {}
        self.handle_records = [bytearray(44) for _ in range(8)]
        self.handle_records[0][0] = 1
        self.handle_records[0][2] = 0x13
        self.flush_handles()
        self.close_log: list[tuple[int, bool]] = []
        self.cache_live = False
        self.cache_acquires = self.cache_releases = 0
        # Original cache/FAT metadata is read by real ARM adapters. Only the
        # original drive/acquire/release/next-function boundaries are mocked.
        for address, value in {
            0x1FD44: 1,
            0x1FD48: 0x4D555445,
            0x1FD50: 0,
            0x1FD74: 2048,
            0x1FD78: 2,
            0x1FD7C: CACHE_TABLE,
            MEDIA: 1,
            MEDIA + 12: 10000,
            MEDIA + 32: 512,
            MEDIA + 36: 2048,
            MEDIA + 44: 2,
            MEDIA + 64: 0,
            0x1F884: 0x1A6B4,
            0x24064: 1,
            0x1A6B4: 512,
            0x1A6B4 + 4: 8,
            0x1A6B4 + 16: 10000,
            0x1A6B4 + 40: 100,
            0x1A6B4 + 44: 2,
            0x1A6B4 + 60: 9,
            0x1A6B4 + 64: 511,
            0x1A6B4 + 68: 1,
        }.items():
            self.uc.mem_write(address, words(value))
        self.uc.mem_write(0x1A6B4 + 10, struct.pack("<H", 1))
        for index in range(2):
            self.uc.mem_write(
                CACHE_TABLE + index * 44 + 32,
                words(0x50001, 30 + index, CACHE_BUFFER + index * 2048),
            )

    def flush_handles(self) -> None:
        self.uc.mem_write(TABLE, b"".join(bytes(x) for x in self.handle_records))

    def available(self) -> int:
        return next(i for i in range(2, 8) if not self.handle_records[i][0])

    def native_entries(self, cluster: int) -> list[bytes]:
        # FindFirst/Next enumerate user entries. Dot records remain accessible
        # through RAW_SLOT on a real temporary directory descriptor.
        return [item.entry for item in self.members[cluster]]

    def hook(self, uc: object, address: int, size: int, user: object) -> None:
        a, b, c, fourth = [self.uc.reg_read(register) for register in REGS]
        if address == CACHE_DRIVE:
            assert self.depth() == 1 and a == 0
            self.return_value(MEDIA)
            return
        if address == FAT_NEXT:
            assert self.depth() == 1 and a == 0 and b in self.directories and not self.cache_live
            self.return_value(0xF0305008)
            return
        if address == CACHE_ACQUIRE:
            assert self.depth() == 1 and a == c == 0 and not self.cache_live
            cluster = 2 + (b - 100) // 8
            sector_in_cluster = (b - 100) % 8
            assert cluster == self.cwd and cluster in self.directories
            page = bytearray(512)
            for slot in range(16):
                row = self.directories[cluster].get(sector_in_cluster * 16 + slot)
                if row is not None:
                    page[slot * 32 : (slot + 1) * 32] = row[12:]
            self.cache_live = True
            self.cache_acquires += 1
            self.uc.mem_write(CACHE_TABLE + 32, words(0x50101, b >> 2, CACHE_BUFFER))
            self.uc.mem_write(fourth, words(0x5A000000))
            pointer = CACHE_BUFFER + (b & 3) * 512
            self.uc.mem_write(pointer, bytes(page))
            self.return_value(0 if self.fault == "cache-acquire" else pointer)
            return
        if address == CACHE_RELEASE:
            assert self.depth() == 1 and a == 0x5A000000 and self.cache_live
            if self.fault == "cache-release":
                self.return_value(-7)
                return
            self.cache_live = False
            self.cache_releases += 1
            self.uc.mem_write(CACHE_TABLE + 32, words(0x50001))
            self.return_value(0)
            return
        if address == TAKE:
            assert self.depth() == 0
            self.uc.mem_write(0x1F854, words(1))
            self.return_value(0)
            return
        if address == GIVE:
            assert self.depth() == 1
            self.uc.mem_write(0x1F854, words(0))
            self.return_value(0)
            return
        if address == CWD:
            assert self.depth() == 1
            path = bytes(self.uc.mem_read(a, 512)).split(b"\0", 1)[0].decode("ascii")
            self.cwd = self.paths[path]
            struct.pack_into("<I", self.handle_records[0], 4, self.cwd)
            self.flush_handles()
            if self.fault == "cwd-owner":
                self.uc.mem_write(0x1F858, words(MAIN + 4))
            self.return_value(0)
            return
        if address == FIRST:
            assert self.depth() == 1
            descriptor = self.available()
            entries = self.native_entries(self.cwd)
            assert entries
            self.dir_handles[descriptor] = [self.cwd, 0]
            handle = self.handle_records[descriptor]
            handle[0] = 1
            handle[2] = 0x11
            struct.pack_into("<I", handle, 4, self.cwd)
            self.flush_handles()
            self.uc.mem_write(a, entries[0])
            self.directory_live = True
            self.return_value(descriptor)
            return
        if address == NEXT:
            assert self.depth() == 1 and a in self.dir_handles
            cluster, at = self.dir_handles[a]
            at += 1
            self.dir_handles[a][1] = at
            entries = self.native_entries(cluster)
            if at == len(entries):
                self.return_value(END)
            else:
                self.uc.mem_write(b, entries[at])
                self.return_value(0)
            return
        if address == RAW_SLOT:
            assert a >= 2 and a in self.dir_handles
            cluster = self.dir_handles[a][0]
            data = self.directories[cluster][b]
            payload = data[12:]
            if self.fault == "short-dot" and cluster and b == 0:
                payload = payload[:31]
            if self.fault == "previous-slot" and cluster == 112 and b == 1 and self.file_handles:
                payload = payload[:26] + bytes((payload[26] ^ 1,)) + payload[27:]
            self.uc.mem_write(c, payload)
            self.return_value(u32(data, 4), u32(data, 8))
            return
        if address == OPEN:
            assert self.depth() == 1
            name = self.name(a)
            item = next(
                item
                for item in self.members[self.cwd]
                if item.alias_name.decode("utf-16le") == name
            )
            descriptor = self.available()
            self.file_handles[descriptor] = (self.contents[(self.cwd, name)], 0)
            self.handles[descriptor] = (name, 0)
            handle = self.handle_records[descriptor]
            location = item.slots[1] if self.cwd else item.slots[0]
            handle[:3] = bytes((1, location.token_high >> 12, 1))
            cluster = int.from_bytes(item.slots[0].raw[26:28], "little")
            for offset, value in (
                (4, cluster),
                (12, cluster),
                (28, location.token_low),
                (32, location.token_high & 4095),
                (40, item.size),
            ):
                struct.pack_into("<I", handle, offset, value)
            self.flush_handles()
            self.return_value(descriptor)
            return
        if address == READ:
            assert self.depth() == 1 and a in self.file_handles
            content, at = self.file_handles[a]
            data = content[at : at + c]
            if data:
                self.uc.mem_write(b, data)
            self.file_handles[a] = (content, at + len(data))
            self.return_value(len(data))
            return
        if address == CLOSE:
            directory = a in self.dir_handles
            assert self.depth() == 1
            self.close_log.append((a, directory))
            if self.fault == ("close-dir" if directory else "close-file"):
                self.return_value(-7)
                return
            if directory:
                del self.dir_handles[a]
            else:
                del self.file_handles[a]
                del self.handles[a]
            self.handle_records[a] = bytearray(44)
            self.flush_handles()
            self.directory_live = bool(self.dir_handles)
            self.return_value(0)
            return
        if address in (SINK_EMIT, SINK_FINISH):
            assert self.depth() == 0
        super().hook(uc, address, size, user)

    def scan(self, destination: Path | None = None) -> dict[str, object]:
        assert self.frames == self.native_frames
        count = sum(u32(packet, 4) in (9, 14) for packet in self.frames)
        stream, end = finish(self.frames, count, self.header)
        complete = bytearray(end)
        complete[:8] = b"AXMSEND4"
        struct.pack_into("<I", complete, 8, 4)
        struct.pack_into("<I", complete, 92, zlib.crc32(complete[:92]))
        return scan_native(
            io.BytesIO(stream), decode_complete(bytes(complete)), destination=destination
        )


class ArchiveTreeProducerARM(unittest.TestCase):
    payload: ClassVar[bytes]
    sy: ClassVar[dict[str, int]]
    artifact: ClassVar[bytes]
    provider: ClassVar[bytes]
    provider_sy: ClassVar[dict[str, int]]

    @classmethod
    def setUpClass(cls) -> None:
        compiler = shutil.which("arm-none-eabi-gcc")
        local = ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
        if compiler is None and local.is_file():
            compiler = str(local)
        if compiler is None:
            raise unittest.SkipTest("ARM compiler required")
        with tempfile.TemporaryDirectory(prefix="archive-tree-producer-") as folder:
            root = Path(folder)
            build_helper(root / "helper", "archive-v4", compiler)
            elf = root / "helper/aspex-original-archive-v4.elf"
            cls.payload, cls.sy = image(elf, CODE), symbols(elf, CODE)
            cls.artifact = (root / "helper/aspex-original-archive-v4.axf").read_bytes()
            subprocess.run(compile_command(root / "provider.elf", compiler), cwd=ROOT, check=True)
            cls.provider = image(root / "provider.elf", 0x520000, "fixture_transfer")
            cls.provider_sy = symbols(root / "provider.elf", 0x520000)

    def machine(self, fault: str = "", *, empty: bool = False) -> TreeMachine:
        def owned(architecture: int, mode: int) -> OwnedMachine:
            engine = OwnedMachine(create_arm_machine(architecture, mode))
            self.addCleanup(engine.close)
            return engine

        with mock.patch.object(original, "create_arm_machine", side_effect=owned):
            return TreeMachine(
                self.payload, self.sy, self.provider, self.provider_sy, self.artifact, fault, empty
            )

    def test_complete_native_directory_and_bound_file_capture(self) -> None:
        machine = self.machine()
        self.assertEqual(
            machine.enter(),
            -8,
            (
                machine.owner_entry,
                machine.cwd,
                machine.cache_acquires,
                [(u32(p, 4), u32(p, 8)) for p in machine.frames[-8:]],
            ),
        )
        self.assertEqual(machine.cwd, 0)
        self.assertFalse(machine.dir_handles or machine.file_handles)
        report = machine.scan()
        self.assertTrue(report["raw_directory_end_proven"])
        self.assertFalse(report["deletion_authorized"])
        self.assertEqual(report["handle_bindings"], 1)
        self.assertEqual(len(machine.close_log), 7)
        self.assertFalse(machine.cache_live)
        self.assertEqual(machine.cache_acquires, machine.cache_releases)
        self.assertEqual(machine.depth(), 0)
        bound = next(p[560:] for p in machine.frames if u32(p, 4) == 13)
        identity = decode_identity(next(p[560:] for p in machine.frames if u32(p, 4) == 9))
        self.assertEqual((bound[:8], u32(bound, 12)), (b"AXHNDL02", 2))
        self.assertEqual(
            (u32(bound, 140), u32(bound, 144)),
            (identity.slots[1].token_low, identity.slots[1].token_high & 4095),
        )

    def test_complete_empty_child_uses_actual_cache_without_fake_descriptor(self) -> None:
        machine = self.machine(empty=True)
        self.assertEqual(machine.enter(), -8, (machine.owner_entry, machine.cwd))
        self.assertEqual(machine.cwd, 0)
        self.assertFalse(machine.dir_handles or machine.file_handles or machine.cache_live)
        self.assertEqual(machine.depth(), 0)
        self.assertEqual(machine.cache_acquires, machine.cache_releases)
        self.assertEqual(len(machine.close_log), 3)
        report = machine.scan()
        self.assertTrue(report["raw_directory_end_proven"])
        self.assertFalse(report["deletion_authorized"])
        self.assertEqual(report["handle_bindings"], 0)
        self.assertEqual(sum(u32(p, 4) == 19 for p in machine.frames), 1)
        self.assertEqual(sum(u32(p, 4) == 20 for p in machine.frames), 1)

    def test_changed_previous_slot_rejects_binding_after_file_lease_release(self) -> None:
        machine = self.machine("previous-slot")
        self.assertIsNone(machine.enter())
        self.assertEqual(machine.owner_entry, -4)  # AX_ARCHIVE_V2_E_BINDING
        self.assertTrue(machine.retained and machine.dir_handles)
        self.assertFalse(machine.file_handles or machine.cache_live)
        self.assertEqual(machine.depth(), 0)
        self.assertEqual(machine.cache_acquires, machine.cache_releases)
        self.assertFalse(any(u32(packet, 4) == 13 for packet in machine.frames))
        self.assertFalse(
            any(event[0] in ("archive.finish", "archive.transfer") for event in machine.events)
        )

    def test_uncertain_owners_never_finish_or_transfer(self) -> None:
        for fault in (
            "cwd-owner",
            "close-dir",
            "close-file",
            "short-dot",
            "cache-acquire",
            "cache-release",
        ):
            with self.subTest(fault=fault):
                machine = self.machine(fault)
                self.assertIsNone(machine.enter())
                self.assertFalse(any(event[0] == "archive.finish" for event in machine.events))
                self.assertTrue(machine.retained)
                self.assertEqual(machine.depth(), 1)
