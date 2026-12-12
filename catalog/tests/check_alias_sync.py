#!/usr/bin/env python3
"""Bounded ARM adapter regression with stubbed stock I/O, not OS acceptance.

Requires arm-none-eabi GCC/binutils and the Python unicorn package. Compiles
the production adapter unchanged, supplies only its original-OS boundaries,
and checks named SAVE copies, independent ownership and partial-failure repair.
Build outputs must be outside the source repository or under its ignored build/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Protocol, cast

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
    UC_ARM_REG_SP,
)
from unicorn.unicorn import Uc

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "catalog/src/stock_catalog.c"
HEADER = ROOT / "catalog/include/ax_catalog.h"
SUPPORT = ROOT / "integration/support.c"
STORAGE = ROOT / "integration/stock_storage.c"
MEMORY = ROOT / "integration/stock_memory.c"
REGS = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]
SAVED = [
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_R8,
    UC_ARM_REG_R9,
    UC_ARM_REG_R10,
    UC_ARM_REG_R11,
]
CODE, HEAP, STACK, RETURN = 0x1000000, 0x2000000, 0x300FFF0, 0x4000000
MANAGER, ARRAY = 0x40000, 0x44000
MISSING = 0xF030500C


def u32(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *values)


type PreservedState = tuple[str, bytes, bytes, bytes, bytes, bytes]


@dataclass
class FileHandle:
    key: tuple[int, str]
    position: int
    writable: bool


class ArmMachine(Protocol):
    """The integer ARM register/memory subset used from the untyped Unicorn API."""

    def mem_map(self, address: int, size: int) -> None: ...
    def mem_read(self, address: int, size: int) -> bytearray: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def hook_add(
        self, kind: int, callback: Callable[[ArmMachine, int, int, object], None]
    ) -> int: ...
    def emu_start(self, begin: int, until: int, *, count: int = 0) -> None: ...
    def emu_stop(self) -> None: ...


# Unicorn 2.1.4 exposes these methods without annotations. Keep that dependency
# boundary local; all callers and callbacks use the precise ARM subset above.
create_arm_machine = cast(Callable[[int, int], ArmMachine], Uc)


class Stock:
    def __init__(self, image: bytes, symbols: dict[str, int]) -> None:
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for base, size in [
            (0, 0x400000),
            (CODE, 0x100000),
            (HEAP, 0x400000),
            (0x3000000, 0x10000),
            (RETURN, 0x1000),
        ]:
            self.uc.mem_map(base, size)
        self.uc.mem_write(CODE, image)
        self.uc.mem_write(0x91A4, u32(MANAGER))
        self.uc.mem_write(MANAGER + 0x1C, u32(ARRAY))
        self.symbols = symbols
        self.next = HEAP
        self.live: set[int] = set()
        self.apps: list[int] = []
        self.files: dict[tuple[int, str], bytearray] = {}
        self.handles: dict[int, FileHandle] = {}
        self.next_handle = 1
        self.writes: list[tuple[int, str]] = []
        self.removals: list[str] = []
        self.fail_write: set[tuple[int, str]] = set()
        self.fail_verify: set[tuple[int, str]] = set()
        self.fail_close: set[tuple[int, str]] = set()
        self.fail_sync = False
        self.syncs = 0
        self.fail_allocate = False
        self.allocation_limit = 0
        self.allow_create = False
        self.fail_register = False
        self.fail_register_dirty = False
        self.fail_register_settings = False
        self.fail_register_type = False
        self.fail_program_dirty = False
        self.fail_load = False
        self.program_sources: dict[int, int] = {}
        self.stopped = False
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    def word(self, address: int) -> int:
        return int.from_bytes(self.uc.mem_read(address, 4), "little")

    def alloc(self, size: int) -> int:
        if self.allocation_limit and size > self.allocation_limit:
            return 0
        if self.fail_allocate:
            self.fail_allocate = False
            return 0
        result = self.next
        self.next += (size + 7) & ~7
        assert self.next < HEAP + 0x400000
        self.live.add(result)
        self.uc.mem_write(result, bytes(size))
        return result

    def free(self, address: int) -> None:
        assert address in self.live, f"double/foreign free {address:x}"
        self.live.remove(address)

    def text(self, address: int) -> str:
        result = bytearray()
        for index in range(32):
            unit = bytes(self.uc.mem_read(address + index * 2, 2))
            if unit == b"\0\0":
                return result.decode("utf-16le")
            result += unit
        raise AssertionError("unterminated stock name")

    def directory(self) -> None:
        self.uc.mem_write(MANAGER + 0x370, u32(len(self.apps)))
        self.uc.mem_write(ARRAY, u32(*self.apps))

    def body(
        self, app_id: int, version: int = 0x10000, state: int = 1, metadata: bytes = b""
    ) -> bytes:
        return (
            u32(0x41435841, 1, 32 + len(metadata), app_id, version, state, 1, len(metadata))
            + metadata
        )

    def add(
        self, name: str, app_id: int, settings: tuple[int, int, int, int], lazy: bool = False
    ) -> int:
        app = self.alloc(204)
        data = self.body(app_id)
        body = 0 if lazy else self.alloc(len(data))
        if body:
            self.uc.mem_write(body, data)
        self.uc.mem_write(app, (name + "\0").encode("utf-16le"))
        self.uc.mem_write(app + 0x40, u32(4, 1234))
        self.uc.mem_write(app + 0x48, u32(15, 1, *settings, body, 0, 0x6B951C))
        self.uc.mem_write(app + 0x6C, bytes([len(self.apps) + 1]) * 96)
        self.apps.append(app)
        self.directory()
        self.files[(2, name)] = bytearray(u32(15, 1, *settings, len(data)) + data)
        self.files[(7, name)] = bytearray(("user note " + name).encode("utf-16le"))
        self.files[(8, name)] = bytearray(("user program " + name).encode("utf-16le"))
        return app

    def load_body(self, app: int) -> None:
        file = bytes(self.files[(2, self.text(app))])
        # Original 10C49D also reloads the first six header words. The body
        # adapter must not lose newer, unsaved settings already in this App.
        self.uc.mem_write(app + 0x48, file[:24])
        data = file[28:]
        pointer = self.alloc(len(data))
        assert pointer
        self.uc.mem_write(pointer, data)
        self.uc.mem_write(app + 0x60, u32(pointer))

    def hook(self, uc: ArmMachine, address: int, size: int, user: object) -> None:
        del size, user
        if address == RETURN:
            self.stopped = True
            uc.emu_stop()
            return
        a, b, c, d = [int(uc.reg_read(reg)) for reg in REGS]
        if address == 0xEF4C0:
            assert (c, d) == (1, 2)
            pointer = self.alloc(b)
            uc.mem_write(a, u32(pointer))
            result = 0 if pointer else 1
        elif address == 0xEF3D0:
            assert a in self.live
            result = 0
        elif address == 0xEF3FA:
            self.free(a)
            result = 0
        elif address == 0x10B64E:
            assert a == MANAGER
            name = self.text(b)
            alias = name.removeprefix("&").replace(" ", "_")
            result = next(
                (p for p in self.apps if self.text(p).removeprefix("&").replace(" ", "_") == alias),
                0,
            )
        elif address == 0x165710:
            key = (a, self.text(b))
            assert a in (2, 7, 8) and d in (0, 1)
            if not d and key not in self.files:
                uc.mem_write(c, u32(MISSING))
                result = 0
            else:
                if d:
                    self.files[key] = bytearray()
                handle_id = self.next_handle
                self.next_handle += 1
                self.handles[handle_id] = FileHandle(key, 0, bool(d))
                uc.mem_write(c, u32(handle_id))
                result = 1
        elif address == 0x29000:
            handle = self.handles[a]
            assert not handle.writable
            data = bytes(self.files[handle.key][handle.position : handle.position + c])
            if handle.key in self.fail_verify and data:
                self.fail_verify.remove(handle.key)
                data = bytes([data[0] ^ 1]) + data[1:]
            uc.mem_write(b, bytes(data))
            handle.position += len(data)
            result = len(data)
        elif address == 0x28F76:
            handle = self.handles[a]
            assert handle.writable
            key = handle.key
            data = bytes(uc.mem_read(b, c))
            self.writes.append(key)
            result = c
            if key in self.fail_write:
                self.fail_write.remove(key)
                result -= 1
            self.files[key][handle.position : handle.position + result] = data[:result]
            handle.position += result
        elif address == 0x28F58:
            handle = self.handles.pop(a)
            result = -1 if handle.key in self.fail_close else 0
            self.fail_close.discard(handle.key)
        elif address == 0x108408:
            self.syncs += 1
            result = -1 if self.fail_sync else 0
            self.fail_sync = False
        elif address == 0x3B5A80:
            result = 0
        elif address == 0x10C49C:
            if self.fail_load:
                self.fail_load = False
            else:
                self.load_body(a)
            result = 0
        elif address == 0x10B6AC:
            assert a == MANAGER and b in self.apps
            name = self.text(b)
            self.removals.append(name)
            for kind in (2, 7, 8):
                self.files.pop((kind, name), None)
            body = self.word(b + 0x60)
            if body:
                self.free(body)
            self.free(b)
            if b in self.program_sources:
                self.free(self.program_sources.pop(b))
            self.apps.remove(b)
            self.directory()
            result = 0
        elif address == 0x16576A:
            self.files.pop((a, self.text(b)), None)
            result = 0
        elif address == 0x10A3DE:
            assert self.allow_create, "existing SAVE copies must not create another App"
            if self.fail_register:
                self.fail_register = False
                result = 0
            else:
                name = self.text(a)
                saved = dict(self.files)
                typed = self.files[(2, name)]
                settings = struct.unpack_from("<4I", typed, 8)
                app_id = int.from_bytes(typed[40:44], "little")
                app = self.add(name, app_id, settings, lazy=True)
                if self.fail_register_dirty:
                    self.fail_register_dirty = False
                    self.uc.mem_write(app + 0x40, u32(self.word(app + 0x40) | 1))
                if self.fail_register_settings:
                    self.fail_register_settings = False
                    self.uc.mem_write(app + 0x50, u32(0x1234))
                if self.fail_register_type:
                    self.fail_register_type = False
                    self.uc.mem_write(app + 0x48, u32(0))
                self.uc.mem_write(app + 0x6C, bytes(96))
                self.files.update(saved)
                result = 1
        elif address == 0x10E766:
            app = a - 0x6C
            assert app in self.apps and (c, d) == (1, 1) and b in self.live
            self.program_sources[app] = b
            if self.fail_program_dirty:
                self.fail_program_dirty = False
                self.uc.mem_write(app + 0x40, u32(self.word(app + 0x40) | 1))
            length = 0
            while bytes(uc.mem_read(b + length, 2)) != b"\0\0":
                length += 2
            self.files[(8, self.text(app))] = bytearray(uc.mem_read(b, length))
            result = 0  # Even invalid source must round-trip; no execution here.
        elif address == 0x10E606:
            result = self.program_sources.get(a - 0x6C, 0)
        elif address == 0x19D44A:
            result = 0
            while a and bytes(uc.mem_read(a + result * 2, 2)) != b"\0\0":
                result += 1
        elif address < 0x400000:
            raise AssertionError(f"unexpected original-OS boundary 0x{address:x}")
        else:
            return
        uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def invoke(self, name: str, *args: int) -> int:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        for index, reg in enumerate(SAVED):
            self.uc.reg_write(reg, 0x12340000 + index)
        for reg, value in zip(REGS, args, strict=False):
            self.uc.reg_write(reg, value)
        if len(args) > 4:
            self.uc.mem_write(STACK, u32(*args[4:]))
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.stopped = False
        self.uc.emu_start(self.symbols[name], 0, count=2000000)
        assert self.stopped and not self.handles
        assert self.uc.reg_read(UC_ARM_REG_SP) == STACK
        assert [self.uc.reg_read(reg) for reg in SAVED] == [
            0x12340000 + index for index in range(8)
        ]
        value = int(self.uc.reg_read(UC_ARM_REG_R0))
        return value if value < 0x80000000 else value - 0x100000000

    def info(self, version: int, state: int) -> tuple[int, bytes]:
        # Real TLV layout: title changed while original copy names must survive.
        title = b"GraphPad Studio"
        metadata = struct.pack("<HHI", 1, 0, len(title)) + title
        metadata += bytes(-len(metadata) % 4)
        title_pointer = self.alloc(len(title))
        self.uc.mem_write(title_pointer, title)
        metadata_pointer = self.alloc(len(metadata))
        self.uc.mem_write(metadata_pointer, metadata)
        result = self.alloc(32)
        self.uc.mem_write(
            result,
            u32(5, version, state, 1, title_pointer, len(title), metadata_pointer, len(metadata)),
        )
        return result, self.body(5, version, state, metadata)

    def preserved(self, app: int) -> PreservedState:
        name = self.text(app)
        note = self.word(app + 0x64)
        loaded_note = b""
        if note:
            loaded_note = bytes(self.uc.mem_read(note, 12))
            loaded_note += bytes(self.uc.mem_read(self.word(note + 4), self.word(note)))
        return (
            name,
            bytes(self.uc.mem_read(app + 0x50, 16)),
            bytes(self.uc.mem_read(app + 0x64, 104)),
            bytes(self.files[(7, name)]),
            bytes(self.files[(8, name)]),
            loaded_note,
        )

    def verify(self, app: int, expected: bytes, before: PreservedState) -> None:
        assert self.preserved(app) == before
        pointer = self.word(app + 0x60)
        assert pointer in self.live
        assert bytes(self.uc.mem_read(pointer, len(expected))) == expected
        settings = bytes(self.uc.mem_read(app + 0x50, 16))
        assert bytes(self.files[(2, self.text(app))]) == (
            u32(15, 1) + settings + u32(len(expected)) + expected
        )


def workspace_record(name: bytes, data: bytes) -> bytes:
    payload = u32(0x31465357, len(name), len(data)) + name + data
    return struct.pack("<HHI", 0xA501, 0, len(payload)) + payload + bytes(-len(payload) % 4)


def check_borrowed_distributions(image: bytes, symbols: dict[str, int]) -> list[str]:
    checks: list[str] = []
    title = b"Borrowed package"
    description = "Retained Note: \U0001f9ee".encode()

    def field(kind: int, data: bytes) -> bytes:
        return struct.pack("<HHI", kind, 0, len(data)) + data + bytes(-len(data) % 4)

    metadata = field(1, title) + field(2, description)
    payload = bytes(range(256)) * 216
    capsule = field(0xA502, payload)
    private = workspace_record(b"private.dat", b"original workspace bytes")
    for offset in range(4):
        stock = Stock(image, symbols)
        stock.allow_create = True
        body = stock.body(5, 0x10002, metadata=metadata + capsule + private)
        source = stock.alloc(len(body) + 3)
        borrowed = source + offset
        stock.uc.mem_write(borrowed, body)
        header, output = stock.alloc(32), stock.alloc(8)
        before = set(stock.live), dict(stock.files)
        stock.fail_allocate = True
        assert (
            stock.invoke(
                "ax_catalog_parse_distribution", borrowed, len(body), header, output, output + 4
            )
            == 1
        )
        assert stock.fail_allocate and (stock.live, stock.files) == before
        stock.fail_allocate = False
        assert bytes(stock.uc.mem_read(header, 32)) == body[:32]
        assert stock.word(output) == borrowed + 32 + len(metadata) + 8
        assert stock.word(output + 4) == len(payload)
        assert bytes(stock.uc.mem_read(stock.word(output), len(payload))) == payload
        assert bytes(stock.uc.mem_read(borrowed, len(body))) == body

        # The byte entry has no explicit Note parts: generated Note metadata
        # must also be read safely at the borrowed stream's alignment.
        name = f"Borrowed{offset}"
        name_pointer, settings, info = stock.alloc(64), stock.alloc(36), stock.alloc(32)
        stock.uc.mem_write(name_pointer, (name + "\0").encode("utf-16le"))
        stock.uc.mem_write(settings, u32(15, 1, 1, 2, 7, 1, 0, 0, 0))
        stock.uc.mem_write(
            info,
            u32(5, 0x10002, 1, 1, borrowed + 40, len(title), borrowed + 32, len(metadata)),
        )
        stock.allocation_limit = 1024
        assert (
            stock.invoke(
                "ax_catalog_create_distribution_bytes",
                name_pointer,
                borrowed,
                len(body),
                settings,
                info,
                0,
            )
            == 0
        )
        app = stock.apps[0]
        assert stock.word(app + 0x60) == 0
        expected = u32(15, 1, 1, 2, 7, 1, len(body)) + body
        assert bytes(stock.files[(2, name)]) == expected
        assert description.decode() in bytes(stock.files[(7, name)]).decode("utf-16le")
        # Destroy the caller's borrowed bytes: later START must load the
        # original owned file, never a pointer into transport memory.
        stock.uc.mem_write(source, b"\xa5" * (len(body) + 3))
        stock.free(source)
        stock.allocation_limit = 0
        assert stock.invoke("ax_catalog_workspace_id", app) == 5
        pointer = stock.word(app + 0x60)
        assert bytes(stock.uc.mem_read(pointer, len(body))) == body
        stock.verify(app, body, stock.preserved(app))
        checks.append(
            f"borrowed body offset {offset}: no large copy, generated Note and durable lazy reload"
        )

    stock = Stock(image, symbols)
    valid = stock.body(5, metadata=metadata + capsule + private)
    source, header, output = stock.alloc(len(valid) * 2 + 3), stock.alloc(32), stock.alloc(8)
    malformed = [
        stock.body(5, metadata=metadata + capsule + capsule),
        stock.body(5, metadata=metadata + capsule + private + private),
        stock.body(5, metadata=metadata + capsule + workspace_record(b"", b"invalid")),
        stock.body(5, metadata=metadata + capsule + field(0xA501, b"WSF1")),
    ]
    for at, value in ((8, 0xFFFFFFFF), (28, 0xFFFFFFFF), (36, 0xFFFFFFFF)):
        changed = bytearray(valid)
        struct.pack_into("<I", changed, at, value)
        malformed.append(bytes(changed))
    changed = bytearray(valid)
    changed[34] = 1  # Unsupported TLV flags.
    malformed.append(bytes(changed))
    # Description has nonzero padding length; no covert suffix may pass.
    assert len(description) % 4
    changed = bytearray(valid)
    changed[32 + len(metadata) - 1] = 1
    malformed.append(bytes(changed))
    malformed.append(valid[:-1])
    for body in malformed:
        borrowed = source + 1
        stock.uc.mem_write(borrowed, body)
        stock.uc.mem_write(output, u32(0xDEADBEEF, 0xDEADBEEF))
        before = set(stock.live), dict(stock.files)
        stock.fail_allocate = True
        assert (
            stock.invoke(
                "ax_catalog_parse_distribution", borrowed, len(body), header, output, output + 4
            )
            == -5
        )
        assert stock.word(output) == stock.word(output + 4) == 0
        assert stock.fail_allocate and (stock.live, stock.files) == before
        assert bytes(stock.uc.mem_read(borrowed, len(body))) == body
    checks.append("borrowed malformed lengths, duplicates, flags and padding fail without mutation")
    return checks


def check_imports(image: bytes, symbols: dict[str, int]) -> list[str]:
    checks = []
    for failure in (
        None,
        "note-write",
        "note-readback",
        "body-write",
        "body-readback",
        "sync",
        "register",
        "register-dirty",
        "register-settings",
        "register-type",
        "program-dirty",
    ):
        stock = Stock(image, symbols)
        stock.allow_create = True
        info, installed = stock.info(0x10002, 1)
        distribution = struct.pack("<HHI", 0xA502, 0, 128) + bytes(range(128))
        body = stock.body(
            5, 0x10002, metadata=installed[32:] + distribution + workspace_record(b"data", b"42")
        )
        body_pointer = stock.alloc(len(body))
        stock.uc.mem_write(body_pointer, body)
        name = "Fresh workspace"
        name_pointer = stock.alloc(64)
        stock.uc.mem_write(name_pointer, (name + "\0").encode("utf-16le"))
        settings = stock.alloc(36)
        stock.uc.mem_write(settings, u32(15, 1, 1, 2, 7, 1, 0, 0, 0))
        note = "My initial Note 🧮".encode("utf-16le")
        program = "An editable, incomplete Program".encode("utf-16le")
        note_pointer, program_pointer = stock.alloc(len(note)), stock.alloc(len(program))
        stock.uc.mem_write(note_pointer, note)
        stock.uc.mem_write(program_pointer, program)
        parts = stock.alloc(16)
        stock.uc.mem_write(parts, u32(note_pointer, len(note), program_pointer, len(program)))
        if failure in ("note-write", "body-write"):
            stock.fail_write.add((7 if failure.startswith("note") else 2, name))
        elif failure in ("note-readback", "body-readback"):
            stock.fail_verify.add((7 if failure.startswith("note") else 2, name))
        elif failure == "sync":
            stock.fail_sync = True
        elif failure == "register":
            stock.fail_register = True
        elif failure == "register-dirty":
            stock.fail_register_dirty = True
        elif failure == "register-settings":
            stock.fail_register_settings = True
        elif failure == "register-type":
            stock.fail_register_type = True
        elif failure == "program-dirty":
            stock.fail_program_dirty = True
        result = stock.invoke(
            "ax_catalog_create_distribution", name_pointer, body_pointer, settings, info, parts
        )
        if failure:
            assert result == (
                -5 if failure.startswith("register") or failure == "program-dirty" else -3
            )
            assert not stock.apps and not stock.files
            assert (
                stock.invoke(
                    "ax_catalog_create_distribution",
                    name_pointer,
                    body_pointer,
                    settings,
                    info,
                    parts,
                )
                == 0
            )
        else:
            assert result == 0
        assert len(stock.apps) == 1
        app = stock.apps[0]
        assert bytes(stock.files[(2, name)]) == u32(15, 1, 1, 2, 7, 1, len(body)) + body
        assert bytes(stock.files[(7, name)]) == note
        assert bytes(stock.files[(8, name)]) == program
        assert stock.word(app + 0x60) == 0  # Registration keeps the original body lazy.
        assert stock.invoke("ax_catalog_workspace_id", app) == 5
        assert bytes(stock.uc.mem_read(stock.word(app + 0x60), len(body))) == body
        before = dict(stock.files), set(stock.live)
        assert (
            stock.invoke(
                "ax_catalog_create_distribution", name_pointer, body_pointer, settings, info, parts
            )
            == -4
        )
        assert (stock.files, stock.live) == before
        checks.append(
            f"new full App import preserves settings/Note/Program; {failure or 'success'} path"
        )
    for kind in (2, 7, 8):
        stock = Stock(image, symbols)
        info, body = stock.info(0x10002, 1)
        body_pointer = stock.alloc(len(body))
        stock.uc.mem_write(body_pointer, body)
        orphan_name = stock.alloc(64)
        stock.uc.mem_write(orphan_name, "Orphan\0".encode("utf-16le"))
        settings = stock.alloc(36)
        stock.files[(kind, "Orphan")] = bytearray(b"recoverable original object")
        original_files = dict(stock.files)
        assert (
            stock.invoke(
                "ax_catalog_create_distribution", orphan_name, body_pointer, settings, info, 0
            )
            == -4
        )
        assert stock.files == original_files and not stock.apps and not stock.writes
    checks.append("unregistered App, Note and linked Program files cannot be overwritten")
    return checks


def check_unreadable_workspace(image: bytes, symbols: dict[str, int]) -> list[str]:
    stock = Stock(image, symbols)
    app = stock.add("Deferred", 5, (1, 2, 7, 1), lazy=True)
    private = workspace_record(b"data", b"recoverable private bytes")
    original = stock.body(5, metadata=private)
    stock.files[(2, "Deferred")] = bytearray(u32(15, 1, 1, 2, 7, 1, len(original)) + original)
    info, installed = stock.info(0x10002, 1)
    result = stock.alloc(24)
    before = dict(stock.files)
    stock.fail_load = True
    assert stock.invoke("ax_catalog_upsert", info, result) == -5
    assert stock.files == before and not stock.writes and stock.word(app + 0x60) == 0
    assert stock.invoke("ax_catalog_upsert", info, result) == 0
    expected = stock.body(5, 0x10002, metadata=installed[32:] + private)
    assert bytes(stock.files[(2, "Deferred")])[28:] == expected
    collision = Stock(image, symbols)
    collision.add("Ambiguous name", 6, (0, 0, 4, 0))
    collision.add("Ambiguous_name", 5, (1, 2, 7, 1))
    info, _ = collision.info(0x10002, 1)
    result = collision.alloc(24)
    before = dict(collision.files)
    assert collision.invoke("ax_catalog_upsert", info, result) == -4
    assert collision.files == before and not collision.writes
    return [
        "unreadable existing body retains private files until successful retry",
        "an existing ambiguous alias is refused without renaming or overwriting either object",
    ]


def check_empty_program_export(image: bytes, symbols: dict[str, int]) -> list[str]:
    stock = Stock(image, symbols)
    app = stock.add("No Program", 5, (0, 0, 4, 0))
    note = stock.alloc(12)
    text = "Original Note".encode("utf-16le")
    note_text = stock.alloc(len(text))
    stock.uc.mem_write(note_text, text)
    stock.uc.mem_write(note, u32(len(text), note_text, 0))
    stock.uc.mem_write(app + 0x64, u32(note))
    result = stock.alloc(16)
    assert (
        stock.invoke("ax_catalog_transfer_parts", app, result, result + 4, result + 8, result + 12)
        == 0
    )
    assert bytes(stock.uc.mem_read(result, 16)) == u32(note_text, len(text), 0, 0)
    assert not stock.writes and not stock.removals
    return ["F8 accepts the original NULL empty Program source and preserves its Note"]


def check_distributions(image: bytes, symbols: dict[str, int]) -> list[str]:
    stock = Stock(image, symbols)
    incoming = stock.add("Incoming", 5, (1, 2, 7, 1))
    resolved = stock.add("Installed copy", 5, (2, 3, 9, 0))
    unknown = struct.pack("<HHI", 0xA503, 0, 3) + b"xyz\0"
    workspace = workspace_record(b"count.dat", u32(17))
    # The ARM adapter validates envelope ownership. The separate production
    # loader test validates the executable; arbitrary bytes suffice here.
    executable = bytes(range(128))
    distribution = struct.pack("<HHI", 0xA502, 0, len(executable)) + executable
    metadata = unknown + distribution + workspace
    original = stock.body(5, metadata=metadata)

    def replace_body(data: bytes) -> None:
        old = stock.word(incoming + 0x60)
        pointer = stock.alloc(len(data))
        stock.uc.mem_write(pointer, data)
        stock.uc.mem_write(incoming + 0x60, u32(pointer))
        stock.free(old)
        settings = bytes(stock.uc.mem_read(incoming + 0x50, 16))
        stock.files[(2, "Incoming")] = bytearray(u32(15, 1) + settings + u32(len(data)) + data)

    replace_body(original)
    preserved = stock.preserved(incoming)
    result = stock.alloc(24)
    pointers = stock.alloc(8)
    assert stock.invoke("ax_catalog_distribution", incoming, pointers, pointers + 4) == 1
    assert stock.word(pointers + 4) == len(executable)
    assert bytes(stock.uc.mem_read(stock.word(pointers), len(executable))) == executable
    info, installed = stock.info(0x10002, 1)
    # Installed metadata is authoritative, including its unknown optional TLV.
    package_metadata = installed[32:] + unknown
    package_pointer = stock.alloc(len(package_metadata))
    stock.uc.mem_write(package_pointer, package_metadata)
    stock.uc.mem_write(info + 24, u32(package_pointer, len(package_metadata)))
    expected = stock.body(5, 0x10002, metadata=package_metadata + workspace)
    assert stock.invoke("ax_catalog_upsert", info, result) == 0
    stock.verify(incoming, original, preserved)
    assert stock.word(result + 12) == 1
    assert stock.invoke("ax_catalog_remove_resolved", 5, result) == 0
    assert stock.apps == [incoming] and resolved not in stock.apps
    stock.verify(incoming, original, preserved)
    checks = ["pending executable survives package reconciliation and stale-projection cleanup"]

    for failure in ("allocate", "write", "readback", "close", "sync"):
        previous = bytes(stock.files[(2, "Incoming")])
        pointer = stock.word(incoming + 0x60)
        live = set(stock.live)
        if failure == "allocate":
            stock.fail_allocate = True
        elif failure == "write":
            stock.fail_write.add((2, "Incoming"))
        elif failure == "readback":
            stock.fail_verify.add((2, "Incoming"))
        elif failure == "close":
            stock.fail_close.add((2, "Incoming"))
        else:
            stock.fail_sync = True
        assert stock.invoke("ax_catalog_distribution_resolved", incoming, info) == (
            -2 if failure == "allocate" else -3
        )
        assert stock.word(incoming + 0x60) == pointer and stock.live == live
        assert bytes(stock.files[(2, "Incoming")]) == previous
        stock.verify(incoming, original, preserved)
        checks.append(f"distribution {failure} failure retains the executable and all user bytes")

    assert stock.invoke("ax_catalog_distribution_resolved", incoming, info) == 0
    stock.verify(incoming, expected, preserved)
    before = len(stock.writes), set(stock.live)
    assert stock.invoke("ax_catalog_distribution_resolved", incoming, info) == 0
    assert (len(stock.writes), stock.live) == before
    assert stock.invoke("ax_catalog_distribution", incoming, pointers, pointers + 4) == 0
    assert stock.word(pointers) == stock.word(pointers + 4) == 0
    checks.append("successful dedup removes only code; unknown TLVs and workspace bytes survive")

    for malformed in (
        metadata + distribution,
        metadata + workspace,
        distribution + workspace_record(b"", b"invalid"),
        distribution + struct.pack("<HHI", 0xA501, 0, 4) + b"WSF1",
    ):
        replace_body(stock.body(5, metadata=malformed))
        malformed_before = bytes(stock.files[(2, "Incoming")]), len(stock.writes)
        assert stock.invoke("ax_catalog_distribution", incoming, pointers, pointers + 4) == -5
        assert stock.word(pointers) == stock.word(pointers + 4) == 0
        assert stock.invoke("ax_catalog_remove_resolved", 5, result) == 0
        assert stock.apps == [incoming]
        assert (bytes(stock.files[(2, "Incoming")]), len(stock.writes)) == malformed_before
    checks.append(
        "duplicate code or workspace records and malformed private data retain recovery bytes"
    )
    return checks


def check_workspaces(image: bytes, symbols: dict[str, int]) -> list[str]:
    stock = Stock(image, symbols)
    first = stock.add("Tally", 8, (1, 2, 7, 1))
    copy = stock.add("Project A", 8, (2, 3, 9, 0))
    unrelated = stock.add("Other package", 9, (0, 0, 4, 0))
    other_file = bytes(stock.files[(2, "Other package")])
    checks: list[str] = []

    def write(app: int, data: bytes, *, failure: str = "") -> int:
        name = stock.alloc(10)
        stock.uc.mem_write(name, b"count.dat\0")
        pointer = stock.alloc(len(data)) if data else 0
        if data:
            stock.uc.mem_write(pointer, data)
        if failure == "allocate":
            stock.fail_allocate = True
        elif failure == "write":
            stock.fail_write.add((2, stock.text(app)))
        elif failure == "readback":
            stock.fail_verify.add((2, stock.text(app)))
        elif failure == "close":
            stock.fail_close.add((2, stock.text(app)))
        elif failure == "sync":
            stock.fail_sync = True
        status = stock.invoke("ax_catalog_workspace_replace", app, name, pointer, len(data))
        stock.free(name)
        if pointer:
            stock.free(pointer)
        return status

    def read(app: int) -> bytes:
        name = stock.alloc(10)
        stock.uc.mem_write(name, b"count.dat\0")
        out = stock.alloc(8)
        assert stock.invoke("ax_catalog_workspace_read", app, name, out, out + 4) == 0
        data = bytes(stock.uc.mem_read(stock.word(out), stock.word(out + 4)))
        stock.free(name)
        stock.free(out)
        return data

    assert stock.invoke("ax_catalog_workspace_id", 0xDEADBEEF) == 0
    assert stock.invoke("ax_catalog_workspace_id", first) == 8
    missing_name = stock.alloc(10)
    missing_output = stock.alloc(8)
    stock.uc.mem_write(missing_name, b"count.dat\0")
    assert (
        stock.invoke(
            "ax_catalog_workspace_read", first, missing_name, missing_output, missing_output + 4
        )
        == -6
    )
    assert stock.word(missing_output) == stock.word(missing_output + 4) == 0
    stock.free(missing_name)
    stock.free(missing_output)
    checks.append("an absent workspace file is distinct from invalid metadata or I/O failure")
    assert write(first, u32(11)) == 0
    assert read(first) == u32(11)
    # Emulate the stock serializer's byte-for-byte SAVE/SEND payload. This
    # fixture proves body ownership; it is not a claim of live USB transfer.
    copied = bytes(stock.files[(2, "Tally")][28:])
    old_copy_body = stock.word(copy + 0x60)
    pointer = stock.alloc(len(copied))
    stock.uc.mem_write(pointer, copied)
    stock.uc.mem_write(copy + 0x60, u32(pointer))
    stock.free(old_copy_body)
    settings = bytes(stock.uc.mem_read(copy + 0x50, 16))
    stock.files[(2, "Project A")] = bytearray(u32(15, 1) + settings + u32(len(copied)) + copied)
    assert read(copy) == u32(11)
    assert write(first, u32(22)) == 0
    assert read(first) == u32(22) and read(copy) == u32(11)
    # The App owns the bytes; changing its directory name does not address a
    # different namespace or collide with another copy of the same package.
    for kind in (2, 7, 8):
        stock.files[(kind, "Garden")] = stock.files.pop((kind, "Project A"))
    stock.uc.mem_write(copy, ("Garden\0".encode("utf-16le")).ljust(64, b"\0"))
    assert read(copy) == u32(11)
    preserved = {app: stock.preserved(app) for app in stock.apps}
    checks.append("workspace body copy and rename retain data; later writes are independent")

    result = stock.alloc(24)
    for state in (0, 1):
        info, package = stock.info(0x10001, state)
        stock.uc.mem_write(info, u32(8))
        assert stock.invoke("ax_catalog_upsert", info, result) == 0
        for app, value in ((first, 22), (copy, 11)):
            metadata = package[32:] + workspace_record(b"count.dat", u32(value))
            expected = stock.body(8, 0x10001, state, metadata)
            stock.verify(app, expected, preserved[app])
            assert read(app) == u32(value)
        before = len(stock.writes), set(stock.live)
        assert stock.invoke("ax_catalog_upsert", info, result) == 0
        assert (len(stock.writes), stock.live) == before
    checks.append("package update, disable and enable preserve each workspace's private TLVs")

    for failure in ("allocate", "write", "readback", "close", "sync"):
        previous = bytes(stock.files[(2, "Tally")])
        body = stock.word(first + 0x60)
        live = set(stock.live)
        assert write(first, u32(33), failure=failure) == (-2 if failure == "allocate" else -3)
        assert stock.word(first + 0x60) == body
        assert stock.live == live
        assert bytes(stock.files[(2, "Tally")]) == previous
        assert stock.preserved(first) == preserved[first]
        assert read(first) == u32(22) and read(copy) == u32(11)
        checks.append(f"workspace {failure} failure preserves old body, file and all user state")

    # Packages cannot inject private data. A malformed existing private record
    # is rejected before a rewrite, retaining its bytes for recovery.
    info, _ = stock.info(0x10002, 1)
    stock.uc.mem_write(info, u32(8))
    injected = workspace_record(b"count.dat", u32(77))
    injected_pointer = stock.alloc(len(injected))
    stock.uc.mem_write(injected_pointer, injected)
    stock.uc.mem_write(info + 24, u32(injected_pointer, len(injected)))
    previous = bytes(stock.files[(2, "Tally")])
    assert stock.invoke("ax_catalog_upsert", info, result) == -1
    body = stock.word(first + 0x60)
    data = bytes(stock.uc.mem_read(body, stock.word(body + 8)))
    private_at = data.index(injected[:4], 32)
    stock.uc.mem_write(body + private_at + 4, u32(0xFFFFFFFF))
    assert write(first, u32(33)) == -5
    stock.uc.mem_write(body, data)
    assert bytes(stock.files[(2, "Tally")]) == previous
    checks.append("private TLV injection and malformed stored lengths fail without mutation")

    assert write(first, b"") == 0 and read(first) == b""
    # Remove the loaded body to force the production adapter's lazy load from
    # the serialized file, including private records and the stock settings.
    stock.free(stock.word(copy + 0x60))
    stock.uc.mem_write(copy + 0x60, u32(0))
    assert read(copy) == u32(11)
    assert stock.invoke("ax_catalog_remove_copy", first, 8, result) == 0
    assert stock.invoke("ax_catalog_workspace_id", first) == 0
    assert read(copy) == u32(11)
    assert stock.preserved(copy) == preserved[copy]
    assert bytes(stock.files[(2, "Other package")]) == other_file
    assert stock.preserved(unrelated) == preserved[unrelated]
    checks.append("empty blobs, lazy reload and selected-copy DELETE preserve other workspaces")
    return checks


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=shutil.which("arm-none-eabi-gcc"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if not args.cc:
        parser.error("supply --cc or install arm-none-eabi-gcc")
    out = args.out.resolve()
    if (out == ROOT or ROOT in out.parents) and not out.is_relative_to(ROOT / "build"):
        parser.error("--out must be outside the source repository or under build/")
    out.mkdir(parents=True, exist_ok=True)
    elf, binary = out / "stock-catalog.elf", out / "stock-catalog.bin"
    command = [
        args.cc,
        "-std=c11",
        "-Os",
        "-marm",
        "-mcpu=arm926ej-s",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-nostdlib",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-I",
        str(HEADER.parent),
        "-I",
        str(ROOT / "integration"),
        "-I",
        str(ROOT / "services/include"),
        str(SOURCE),
        str(SUPPORT),
        str(STORAGE),
        str(MEMORY),
        "-Wl,-Ttext=0x1000000,-e,ax_catalog_upsert",
        "-o",
        str(elf),
    ]
    subprocess.run(command, check=True)
    prefix = args.cc.removesuffix("gcc")
    subprocess.run([prefix + "objcopy", "-O", "binary", str(elf), str(binary)], check=True)
    listing = subprocess.check_output([prefix + "nm", "-n", str(elf)], text=True)
    symbols = {
        parts[2]: int(parts[0], 16)
        for line in listing.splitlines()
        if len(parts := line.split()) == 3
    }
    stock = Stock(binary.read_bytes(), symbols)
    first = stock.add("GraphPad", 5, (1, 2, 7, 1))
    second = stock.add("XFunction", 5, (2, 3, 9, 0), lazy=True)
    unrelated = stock.add("Other package", 6, (0, 0, 4, 0))
    # One copy owns an unsaved loaded note, the other only an existing file.
    note_text = "unsaved edit".encode("utf-16le")
    note_buffer = stock.alloc(len(note_text))
    stock.uc.mem_write(note_buffer, note_text)
    note = stock.alloc(12)
    stock.uc.mem_write(note, u32(len(note_text), note_buffer, 1))
    stock.uc.mem_write(first + 0x64, u32(note))
    stock.uc.mem_write(second + 0x40, u32(0))
    stock.uc.mem_write(second + 0x50, u32(3, 4, 6, 2))
    preserved = {app: stock.preserved(app) for app in stock.apps}
    other_file = bytes(stock.files[(2, "Other package")])
    result = stock.alloc(24)
    checks = []

    for app_version, state, label in [
        (0x10001, 1, "package update"),
        (0x10001, 0, "disable all copies"),
        (0x10001, 1, "enable all copies"),
    ]:
        info, expected = stock.info(app_version, state)
        assert stock.invoke("ax_catalog_upsert", info, result) == 0
        assert stock.word(result + 12) == 2
        for app in (first, second):
            stock.verify(app, expected, preserved[app])
        assert stock.word(first + 0x60) != stock.word(second + 0x60)
        before = len(stock.writes), set(stock.live)
        assert stock.invoke("ax_catalog_upsert", info, result) == 0
        assert stock.word(result + 12) == 0
        assert (len(stock.writes), stock.live) == before
        checks.append(label + ": independent bodies, user state and verified no-op")

    for failure, expected_status in [("write", -3), ("allocate", -2)]:
        info, expected = stock.info(0x10002 if failure == "write" else 0x10003, 0)
        old_first = bytes(stock.files[(2, "GraphPad")])
        if failure == "write":
            stock.fail_write.add((2, "GraphPad"))
        else:
            stock.fail_allocate = True
        assert stock.invoke("ax_catalog_upsert", info, result) == expected_status
        assert struct.unpack("<i", stock.uc.mem_read(result + 20, 4))[0] == expected_status
        assert bytes(stock.files[(2, "GraphPad")]) == old_first
        stock.verify(second, expected, preserved[second])
        assert stock.invoke("ax_catalog_upsert", info, result) == 0
        for app in (first, second):
            stock.verify(app, expected, preserved[app])
        checks.append(
            f"{failure} failure: remaining copy synchronized, first error retained, retry repaired"
        )

    before_removal = list(stock.apps), dict(stock.files)
    assert stock.invoke("ax_catalog_remove_copy", 0xDEADBEEF, 5, result) == -5
    assert stock.invoke("ax_catalog_remove_copy", first, 6, result) == -5
    assert (stock.apps, stock.files) == before_removal
    first_file = bytes(stock.files[(2, "GraphPad")])
    assert stock.invoke("ax_catalog_remove_copy", second, 5, result) == 0
    assert stock.word(result + 16) == 1
    assert stock.apps == [first, unrelated]
    assert all(name != "XFunction" for kind, name in stock.files)
    assert stock.preserved(first) == preserved[first]
    assert bytes(stock.files[(2, "GraphPad")]) == first_file
    assert stock.invoke("ax_catalog_remove_copy", first, 5, result) == 1
    assert stock.word(result + 16) == 0
    assert stock.apps == [first, unrelated]
    assert bytes(stock.files[(2, "GraphPad")]) == first_file
    checks.append(
        "Catalog Delete validates selection, removes only one copy, and defers last-copy uninstall"
    )

    stock.add("Third copy", 5, (2, 2, 3, 0))
    assert stock.invoke("ax_catalog_remove", 5, result) == 0
    assert stock.word(result + 16) == 2
    assert stock.apps == [unrelated]
    assert stock.removals == ["XFunction", "GraphPad", "Third copy"]
    assert all(name == "Other package" for kind, name in stock.files)
    assert stock.preserved(unrelated) == preserved[unrelated]
    assert bytes(stock.files[(2, "Other package")]) == other_file
    checks.append("REMOVE deletes every package copy and preserves unrelated Apps")
    checks.extend(check_workspaces(binary.read_bytes(), symbols))
    checks.extend(check_distributions(binary.read_bytes(), symbols))
    checks.extend(check_imports(binary.read_bytes(), symbols))
    checks.extend(check_borrowed_distributions(binary.read_bytes(), symbols))
    checks.extend(check_unreadable_workspace(binary.read_bytes(), symbols))
    checks.extend(check_empty_program_export(binary.read_bytes(), symbols))
    report = {
        "schema": "aspex.catalog.alias-sync.arm-regression.v1",
        "status": "PASS",
        "scope": "Production ARM adapter with host stubs for original OS boundaries; not original-OS acceptance",
        "unicorn_version": version("unicorn"),
        "checks": checks,
        "source_sha256": hashlib.sha256(SOURCE.read_bytes()).hexdigest(),
        "header_sha256": hashlib.sha256(HEADER.read_bytes()).hexdigest(),
        "support_sha256": hashlib.sha256(SUPPORT.read_bytes()).hexdigest(),
        "storage_sha256": hashlib.sha256(STORAGE.read_bytes()).hexdigest(),
        "memory_sha256": hashlib.sha256(MEMORY.read_bytes()).hexdigest(),
        "memory_profile_sha256": hashlib.sha256(
            (ROOT / "services/include/stock19148_profile.h").read_bytes()
        ).hexdigest(),
        "test_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "elf_sha256": hashlib.sha256(elf.read_bytes()).hexdigest(),
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
        "build_command": command,
    }
    (out / "review.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"status": report["status"], "checks": len(checks), "out": str(out)}))


if __name__ == "__main__":
    main()
