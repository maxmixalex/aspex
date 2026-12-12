"""Read-kit trust, preflight and retained USB owner seams; no physical device."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from typing import cast
from unittest.mock import Mock, patch

from aspex_manager import deployment, lifecycle, ownership
from aspex_manager.recovery import exact_image
from aspex_manager.web import Desktop
from finalizer.admission import Admission
from finalizer.windows_output import UnconfirmedWorkerExitError, WindowsFeatures
from migration.removal_protocol import Binding
from tests.test_finalizer_windows_output import ENDPOINT, FakeContext
from tests.test_manager_deployment_ownership import Owner
from tools.usb_journal import EventJournal
from tools.windows_deploy_admission import CONNECTION_BINDINGS


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ReadKitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.image = self.root / "stage1"
        self.image.mkdir()
        self.candidate = b'{"immutable": "receipt"}'
        (self.image / "candidate.json").write_bytes(self.candidate)
        self.profile = self.root / "profile.json"
        self.profile.write_bytes(b"profile")
        self.admission = Mock(spec=Admission)
        self.admission.code = {"firmware_revision": 17818}
        self.admission.sha256 = "a" * 64
        self.admission.ready_record = Mock()
        self.admission.ready_record.hashes = {Binding.BACKUP_RECEIPT: bytes.fromhex("b" * 64)}
        self.admission.control_proof = None
        self.document: dict[str, object] = {
            "schema": "aspex.windows.finalizer-read-permit.v1",
            "operation": "collect-terminal-proof",
            "predeployment_authorized": True,
            "model_only": False,
            "firmware_writes_permitted": False,
            "image_directory": "stage1",
            "image_name": "finalizer.sb",
            "revision": 17818,
            "endpoint": asdict(ENDPOINT),
            "bindings": {
                "candidate_sha256": "c" * 64,
                "candidate_receipt_sha256": sha(self.candidate),
                "admission_sha256": "a" * 64,
                "backup_receipt_sha256": "b" * 64,
                "physical_profile_sha256": sha(b"profile"),
                "transport_source_sha256": "d" * 64,
                "predeployment_review_sha256": "e" * 64,
            },
        }

    def load(self) -> lifecycle.ReadKit:
        path = self.root / "read-kit.json"
        raw = json.dumps(self.document).encode()
        path.write_bytes(raw)
        with (
            patch.object(lifecycle, "exact_image", return_value=self.admission) as image,
            patch.object(lifecycle, "profile_path", return_value=self.profile),
            patch.object(lifecycle, "source_identity", return_value="d" * 64),
        ):
            result = lifecycle.load_kit(path, sha(raw))
        image.assert_called_once_with(
            self.image,
            "c" * 64,
            image_name="finalizer.sb",
            physical=True,
            predeployment_review_sha256="e" * 64,
        )
        return result

    def test_independent_read_permit_does_not_require_postexecution_acceptance(self) -> None:
        kit = self.load()
        self.assertNotIn("physical_device_acceptance", self.document)
        self.assertEqual(kit.endpoint, ENDPOINT)
        self.assertIs(kit.admission, self.admission)

    def test_model_missing_revision_and_foreign_host_fail_before_usb(self) -> None:
        changes = (
            ("model_only", True),
            ("predeployment_authorized", False),
            ("firmware_writes_permitted", True),
            ("revision", 19148),
            ("image_directory", "../stage1"),
            ("schema", "model-only"),
        )
        for key, value in changes:
            old = self.document[key]
            self.document[key] = value
            with self.subTest(key=key), patch.object(lifecycle, "WindowsFeatures") as usb:
                with self.assertRaises(ValueError):
                    self.load()
                usb.assert_not_called()
            self.document[key] = old
        with patch.object(lifecycle, "source_identity", return_value="e" * 64):
            path = self.root / "read-kit.json"
            raw = json.dumps(self.document).encode()
            path.write_bytes(raw)
            with (
                patch.object(lifecycle, "exact_image", return_value=self.admission),
                patch.object(lifecycle, "profile_path", return_value=self.profile),
            ):
                with self.assertRaisesRegex(ValueError, "maintained host"):
                    lifecycle.load_kit(path, sha(raw))

    def test_digest_is_independent_and_absent_kit_cannot_open_usb(self) -> None:
        with patch.object(lifecycle, "bounded_file") as read:
            with self.assertRaises(ValueError):
                lifecycle.load_kit(self.root / "missing", "invalid")
            read.assert_not_called()
        with patch.object(lifecycle, "WindowsFeatures") as usb:
            with self.assertRaises(ValueError):
                lifecycle.collect(
                    self.root / "missing",
                    "a" * 64,
                    self.root,
                    self.root / "out",
                    self.root / "trace",
                )
            usb.assert_not_called()
        kit = self.load()
        with self.assertRaisesRegex(ValueError, "independent review"):
            lifecycle.load_kit(kit.path, "f" * 64)

    def test_model_image_receipt_cannot_be_promoted_by_read_permit(self) -> None:
        raw, package = b"synthetic SB", b"synthetic admission"
        (self.image / "finalizer.sb").write_bytes(raw)
        (self.image / "admission.bin").write_bytes(package)
        receipt = {
            "schema": "aspex.finalizer.native-model-image.v2",
            "model_only": True,
            "status": "built-and-verified",
            "candidate_sha256": sha(raw),
            "admission_sha256": self.admission.sha256,
            "admission_bytes": len(package),
        }
        (self.image / "candidate.json").write_text(json.dumps(receipt))
        with (
            patch("finalizer.qualification.parse", return_value=self.admission),
            patch("finalizer.qualification.inspect") as inspect,
        ):
            with self.assertRaisesRegex(ValueError, "exact finalizer admission"):
                exact_image(self.image, sha(raw), image_name="finalizer.sb", physical=True)
            inspect.assert_not_called()

    def test_desktop_supplied_kit_hides_implementation_hashes_and_retains_proof(self) -> None:
        desktop = Desktop(None, (self.root / "read-kit.json", "a" * 64, self.root / "backup"))
        desktop.output = self.root / "saved"
        with patch.object(lifecycle, "collect", return_value={"usb_output": "proof"}) as collect:
            self.assertEqual(
                desktop.perform({"action": "lifecycle-collect"}), {"usb_output": "proof"}
            )
            self.assertEqual(
                collect.call_args.args[:3],
                (self.root / "read-kit.json", "a" * 64, self.root / "backup"),
            )
        with patch.object(
            lifecycle, "continue_cleanup", return_value={"prepared": True}
        ) as continuation:
            self.assertEqual(desktop.perform({"action": "lifecycle-continue"}), {"prepared": True})
            self.assertEqual(continuation.call_args.args[3], Path("proof"))
        with self.assertRaisesRegex(ValueError, "reviewed read kit"):
            Desktop(None).perform({"action": "lifecycle-collect"})

    def test_unconfirmed_finalizer_exit_retains_output_owners_on_original_thread(self) -> None:
        closed: list[str] = []
        context = FakeContext()
        retained: list[ownership.RetainedDeployment] = []
        with (
            patch("finalizer.windows_output._Job", return_value=context.job),
            patch("finalizer.windows_output.multiprocessing.get_context", return_value=context),
        ):
            worker = WindowsFeatures(ENDPOINT, EventJournal(self.root))
            context.process.stubborn = True
            context.parent.timeout = b"G"
            from finalizer.output_host import OutputSession

            def read(*_: object) -> dict[str, object]:
                OutputSession(worker).exchange(3)
                raise AssertionError("Unconfirmed exit must fail")

            kit = lifecycle.ReadKit(
                self.root / "read-kit.json",
                "a" * 64,
                self.image,
                "finalizer.sb",
                "c" * 64,
                ENDPOINT,
                cast(Admission, self.admission),
            )
            with (
                patch.object(lifecycle, "load_kit", return_value=kit),
                patch.object(lifecycle, "describe", return_value={}),
                patch.object(lifecycle, "require_windows"),
                patch.object(
                    lifecycle,
                    "WindowsDirectory",
                    side_effect=lambda path, create: Owner(str(path), closed),
                ),
                patch.object(lifecycle, "EventJournal", return_value=Mock()),
                patch.object(lifecycle, "WindowsFeatures", return_value=worker),
                patch.object(lifecycle, "read_owned_output", side_effect=read),
                patch.object(ownership, "_RETAINED_DEPLOYMENTS", retained),
            ):
                with self.assertRaises(UnconfirmedWorkerExitError) as caught:
                    lifecycle.collect(
                        kit.path, kit.digest, self.root, Path("output"), Path("trace")
                    )
                self.assertEqual(closed, [])
                self.assertFalse(deployment.confirm_retained_exit(caught.exception))
                context.process.alive, context.process.exitcode = False, -9
                self.assertTrue(deployment.confirm_retained_exit(caught.exception))
                self.assertEqual(closed, ["trace", "output"])
                self.assertEqual(retained, [])

    def test_current_read_kit_requires_explicit_mode_without_session_pins(self) -> None:
        self.document["connection_binding"] = "current-loader-connection"
        self.document.pop("endpoint")
        kit = self.load()
        self.assertIsNone(kit.endpoint)
        self.assertEqual(kit.connection_binding, "current-loader-connection")
        bindings = self.document["bindings"]
        assert isinstance(bindings, dict)
        for key in CONNECTION_BINDINGS:
            with self.subTest(key=key):
                bindings[key] = "f" * 64
                with self.assertRaisesRegex(ValueError, "preselect"):
                    self.load()
                del bindings[key]
        self.document["endpoint"] = asdict(ENDPOINT)
        with self.assertRaisesRegex(ValueError, "preselect"):
            self.load()
        self.document["connection_binding"] = "unknown"
        with self.assertRaisesRegex(ValueError, "Unknown"):
            self.load()
        self.document["connection_binding"] = "fixed"
        self.document.pop("endpoint")
        with self.assertRaises((ValueError, TypeError)):
            self.load()

    def test_current_collection_records_actual_connection_without_rewriting_kit(self) -> None:
        self.document["connection_binding"] = "current-loader-connection"
        self.document.pop("endpoint")
        kit = self.load()
        before = kit.path.read_bytes()
        directory, trace_owner = Mock(), Mock()
        directory.__enter__ = Mock(return_value=directory)
        directory.__exit__ = Mock(return_value=False)
        trace_owner.__enter__ = Mock(return_value=trace_owner)
        trace_owner.__exit__ = Mock(return_value=False)
        directory.read.return_value = b"actual receipt"
        worker = Mock(spec=WindowsFeatures)
        worker.endpoint = ENDPOINT
        worker._failed, worker._exit_confirmed = False, True
        with (
            patch.object(lifecycle, "load_kit", return_value=kit),
            patch.object(lifecycle, "describe", return_value={}),
            patch.object(lifecycle, "require_windows"),
            patch.object(lifecycle, "check_backup"),
            patch.object(lifecycle, "WindowsDirectory", side_effect=[directory, trace_owner]),
            patch.object(lifecycle, "EventJournal", return_value=Mock(seal=Mock(return_value={}))),
            patch.object(lifecycle, "WindowsFeatures", return_value=worker) as factory,
            patch.object(lifecycle, "read_owned_output", return_value={"verified": True}) as read,
        ):
            result = lifecycle.collect(
                kit.path, kit.digest, self.root, self.root / "out", self.root / "trace"
            )
        self.assertIsNone(factory.call_args.args[0])
        read.assert_called_once_with(worker, kit.admission, directory)
        worker.close.assert_called_once()
        self.assertEqual(result["actual_endpoint"], asdict(ENDPOINT))
        self.assertEqual(kit.path.read_bytes(), before)
        self.assertIsNone(kit.endpoint)


if __name__ == "__main__":
    unittest.main()
