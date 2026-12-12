"""Manager restoration handoff; semantic proof math is tested by stock_restore."""

from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from typing import Self, cast
from unittest.mock import Mock, patch

from aspex_manager import deployment, restoration
from aspex_manager.lifecycle import ReadKit
from aspex_manager.web import Desktop
from finalizer.admission import Admission
from tests.test_finalizer_windows_output import ENDPOINT
from tools.model_deploy_journal import TargetProof
from tools.stock_restore import sha


class ProofDirectory:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def names(self) -> tuple[str, ...]:
        return (*self.files, ".lock")

    def read(self, name: str) -> bytes:
        return self.files[name]


class ManagerRestorationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.image = self.root / "terminal"
        self.original = self.root / "original"
        self.image.mkdir()
        self.original.mkdir()
        for path, data in (
            (self.image / "terminal.sb", b"terminal SB"),
            (self.image / "candidate.json", b"{}"),
            (self.image / "admission.bin", b"immutable package"),
            (self.original / "original.sb", b"stock SB"),
            (self.original / "provenance.json", b"{}"),
            (self.original / "restore-proof.json", b"{}"),
        ):
            path.write_bytes(data)
        admission = Mock(spec=Admission)
        admission.control_proof = b"stage nine"
        self.admission = admission
        admission.code = {"firmware_revision": 17818}
        self.kit = ReadKit(
            self.root / "read-kit.json",
            "a" * 64,
            self.image,
            "terminal.sb",
            sha(b"terminal SB"),
            ENDPOINT,
            cast(Admission, admission),
            predeployment_review_sha256="9" * 64,
        )
        self.files = {
            name: name.encode()
            for name in (
                "info.bin",
                "terminal.bin",
                "control-proof.bin",
                "feature-wire.json",
                "receipt.json",
            )
        }
        self.bindings = {
            "backup_receipt_sha256": sha(b"{}"),
            "stock_recovery_evidence_sha256": "b" * 64,
            "terminal_evidence_sha256": "c" * 64,
            "terminal_admission_sha256": "d" * 64,
            "terminal_usb_receipt_sha256": sha(self.files["receipt.json"]),
            "user_archive_receipt_sha256": "e" * 64,
            "predeployment_review_sha256": "9" * 64,
        }
        self.config = self.root / "deployment.json"
        self.document: dict[str, object] = {
            "schema": "aspex.windows.deployment-input.v1",
            "endpoint": asdict(ENDPOINT),
            "bindings": self.bindings,
            "base_image": str(self.image / "terminal.sb"),
            "target_image": str(self.original / "original.sb"),
            "maximum_image_bytes": 65536,
        }
        self.selected = {"revision": 17818, "backup_kind": "existing-user-backup"}
        self.admission_path = self.root / "admission.json"
        self.admission_path.write_bytes(b"reviewed")
        self.target_receipt = json.dumps(self.bindings).encode()
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(
            patch("aspex_manager.restoration.lifecycle.load_kit", return_value=self.kit)
        )
        self.stack.enter_context(
            patch(
                "aspex_manager.restoration.deployment.Admission.inspect", return_value=self.selected
            )
        )
        self.stack.enter_context(
            patch.object(
                restoration,
                "restore_proof",
                return_value={"status": "verified", "maximum_modified_span_bytes": 65536},
            )
        )
        self.saved = self.stack.enter_context(
            patch(
                "aspex_manager.restoration.lifecycle.verify_saved",
                return_value={
                    "stage": "controls-removed",
                    "usb_receipt_sha256": sha(self.files["receipt.json"]),
                },
            )
        )
        self.stack.enter_context(
            patch.object(restoration, "WindowsDirectory", return_value=ProofDirectory(self.files))
        )
        self.stack.enter_context(patch.object(restoration, "verify_owned_output", return_value={}))
        self.create = self.stack.enter_context(
            patch.object(
                restoration,
                "create",
                return_value=(self.target_receipt, b"exact terminal evidence"),
            )
        )

    def proof(self) -> TargetProof:
        self.config.write_text(json.dumps(self.document))
        return restoration.prepare_proof(
            self.config,
            self.admission_path,
            "f" * 64,
            self.original,
            self.kit.path,
            self.kit.digest,
            self.root / "archive",
            self.root / "usb",
        )

    def test_actual_terminal_bytes_and_full_evidence_are_passed_to_stock_validator(self) -> None:
        proof = self.proof()
        self.assertEqual(proof, TargetProof(self.target_receipt, b"exact terminal evidence"))
        self.create.assert_called_once_with(
            b"terminal SB",
            b"stock SB",
            b"{}",
            b"immutable package",
            self.files,
            maximum_image_bytes=65536,
            context="windows",
            predeployment_review_sha256="9" * 64,
        )
        self.saved.assert_called_once()

    def test_first_stage_foreign_revision_and_short_history_fail_before_usb_proof(self) -> None:
        for fault in ("stage", "revision", "maximum"):
            with self.subTest(fault=fault):
                if fault == "stage":
                    self.admission.control_proof = None  # mock, never a real Admission
                elif fault == "revision":
                    self.selected["revision"] = 19148
                else:
                    self.document["maximum_image_bytes"] = 32768
                with self.assertRaises(ValueError):
                    self.proof()
                self.saved.assert_not_called()
                self.create.assert_not_called()
                self.admission.control_proof = b"stage nine"
                self.selected["revision"] = 17818

    def test_changed_base_original_and_usb_receipt_cannot_create_proof(self) -> None:
        alternate = self.root / "alternate.sb"
        alternate.write_bytes(b"different bytes")
        for key in ("base_image", "target_image"):
            before = self.document[key]
            self.document[key] = str(alternate)
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.proof()
            self.document[key] = before
        self.saved.return_value = {"stage": "controls-removed", "usb_receipt_sha256": "0" * 64}
        with self.assertRaisesRegex(ValueError, "receipt changed"):
            self.proof()
        self.create.assert_not_called()

    def test_resume_delegates_with_reopened_proof_and_complete_archive_owner(self) -> None:
        self.config.write_text(json.dumps(self.document))
        with patch(
            "aspex_manager.restoration.deployment.run", return_value={"job_sha256": "1" * 64}
        ) as run:
            result = restoration.run(
                self.config,
                self.admission_path,
                "f" * 64,
                self.original,
                self.root / "journal",
                self.root / "trace",
                kit_path=self.kit.path,
                kit_sha256=self.kit.digest,
                user_archive=self.root / "archive",
                usb_output=self.root / "usb",
                job_sha256="1" * 64,
                loader_receipt=b"actual current Loader receipt",
                loader_log=b"actual current Loader log",
                recover_connection=True,
            )
        self.assertEqual(run.call_args.kwargs["restore_archive_path"], self.root / "archive")
        self.assertEqual(
            run.call_args.kwargs["target_proof"],
            TargetProof(self.target_receipt, b"exact terminal evidence"),
        )
        self.assertEqual(run.call_args.kwargs["job_sha256"], "1" * 64)
        self.assertEqual(run.call_args.kwargs["loader_receipt"], b"actual current Loader receipt")
        self.assertEqual(run.call_args.kwargs["loader_log"], b"actual current Loader log")
        self.assertIs(run.call_args.kwargs["recover_connection"], True)
        self.assertEqual(run.call_args.kwargs["restoration_selection"], result["restoration"])
        self.assertFalse(result["physical_device_acceptance"])

    def test_desktop_uses_same_transaction_and_distinguishes_both_backups(self) -> None:
        self.config.write_text(json.dumps(self.document))
        desktop = Desktop(None, (self.kit.path, self.kit.digest, self.root / "archive"))
        desktop.output = self.root / "saved"
        desktop.read_kit = {
            "kit": str(self.kit.path),
            "kit_sha256": self.kit.digest,
            "backup": str(self.root / "archive"),
            "usb_output": str(self.root / "usb"),
        }
        request: dict[str, object] = {
            "action": "restoration-prepare",
            "config": str(self.config),
            "backup": str(self.original),
            "admission": str(self.admission_path),
            "admission_sha256": "f" * 64,
        }
        with patch(
            "aspex_manager.web.run_restoration",
            return_value={"job_sha256": "1" * 64, "next_step": "Prepared stock restoration"},
        ) as run:
            desktop.perform(request)
            self.assertEqual(run.call_args.args[3].resolve(), self.original.resolve())
            self.assertEqual(run.call_args.kwargs["user_archive"], self.root / "archive")
            self.assertIsNone(run.call_args.kwargs["job_sha256"])
        request["action"] = "restoration-deploy"
        request.pop("config")
        request.pop("backup")
        with patch(
            "aspex_manager.web.run_restoration",
            return_value={"job_sha256": "1" * 64, "next_step": "Completed"},
        ) as run:
            desktop.perform(request)
            self.assertEqual(run.call_args.kwargs["job_sha256"], "1" * 64)
            self.assertEqual(run.call_args.args[3].resolve(), self.original.resolve())

    def test_current_restore_keeps_origin_proof_without_pinning_new_connection(self) -> None:
        self.selected["connection_binding"] = "current-loader-connection"
        self.document["connection_binding"] = "current-loader-connection"
        self.document.pop("endpoint")
        before = self.kit.endpoint
        with patch.object(
            deployment,
            "reviewed_selection",
            return_value=(self.document, None, self.bindings, Mock(), self.selected),
        ) as reviewed:
            proof = self.proof()
        self.assertEqual(proof, TargetProof(self.target_receipt, b"exact terminal evidence"))
        self.assertEqual(self.kit.endpoint, before)
        reviewed.assert_called_once_with(self.config, self.admission_path, "f" * 64)
        self.create.assert_called_once()

    def test_fixed_restore_still_rejects_another_connection(self) -> None:
        self.document["endpoint"] = {**asdict(ENDPOINT), "port_sha256": "1" * 64}
        with self.assertRaisesRegex(ValueError, "physical port"):
            self.proof()
        self.saved.assert_not_called()
        self.create.assert_not_called()

    def test_current_restore_keeps_terminal_revision_and_history_gates(self) -> None:
        self.selected["connection_binding"] = "current-loader-connection"
        self.document["connection_binding"] = "current-loader-connection"
        self.document.pop("endpoint")
        with patch.object(
            deployment,
            "reviewed_selection",
            return_value=(self.document, None, self.bindings, Mock(), self.selected),
        ):
            self.selected["revision"] = 19148
            with self.assertRaises(ValueError):
                self.proof()
            self.selected["revision"] = 17818
            self.document["maximum_image_bytes"] = 32768
            with self.assertRaisesRegex(ValueError, "maximum historical span"):
                self.proof()
            self.document["maximum_image_bytes"] = 65536
            self.saved.return_value = {"stage": "resources-removed"}
            with self.assertRaisesRegex(ValueError, "stage-nine"):
                self.proof()
        self.create.assert_not_called()


if __name__ == "__main__":
    unittest.main()
