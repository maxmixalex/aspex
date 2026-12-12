"""Fixed launchers select current Loader evidence and immutable saved operations."""

from __future__ import annotations

import base64
import io
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext, redirect_stderr
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from aspex_manager.__main__ import main
from aspex_manager.web import Desktop
from tests import test_updater_inspection as inspection_tests
from tests.test_deployment_return import ENDPOINT, fixture, loader
from tests.test_manager_original_data_backup import document as data_document
from tests.test_preparation_cancel import fixture as cancellation_fixture
from tests.test_updater_loader_receipt import encoded, evidence
from tools.json_data import decode_object, object_value
from tools.model_deploy_journal import Journal, canonical, sha
from tools.windows_updater_transaction import RETURN_MARKER


def loading_folder(path: Path) -> tuple[bytes, bytes]:
    path.mkdir()
    raw, log = loader()
    (path / "load-receipt.json").write_bytes(raw)
    (path / "run.jsonl").write_bytes(log)
    return raw, log


@contextmanager
def operation(
    *, prepared: bool = False
) -> Iterator[tuple[Path, tuple[Path, Path, str, Path], Path, str, bytes, bytes]]:
    with fixture() as (record, _media, _base, _target, path, permission):
        path = path.resolve()
        config = path / "config.json"
        config.write_bytes(
            canonical(
                {
                    "schema": "aspex.windows.deployment-input.v1",
                    "endpoint": asdict(ENDPOINT),
                    "bindings": object_value(decode_object(record.job.data)["bindings"]),
                }
            )
        )
        document = decode_object(permission.raw)
        if prepared:
            document["operation"] = "inspect-system-replicas"
            del document["job_sha256"]
        permit = path / "permit.json"
        permit.write_bytes(canonical(document))
        folder = path / "current-loader"
        raw, log = loading_folder(folder)
        inputs = config, permit, sha(permit.read_bytes()), path / "backup"
        yield folder, inputs, path / "journal", record.job.digest, raw, log


@contextmanager
def continued_operation() -> Iterator[
    tuple[Journal, tuple[Path, Path, str, Path], Path, tuple[Path, str], Path]
]:
    with cancellation_fixture(current=True) as (
        record,
        _media,
        _base,
        _target,
        path,
        read_permission,
    ):
        path = path.resolve()
        read = path / "read.json"
        read.write_bytes(read_permission.raw)
        document = decode_object(read_permission.raw)
        document["operation"] = "install-or-update"
        document["job_sha256"] = record.job.digest
        write = path / "write.json"
        write.write_bytes(canonical(document))
        journal = path / "journal"
        config = path / "config.json"
        config.write_bytes(
            canonical(
                {
                    "schema": "aspex.windows.deployment-input.v1",
                    "bindings": object_value(document["bindings"]),
                    "base_image": str(journal / "base.bin"),
                    "target_image": str(journal / "target.bin"),
                }
            )
        )
        folder = path / "current-loader"
        loading_folder(folder)
        yield (
            record,
            (config, write, sha(write.read_bytes()), path / "backup"),
            folder,
            (read, read_permission.expected_sha256),
            journal,
        )


class FixedLauncherTests(unittest.TestCase):
    def test_launcher_requires_complete_fixed_kit_and_independent_saved_digest(self) -> None:
        args = [
            "--no-browser",
            "--deployment-config",
            "config",
            "--deployment-admission",
            "permit",
            "--deployment-admission-sha256",
            "a" * 64,
            "--deployment-backup",
            "backup",
            "--loader-results",
            "current",
            "--deployment-journal",
            "transaction",
            "--deployment-job-sha256",
            "b" * 64,
        ]
        with patch("aspex_manager.web.serve", return_value=0) as serve:
            self.assertEqual(main(args), 0)
        self.assertEqual(serve.call_args.kwargs["loader_results"], Path("current"))
        self.assertEqual(
            serve.call_args.kwargs["deployment_transaction"], (Path("transaction"), "b" * 64)
        )
        for bad in (
            ["--loader-results", "current"],
            args[:-2],
            [*args[:-4], "--deployment-job-sha256", "b" * 64],
            ["--deployment-journal", "transaction", "--deployment-job-sha256", "b" * 64],
        ):
            with (
                self.subTest(args=bad),
                patch("aspex_manager.web.serve") as no_start,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(bad), 1)
                no_start.assert_not_called()

    def test_launcher_cancellation_selection_is_a_complete_independent_pair(self) -> None:
        args = [
            "--deployment-config",
            "config",
            "--deployment-admission",
            "write",
            "--deployment-admission-sha256",
            "a" * 64,
            "--deployment-backup",
            "backup",
            "--deployment-journal",
            "journal",
            "--deployment-job-sha256",
            "b" * 64,
            "--loader-results",
            "current",
            "--deployment-cancel-admission",
            "read",
            "--deployment-cancel-admission-sha256",
            "c" * 64,
        ]
        with patch("aspex_manager.web.serve", return_value=0) as serve:
            self.assertEqual(main(args), 0)
        self.assertEqual(serve.call_args.kwargs["cancellation_admission"], (Path("read"), "c" * 64))
        for key in (
            "--deployment-cancel-admission",
            "--deployment-cancel-admission-sha256",
            "--loader-results",
        ):
            bad = list(args)
            index = bad.index(key)
            del bad[index : index + 2]
            with (
                self.subTest(key=key),
                patch("aspex_manager.web.serve") as server,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(bad), 1)
                server.assert_not_called()

    def test_continued_window_restores_read_cancel_without_changing_saved_job(self) -> None:
        with continued_operation() as (record, inputs, folder, read, journal):
            before_names = record.directory.names()
            # The lock is control state, not an immutable journal payload.
            before = {name: record.directory.read(name) for name in before_names if name != ".lock"}
            # Only the platform directory boundary and synthetic fixture's base
            # classification are substituted; production Journal.load stays real.
            with (
                patch(
                    "aspex_manager.web.WindowsDirectory", return_value=nullcontext(record.directory)
                ) as opening,
                patch("aspex_manager.web.check_image", return_value={"exact_original_image": True}),
                patch("aspex_manager.web.run_deployment") as device,
            ):
                desktop = Desktop(
                    None,
                    deployment_inputs=inputs,
                    deployment_transaction=(journal, record.job.digest),
                    loader_results=folder,
                    cancellation_admission=read,
                )
            opening.assert_called_once_with(journal, create=False)
            device.assert_not_called()
            self.assertEqual(before_names, record.directory.names())
            self.assertEqual(
                before,
                {
                    name: record.directory.read(name)
                    for name in record.directory.names()
                    if name != ".lock"
                },
            )
            self.assertTrue(desktop.snapshot()["cancellation_available"])
            desktop.output = journal.parent / "outputs"
            with patch(
                "aspex_manager.web.cancel_deployment", return_value={"cancelled": True}
            ) as cancel:
                desktop.perform({"action": "updater-cancel"})
                self.assertEqual(cancel.call_args.args[1:3], read)
                self.assertEqual(cancel.call_args.kwargs["job_sha256"], record.job.digest)

    def test_continued_cancellation_rejects_invalid_inputs_but_preserves_recovery(self) -> None:
        for fault in (
            "sha",
            "write-permit",
            "pending",
            "advanced",
            "marker",
            "base",
            "archive",
            "corrupt",
        ):
            with (
                self.subTest(fault=fault),
                continued_operation() as (record, inputs, folder, read, journal),
            ):
                if fault == "sha":
                    read = (read[0], "0" * 64)
                elif fault == "write-permit":
                    read = (inputs[1], inputs[2])
                elif fault in ("pending", "advanced"):
                    record.append("intent")
                    if fault == "advanced":
                        record.append("verified")
                elif fault == "marker":
                    record.directory.publish(RETURN_MARKER, b"{}")
                elif fault == "corrupt":
                    record.directory.publish("state-00000001.json", b"{}\n")
                elif fault == "archive":
                    config = decode_object(inputs[0].read_bytes())
                    config["user_archive"] = "archive"
                    inputs[0].write_bytes(canonical(config))
                before_names = record.directory.names()
                # The lock is control state, not an immutable journal payload.
                before = {
                    name: record.directory.read(name) for name in before_names if name != ".lock"
                }
                with (
                    patch(
                        "aspex_manager.web.WindowsDirectory",
                        return_value=nullcontext(record.directory),
                    ),
                    patch(
                        "aspex_manager.web.check_image",
                        return_value={"exact_original_image": fault != "base"},
                    ),
                    patch("aspex_manager.web.cancel_deployment") as device,
                    patch("aspex_manager.web.run_deployment") as deployment,
                ):
                    if fault in ("pending", "advanced"):
                        desktop = Desktop(
                            None,
                            deployment_inputs=inputs,
                            deployment_transaction=(journal, record.job.digest),
                            loader_results=folder,
                            cancellation_admission=read,
                        )
                        self.assertIsNone(desktop.cancellation)
                        assert desktop.deployment is not None
                        self.assertEqual(desktop.deployment["journal"], str(journal.resolve()))
                        self.assertEqual(desktop.deployment["job_sha256"], record.job.digest)
                        self.assertIsNotNone(desktop.fixed_loading)
                    else:
                        with self.assertRaises((ValueError, OSError, TypeError)):
                            Desktop(
                                None,
                                deployment_inputs=inputs,
                                deployment_transaction=(journal, record.job.digest),
                                loader_results=folder,
                                cancellation_admission=read,
                            )
                device.assert_not_called()
                deployment.assert_not_called()
                self.assertEqual(before_names, record.directory.names())
                self.assertEqual(
                    before,
                    {
                        name: record.directory.read(name)
                        for name in record.directory.names()
                        if name != ".lock"
                    },
                )

    def test_fixed_inspection_and_data_backup_use_actual_loader_validator(self) -> None:
        selected, receipt, events = evidence()
        for kind, document in (
            ("inspection", inspection_tests.SelectionTests().document()),
            ("data", data_document()),
        ):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary)
                bound = object_value(document["bindings"])
                bound["fixed_updater_loader_sha256"] = selected.loader_sha256
                bound["physical_port_sha256"] = selected.port_sha256
                permit = path / "permit.json"
                permit.write_bytes(canonical(document))
                folder = path / "loaded"
                raw, log = loading_folder(folder)
                if kind == "inspection":
                    desktop = Desktop(
                        None,
                        inspection_kit=(permit, sha(permit.read_bytes()), path / "backup"),
                        loader_results=folder,
                    )
                else:
                    desktop = Desktop(
                        None,
                        data_backup_kit=(
                            permit,
                            sha(permit.read_bytes()),
                            path / "backup",
                            path / "archive",
                        ),
                        loader_results=folder,
                    )
                self.assertTrue(desktop.snapshot()["loading_results_selected"])
                self.assertEqual(
                    desktop.selected_loading_results({}), {"loader_receipt": raw, "loader_log": log}
                )
                for key in ("loader_receipt", "loader_log"):
                    with self.assertRaisesRegex(ValueError, "cannot be overridden"):
                        desktop.selected_loading_results({key: base64.b64encode(raw).decode()})
                bad, _ = encoded({**receipt, "worker_exit_code": 1}, events)
                (folder / "load-receipt.json").write_bytes(bad)
                with self.assertRaises(ValueError):
                    if kind == "inspection":
                        Desktop(
                            None,
                            inspection_kit=(permit, sha(permit.read_bytes()), path / "backup"),
                            loader_results=folder,
                        )
                    else:
                        Desktop(
                            None,
                            data_backup_kit=(
                                permit,
                                sha(permit.read_bytes()),
                                path / "backup",
                                path / "archive",
                            ),
                            loader_results=folder,
                        )

    def test_data_backup_fixed_action_reaches_runner_without_manual_log_fields(self) -> None:
        selected, _receipt, _events = evidence()
        for fixed in (True, False):
            with self.subTest(fixed=fixed), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary)
                document = data_document()
                bound = object_value(document["bindings"])
                bound["fixed_updater_loader_sha256"] = selected.loader_sha256
                bound["physical_port_sha256"] = selected.port_sha256
                permit = path / "permit.json"
                permit.write_bytes(canonical(document))
                folder = path / "loaded"
                raw, log = loading_folder(folder)
                desktop = Desktop(
                    None,
                    data_backup_kit=(
                        permit,
                        sha(permit.read_bytes()),
                        path / "backup",
                        path / "archive",
                    ),
                    loader_results=folder if fixed else None,
                )
                desktop.output = path / "output"
                fields: dict[str, object] = {
                    "loader_receipt": base64.b64encode(raw).decode(),
                    "loader_log": base64.b64encode(log).decode(),
                }
                valid: dict[str, object] = {
                    "action": "original-data-backup",
                    **({} if fixed else fields),
                }
                invalid = [
                    {**valid, "archive": "page-selected"},
                    {"action": "original-data-backup", **(fields if fixed else {})},
                ]
                with patch(
                    "aspex_manager.web.original_data_backup.run", return_value={"complete": True}
                ) as runner:
                    for request in invalid:
                        with self.assertRaises(ValueError):
                            desktop.perform(request)
                        runner.assert_not_called()
                        self.assertFalse(desktop.data_backup_started)
                    self.assertEqual(desktop.perform(valid), {"complete": True})
                    runner.assert_called_once()
                    self.assertEqual(runner.call_args.kwargs["loader_receipt"], raw)
                    self.assertEqual(runner.call_args.kwargs["loader_log"], log)

    def test_saved_transaction_is_hashed_against_independent_launcher_and_admission(self) -> None:
        with (
            operation() as (folder, inputs, journal, digest, raw, log),
            patch("aspex_manager.web.run_deployment") as device,
        ):
            desktop = Desktop(
                None,
                deployment_inputs=inputs,
                loader_results=folder,
                deployment_transaction=(journal, digest),
            )
            self.assertEqual(
                desktop.deployment,
                {
                    "config": str(inputs[0]),
                    "backup": str(inputs[3]),
                    "journal": str(journal),
                    "job_sha256": digest,
                },
            )
            self.assertFalse(desktop.snapshot()["cancellation_available"])
            self.assertEqual(
                desktop.selected_loading_results({}), {"loader_receipt": raw, "loader_log": log}
            )
            device.assert_not_called()
            with self.assertRaisesRegex(ValueError, "independent launcher digest"):
                Desktop(None, deployment_inputs=inputs, deployment_transaction=(journal, "0" * 64))
            permit = decode_object(inputs[1].read_bytes())
            permit["job_sha256"] = "f" * 64
            inputs[1].write_bytes(canonical(permit))
            with self.assertRaisesRegex(ValueError, "different saved transaction"):
                Desktop(
                    None,
                    deployment_inputs=(
                        inputs[0],
                        inputs[1],
                        sha(inputs[1].read_bytes()),
                        inputs[3],
                    ),
                    deployment_transaction=(journal, digest),
                )

    def test_fixed_deployment_does_not_accept_changed_loader_log(self) -> None:
        with operation() as (folder, inputs, _journal, _digest, _raw, log):
            (folder / "run.jsonl").write_bytes(log + b"{}\n")
            with patch("aspex_manager.web.run_deployment") as device, self.assertRaises(ValueError):
                Desktop(None, deployment_inputs=inputs, loader_results=folder)
            device.assert_not_called()

    def prepare(
        self,
        folder: Path,
        inputs: tuple[Path, Path, str, Path],
        journal: Path,
        digest: str,
        *,
        cancellation_available: bool | None = True,
    ) -> Desktop:
        desktop = Desktop(None, deployment_inputs=inputs, loader_results=folder)
        desktop.output = journal / "outputs"
        values: dict[str, object] = {
            "action": "updater-prepare",
            "config": str(inputs[0]),
            "admission": str(inputs[1]),
            "admission_sha256": inputs[2],
            "backup": str(inputs[3]),
            "journal": str(journal),
        }
        with patch(
            "aspex_manager.web.run_deployment",
            return_value={
                "schema": "aspex.windows.deployment-prepared.v1",
                "job_sha256": digest,
                "actual_device_writes": False,
                **(
                    {"cancellation_available": cancellation_available}
                    if cancellation_available is not None
                    else {}
                ),
            },
        ):
            desktop.perform(values)
        self.assertEqual(
            desktop.snapshot()["cancellation_available"], cancellation_available is True
        )
        return desktop

    def test_cancel_keeps_original_read_permission_and_loader_and_is_one_attempt(self) -> None:
        with operation(prepared=True) as (folder, inputs, journal, digest, raw, log):
            desktop = self.prepare(folder, inputs, journal, digest)
            with patch(
                "aspex_manager.web.cancel_deployment", return_value={"cancelled": True}
            ) as cancelled:
                with self.assertRaisesRegex(ValueError, "only this prepared operation"):
                    desktop.perform({"action": "updater-cancel", "journal": "other"})
                self.assertTrue(desktop.snapshot()["cancellation_available"])
                self.assertEqual(desktop.perform({"action": "updater-cancel"}), {"cancelled": True})
                self.assertEqual(
                    cancelled.call_args.args[:5], (*inputs[:2], inputs[2], inputs[3], journal)
                )
                self.assertEqual(
                    cancelled.call_args.kwargs,
                    {"job_sha256": digest, "loader_receipt": raw, "loader_log": log},
                )
                with self.assertRaisesRegex(ValueError, "cannot be cancelled again"):
                    desktop.perform({"action": "updater-cancel"})
                cancelled.assert_called_once()
            self.assertFalse(desktop.snapshot()["cancellation_available"])
            self.assertIsNone(desktop.deployment)

    def test_cancel_failure_cannot_be_clicked_again(self) -> None:
        with operation(prepared=True) as (folder, inputs, journal, digest, _raw, _log):
            desktop = self.prepare(folder, inputs, journal, digest)
            with patch(
                "aspex_manager.web.cancel_deployment", side_effect=OSError("unconfirmed close")
            ) as cancelled:
                with self.assertRaises(OSError):
                    desktop.perform({"action": "updater-cancel"})
                with self.assertRaises(ValueError):
                    desktop.perform({"action": "updater-cancel"})
                cancelled.assert_called_once()
            self.assertFalse(desktop.snapshot()["connection_ended"])
            self.assertTrue(desktop.snapshot()["loading_results_consumed"])
            with (
                patch("aspex_manager.web.run_deployment") as deploy,
                patch("aspex_manager.web.run_restoration") as restore,
            ):
                for action in (
                    "updater-prepare",
                    "updater-deploy",
                    "updater-recover",
                    "restoration-prepare",
                    "restoration-deploy",
                    "restoration-recover",
                ):
                    with (
                        self.subTest(action=action),
                        self.assertRaisesRegex(ValueError, "return attempt"),
                    ):
                        desktop.perform({"action": action})
                with self.assertRaisesRegex(ValueError, "return attempt"):
                    desktop.selected_loading_results(
                        {"loader_receipt": "replacement", "loader_log": "replacement"}
                    )
                deploy.assert_not_called()
                restore.assert_not_called()

    def test_backend_must_explicitly_offer_cancellation(self) -> None:
        for available in (False, None):
            with (
                self.subTest(available=available),
                operation(prepared=True) as (folder, inputs, journal, digest, _raw, _log),
            ):
                desktop = self.prepare(
                    folder, inputs, journal, digest, cancellation_available=available
                )
                with (
                    patch("aspex_manager.web.cancel_deployment") as backend,
                    self.assertRaises(ValueError),
                ):
                    desktop.perform({"action": "updater-cancel"})
                backend.assert_not_called()

    def test_prepare_without_selected_return_never_offers_cancel(self) -> None:
        with operation(prepared=True) as (_folder, inputs, journal, digest, _raw, _log):
            desktop = Desktop(None)
            desktop.output = journal / "out"
            with patch(
                "aspex_manager.web.run_deployment",
                return_value={
                    "schema": "aspex.windows.deployment-prepared.v1",
                    "job_sha256": digest,
                    "actual_device_writes": False,
                },
            ):
                desktop.perform(
                    {
                        "action": "updater-prepare",
                        "config": str(inputs[0]),
                        "backup": str(inputs[3]),
                        "admission": str(inputs[1]),
                        "admission_sha256": inputs[2],
                    }
                )
            self.assertFalse(desktop.snapshot()["cancellation_available"])

    def test_successful_return_consumes_loading_inputs_without_faking_home(self) -> None:
        with operation() as (folder, inputs, _journal, _digest, _raw, _log):
            desktop = Desktop(None, deployment_inputs=inputs, loader_results=folder)
            result = {
                "updater_exit_command_accepted": True,
                "updater_exit_worker_closed": True,
                "normal_stock_restart_verified": False,
                "safe_to_disconnect_established": False,
            }
            with patch.object(desktop, "perform", return_value=result):
                desktop.run({"action": "updater-deploy"})
            self.assertEqual(desktop.job["result"], result)
            self.assertTrue(desktop.snapshot()["connection_ended"])
            with self.assertRaisesRegex(ValueError, "cannot be reused"):
                desktop.selected_loading_results({})


if __name__ == "__main__":
    unittest.main()
