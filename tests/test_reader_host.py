"""Host contracts use transport fixtures, never a physical USB device."""

from __future__ import annotations

import hashlib
import io
import json
import struct
import tempfile
import unittest
import zlib
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from firmware.sb_gate import aes, crc_mpeg
from hardware.reader import __main__ as cli
from hardware.reader import host, image


def image_fixture() -> tuple[bytes, dict[str, object]]:
    binary = bytes(range(128))
    raw = image.encode(binary)
    record: dict[str, object] = {
        "schema": "aspex.sram-reader-build.v1",
        "load_address": image.START,
        "entry": image.START,
        "sram_end": image.END,
        "bss_start": image.START + len(binary),
        "bss_end": image.START + 4096,
        "stack_bottom": image.END - image.STACK_BYTES,
        "binary_bytes": len(binary),
        "binary_sha256": hashlib.sha256(binary).hexdigest(),
        "image_sha256": hashlib.sha256(raw).hexdigest(),
        "image": "aspex-nand-reader.sb",
        "build_id": bytes(range(16)).hex(),
    }
    return raw, record


class ROM:
    def __init__(self) -> None:
        self.writes: list[bytes] = []
        self.bad_status = False
        self.short = False

    def set_report(self, kind: int, ident: int, data: bytes, timeout_ms: int = 2000) -> int:
        assert kind == 2 and ident in (1, 2) and 1 <= timeout_ms <= 2000
        self.writes.append(data)
        return len(data) - 1 if self.short else len(data)

    def get_report(self, kind: int, ident: int, length: int, timeout_ms: int = 2000) -> bytes:
        raise AssertionError("ROM must not use feature reads")

    def interrupt(self, length: int, timeout_ms: int = 2000) -> bytes:
        assert length == 14
        tag = struct.unpack_from("<I", self.writes[0], 5)[0]
        return struct.pack("<BIIIB", 4, 0x53544C42, tag + int(self.bad_status), 0, 0)


class Device:
    def __init__(self) -> None:
        self.response = b""
        self.operations: list[int] = []
        self.pages_read = 0
        self.stopped = False
        self.bad_id = False
        self.corrupt_second = False
        self.fail_page: int | None = None
        self.corruption = ""
        self.closed = False

    def close(self) -> None:
        self.closed = True

    def set_report(self, kind: int, ident: int, data: bytes, timeout_ms: int = 2000) -> int:
        assert (kind, ident, len(data), data[0]) == (3, 1, 33, 1)
        request = data[1:]
        magic, op, seq, page, offset, length, reserved, crc = struct.unpack("<8I", request)
        assert magic == host.MAGIC and crc == zlib.crc32(request[:28])
        assert not offset and not reserved
        operation = op & 0xFFFF
        self.operations.append(operation)
        payload = b""
        status = -6 if self.stopped else 0
        if not status and operation == 1:
            ident_bytes = b"unknown!" if self.bad_id else bytes.fromhex("ecf1009540000000")
            payload = (
                ident_bytes
                + struct.pack("<6I", 2048, 64, host.PAGE_COUNT, 64, 1, self.pages_read)
                + bytes(range(16))
                + struct.pack("<I", 2112)
                + bytes(12)
            )
        elif not status and operation == 2:
            if self.fail_page is not None and self.pages_read == self.fail_page:
                raise OSError("Injected disconnected transport")
            assert length == 2112
            raw = bytearray((page + n * 3) & 255 for n in range(2112))
            if self.corrupt_second and self.pages_read >= host.PAGE_COUNT:
                raw[2048] ^= 1
            payload = bytes(raw)
            self.pages_read += 1
        elif not status and operation == 3:
            self.stopped = True
        header = struct.pack(
            "<IIIiIII", host.MAGIC, op, seq, status, page, len(payload), zlib.crc32(payload)
        )
        self.response = (
            bytes((2,))
            + header
            + struct.pack("<I", zlib.crc32(header))
            + payload
            + bytes(2112 - len(payload))
        )
        return len(data)

    def get_report(self, kind: int, ident: int, length: int, timeout_ms: int = 2000) -> bytes:
        assert (kind, ident, length) == (3, 2, 2145)
        response = bytearray(self.response)
        if self.corruption == "short":
            return bytes(response[:-1])
        if self.corruption == "sequence":
            response[9] ^= 1
        if self.corruption == "payload":
            response[33] ^= 1
        if self.corruption == "padding":
            response[-1] = 1
        if self.corruption == "report":
            response[0] = 1
        return bytes(response)

    def interrupt(self, length: int, timeout_ms: int = 2000) -> bytes:
        raise AssertionError("The running reader must not use ROM status reports")


class ReaderHostTests(unittest.TestCase):
    def test_hynix_profile_requires_exact_id_and_geometry(self) -> None:
        baseline = host.Reader(Device()).info()
        hynix = replace(baseline, nand_id="adf1001dadf1001d")
        hynix.require_known(baseline.build_id)
        for index in range(8):
            raw = bytearray.fromhex(hynix.nand_id)
            raw[index] ^= 0x80 if index == 2 else 1
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "Unknown NAND"):
                replace(hynix, nand_id=raw.hex()).require_known(baseline.build_id)
        with self.assertRaisesRegex(ValueError, "geometry"):
            replace(hynix, main_bytes=0, spare_bytes=0, pages=0, pages_per_block=0).require_known(
                baseline.build_id
            )

    def test_verify_cli_never_opens_usb(self) -> None:
        raw, record = image_fixture()
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            manifest = directory / "build.json"
            manifest.write_text(json.dumps(record))
            (directory / "aspex-nand-reader.sb").write_bytes(raw)
            with (
                patch("sys.argv", ["reader", "verify", "--manifest", str(manifest)]),
                patch.object(cli, "USB") as usb,
                redirect_stdout(io.StringIO()) as output,
            ):
                cli.main()
                usb.assert_not_called()
                self.assertIn("valid-canonical-image", output.getvalue())

    def test_stop_cli_requires_the_selected_build(self) -> None:
        raw, record = image_fixture()
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            manifest = directory / "build.json"
            (directory / "aspex-nand-reader.sb").write_bytes(raw)
            for matching in (False, True):
                record["build_id"] = bytes(range(16)).hex() if matching else "wrong"
                manifest.write_text(json.dumps(record))
                device = Device()
                with (
                    patch(
                        "sys.argv",
                        [
                            "reader",
                            "stop",
                            "--manifest",
                            str(manifest),
                            "--bus",
                            "1",
                            "--address",
                            "2",
                        ],
                    ),
                    patch.object(cli, "USB", return_value=device),
                    redirect_stdout(io.StringIO()),
                ):
                    if matching:
                        cli.main()
                    else:
                        with self.assertRaisesRegex(ValueError, "build differs"):
                            cli.main()
                self.assertEqual(device.operations, [1, 3] if matching else [1])
                self.assertEqual(device.stopped, matching)
                self.assertTrue(device.closed)

    def test_canonical_image_and_constrained_addresses(self) -> None:
        raw, record = image_fixture()
        self.assertEqual(image.validate(raw, record), bytes(range(128)))
        for field, value in (
            ("entry", 0x80000000),
            ("load_address", 0),
            ("bss_end", image.END),
            ("binary_bytes", 65536),
        ):
            changed = dict(record)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                image.validate(raw, changed)
        for offset in (0, 24, 100, len(raw) - 1):
            changed_bytes = bytearray(raw)
            changed_bytes[offset] ^= 1
            changed = dict(record)
            changed["image_sha256"] = hashlib.sha256(changed_bytes).hexdigest()
            with self.assertRaises(ValueError):
                image.validate(bytes(changed_bytes), changed)

    def test_authenticated_format_still_rejects_noncanonical_load(self) -> None:
        raw, record = image_fixture()
        key = hashlib.sha256(b"Aspex SRAM reader image key\0" + bytes(range(128))).digest()[:16]
        body = bytearray(aes(raw[160:-32], key, raw[:16]))
        body[:16] = image.command(2, 0x80000000, 128, crc_mpeg(bytes(range(128))))
        changed = raw[:160] + aes(body, key, raw[:16], True)
        changed += aes(hashlib.sha1(changed).digest() + bytes(12), key, raw[:16], True)
        record["image_sha256"] = hashlib.sha256(changed).hexdigest()
        with self.assertRaisesRegex(ValueError, "canonical"):
            image.validate(changed, record)

    def test_rom_report_framing_and_complete_status(self) -> None:
        raw, record = image_fixture()
        transport = ROM()
        receipt = host.download(transport, raw, record, tag=0x12345678)
        first = transport.writes[0]
        self.assertEqual(len(first), 32)
        self.assertEqual(struct.unpack_from("<III", first, 1), (0x43544C42, 0x12345678, len(raw)))
        self.assertEqual(first[16], 2)
        self.assertEqual(struct.unpack_from(">I", first, 17)[0], len(raw))
        reconstructed = b"".join(data[1:] for data in transport.writes[1:])
        self.assertEqual(reconstructed[: len(raw)], raw)
        self.assertEqual(reconstructed[len(raw) :], bytes((-len(raw)) % 48))
        self.assertFalse(receipt["reader_execution_verified"])
        for bad in ("short", "bad_status"):
            failed = ROM()
            setattr(failed, bad, True)
            with self.assertRaises(OSError):
                host.download(failed, raw, record, tag=7)

    def test_bad_image_is_rejected_before_usb(self) -> None:
        raw, record = image_fixture()
        device = ROM()
        with self.assertRaises(ValueError):
            host.download(device, raw[:-16], record)
        self.assertFalse(device.writes)

    def test_response_integrity_and_unknown_identity(self) -> None:
        for corruption in ("short", "sequence", "payload", "padding", "report"):
            device = Device()
            device.corruption = corruption
            with self.subTest(corruption=corruption), self.assertRaises(OSError):
                host.Reader(device).info()
        device = Device()
        device.bad_id = True
        identity = host.Reader(device).info()
        with self.assertRaisesRegex(ValueError, "Unknown NAND"):
            identity.require_known(bytes(range(16)).hex())
        self.assertEqual(device.operations, [1])

    def test_two_independent_reads_keep_raw_serial_order(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, patch.object(host, "PAGE_COUNT", 260):
            device = Device()
            target = Path(temporary) / "capture"
            receipt = host.acquire(host.Reader(device), target, bytes(range(16)).hex())
            self.assertEqual(receipt["status"], "verified-two-pass")
            self.assertTrue(receipt["two_pass_equal"])
            self.assertEqual(receipt["schema"], "aspex.raw-nand-acquisition.v2")
            self.assertFalse(receipt["logical_page_decoded"])
            self.assertTrue(receipt["stop_confirmed"])
            first, second = (target / f"pass-{n}.raw" for n in (1, 2))
            self.assertEqual(first.read_bytes(), second.read_bytes())
            saved = json.loads((target / "acquisition.json").read_text())
            raw = first.read_bytes()
            prefix = b"".join(raw[i : i + 2048] for i in range(0, len(raw), 2112))
            suffix = b"".join(raw[i + 2048 : i + 2112] for i in range(0, len(raw), 2112))
            for item in saved["passes"]:
                self.assertEqual(item["raw_prefix_2048_sha256"], hashlib.sha256(prefix).hexdigest())
                self.assertEqual(item["raw_suffix_64_sha256"], hashlib.sha256(suffix).hexdigest())
                self.assertNotIn("main_sha256", item)
                self.assertNotIn("spare_sha256", item)
            self.assertEqual(first.stat().st_size, 260 * 2112)
            self.assertEqual(device.operations.count(2), 520)
            self.assertEqual(
                json.loads((target / "acquisition.json").read_text())["status"], "verified-two-pass"
            )
            self.assertNotEqual(first.read_bytes()[2048:2112], bytes([255]) * 64)

    def test_mismatch_and_disconnect_keep_failed_receipts(self) -> None:
        for failure in ("mismatch", "disconnect", "unknown"):
            with (
                self.subTest(failure=failure),
                tempfile.TemporaryDirectory() as temporary,
                patch.object(host, "PAGE_COUNT", 4),
            ):
                device = Device()
                device.corrupt_second = failure == "mismatch"
                device.fail_page = 2 if failure == "disconnect" else None
                device.bad_id = failure == "unknown"
                target = Path(temporary) / "capture"
                with self.assertRaises((OSError, ValueError)):
                    host.acquire(host.Reader(device), target, bytes(range(16)).hex())
                receipt = json.loads((target / "acquisition.json").read_text())
                self.assertEqual(receipt["status"], "failed")
                self.assertFalse(receipt["two_pass_equal"])
                self.assertTrue(receipt["stop_confirmed"])
                self.assertTrue(device.stopped)
                if failure == "unknown":
                    self.assertNotIn(2, device.operations)
                if failure == "disconnect":
                    self.assertEqual((target / "pass-1.raw").stat().st_size, 2 * 2112)
                if failure == "mismatch":
                    self.assertTrue((target / "pass-2.raw").is_file())


if __name__ == "__main__":
    unittest.main()
