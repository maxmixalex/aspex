"""Compose real protocol/admission validators without granting device writes."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

from finalizer.admission import Admission, parse
from finalizer.continue_finalizer import prepare_usb
from finalizer.output_host import read_output, verify_output
from tests.test_finalizer_output import export_fixture
from tests.test_finalizer_output_host import FixtureFeatures


class UsbContinuationTests(unittest.TestCase):
    fixture_directory: ClassVar[tempfile.TemporaryDirectory[str]]
    package: ClassVar[bytes]
    terminal: ClassVar[bytes]
    proof: ClassVar[bytes]
    info: ClassVar[bytes]
    admission: ClassVar[Admission]

    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture_directory = tempfile.TemporaryDirectory(prefix="aspex-continuation-fixture-")
        cls.package, cls.terminal, cls.proof, cls.info = export_fixture(
            Path(cls.fixture_directory.name)
        )
        cls.admission = parse(cls.package)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.fixture_directory.cleanup()

    def inputs(self, root: Path) -> tuple[Path, Path]:
        image, capture = root / "image", root / "capture"
        image.mkdir()
        (image / "admission.bin").write_bytes(self.package)
        (image / "candidate.json").write_text(
            json.dumps({"admission_sha256": self.admission.sha256})
        )
        read_output(FixtureFeatures(self.info, self.terminal, self.proof), self.admission, capture)
        return image, capture

    def test_only_actual_verified_proof_is_added_to_immutable_package(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image, capture = self.inputs(root)
            output = root / "continuation.bin"
            digest = prepare_usb(image, capture, output)
            self.assertEqual(hashlib.sha256(output.read_bytes()).hexdigest(), digest)
            continued = parse(output.read_bytes())
            self.assertEqual(continued.control_proof, self.proof)
            self.assertEqual(continued.ready_record, self.admission.ready_record)
            self.assertEqual(continued.segments, self.admission.segments)
            for field in (
                "original_bytes",
                "installed_bytes",
                "installed_sha256",
                "source_nand_sha256",
                "code",
            ):
                self.assertEqual(getattr(continued, field), getattr(self.admission, field))
            receipt = verify_output(capture, self.admission)
            self.assertFalse(receipt["removal_authorized"])
            self.assertFalse(receipt["physical_device_acceptance"])
            self.assertFalse(receipt["controller_detachment_observed"])
            with self.assertRaises(FileExistsError):
                prepare_usb(image, capture, output)

    def test_partial_or_changed_capture_never_creates_output(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image, capture = self.inputs(root)
            (capture / "feature-wire.json").write_text("[]\n")
            output = root / "continuation.bin"
            with self.assertRaises(ValueError):
                prepare_usb(image, capture, output)
            self.assertFalse(output.exists())

    def test_second_stage_cannot_be_reused_as_a_first_stage(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image, capture = self.inputs(root)
            continued = root / "continued.bin"
            digest = prepare_usb(image, capture, continued)
            (image / "admission.bin").write_bytes(continued.read_bytes())
            (image / "candidate.json").write_text(json.dumps({"admission_sha256": digest}))
            output = root / "must-not-exist.bin"
            with self.assertRaisesRegex(ValueError, "first-stage"):
                prepare_usb(image, capture, output)
            self.assertFalse(output.exists())

    def test_exact_bytes_used_for_package_must_match_verified_proof(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image, capture = self.inputs(root)
            original = verify_output

            def change_after_verification(path: Path, admission: Admission) -> dict[str, object]:
                self.assertEqual(admission, self.admission)
                receipt = original(path, self.admission)
                changed = bytearray(self.proof)
                changed[616] ^= 1
                (path / "control-proof.bin").write_bytes(changed)
                return receipt

            output = root / "must-not-exist.bin"
            with patch("finalizer.continue_finalizer.verify_output", change_after_verification):
                with self.assertRaisesRegex(ValueError, "changed after"):
                    prepare_usb(image, capture, output)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
