"""Physical sector-journal writes cannot satisfy NAND erase-before-program."""

from __future__ import annotations

import json
import unittest
from unittest.mock import Mock, patch

from tests.test_deployment_return import ENDPOINT, fixture
from tools.model_deploy_journal import Journal
from tools.windows_updater_transaction import (
    TransactionStorageApi,
    WindowsTransactionWorker,
    WriteIntent,
)
from tools.windows_updater_worker import WindowsReadWorker


class PhysicalWriteSafetyTests(unittest.TestCase):
    def test_new_and_pending_jobs_stop_before_worker_without_journal_changes(self) -> None:
        for pending in (False, True):
            with (
                self.subTest(pending=pending),
                fixture() as (
                    record,
                    _media,
                    base,
                    target,
                    _path,
                    permitted,
                ),
            ):
                if pending:
                    record.append("intent")
                names = record.directory.names()
                saved = {name: record.directory.read(name) for name in names if name != ".lock"}
                state = record.state
                with (
                    patch.object(WindowsReadWorker, "__init__", return_value=None) as spawn,
                    self.assertRaisesRegex(ValueError, "erase-before-program"),
                ):
                    WindowsTransactionWorker(ENDPOINT, Mock(), permitted, record)
                spawn.assert_not_called()
                self.assertEqual(record.directory.names(), names)
                self.assertEqual({name: record.directory.read(name) for name in saved}, saved)
                bindings = json.loads(record.job.data)["bindings"]
                loaded = Journal.load(
                    record.directory, base, target, bindings, record.job.digest, context="windows"
                )
                self.assertEqual(loaded.state, state)
                self.assertEqual(loaded.job.data, record.job.data)

    def test_direct_native_write_stops_before_query_or_ioctl(self) -> None:
        with fixture() as (record, _media, _base, _target, _path, _permitted):
            record.append("intent")
            intent = WriteIntent.current(record)
            api = object.__new__(TransactionStorageApi)
            with (
                patch.object(api, "query") as query,
                patch.object(api, "control", create=True) as control,
                self.assertRaisesRegex(ValueError, "erase-before-program"),
            ):
                api.write_intent(1, intent, record.job)
            query.assert_not_called()
            control.assert_not_called()
            self.assertEqual((record.state.generation, record.state.cursor), (1, 0))
            self.assertTrue(record.state.pending)

    def test_original_admission_failure_still_precedes_worker(self) -> None:
        with fixture() as (record, _media, _base, _target, _path, permitted):
            with (
                patch.object(
                    type(permitted), "deployment", side_effect=ValueError("invalid admission")
                ),
                patch.object(WindowsReadWorker, "__init__", return_value=None) as spawn,
                self.assertRaisesRegex(ValueError, "invalid admission"),
            ):
                WindowsTransactionWorker(ENDPOINT, Mock(), permitted, record)
            spawn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
