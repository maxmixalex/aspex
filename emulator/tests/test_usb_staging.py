"""Stopped-CPU host DMA must avoid every endpoint and restore temporary SRAM."""

import struct
import unittest
from pathlib import Path

from tools.model_protocol import RunStop
from tools.usb_updater import BASE, Host


class MemoryRSP:
    """Exercise real Host.staged against an independent synchronous DMA fixture."""

    def __init__(self) -> None:
        self.memory = bytearray(bytes(range(256)) * 2048)
        self.memory[0x30000:0x31400] = bytes(0x1400)
        self.words = {BASE + 0x158: 0x30000}
        self.writes: list[tuple[int, bytes]] = []
        self.dma_error = False
        self.corrupt_restore = False

    def queue(self, index: int, count: int, pages: list[int]) -> None:
        qh = 0x30000 + 64 * index
        td = 0x31000 + 32 * index
        struct.pack_into("<I", self.memory, qh + 4, td)
        overlay = struct.pack("<8I", 1, count << 16 | 0x8080, *pages, 0)
        self.memory[qh + 8 : qh + 40] = overlay
        self.memory[td : td + 32] = overlay

    def command(self, body: str) -> str:
        if not body.startswith("m"):
            raise AssertionError("The fixture permits memory reads only")
        address, count = (int(value, 16) for value in body[1:].split(","))
        if address >= BASE:
            if count != 4:
                raise AssertionError("Unexpected MMIO extent")
            return struct.pack("<I", self.words.get(address, 0)).hex()
        return self.memory[address : address + count].hex()

    def write(self, address: int, data: bytes) -> None:
        self.writes.append((address, data))
        if address < BASE:
            self.memory[address : address + len(data)] = data
            if self.corrupt_restore and len(data) >= 4096:
                self.memory[address] ^= 255
            return
        (value,) = struct.unpack("<I", data)
        self.words[address] = value
        if address != BASE + 0x800:
            return
        endpoint, operation = value & 15, value >> 5 & 3
        qh = 0x30000 + 64 * (2 * endpoint + (operation == 1))
        size = struct.unpack_from("<I", self.memory, qh + 12)[0] >> 16 & 0x3FFF
        native = struct.unpack_from("<I", self.memory, qh + 16)[0]
        if operation == 1:
            target = self.words[BASE + 0x818]
            self.memory[target : target + size] = self.memory[native : native + size]
            self.words[BASE + 0x814] = 0x10000 if self.dma_error else size
        elif operation == 2:
            source, count = self.words[BASE + 0x80C], self.words[BASE + 0x810]
            self.memory[native : native + count] = self.memory[source : source + count]
        else:
            raise AssertionError("Unexpected DMA operation")

    def reg(self, num: int) -> int:
        raise AssertionError("DMA must not access CPU registers")

    def registers(self) -> dict[str, str]:
        raise AssertionError("DMA must not access CPU registers")

    def run(self, seconds: float) -> RunStop:
        raise AssertionError("Temporary SRAM must be restored before any CPU resume")


class StagingTests(unittest.TestCase):
    def test_observed_inquiry_endpoint_does_not_block_control_in(self) -> None:
        rsp = MemoryRSP()
        rsp.queue(1, 18, [0x40000, 0, 0, 0, 0])
        # archive-v2-export-run: EP3 IN was still primed for 36-byte INQUIRY;
        # its fifth conservative page pointer was 0x78000 (token 0x248080).
        rsp.queue(7, 36, [0x74000, 0x75000, 0x76000, 0x77000, 0x78000])
        before = bytes(rsp.memory)
        host = Host(rsp, Path())
        self.assertEqual(host.staged(3, True), before[0x74000:0x74024])
        self.assertEqual(rsp.memory, before)
        self.assertEqual(host.staged(0, True), before[0x40000:0x40012])
        self.assertEqual(rsp.memory, before)
        for transfer in host.staging:
            self.assertNotEqual(transfer["address"], "0x78000")
            self.assertTrue(transfer["restored_before_cpu_resume"])

    def test_out_uses_another_page_without_touching_unrelated_dma(self) -> None:
        rsp = MemoryRSP()
        rsp.queue(8, 512, [0x40000, 0, 0, 0, 0])
        rsp.queue(7, 36, [0x7C000, 0x7D000, 0x7E000, 0x7F000, 0])
        expected = rsp.memory.copy()
        payload = bytes(reversed(range(31)))
        expected[0x40000 : 0x40000 + len(payload)] = payload
        host = Host(rsp, Path())
        self.assertEqual(host.staged(4, False, payload), b"")
        self.assertEqual(rsp.memory, expected)
        self.assertNotEqual(host.staging[0]["address"], "0x7c000")

    def test_whole_rounded_extent_must_fit_between_excluded_pages(self) -> None:
        rsp = MemoryRSP()
        rsp.queue(1, 8193, [0x40000, 0x41000, 0x42000, 0, 0])
        rsp.queue(7, 36, [0x78000, 0x7A000, 0, 0, 0])
        before = bytes(rsp.memory)
        host = Host(rsp, Path())
        self.assertEqual(host.staged(0, True), before[0x40000:0x42001])
        address = int(str(host.staging[0]["address"]), 16)
        extent = int(str(host.staging[0]["saved_extent"]))
        self.assertEqual(extent, 12288)
        self.assertGreaterEqual(address, 0x78000)
        self.assertLessEqual(address + extent, 0x80000)
        for page in (0x78000, 0x7A000):
            self.assertTrue(address >= page + 4096 or address + extent <= page)
        self.assertEqual(rsp.memory, before)

    def test_fragmented_window_refuses_before_any_write(self) -> None:
        rsp = MemoryRSP()
        rsp.queue(1, 8192, [0x40000, 0x41000, 0, 0, 0])
        rsp.queue(7, 36, [0x78000, 0x7A000, 0x7C000, 0x7E000, 0])
        before = bytes(rsp.memory)
        host = Host(rsp, Path())
        with self.assertRaisesRegex(RuntimeError, "no host staging span"):
            host.staged(0, True)
        self.assertEqual(rsp.writes, [])
        self.assertEqual(rsp.memory, before)
        self.assertIn("staging_rejections", host.log)

    def test_dma_failure_restores_full_temporary_extent(self) -> None:
        rsp = MemoryRSP()
        rsp.queue(1, 18, [0x40000, 0, 0, 0, 0])
        rsp.dma_error = True
        before = bytes(rsp.memory)
        host = Host(rsp, Path())
        with self.assertRaisesRegex(RuntimeError, "VH IN DMA error"):
            host.staged(0, True)
        self.assertEqual(rsp.memory, before)
        self.assertTrue(host.staging[0]["restored_before_cpu_resume"])

    def test_failed_restore_does_not_resume_cpu(self) -> None:
        rsp = MemoryRSP()
        rsp.queue(1, 18, [0x40000, 0, 0, 0, 0])
        rsp.corrupt_restore = True
        host = Host(rsp, Path())
        with self.assertRaisesRegex(RuntimeError, "refusing CPU resume"):
            host.staged(0, True)
        self.assertFalse(host.staging[0]["restored_before_cpu_resume"])

    def test_zero_length_status_has_no_sram_extent(self) -> None:
        rsp = MemoryRSP()
        rsp.queue(0, 0, [0x78000, 0x79000, 0x7A000, 0x7B000, 0])
        rsp.queue(7, 36, [0x7C000, 0x7D000, 0x7E000, 0x7F000, 0])
        before = bytes(rsp.memory)
        host = Host(rsp, Path())
        self.assertEqual(host.staged(0, False, b""), b"")
        self.assertEqual(rsp.memory, before)
        self.assertEqual(host.staging[0]["saved_extent"], 0)
        self.assertTrue(all(address >= BASE for address, _ in rsp.writes))


if __name__ == "__main__":
    unittest.main()
