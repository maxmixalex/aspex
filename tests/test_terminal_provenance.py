"""Bound exact initial-cleanup provenance without granting a device operation."""

from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from migration.terminal_provenance import SCHEMA, interrupted_wire, load, system_link
from tests.test_terminal_receipt import frame_fixture
from tools.model_checkpoint import NAND_BYTES, digest


def reference(path: Path) -> dict[str, object]:
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": digest(path)}


class TerminalProvenanceTests(unittest.TestCase):
    def test_references_reopen_files_and_reject_mutation_during_validation(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payload = root / "payload"
            payload.write_bytes(b"synthetic referenced evidence")
            ref = reference(payload)
            record: dict[str, object] = {
                "schema": SCHEMA,
                "census": dict.fromkeys(
                    ("summary", "inventory", "active_container", "archive"), ref
                ),
                "install_chain": [
                    dict.fromkeys(("report", "nand", "base_image", "target_image"), ref)
                ],
                "interrupted": None,
                "revalidation_nand": None,
                "cut": None,
            }
            path = root / "provenance.json"
            path.write_text(json.dumps(record))
            proof = load(path)
            proof.unchanged()
            self.assertIn(payload, proof.references)
            payload.write_bytes(b"changed referenced evidence")
            with self.assertRaisesRegex(ValueError, "changed during"):
                proof.unchanged()
            with self.assertRaisesRegex(ValueError, "identity changed"):
                load(path)

    def test_unknown_partial_and_unbounded_provenance_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            payload = root / "payload"
            payload.write_bytes(b"x")
            ref = reference(payload)
            census: dict[str, object] = dict.fromkeys(
                ("summary", "inventory", "active_container", "archive"), ref
            )
            links: list[dict[str, object]] = [
                dict.fromkeys(("report", "nand", "base_image", "target_image"), ref)
            ]
            valid: dict[str, object] = {
                "schema": SCHEMA,
                "census": dict.fromkeys(
                    ("summary", "inventory", "active_container", "archive"), ref
                ),
                "install_chain": [
                    dict.fromkeys(("report", "nand", "base_image", "target_image"), ref)
                ],
                "interrupted": None,
                "revalidation_nand": None,
                "cut": None,
            }
            variants = [
                {**valid, "schema": "unknown"},
                {**valid, "trust_source": True},
                {**valid, "install_chain": []},
                {**valid, "install_chain": links * 17},
                {**valid, "interrupted": {"report": ref, "wire": ref, "nand": ref}},
                {**valid, "cut": {"report": ref, "nand": ref}},
                {**valid, "census": {"summary": ref}},
            ]
            path = root / "provenance.json"
            for record in variants:
                with self.subTest(record=record):
                    path.write_text(json.dumps(record))
                    with self.assertRaises(ValueError):
                        load(path)
            link = root / "link"
            link.symlink_to(payload)
            path.write_text(
                json.dumps({**valid, "census": {**census, "summary": {**ref, "path": str(link)}}})
            )
            with self.assertRaisesRegex(ValueError, "Regular"):
                load(path)

    def test_system_ancestry_requires_closed_exact_source_model_and_three_full_reads(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            image, nand, report_path = root / "image", root / "nand", root / "run.json"
            image.write_bytes(b"SB" * 2048)
            with nand.open("wb") as stream:
                stream.truncate(NAND_BYTES)
            target_sha, nand_sha = digest(image), digest(nand)
            source_sha, model_sha = hashlib.sha256(b"source").hexdigest(), "a" * 64
            copies: list[dict[str, object]] = [
                {
                    "tag": tag,
                    "matches_input": True,
                    "base_matches_input": True,
                    "base_original_sha256": target_sha,
                    "original_bytes_sha256": target_sha,
                    "sector_size": 2048,
                    "preflight_reads": 2,
                    "reads": 2,
                    "writes": 0,
                    "changed_sectors": 0,
                    "changed_runs": [],
                }
                for tag in ("0x50", "0x60", "0x70")
            ]
            valid: dict[str, object] = {
                "schema": "aspex.runtime.model-install.v1",
                "status": "installed-and-readback-verified",
                "error": None,
                "exit_code": 0,
                "physical_device_test": False,
                "data_volume_formatted": False,
                "input_seed_overwritten": False,
                "seed_unchanged": True,
                "seed_sha256": source_sha,
                "candidate_sha256": target_sha,
                "qemu_sha256": model_sha,
                "nand": {
                    "bytes": NAND_BYTES,
                    "before_sha256": source_sha,
                    "after_sha256": nand_sha,
                },
                "usb_session": {"firmware_transfers": copies},
            }

            def check(record: dict[str, object]) -> str:
                report_path.write_text(json.dumps(record))
                return system_link(
                    report_path, nand, image, image, source_sha, model_sha, zero_write=True
                )

            self.assertEqual(check(valid), nand_sha)
            for field, value in (
                ("seed_sha256", "b" * 64),
                ("candidate_sha256", "b" * 64),
                ("qemu_sha256", "b" * 64),
                ("exit_code", -24),
                ("seed_unchanged", False),
                ("physical_device_test", True),
                ("data_volume_formatted", True),
                ("data_volume_formatted", None),
                ("input_seed_overwritten", True),
                ("input_seed_overwritten", None),
                ("error", "interrupted"),
                ("status", "partial"),
            ):
                with self.subTest(field=field), self.assertRaises(ValueError):
                    check({**valid, field: value})
            for field, copy_value in (
                ("reads", 1),
                ("preflight_reads", 1),
                ("matches_input", False),
                ("base_matches_input", False),
                ("sector_size", 512),
                ("base_original_sha256", "b" * 64),
                ("writes", 1),
                ("changed_sectors", 1),
                ("changed_runs", [[0, 1]]),
            ):
                changed = copy.deepcopy(copies)
                changed[2][field] = copy_value
                with self.subTest(copy_field=field), self.assertRaises(ValueError):
                    check({**valid, "usb_session": {"firmware_transfers": changed}})
            with self.assertRaises(ValueError):
                check({**valid, "usb_session": {"firmware_transfers": copies[:2]}})

    def test_product_terminal_or_failed_owner_is_never_environment_interruption(self) -> None:
        _, admission = frame_fixture()
        reports: tuple[dict[str, object], ...] = (
            {
                "schema": "aspex.finalizer.native-terminal.v2",
                "status": "failed",
                "error": "RSP closed",
                "terminal": {"status": -7},
            },
            {
                "schema": "aspex.finalizer.native-terminal.v2",
                "status": "failed",
                "error": "RSP closed",
                "failed_owner_snapshot": {},
            },
            {
                "schema": "aspex.finalizer.native-terminal.v2",
                "status": "native-stage-closed",
                "error": None,
            },
        )
        for report in reports:
            with (
                self.subTest(report=report),
                self.assertRaisesRegex(ValueError, "terminal failure"),
            ):
                interrupted_wire(report, admission, Path("never-opened"), Path("never-opened"))


if __name__ == "__main__":
    unittest.main()
