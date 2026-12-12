"""Outer NTFS owners outlive a worker whose native exit is unconfirmed."""

from __future__ import annotations

import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from typing import Self
from unittest.mock import Mock, patch

from aspex_manager import deployment, ownership
from tests.test_windows_updater_worker import CDB, ENDPOINT, Context
from tools.model_deploy_journal import Journal, sha
from tools.usb_journal import EventJournal
from tools.windows_deploy_admission import Admission
from tools.windows_updater_worker import UnconfirmedWorkerExitError, WindowsReadWorker


class Owner:
    def __init__(self, name: str, closed: list[str]) -> None:
        self.name, self.closed = name, closed

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.closed.append(self.name)


class DeploymentOwnerTests(unittest.TestCase):
    def exercise(
        self, unresolved: bool, *, archive: bool = False, configured_archive: bool = False
    ) -> tuple[list[str], Mock]:
        closed: list[str] = []
        document = {
            "schema": "aspex.windows.deployment-input.v1",
            "endpoint": {
                "path": ENDPOINT.path,
                "instance_sha256": ENDPOINT.instance_sha256,
                "port_sha256": ENDPOINT.port_sha256,
            },
            "bindings": {"backup_raw_sha256": "a" * 64},
            "base_image": "base",
            "target_image": "target",
            "image_receipt": "image",
            "bootstrap_receipt": "bootstrap",
        }

        if configured_archive:
            document["user_archive"] = "archive"

        def file(path: Path, maximum: int) -> bytes:
            return json.dumps(document).encode() if str(path) == "config" else b"fixture"

        def directory(path: Path, *, create: bool) -> Owner:
            self.assertTrue(create)
            return Owner(str(path), closed)

        context = Context()
        trace = Mock()
        retained: list[ownership.RetainedDeployment] = []
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("tools.windows_updater_worker._Job", return_value=context.job),
            patch("tools.windows_updater_worker.multiprocessing.get_context", return_value=context),
        ):
            worker = WindowsReadWorker(ENDPOINT, EventJournal(Path(temporary)))
            worker.open(ENDPOINT)
            context.process.stubborn = unresolved
            context.parent.timeout = b"R"

            def prepare(*_: object, **__: object) -> dict[str, object]:
                worker.read(1, CDB, 8192)
                raise AssertionError("Timeout must fail")

            with (
                patch.object(deployment, "bounded_file", side_effect=file),
                patch.object(Admission, "inspect", return_value={}),
                patch.object(deployment, "require_windows"),
                patch.object(deployment, "BackupOwner", return_value=Owner("backup", closed)),
                patch.object(deployment, "ArchiveOwner", return_value=Owner("archive", closed)),
                patch.object(deployment, "WindowsDirectory", side_effect=directory),
                patch.object(deployment, "EventJournal", return_value=trace),
                patch.object(deployment, "prepare", side_effect=prepare),
                patch.object(ownership, "_RETAINED_DEPLOYMENTS", retained),
                self.assertRaises(OSError) as caught,
            ):
                deployment.run(
                    Path("config"),
                    Path("admission"),
                    "a" * 64,
                    Path("backup"),
                    Path("journal"),
                    Path("trace"),
                    restore_archive_path=Path("archive") if archive else None,
                )
            trace.seal.assert_not_called()
            if unresolved:
                self.assertIsInstance(caught.exception, UnconfirmedWorkerExitError)
                self.assertEqual(closed, [])
                self.assertEqual(len(retained), 1)
                item = retained[0]
                self.assertIs(item.error.owner, worker)
                self.assertFalse(worker._exit_confirmed)
                self.assertFalse(context.process.closed)
                commands = list(context.parent.sent)
                cancellations = context.process.calls.count("terminate")
                with patch.object(ownership, "_RETAINED_DEPLOYMENTS", retained):
                    self.assertFalse(deployment.confirm_retained_exit(item.error))
                    self.assertEqual(closed, [])
                    self.assertFalse(worker._exit_confirmed)
                    # Actual process observation changes; time alone does not.
                    context.process.alive = False
                    context.process.exitcode = -9
                    self.assertTrue(deployment.confirm_retained_exit(item.error))
                self.assertTrue(worker._exit_confirmed)
                self.assertEqual(retained, [])
                self.assertEqual(context.parent.sent, commands)
                self.assertEqual(context.process.calls.count("terminate"), cancellations)
            else:
                self.assertEqual(retained, [])
                self.assertTrue(worker._exit_confirmed)
        return closed, trace

    def test_still_live_writer_retains_backup_journal_and_trace(self) -> None:
        closed, _ = self.exercise(True)
        self.assertEqual(closed, ["trace", "journal", "backup"])

    def test_unconfirmed_restoration_retains_the_complete_archive_too(self) -> None:
        closed, _ = self.exercise(True, archive=True)
        self.assertEqual(closed, ["archive", "trace", "journal", "backup"])

    def test_finalizer_configuration_retains_complete_archive_until_worker_exit(self) -> None:
        closed, _ = self.exercise(True, configured_archive=True)
        self.assertEqual(closed, ["archive", "trace", "journal", "backup"])

    def test_failed_native_cleanup_is_retained_and_never_repeated(self) -> None:
        worker = WindowsReadWorker.__new__(WindowsReadWorker)
        error = UnconfirmedWorkerExitError(worker)
        resources = (object(), object(), object())
        stack = ExitStack()
        cleanup = Mock(side_effect=OSError("uncertain native close"))
        stack.callback(cleanup)
        item = ownership.RetainedDeployment(error, stack, resources)
        retained = [item]
        with (
            patch.object(worker, "confirm_exit", return_value=True),
            patch.object(ownership, "_RETAINED_DEPLOYMENTS", retained),
        ):
            with self.assertRaisesRegex(OSError, "uncertain native close"):
                deployment.confirm_retained_exit(error)
            with self.assertRaisesRegex(OSError, "cleanup previously failed"):
                deployment.confirm_retained_exit(error)
        self.assertIs(item.resources, resources)
        self.assertTrue(item.release_failed)
        cleanup.assert_called_once()
        self.assertEqual(retained, [item])

    def test_confirmed_terminated_writer_allows_outer_cleanup_after_failure(self) -> None:
        closed, _ = self.exercise(False)
        self.assertEqual(closed, ["trace", "journal", "backup"])

    def test_explicit_recovery_unknown_exit_retains_original_job_and_new_trace(self) -> None:
        closed: list[str] = []
        context = Context()
        retained: list[ownership.RetainedDeployment] = []
        job = Mock()
        job.bindings = {"backup_raw_sha256": "a" * 64}
        job.data = json.dumps({"bindings": job.bindings}).encode()
        directory = Mock()
        directory.__enter__ = Mock(return_value=directory)
        directory.__exit__ = Mock(side_effect=lambda *_: closed.append("journal"))
        directory.names.return_value = []
        directory.read.return_value = job.data
        trace_owner = Mock()
        trace_owner.__enter__ = Mock(return_value=trace_owner)
        trace_owner.__exit__ = Mock(side_effect=lambda *_: closed.append("trace"))
        trace = Mock()
        admission = Mock()
        admission.loader_evidence.return_value = {"usb_port_sha256": ENDPOINT.port_sha256}
        document = {"base_image": "base", "target_image": "target"}
        selected = {"connection_binding": "current-loader-connection"}
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch("tools.windows_updater_worker._Job", return_value=context.job),
            patch("tools.windows_updater_worker.multiprocessing.get_context", return_value=context),
        ):
            worker = WindowsReadWorker(ENDPOINT, EventJournal(Path(temporary)))
            worker.open(ENDPOINT)
            context.process.stubborn = True
            context.parent.timeout = b"R"

            def recovery(*_: object, **__: object) -> dict[str, object]:
                worker.read(1, CDB, 8192)
                raise AssertionError("Unconfirmed native exit must fail")

            with (
                patch.object(
                    deployment,
                    "reviewed_selection",
                    return_value=(document, None, job.bindings, admission, selected),
                ),
                patch.object(
                    deployment,
                    "bounded_file",
                    side_effect=lambda path, *_: (
                        json.dumps(document).encode() if path == Path("config") else b"fixture"
                    ),
                ),
                patch.object(deployment, "require_windows"),
                patch.object(deployment, "BackupOwner", return_value=Owner("backup", closed)),
                patch.object(deployment, "WindowsDirectory", side_effect=[directory, trace_owner]),
                patch.object(deployment, "EventJournal", return_value=trace),
                patch.object(Journal, "load", return_value=Mock(job=job)),
                patch.object(deployment, "recover", side_effect=recovery) as recover,
                patch.object(deployment, "deploy") as ordinary,
                patch.object(ownership, "_RETAINED_DEPLOYMENTS", retained),
            ):
                with self.assertRaises(UnconfirmedWorkerExitError) as caught:
                    deployment.run(
                        Path("config"),
                        Path("admission"),
                        "a" * 64,
                        Path("backup"),
                        Path("old-journal"),
                        Path("new-trace"),
                        job_sha256=sha(job.data),
                        loader_receipt=b"current receipt",
                        loader_log=b"current log",
                        recover_connection=True,
                    )
                self.assertEqual(closed, [])
                trace.seal.assert_not_called()
                recover.assert_called_once()
                ordinary.assert_not_called()
                self.assertEqual(len(retained), 1)
                self.assertIs(retained[0].error.owner, worker)
                sent = list(context.parent.sent)
                self.assertFalse(deployment.confirm_retained_exit(caught.exception))
                self.assertEqual(closed, [])
                context.process.alive = False
                context.process.exitcode = -9
                self.assertTrue(deployment.confirm_retained_exit(caught.exception))
                self.assertEqual(context.parent.sent, sent)
                self.assertEqual(retained, [])
                self.assertEqual(closed, ["trace", "journal", "backup"])
