"""Production ARM backing adapter boundaries, not original-OS acceptance."""

from __future__ import annotations

import json
import struct
import subprocess
import unittest
from pathlib import Path
from typing import ClassVar

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)

from catalog.tests.check_alias_sync import REGS, create_arm_machine

ROOT = Path(__file__).resolve().parents[2]
CODE, HEAP, STACK, RETURN = 0x1000000, 0x2000000, 0x300FFF0, 0x4000000
MISSING = 0xF030500C
NAMES = (
    "ax_exchange_close",
    "ax_exchange_copy",
    "ax_exchange_format",
    "ax_exchange_get_status",
    "ax_exchange_open",
    "ax_exchange_resize_commit",
    "ax_exchange_resize_prepare",
    "ax_stock_allocate",
    "ax_stock_file_close",
    "ax_stock_file_open",
    "ax_stock_file_read",
    "ax_stock_file_seek",
    "ax_stock_file_size",
    "ax_stock_file_write",
    "ax_stock_release",
    "ax_stock_storage_sync",
)
BOUNDARIES = {name: 0x400100 + i * 4 for i, name in enumerate(NAMES)}


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(v & 0xFFFFFFFF for v in values))


class Stock:
    def __init__(self, image: bytes, symbols: dict[str, int]) -> None:
        self.symbols = symbols
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for address, size in (
            (0, 0x401000),
            (CODE, 0x100000),
            (HEAP, 0x10000),
            (0x3000000, 0x10000),
            (RETURN, 0x1000),
        ):
            self.uc.mem_map(address, size)
        self.uc.mem_write(CODE, image)
        for address, value in (
            (0x29038, 0x4C06B510),
            (0x29078, 0x4903B500),
            (0x1F884, 0x1A6B4),
            (0x24064, 1),
            (0x1F878, 0x1F84C),
            (0x1A6B4, 2048),
            (0x1A6B4 + 16, 49632),
            (0x1A6B4 + 32, 6000),
        ):
            self.uc.mem_write(address, words(value))
        for address, value in ((0x1A6B4 + 4, 8), (0x1A6B4 + 44, 2), (0x1A6B4 + 68, 1)):
            self.uc.mem_write(address, bytes((value,)))
        self.files: dict[str, int] = {}
        self.handles: dict[int, tuple[str, int]] = {}
        self.next_handle = 1
        self.open_error = 0
        self.read_error = False
        self.exchange_error = 0
        self.format_error = 0
        self.write_excess = False
        self.volume_status = [8192, 100, 0, 0, 7, 0, 0]
        self.events: list[tuple[str, object]] = []
        self.live = 0
        self.stopped = False
        self.uc.hook_add(UC_HOOK_CODE, self.hook)

    def string(self, pointer: int, wide: bool = False) -> str:
        data = bytearray()
        width = 2 if wide else 1
        while True:
            unit = bytes(self.uc.mem_read(pointer, width))
            pointer += width
            if not any(unit):
                break
            data.extend(unit)
        return data.decode("utf-16le" if wide else "ascii")

    def hook(self, uc: object, address: int, size: int, user: object) -> None:
        del uc, size, user
        if address == RETURN:
            self.stopped = True
            self.uc.emu_stop()
            return
        if CODE <= address < CODE + 0x100000:
            return
        a, b, c, _ = [self.uc.reg_read(register) for register in REGS]
        result = 0
        if address in (0x29038, 0x29078):
            self.events.append(("lock" if address == 0x29038 else "unlock", 0))
        else:
            name = next((n for n, at in BOUNDARIES.items() if at == address), None)
            assert name, hex(address)
            if name == "ax_stock_file_open":
                path, mode = self.string(a, True), self.string(b)
                self.events.append(("open", (path, mode)))
                if self.open_error and mode == "r+":
                    result = self.open_error
                elif path not in self.files and mode == "r+":
                    result = MISSING
                else:
                    self.files.setdefault(path, 0)
                    result = self.next_handle
                    self.next_handle += 1
                    self.handles[result] = (path, self.files[path] if mode == "a+" else 0)
            elif name == "ax_stock_file_size":
                result = self.files[self.handles[a][0]]
            elif name == "ax_stock_file_seek":
                path, _ = self.handles[a]
                assert c == 0 and b <= self.files[path]
                self.handles[a] = (path, b)
            elif name == "ax_stock_file_read":
                path, at = self.handles[a]
                if self.read_error:
                    result = -7
                else:
                    result = min(c, self.files[path] - at)
                    self.uc.mem_write(b, bytes(result))
                    self.handles[a] = (path, at + result)
            elif name == "ax_stock_file_write":
                path, at = self.handles[a]
                assert not any(self.uc.mem_read(b, c)), "allocation writes must be zero"
                self.handles[a] = (path, at + c)
                self.files[path] = max(self.files[path], at + c)
                self.events.append(("write", c))
                result = c
                if self.write_excess:
                    result += 1
            elif name == "ax_stock_file_close":
                del self.handles[a]
                self.events.append(("close", a))
            elif name == "ax_stock_allocate":
                assert a <= 4096 and not self.live
                self.live = 1
                self.events.append(("allocate", a))
                result = HEAP + 4096
            elif name == "ax_stock_release":
                assert a == HEAP + 4096 and self.live
                self.live = 0
            elif name == "ax_stock_storage_sync":
                self.events.append(("sync", 0))
            elif name == "ax_exchange_format":
                self.events.append(("format", b))
                result = self.format_error
            elif name == "ax_exchange_open":
                self.events.append(("mount", 0))
                result = self.exchange_error
                if not result:
                    self.uc.mem_write(b, words(HEAP + 8192))
            elif name == "ax_exchange_close":
                self.events.append(("unmount", 0))
            elif name == "ax_exchange_get_status":
                assert a == HEAP + 8192
                self.uc.mem_write(b, words(*self.volume_status))
            else:
                raise AssertionError(name)
        self.uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        self.uc.reg_write(UC_ARM_REG_PC, self.uc.reg_read(UC_ARM_REG_LR))

    def invoke(self, name: str, *arguments: int) -> int:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        for register, value in zip(REGS, (*arguments, 0, 0, 0, 0), strict=False):
            self.uc.reg_write(register, value)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.stopped = False
        self.uc.emu_start(self.symbols[name], 0, count=10000000)
        assert self.stopped and not self.live
        value = self.uc.reg_read(UC_ARM_REG_R0)
        return value - 0x100000000 if value & 0x80000000 else value


class BackingContract(unittest.TestCase):
    image: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]

    def fixture(self) -> Stock:
        return Stock(self.image, self.symbols)

    def test_io_error_never_authorizes_creation(self) -> None:
        for status in (-1, -7, 0xF030500D):
            stock = self.fixture()
            stock.open_error = status
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), -7)
            self.assertEqual(stock.events, [("open", ("ASPEXUSB.DAT", "r+"))])
            self.assertFalse(stock.files)

    def test_exact_missing_status_and_real_free_clusters_gate_creation(self) -> None:
        stock = self.fixture()
        stock.uc.mem_write(0x1A6B4 + 32, words(2048))
        self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), -18)
        self.assertFalse(stock.files)  # Headers require the 2049th original cluster.
        self.assertEqual(
            [e for e in stock.events if e[0] == "open"], [("open", ("ASPEXUSB.DAT", "r+"))]
        )

    def test_default_capacity_allocates_exact_bytes_before_format(self) -> None:
        stock = self.fixture()
        self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), 0)
        self.assertEqual(stock.files["ASPEXUSB.DAT"], 4096 + 32 * 1024 * 1024)
        self.assertEqual([e for e in stock.events if e[0] == "format"], [("format", 65536)])
        self.assertEqual([e for e in stock.events if e[0] == "allocate"], [("allocate", 4096)])
        self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)
        self.assertFalse(stock.handles)

    def test_existing_invalid_or_unreadable_container_never_formats(self) -> None:
        for unreadable in (False, True):
            stock = self.fixture()
            stock.files["ASPEXUSB.DAT"] = 4096 + 4 * 1024 * 1024
            stock.read_error = unreadable
            stock.exchange_error = -7
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), -7)
            self.assertNotIn("format", [e[0] for e in stock.events])
            self.assertNotIn("write", [e[0] for e in stock.events])
            self.assertFalse(stock.handles)

    def test_impossible_original_write_count_never_publishes_a_volume(self) -> None:
        stock = self.fixture()
        stock.write_excess = True
        self.assertEqual(stock.invoke("ax_exchange_stock_open", 65536, HEAP), -7)
        self.assertNotIn("format", [event for event, _ in stock.events])
        self.assertFalse(stock.handles)

    def test_archive_identity_binds_complete_backing_length_and_no_write(self) -> None:
        stock = self.fixture()
        size = 4096 + 8192 * 512 + 512  # Safe rollback may retain an allocated tail.
        stock.files["ASPEXUSB.DAT"] = size
        self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
        self.assertEqual(stock.invoke("ax_exchange_stock_identity", HEAP + 8192, HEAP + 128), 0)
        identity = bytes(stock.uc.mem_read(HEAP + 128, 84))
        self.assertEqual(struct.unpack_from("<5I", identity), (size, 8192, 7, 0, 0))
        self.assertEqual(identity[20:44], "ASPEXUSB.DAT".encode("utf-16le"))
        self.assertFalse(any(identity[44:]))
        self.assertNotIn("write", [event for event, _ in stock.events])
        self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)

    def test_archive_identity_refuses_changed_length_foreign_mount_dirty_and_open_handles(
        self,
    ) -> None:
        for field, value, expected in ((2, 1, -11), (3, 1, -11), (5, 1, -12), (6, 1, -12)):
            stock = self.fixture()
            stock.files["ASPEXUSB.DAT"] = 4096 + 8192 * 512
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
            stock.volume_status[field] = value
            self.assertEqual(
                stock.invoke("ax_exchange_stock_identity", HEAP + 8192, HEAP + 128), expected
            )
            self.assertFalse(any(stock.uc.mem_read(HEAP + 128, 84)))
            self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)
        stock = self.fixture()
        stock.files["ASPEXUSB.DAT"] = 4096 + 8192 * 512
        self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
        self.assertEqual(stock.invoke("ax_exchange_stock_identity", HEAP + 1, HEAP + 128), -10)
        stock.files["ASPEXUSB.DAT"] += 512
        self.assertEqual(stock.invoke("ax_exchange_stock_identity", HEAP + 8192, HEAP + 128), -7)
        self.assertFalse(any(stock.uc.mem_read(HEAP + 128, 84)))
        self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)

    def test_archive_identity_rejects_unaligned_or_impossible_geometry(self) -> None:
        for extra, sectors in ((1, 8192), (0, 0), (0, 8193), (0, 0xFFFFFFFF)):
            stock = self.fixture()
            stock.files["ASPEXUSB.DAT"] = 4096 + 8192 * 512 + extra
            self.assertEqual(stock.invoke("ax_exchange_stock_open", 0, HEAP), 0)
            stock.volume_status[0] = sectors
            self.assertEqual(
                stock.invoke("ax_exchange_stock_identity", HEAP + 8192, HEAP + 128), -13
            )
            self.assertFalse(any(stock.uc.mem_read(HEAP + 128, 84)))
            self.assertEqual(stock.invoke("ax_exchange_stock_close", HEAP + 8192), 0)


def check(output: Path, compiler: str) -> None:
    output.mkdir(parents=True, exist_ok=True)
    elf, binary = output / "stock-backing.elf", output / "stock-backing.bin"
    command = [
        compiler,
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
        "-Istorage/include",
        "-Iservices/include",
        "-Iintegration",
        "storage/src/stock19148.c",
        "integration/support.c",
        "-Wl,-Ttext=0x1000000,-e,ax_exchange_stock_open,-z,noexecstack",
    ]
    command.extend(f"-Wl,--defsym,{name}={address:#x}" for name, address in BOUNDARIES.items())
    command.extend(["-lgcc", "-o", str(elf)])
    subprocess.run(command, cwd=ROOT, check=True)
    prefix = compiler.removesuffix("gcc")
    subprocess.run([prefix + "objcopy", "-O", "binary", str(elf), str(binary)], check=True)
    listing = subprocess.check_output([prefix + "nm", "-n", str(elf)], text=True)
    BackingContract.symbols = {
        fields[2]: int(fields[0], 16)
        for line in listing.splitlines()
        if len(fields := line.split()) == 3
    }
    BackingContract.image = binary.read_bytes()
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(BackingContract)
    )
    (output / "report.json").write_text(
        json.dumps(
            {
                "scope": __doc__,
                "original_os_acceptance": False,
                "device_acceptance": False,
                "tests": result.testsRun,
                "success": result.wasSuccessful(),
            },
            indent=2,
        )
        + "\n"
    )
    if not result.wasSuccessful():
        raise SystemExit(1)
