"""Host exchange/durability gates using the actual C admission/protocol fixture.

The fixture is synthetic and creates no device, backup or deployment authority.
"""

import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import ClassVar

from finalizer.admission import Admission, parse
from finalizer.output_host import (
    FEATURE_BYTES,
    MAGIC,
    OutputSession,
    read_output,
    verify_info,
    verify_output,
)
from tests.test_finalizer_output import export_fixture


class FixtureFeatures:
    def __init__(self, info: bytes, report: bytes, proof: bytes) -> None:
        self.info, self.report, self.proof = info, report, proof
        self.command = b""
        self.calls = 0
        self.fault = ""

    def set_report(self, kind: int, ident: int, data: bytes, timeout_ms: int = 2000) -> int:
        assert (kind, ident, timeout_ms) == (3, 1, 2000)
        self.command = data
        self.calls += 1
        return FEATURE_BYTES - (self.fault == "short-command")

    def get_report(self, kind: int, ident: int, length: int, timeout_ms: int = 2000) -> bytes:
        assert (kind, ident, length, timeout_ms) == (3, 2, FEATURE_BYTES, 2000)
        _, op, seq, selector = struct.unpack_from("<4I", self.command, 1)
        payload = (
            self.info
            if op == 0x10001
            else (self.report, self.proof)[selector]
            if op == 0x10002
            else b""
        )
        if self.fault == "second-read" and self.calls == 5:
            payload = payload[:-1] + bytes([payload[-1] ^ 1])
        header = struct.pack("<7I", MAGIC, op, seq, 0, selector, len(payload), zlib.crc32(payload))
        response = (
            b"\x02"
            + header
            + struct.pack("<I", zlib.crc32(header))
            + payload
            + bytes(1024 - len(payload))
        )
        if self.fault == "bad-crc":
            response = response[:29] + bytes([response[29] ^ 1]) + response[30:]
        if self.fault == "short-response":
            response = response[:-1]
        return response


class FinalizerOutputHost(unittest.TestCase):
    temporary: ClassVar[tempfile.TemporaryDirectory[str]]
    package: ClassVar[bytes]
    report: ClassVar[bytes]
    proof: ClassVar[bytes]
    info: ClassVar[bytes]
    admission: ClassVar[Admission]

    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-output-native-fixture-")
        cls.package, cls.report, cls.proof, cls.info = export_fixture(Path(cls.temporary.name))
        cls.admission = parse(cls.package)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def device(self) -> FixtureFeatures:
        return FixtureFeatures(self.info, self.report, self.proof)

    def test_selected_revision_native_info_and_complete_readback(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            package, report, proof, info = export_fixture(root, 17818)
            admission = parse(package)
            self.assertEqual(admission.code["firmware_revision"], 17818)
            self.assertEqual(struct.unpack_from("<I", info, 16)[0], 17818)
            verify_info(info, admission)
            for revision in (0, 19148, 17819):
                changed = bytearray(info)
                struct.pack_into("<I", changed, 16, revision)
                with self.assertRaisesRegex(ValueError, "exact admitted image"):
                    verify_info(bytes(changed), admission)
            for data, identity in ((info, self.admission), (self.info, admission)):
                with self.assertRaisesRegex(ValueError, "exact admitted image"):
                    verify_info(data, identity)
            device = FixtureFeatures(info, report, proof)
            output = root / "capture"
            receipt = read_output(device, admission, output)
            self.assertEqual(device.calls, 7)
            self.assertEqual(receipt, verify_output(output, admission))
            self.assertFalse(receipt["removal_authorized"])

    def test_two_actual_reads_durable_reopen_trace_and_stop(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "capture"
            device = self.device()
            receipt = read_output(device, self.admission, output)
            self.assertEqual(device.calls, 7)
            self.assertEqual(receipt, verify_output(output, self.admission))
            self.assertTrue(receipt["fsynced_and_reopened"])
            self.assertFalse(receipt["physical_device_acceptance"])
            self.assertFalse(receipt["controller_detachment_observed"])
            self.assertFalse(receipt["removal_authorized"])
            trace = json.loads((output / "feature-wire.json").read_text())
            trace[3]["response_hex"] = trace[0]["response_hex"]
            (output / "feature-wire.json").write_text(json.dumps(trace))
            with self.assertRaisesRegex(ValueError, "identity"):
                verify_output(output, self.admission)

    def test_changed_second_read_keeps_partial_wire_without_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "capture"
            device = self.device()
            device.fault = "second-read"
            with self.assertRaisesRegex(ValueError, "second complete"):
                read_output(device, self.admission, output)
            self.assertTrue((output / "feature-wire.json").is_file())
            self.assertFalse((output / "receipt.json").exists())
            self.assertEqual(device.calls, 5)

    def test_short_bad_crc_and_failure_forbid_retry(self) -> None:
        for fault in ("short-command", "short-response", "bad-crc"):
            device = self.device()
            device.fault = fault
            session = OutputSession(device)
            with self.subTest(fault=fault), self.assertRaises((ValueError, OSError)):
                session.exchange(1)
            with self.assertRaisesRegex(ValueError, "no retry"):
                session.exchange(1)
            self.assertEqual(device.calls, 1)

    def test_proof_manifest_mismatch_is_not_published(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            device = self.device()
            changed = bytearray(self.proof)
            changed[616] ^= 1
            device.proof = bytes(changed)
            info = bytearray(self.info)
            import hashlib

            info[144:176] = hashlib.sha256(device.proof).digest()
            device.info = bytes(info)
            output = Path(root) / "capture"
            with self.assertRaisesRegex(ValueError, "terminal manifest"):
                read_output(device, self.admission, output)
            self.assertFalse((output / "receipt.json").exists())


if __name__ == "__main__":
    unittest.main()
