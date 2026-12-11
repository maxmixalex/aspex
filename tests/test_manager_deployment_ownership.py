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
