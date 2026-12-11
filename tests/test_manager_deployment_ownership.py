"""Outer NTFS owners outlive a worker whose native exit is unconfirmed."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Self
from unittest.mock import Mock, patch

from aspex_manager import deployment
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
    def exercise(self, unresolved: bool) -> tuple[list[str], Mock]:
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

        def file(path: Path, maximum: int) -> bytes:
            return json.dumps(document).encode() if str(path) == "config" else b"fixture"

        def directory(path: Path, *, create: bool) -> Owner:
            self.assertTrue(create)
            return Owner(str(path), closed)

        context = Context()
        trace = Mock()
        retained: list[tuple[UnconfirmedWorkerExitError, object]] = []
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
                patch.object(deployment, "WindowsDirectory", side_effect=directory),
                patch.object(deployment, "EventJournal", return_value=trace),
                patch.object(deployment, "prepare", side_effect=prepare),
                patch.object(deployment, "_RETAINED_DEPLOYMENTS", retained),
                self.assertRaises(OSError) as caught,
            ):
                deployment.run(
                    Path("config"),
                    Path("admission"),
                    "a" * 64,
                    Path("backup"),
                    Path("journal"),
                    Path("trace"),
                )
            trace.seal.assert_not_called()
            if unresolved:
                self.assertIsInstance(caught.exception, UnconfirmedWorkerExitError)
                self.assertEqual(closed, [])
                self.assertEqual(len(retained), 1)
                error, stack = retained[0]
                self.assertIs(error.owner, worker)
                self.assertFalse(worker._exit_confirmed)
                self.assertFalse(context.process.closed)
                # Test-only resolution of the fake process, after proving the
                # production path kept every outer owner and produced no result.
                context.process.stubborn = False
                worker.close(1)
                self.assertTrue(worker._exit_confirmed)
                from contextlib import ExitStack

                assert isinstance(stack, ExitStack)
                stack.close()
            else:
                self.assertEqual(retained, [])
                self.assertTrue(worker._exit_confirmed)
        return closed, trace

    def test_still_live_writer_retains_backup_journal_and_trace(self) -> None:
        closed, _ = self.exercise(True)
        self.assertEqual(closed, ["trace", "journal", "backup"])

    def test_confirmed_terminated_writer_allows_outer_cleanup_after_failure(self) -> None:
        closed, _ = self.exercise(False)
        self.assertEqual(closed, ["trace", "journal", "backup"])
