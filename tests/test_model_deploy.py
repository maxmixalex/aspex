"""Model-only Bootstrap removal gates, using synthetic files and image identities."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import TypedDict, cast
from unittest.mock import patch

from aspex_manager.protocol import AppSections
from firmware.delta_image import DeltaPlan
from firmware.layout import image_layout
from migration.archive import write_archive
from migration.plan import StockProfile, make_plan
from migration.receipt import create_model_receipt, validate_model_receipt
from migration.snapshot import FileRecord, encode_snapshot
from tests.test_app_transfer import native_message
from tests.test_migration import settings
from tools import model_deploy as deploy
from tools.json_data import object_value
from tools.model_deploy import validate_copied_removal_seed, validate_removal_inputs


class USBRestorePaths(TypedDict):
    stock_restore_proof: Path | None
    stock_restore_evidence: Path | None
    stock_restore_run: Path | None
    stock_restore_backup: Path | None
    model: Path | None


class EvidencePaths(TypedDict):
    archive: Path
    before_capture: Path
    after_capture: Path
    stopped_nand: Path
    base_image: Path
    target_image: Path


def path_items(paths: EvidencePaths) -> tuple[tuple[str, Path], ...]:
    return (
        ("archive", paths["archive"]),
        ("before_capture", paths["before_capture"]),
        ("after_capture", paths["after_capture"]),
        ("stopped_nand", paths["stopped_nand"]),
        ("base_image", paths["base_image"]),
        ("target_image", paths["target_image"]),
    )


@contextmanager
def fixture(revision: int = 19148) -> Iterator[tuple[EvidencePaths, Path, dict[str, object]]]:
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        paths: EvidencePaths = {
            "archive": root / "recovery.axm",
            "before_capture": root / "before.bin",
            "after_capture": root / "after.bin",
            "stopped_nand": root / "closed-nand.fixture",
            "base_image": root / "aspex-image.fixture",
            "target_image": root / "stock-image.fixture",
        }
        target = f"synthetic Rev{revision} original-image identity, never executed".encode("ascii")
        template = bytes(400)
        profile = StockProfile(hashlib.sha256(target).hexdigest(), template, b"\x3c\0\0\0")
        files = (
            FileRecord("calc.settings", settings(("Tally",))),
            FileRecord("Tally.hpapp", AppSections.parse(native_message()).body),
            FileRecord("AXRT0.bin", b"inactive recovery bytes"),
            FileRecord("private.dat", b"user content"),
        )
        plan = make_plan(files, profile)
        write_archive(paths["archive"], plan, {"synthetic_fixture": True})
        paths["before_capture"].write_bytes(encode_snapshot(files))
        paths["after_capture"].write_bytes(
            encode_snapshot(
                tuple(
                    FileRecord(item.original.name, item.replacement, item.original.attributes)
                    for item in plan.files
                )
            )
        )
        paths["stopped_nand"].write_bytes(bytes(range(64)))
        paths["base_image"].write_bytes(b"synthetic modified-image identity")
        paths["target_image"].write_bytes(target)
        # The production path accepts only the pinned manufacturer's image and
        # full raw model medium. Small fixtures exercise binding and tampering
        # without redistributing either proprietary firmware or a NAND image.
        with (
            patch("migration.receipt.NAND_BYTES", 64),
            patch("migration.plan.TEMPLATE_SHA256", hashlib.sha256(template).hexdigest()),
            patch(
                "migration.plan.LAYOUTS",
                {revision: replace(image_layout(revision), original_sha256=profile.image_sha256)},
            ),
            patch(
                "migration.plan.load_profile",
                return_value={"revision": revision, "original_sb_sha256": profile.image_sha256},
            ),
        ):
            record = create_model_receipt(
                **paths,
                cache_flush_status=0,
                media_flush_status=0,
                model_stopped=True,
                normal_save_after_migration=False,
            )
            receipt = root / "removal.json"
            receipt.write_text(json.dumps(record))
            yield paths, receipt, record


class ModelRemovalTests(unittest.TestCase):
    def test_without_all_evidence_bootstrap_removal_remains_rejected(self) -> None:
        absent = Path("not-accessed")
        with self.assertRaisesRegex(ValueError, "requires user-object migration"):
            validate_removal_inputs(
                removes_bootstrap=True,
                receipt=None,
                archive=None,
                before_capture=None,
                after_capture=None,
                seed=absent,
                base=absent,
                target=absent,
            )
        self.assertIsNone(
            validate_removal_inputs(
                removes_bootstrap=False,
                receipt=None,
                archive=None,
                before_capture=None,
                after_capture=None,
                seed=absent,
                base=absent,
                target=absent,
            )
        )
        with self.assertRaisesRegex(ValueError, "only used for exact-stock"):
            validate_removal_inputs(
                removes_bootstrap=False,
                receipt=absent,
                archive=None,
                before_capture=None,
                after_capture=None,
                seed=absent,
                base=absent,
                target=absent,
            )

    def test_valid_removal_receipt_preserves_all_input_files(self) -> None:
        for revision in (19148, 17818):
            with self.subTest(revision=revision), fixture(revision) as (paths, receipt, expected):
                before = {name: path.read_bytes() for name, path in path_items(paths)}
                actual = validate_removal_inputs(
                    removes_bootstrap=True,
                    receipt=receipt,
                    archive=paths["archive"],
                    before_capture=paths["before_capture"],
                    after_capture=paths["after_capture"],
                    seed=paths["stopped_nand"],
                    base=paths["base_image"],
                    target=paths["target_image"],
                )
                self.assertEqual(actual, expected)
                self.assertEqual(
                    {name: path.read_bytes() for name, path in path_items(paths)}, before
                )
                self.assertFalse(expected["physical_device_test"])
                self.assertTrue(expected["inactive_native_files_retained"])
                paths["target_image"].write_bytes(b"another original firmware")
                with self.assertRaisesRegex(ValueError, "archive's exact original firmware"):
                    validate_model_receipt(receipt, **paths)

    def test_changed_nand_archive_capture_and_images_invalidate_receipt(self) -> None:
        with fixture() as (paths, receipt, _record):
            for name, path in path_items(paths):
                original = path.read_bytes()
                changed = bytearray(original)
                changed[len(changed) // 2] ^= 0x80
                path.write_bytes(changed)
                with self.subTest(file=name), self.assertRaises(ValueError):
                    validate_model_receipt(receipt, **paths)
                self.assertEqual(path.read_bytes(), changed)
                path.write_bytes(original)

    def test_unclosed_resaved_or_unflushed_state_never_creates_a_removal_receipt(self) -> None:
        with fixture() as (paths, receipt, original):
            before = paths["stopped_nand"].read_bytes()
            for cache, media, stopped, resaved in (
                (1, 0, True, False),
                (0, -1, True, False),
                (0, 0, False, False),
                (0, 0, True, True),
            ):
                with self.subTest(state=(cache, media, stopped, resaved)):
                    with self.assertRaisesRegex(ValueError, "closed model"):
                        create_model_receipt(
                            **paths,
                            cache_flush_status=cache,
                            media_flush_status=media,
                            model_stopped=stopped,
                            normal_save_after_migration=resaved,
                        )
            self.assertEqual(paths["stopped_nand"].read_bytes(), before)
            self.assertEqual(json.loads(receipt.read_text()), original)
            altered = dict(original, model_stopped=False)
            receipt.write_text(json.dumps(altered))
            with self.assertRaises(ValueError):
                validate_model_receipt(receipt, **paths)

    def test_actual_copy_is_bound_again_before_original_sector_writes(self) -> None:
        with fixture() as (paths, _receipt, record):
            directory = paths["stopped_nand"].parent
            good = {
                "seed_sha256": record["stopped_nand_sha256"],
                "candidate_sha256": record["target_image_sha256"],
                "nand": {
                    "before_sha256": record["stopped_nand_sha256"],
                    "bytes": record["stopped_nand_bytes"],
                },
            }
            report = directory / "run.json"
            report.write_text(json.dumps(good))
            validate_copied_removal_seed(directory, record)
            for wrong in (
                dict(good, seed_sha256="changed source"),
                dict(good, candidate_sha256="changed image"),
                dict(good, nand={"before_sha256": "changed copy", "bytes": 64}),
                dict(good, nand={"before_sha256": record["stopped_nand_sha256"], "bytes": 63}),
            ):
                report.write_text(json.dumps(wrong))
                with self.assertRaisesRegex(ValueError, "copied NAND or target"):
                    validate_copied_removal_seed(directory, record)

    def test_usb_stock_path_is_explicit_complete_and_exclusive(self) -> None:
        absent = Path("not-accessed")
        options: USBRestorePaths = {
            "stock_restore_proof": absent,
            "stock_restore_evidence": absent,
            "stock_restore_run": absent,
            "stock_restore_backup": absent,
            "model": absent,
        }

        def check(
            values: USBRestorePaths,
            *,
            removes_bootstrap: bool = True,
            finalizer_receipt: Path | None = None,
        ) -> dict[str, object] | None:
            return validate_removal_inputs(
                removes_bootstrap=removes_bootstrap,
                receipt=None,
                archive=None,
                before_capture=None,
                after_capture=None,
                seed=absent,
                base=absent,
                target=absent,
                finalizer_receipt=finalizer_receipt,
                **values,
            )

        missing: tuple[USBRestorePaths, ...] = (
            {**options, "stock_restore_proof": None},
            {**options, "stock_restore_evidence": None},
            {**options, "stock_restore_run": None},
            {**options, "stock_restore_backup": None},
            {**options, "model": None},
        )
        with patch.object(deploy, "validate_stock_restore_source") as validate:
            validate.return_value = {"schema": "aspex.stock-restore.target.v1"}
            self.assertEqual(check(options), validate.return_value)
            validate.assert_called_once_with(
                base=absent,
                target=absent,
                proof=absent,
                evidence=absent,
                run=absent,
                backup=absent,
                seed=absent,
                model=absent,
            )
            for index, values in enumerate(missing):
                with (
                    self.subTest(missing=index),
                    self.assertRaisesRegex(ValueError, "Complete USB"),
                ):
                    check(values)
            with self.assertRaisesRegex(ValueError, "one complete"):
                check(options, finalizer_receipt=absent)
            with self.assertRaisesRegex(ValueError, "only used for exact-stock"):
                check(options, removes_bootstrap=False)
            self.assertEqual(validate.call_count, 1)

    def test_usb_stock_cli_passes_evidence_and_retains_full_historical_span(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base, target = root / "base.sb", root / "original.sb"
            base.write_bytes(bytes(4096))
            target.write_bytes(bytes(2048))
            proposed = cast(
                DeltaPlan,
                {
                    "base": {"exact_original_image": False},
                    "target": {"exact_original_image": True, "revision": 19148},
                    "span_sectors": 2,
                    "execution_requirement": "synthetic fixture; no Guest",
                },
            )
            evidence: dict[str, object] = {
                "schema": "aspex.stock-restore.target.v1",
                "base_image_sha256": hashlib.sha256(base.read_bytes()).hexdigest(),
                "target_image_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                "terminal_span_sectors": 8,
                "stopped_nand_sha256": "1" * 64,
                "stopped_nand_bytes": 138412032,
            }
            argv = [
                "model_deploy",
                "--base",
                str(base),
                "--target",
                str(target),
                "--updater",
                str(root / "updater"),
                "--binary",
                str(root / "model"),
                "--seed",
                str(root / "closed-nand"),
                "--out",
                str(root / "new-install"),
            ]
            for name in ("proof", "evidence", "run", "backup"):
                argv.extend(("--stock-restore-" + name, str(root / name)))
            with (
                patch.object(sys, "argv", argv),
                patch.object(deploy, "plan", return_value=proposed),
                patch.object(
                    deploy, "validate_stock_restore_source", return_value=evidence
                ) as gate,
                patch.object(deploy, "install", return_value=0) as installer,
            ):
                self.assertEqual(deploy.main(), 0)
                gate.assert_called_once_with(
                    base=base,
                    target=target,
                    proof=root / "proof",
                    evidence=root / "evidence",
                    run=root / "run",
                    backup=root / "backup",
                    seed=root / "closed-nand",
                    model=root / "model",
                )
                metadata = object_value(installer.call_args.kwargs["report_metadata"])
                plan = object_value(metadata["offline_plan"])
                self.assertEqual(plan["span_sectors"], 8)
                self.assertIn("0xff tail", str(plan["execution_requirement"]))
                self.assertEqual(metadata["bootstrap_removal_migration"], evidence)
                self.assertFalse(metadata["physical_device_write"])
                self.assertIn(
                    "tools/stock_restore.py", object_value(metadata["stock_restore_sources"])
                )


if __name__ == "__main__":
    unittest.main()
