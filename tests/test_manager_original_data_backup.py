"""Separate read permission and retained owners for the original data-volume runner."""

from __future__ import annotations

import io
import json
import struct
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from typing import Self, cast
from unittest.mock import Mock, patch

from aspex_manager import initial_cleanup, inspection, native_backup, ownership, uninstall_program
from aspex_manager import original_data_backup as runner
from aspex_manager.__main__ import main
from finalizer.backup_inventory import CapturedInventory, VerifiedBackup, from_verified
from finalizer.windows_output import UnconfirmedWorkerExitError
from firmware.compatibility import profile_path
from migration.maintenance_history import MaintenanceHistory
from migration.msc_archive import verify_backup
from migration.msc_format import canonical_json
from tests.test_backup_inventory import fixture
from tests.test_finalizer_inventory_plan import member
from tests.test_maintenance_history import fixture as history_fixture
from tests.test_manager_uninstall_program import package, put
from tests.test_updater_loader_receipt import encoded, evidence
from tests.test_windows_updater import ENDPOINT, FakeStorage
from tools.json_data import object_value
from tools.model_deploy_journal import canonical, sha
from tools.windows_updater_worker import WindowsReadWorker


def document(archive_sha: str = "e" * 64) -> dict[str, object]:
    selected, _, _ = evidence()
    return {
        "schema": "aspex.windows.original-data-backup-permit.v1",
        "operation": "original-data-backup",
        "data_backup_authorized": True,
        "model_only": False,
        "firmware_writes_permitted": False,
        "physical_device_acceptance": False,
        "revision": 17818,
        "bindings": {
            "physical_profile_sha256": sha(profile_path(17818).read_bytes()),
            "data_backup_source_sha256": runner.source_identity(),
            "physical_port_sha256": selected.port_sha256,
            "backup_raw_sha256": selected.raw_sha256,
            "original_sb_sha256": selected.original_sha256,
            "fixed_updater_loader_sha256": selected.loader_sha256,
            "v4_archive_receipt_sha256": archive_sha,
        },
    }


class Owner:
    def __init__(self, name: str, events: list[str]) -> None:
        self.name, self.events, self.fail = name, events, False
        self.members_changed = False
        self.saved: dict[str, bytes] = {}
        self.directory: Path | None = None

    def __enter__(self) -> Self:
        self.events.append("hold:" + self.name)
        return self

    def __exit__(self, *_: object) -> None:
        self.events.append("release:" + self.name)

    def check(self) -> None:
        self.events.append("check:" + self.name)
        if self.fail or self.members_changed:
            raise OSError("held owner changed: " + self.name)

    def check_retained(self) -> None:
        self.events.append("retained:" + self.name)
        if self.fail:
            raise OSError("held owner unavailable: " + self.name)

    def _check(self) -> int:
        self.check()
        return 1

    def verify(self, digest: str) -> dict[str, object]:
        assert self.directory is not None
        self.events.append("verify:archive")
        return verify_backup(self.directory, digest)

    def publish(self, name: str, data: bytes) -> None:
        self.events.append("publish:" + name)
        self.saved[name] = data


class Worker(FakeStorage):
    def __init__(self, events: list[str]) -> None:
        super().__init__()
        selected, _, _ = evidence()
        assert selected.port_sha256 is not None
        self.devices = (replace(ENDPOINT, port_sha256=selected.port_sha256),)
        self.events = events
        self._closed = False
        self._exit_confirmed = False
        self.failure = ""
        self.close_calls = 0

    def open(self, endpoint: object) -> int:
        assert endpoint == self.devices[0]
        self.opened = True
        return 17

    def close(self, handle: int) -> None:
        self.close_calls += 1
        self.events.append("worker-close")
        if self.failure == "unknown":
            raise UnconfirmedWorkerExitError(cast(WindowsReadWorker, self))
        self._exit_confirmed = True
        if self.failure == "close":
            raise OSError("confirmed worker nonzero exit")
        self.closed = self._closed = True

    def abort(self) -> None:
        self.events.append("worker-abort")
        self.close(17)


class SelectionTests(unittest.TestCase):
    def test_cleanup_group_requires_exact_independently_qualified_program(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            installed = root / "installed.sb"
            installed.write_bytes(b"bounded selected image")
            files, template, review = package(17818)
            put(root, files)
            program = root / "finalizer/program-qualification.json"
            self.assertIsNone(runner.select_cleanup(None, None, None, False, 17818))
            cases: tuple[tuple[Path | None, Path | None, str | None, bool], ...] = (
                (None, program, review, True),
                (installed, None, review, True),
                (installed, program, None, True),
                (installed, program, review, False),
            )
            for values in cases:
                with self.subTest(values=values), self.assertRaises(ValueError):
                    runner.select_cleanup(*values, 17818)
            with patch(
                "finalizer.loader_template._sections", return_value=(template["symbols"], {})
            ):
                selected = runner.select_cleanup(installed, program, review, True, 17818)
                assert selected is not None
                self.assertEqual(selected.program.review_sha256, review)
                self.assertEqual(selected.installed_sha256, sha(installed.read_bytes()))
                with self.assertRaises(ValueError):
                    runner.select_cleanup(installed, program, "f" * 64, True, 17818)
                with self.assertRaisesRegex(ValueError, "another original revision"):
                    runner.select_cleanup(installed, program, review, True, 19148)

    def test_independent_scope_and_all_exact_bindings_are_mandatory(self) -> None:
        mutations = [
            ("schema", "aspex.windows.updater-inspection-permit.v1"),
            ("operation", "inspect-original-updater"),
            ("operation", "install-or-update"),
            ("data_backup_authorized", False),
            ("model_only", True),
            ("firmware_writes_permitted", True),
            ("physical_device_acceptance", True),
            ("revision", 19148),
            ("return_command", "c123"),
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "permit.json"
            data = document()
            path.write_bytes(canonical(data))
            selected = runner.load_selection(path, sha(path.read_bytes()))
            self.assertEqual(selected.archive_receipt_sha256, "e" * 64)
            self.assertIsNone(selected.updater.return_command)
            for key, value in mutations:
                changed = {**data, key: value}
                path.write_bytes(canonical(changed))
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    runner.load_selection(path, sha(path.read_bytes()))
            for key in object_value(data["bindings"]):
                changed = {
                    **data,
                    "bindings": {
                        k: v for k, v in object_value(data["bindings"]).items() if k != key
                    },
                }
                path.write_bytes(canonical(changed))
                with self.subTest(missing=key), self.assertRaises((ValueError, TypeError)):
                    runner.load_selection(path, sha(path.read_bytes()))

    def test_c031_requires_explicit_separate_permit_and_same_fixed_loader(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "permit.json"
            data = {**document(), "return_command": "c031"}
            path.write_bytes(canonical(data))
            selected = runner.load_selection(path, sha(path.read_bytes()))
            self.assertEqual(selected.updater.return_command, "c031")
            _, receipt, events = evidence()
            raw, log = encoded(receipt, events)
            self.assertIsNotNone(inspection.validate_loader(selected.updater, raw, log))
            changed = replace(selected.updater, loader_sha256="f" * 64)
            with self.assertRaises(ValueError):
                inspection.validate_loader(changed, raw, log)
            with self.assertRaises(ValueError):
                runner.load_selection(path, "0" * 64)

    def test_output_cannot_modify_either_held_backup(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            permit = base / "permit.json"
            permit.write_bytes(canonical(document()))
            _, receipt, events = evidence()
            raw, log = encoded(receipt, events)
            for output, trace in (
                (base / "archive" / "output", base / "trace"),
                (base / "output", base / "original" / "trace"),
                (base / "output", base / "output" / "trace"),
            ):
                with (
                    self.subTest(output=output, trace=trace),
                    patch.object(runner, "require_windows") as windows,
                    self.assertRaisesRegex(ValueError, "separate new output"),
                ):
                    runner.run(
                        permit,
                        sha(permit.read_bytes()),
                        base / "original",
                        base / "archive",
                        output,
                        trace,
                        loader_receipt=raw,
                        loader_log=log,
                    )
                windows.assert_not_called()

    def test_history_permit_requires_explicit_authorization_and_independent_digest(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / "permit.json"
            row, _summary, _ = history_fixture(17818)
            artifact = root / "maintenance-history.json"
            artifact.write_bytes(canonical_json(row) + b"\n")
            digest = sha(artifact.read_bytes())
            data = document()
            path.write_bytes(canonical(data))
            original = runner.load_selection(path, sha(path.read_bytes()))
            self.assertIsNone(original.history_sha256)
            self.assertIsNone(runner.select_history(original, None, None, None))
            for authorized, binding in ((True, None), (False, digest), ("yes", digest)):
                bad = {
                    **data,
                    "maintenance_history_authorized": authorized,
                    "bindings": {
                        **object_value(data["bindings"]),
                        "maintenance_history_sha256": binding,
                    },
                }
                path.write_bytes(canonical(bad))
                with (
                    self.subTest(authorized=authorized),
                    self.assertRaises((ValueError, TypeError)),
                ):
                    runner.load_selection(path, sha(path.read_bytes()))
            data["maintenance_history_authorized"] = True
            object_value(data["bindings"])["maintenance_history_sha256"] = digest
            path.write_bytes(canonical(data))
            selected = runner.load_selection(path, sha(path.read_bytes()))
            self.assertEqual(selected.history_sha256, digest)
            cleanup = cast(runner.CleanupSelection, object())
            for permit, group, file, expected in (
                (original, cleanup, artifact, digest),
                (selected, None, artifact, digest),
                (selected, cleanup, None, digest),
                (selected, cleanup, artifact, None),
                (selected, cleanup, artifact, "f" * 64),
                (selected, cleanup, None, None),
            ):
                with self.subTest(expected=expected), self.assertRaises(ValueError):
                    runner.select_history(permit, group, file, expected)
            history = runner.select_history(selected, cleanup, artifact, digest)
            assert history is not None
            history.check()
            artifact.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                history.check()
            self.assertIn("migration/maintenance_history.py", runner.SOURCE_FILES)
            self.assertIn("aspex_manager/maintenance_history.py", runner.SOURCE_FILES)

    def test_held_verified_archive_is_parsed_without_a_second_writable_flush(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            _, path, digest = fixture(Path(temp))
            verified = verify_backup(path, digest)
            with patch(
                "finalizer.backup_inventory.verify_backup", side_effect=AssertionError("no reflush")
            ):
                saved = from_verified(path, digest, verified)
                self.assertEqual(saved.revision, 17818)
                self.assertEqual(len(saved.members), 3)
                with self.assertRaisesRegex(ValueError, "selected receipt"):
                    from_verified(path, "f" * 64, verified)


class LifecycleTests(unittest.TestCase):
    def exercise(
        self,
        fault: str = "",
        *,
        returned: bool = False,
        reads: int = 1,
        cleanup: bool = False,
        history: bool = False,
    ) -> tuple[list[str], Owner, Worker]:
        events: list[str] = []
        raw_owner, archive_owner = Owner("raw", events), Owner("archive", events)
        output_owner, trace_owner = Owner("output", events), Owner("trace", events)
        worker = Worker(events)
        worker.failure = fault if fault in ("unknown", "close") else ""
        retained: list[ownership.RetainedDeployment] = []
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            _, archive, digest = fixture(base)
            archive_owner.directory = archive
            permit = base / "permit.json"
            data = document(digest)
            history_path = base / "maintenance-history.json"
            history_sha: str | None = None
            history_summary: dict[str, object] = {}
            if history:
                history_row, history_summary, _ = history_fixture(17818)
                history_path.write_bytes(canonical_json(history_row) + b"\n")
                history_sha = sha(history_path.read_bytes())
                data["maintenance_history_authorized"] = True
                object_value(data["bindings"])["maintenance_history_sha256"] = history_sha
            if returned:
                data["return_command"] = "c031"
            permit.write_bytes(canonical(data))
            _, receipt, loader_events = evidence()
            loader_raw, loader_log = encoded(receipt, loader_events)
            trace = Mock()
            installed = base / "installed.sb"
            installed.write_bytes(b"selected installed image")
            program = uninstall_program.Program(
                base / "program.json",
                "f" * 64,
                "d" * 64,
                {
                    "revision": 17818,
                    "physical_profile_sha256": sha(profile_path(17818).read_bytes()),
                },
            )
            current: list[native_backup.NativeBackup] = []

            def seal() -> dict[str, object]:
                events.append("trace-seal")
                self.assertTrue(worker._closed)
                if fault == "seal":
                    raise OSError("trace seal failed")
                return {"sealed": True}

            trace.seal.side_effect = seal

            def capture(session: object, backup: object, destination: Path) -> object:
                from tools.windows_updater import WindowsReadOnly

                self.assertIsInstance(session, WindowsReadOnly)
                assert isinstance(session, WindowsReadOnly)
                events.append("capture")
                if fault == "owner":
                    archive_owner.fail = True
                # Real session read invokes all fresh ownership checks.
                for _ in range(reads):
                    session._read(b"\xc0\x13\x02" + struct.pack(">QI", 0, 4) + b"\0", 8192)
                if fault == "capture":
                    raise OSError("capture failed")
                if fault == "members":
                    archive_owner.members_changed = True
                if cleanup:
                    assert isinstance(backup, VerifiedBackup)
                    census = CapturedInventory(
                        (
                            member("KEEP.TXT", b"KEEP    TXT", 0),
                            member("ASPEXUSB.DAT", b"ASPEXUSBDAT", 1),
                        ),
                        (),
                        destination / "active-container.dat",
                        b"actual captured inventory",
                        history_summary,
                    )
                    captured = native_backup.NativeBackup(
                        backup, census, {"actual": "export result"}, {"recovery_complete": True}
                    )
                    if history:
                        census.summary["backup_receipt_sha256"] = backup.receipt_sha256
                        if fault == "history-source":
                            census.summary["maintenance_source"] = {
                                **object_value(census.summary["maintenance_source"]),
                                "port_sha256": "f" * 64,
                            }
                        elif fault == "history-changed":
                            history_path.write_bytes(b"changed after selection")
                    current.append(captured)
                    return captured
                return Mock(summary={"recovery_complete": True})

            def prepare(
                backup: VerifiedBackup,
                census: CapturedInventory,
                container: dict[str, object],
                **kwargs: object,
            ) -> dict[str, object]:
                self.assertTrue(worker._closed)
                self.assertIn("trace-seal", events)
                self.assertFalse(any(event.startswith("release:") for event in events))
                self.assertIs(backup, current[0].backup)
                self.assertIs(census, current[0].census)
                self.assertIs(container, current[0].container)
                self.assertEqual(
                    kwargs["original_image"], (base / "original/original.sb").resolve()
                )
                self.assertEqual(
                    kwargs["recovery_nand"], (base / "original/Rev17818.bin").resolve()
                )
                self.assertEqual(kwargs["component"], program.component)
                self.assertEqual(kwargs["selected_resources"], ["ASPEXUSB.DAT"])
                self.assertEqual(kwargs["boot_sequence"], 1)
                self.assertIsInstance(kwargs["transaction"], bytes)
                self.assertEqual(len(cast(bytes, kwargs["transaction"])), 16)
                self.assertEqual(kwargs["output"], base / "output/cleanup")
                actual_history = kwargs["maintenance_history"]
                if history:
                    self.assertIsInstance(actual_history, MaintenanceHistory)
                    assert isinstance(actual_history, MaintenanceHistory)
                    actual_history.check_capture(backup.revision, census.summary)
                    self.assertEqual(actual_history.sha256, history_sha)
                else:
                    self.assertIsNone(actual_history)
                events.append("cleanup-prepare")
                if fault == "cleanup":
                    raise ValueError("preparation rejected")
                return {"admission_sha256": "e" * 64, "removal_authorized": False}

            def return_once(session: object) -> dict[str, object]:
                events.append("c031")
                if fault == "return":
                    raise OSError("C031 incomplete reply")
                return {"updater_exit_command_accepted": True, "updater_exit_verified": False}

            def directory(path: Path, *, create: bool) -> Owner:
                self.assertTrue(create)
                return trace_owner if path == base / "trace" else output_owner

            with ExitStack() as stack:
                stack.enter_context(patch.object(runner, "require_windows"))
                stack.enter_context(patch.object(inspection, "open_backup", return_value=raw_owner))
                stack.enter_context(
                    patch.object(inspection, "verify_backup", return_value=b"original")
                )
                stack.enter_context(
                    patch.object(runner, "ArchiveOwner", return_value=archive_owner)
                )
                stack.enter_context(patch.object(runner, "WindowsDirectory", side_effect=directory))
                stack.enter_context(patch.object(runner, "EventJournal", return_value=trace))
                normal = stack.enter_context(
                    patch.object(runner, "WindowsReadWorker", return_value=worker)
                )
                terminal = stack.enter_context(
                    patch.object(runner, "WindowsReturnWorker", return_value=worker)
                )
                stack.enter_context(patch.object(native_backup, "capture", side_effect=capture))
                stack.enter_context(patch.object(uninstall_program, "select", return_value=program))
                prepared = stack.enter_context(
                    patch.object(initial_cleanup, "prepare", side_effect=prepare)
                )
                finish = stack.enter_context(
                    patch.object(runner, "finish_inspection", side_effect=return_once)
                )
                stack.enter_context(patch.object(ownership, "_RETAINED_DEPLOYMENTS", retained))
                arguments = (
                    permit,
                    sha(permit.read_bytes()),
                    base / "original",
                    archive,
                    base / "output",
                    base / "trace",
                )
                if fault:
                    with self.assertRaises((OSError, ValueError)):
                        runner.run(
                            *arguments,
                            loader_receipt=loader_raw,
                            loader_log=loader_log,
                            installed_image=installed if cleanup else None,
                            finalizer_program=program.path if cleanup else None,
                            finalizer_review_sha256=program.review_sha256 if cleanup else None,
                            all_aspex_resources=cleanup,
                            history_path=history_path if history else None,
                            expected_history_sha256=history_sha,
                        )
                    self.assertNotIn("result.json", output_owner.saved)
                    if fault not in ("seal", "cleanup", "history-source"):
                        trace.seal.assert_not_called()
                else:
                    result = runner.run(
                        *arguments,
                        loader_receipt=loader_raw,
                        loader_log=loader_log,
                        installed_image=installed if cleanup else None,
                        finalizer_program=program.path if cleanup else None,
                        finalizer_review_sha256=program.review_sha256 if cleanup else None,
                        all_aspex_resources=cleanup,
                        history_path=history_path if history else None,
                        expected_history_sha256=history_sha,
                    )
                    self.assertTrue(object_value(result["transport"])["session_closed"])
                    self.assertFalse(result["physical_device_acceptance"])
                    self.assertFalse(result["normal_stock_home_observed"])
                    self.assertFalse(result["deployment_authorized"])
                    self.assertEqual(json.loads(output_owner.saved["result.json"]), result)
                    if cleanup:
                        prepared.assert_called_once()
                        binding = object_value(result["cleanup_preparation"])
                        self.assertFalse(binding["boot_sequence_is_hardware_counter"])
                        self.assertTrue(binding["files_only"])
                    else:
                        prepared.assert_not_called()
                self.assertEqual(
                    finish.call_count,
                    1 if returned and fault not in ("owner", "capture", "members") else 0,
                )
                self.assertEqual(terminal.call_count, int(returned))
                self.assertEqual(normal.call_count, int(not returned))
            if fault == "unknown":
                self.assertFalse(any(item.startswith("release:") for item in events))
                self.assertEqual(len(retained), 1)
                self.assertIn(archive_owner, retained[0].resources)
                self.assertIn(raw_owner, retained[0].resources)
                self.assertFalse(worker._exit_confirmed)
                # Test teardown after the simulated process has actually exited.
                worker._exit_confirmed = worker._closed = True
                retained[0].stack.close()
            else:
                self.assertEqual(retained, [])
        return events, output_owner, worker

    def test_success_closes_worker_then_seals_trace_before_publication(self) -> None:
        events, _, worker = self.exercise()
        self.assertLess(events.index("capture"), events.index("worker-close"))
        self.assertLess(events.index("worker-close"), events.index("trace-seal"))
        self.assertLess(events.index("trace-seal"), events.index("publish:result.json"))
        self.assertEqual(worker.close_calls, 1)
        self.assertGreater(events.count("check:archive"), 3)

    def test_only_explicit_permit_sends_one_return(self) -> None:
        events, _, _ = self.exercise(returned=True)
        self.assertEqual(events.count("c031"), 1)
        self.assertLess(events.index("c031"), events.index("worker-close"))

    def test_optional_cleanup_uses_this_capture_after_close_and_never_masks_failure(self) -> None:
        events, _, _ = self.exercise(cleanup=True)
        self.assertLess(events.index("trace-seal"), events.index("cleanup-prepare"))
        self.assertLess(events.index("cleanup-prepare"), events.index("publish:result.json"))
        failed, output, _ = self.exercise("cleanup", cleanup=True)
        self.assertIn("trace-seal", failed)
        self.assertNotIn("result.json", output.saved)

    def test_history_is_loaded_against_current_capture_only_after_confirmed_close(self) -> None:
        events, output, _ = self.exercise(cleanup=True, history=True)
        self.assertLess(events.index("worker-close"), events.index("cleanup-prepare"))
        result = json.loads(output.saved["result.json"])
        self.assertIn("maintenance_history", result["cleanup_preparation"])
        for fault in ("history-source", "history-changed"):
            with self.subTest(fault=fault):
                failed, saved, _ = self.exercise(fault, cleanup=True, history=True)
                self.assertNotIn("cleanup-prepare", failed)
                self.assertNotIn("result.json", saved.saved)

    def test_large_read_stream_keeps_full_archive_checks_at_boundaries(self) -> None:
        short, _, _ = self.exercise(reads=1)
        large, _, _ = self.exercise(reads=4096)
        self.assertEqual(large.count("check:archive"), short.count("check:archive"))
        self.assertEqual(large.count("check:archive"), 5)
        self.assertEqual(large.count("retained:archive") - short.count("retained:archive"), 4095)
        self.assertEqual(large.count("check:raw") - short.count("check:raw"), 4095)
        # A newly added member is detected by the full completion boundary,
        # before the optional return command or any successful publication.
        events, output, _ = self.exercise("members", returned=True, reads=64)
        self.assertNotIn("c031", events)
        self.assertNotIn("result.json", output.saved)

    def test_failures_do_not_publish_success_and_unknown_exit_retains_all_owners(self) -> None:
        for fault in ("capture", "owner", "close", "unknown", "seal", "return"):
            with self.subTest(fault=fault):
                self.exercise(fault, returned=fault == "return")

    def test_cli_is_a_separate_command_and_rejects_model_before_loading_files(self) -> None:
        arguments = [
            "original-data-backup",
            "--permit",
            "permit",
            "--permit-sha256",
            "a" * 64,
            "--original-backup",
            "original",
            "--archive",
            "archive",
            "--out",
            "output",
            "--trace",
            "trace",
            "--loader-receipt",
            "receipt",
            "--loader-log",
            "log",
        ]
        with (
            patch.object(runner, "run", return_value={"device_writes_performed": False}) as run,
            patch("aspex_manager.recovery.bounded_file", return_value=b"bytes"),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(main(arguments), 0)
        self.assertEqual(
            run.call_args.args[:4], (Path("permit"), "a" * 64, Path("original"), Path("archive"))
        )
        with patch.object(runner, "run") as run, redirect_stderr(io.StringIO()):
            self.assertEqual(main(["--model", "model.json", *arguments]), 1)
        run.assert_not_called()
        with (
            patch.object(runner, "run") as run,
            patch("aspex_manager.recovery.bounded_file") as read,
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(main([*arguments, "--all-aspex-resources"]), 1)
        run.assert_not_called()
        read.assert_not_called()
        with (
            patch.object(runner, "run", return_value={}) as run,
            patch("aspex_manager.recovery.bounded_file", return_value=b"bytes"),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(
                main(
                    [
                        *arguments,
                        "--installed-image",
                        "installed.sb",
                        "--finalizer-program",
                        "program.json",
                        "--finalizer-review-sha256",
                        "f" * 64,
                        "--all-aspex-resources",
                    ]
                ),
                0,
            )
        self.assertEqual(run.call_args.kwargs["installed_image"], Path("installed.sb"))
        self.assertEqual(run.call_args.kwargs["finalizer_program"], Path("program.json"))
        self.assertTrue(run.call_args.kwargs["all_aspex_resources"])
        pending = UnconfirmedWorkerExitError(cast(WindowsReadWorker, Worker([])))
        with (
            patch.object(runner, "run", side_effect=pending),
            patch.object(runner, "wait_for_retained_exit") as wait,
            patch("aspex_manager.recovery.bounded_file", return_value=b"bytes"),
            redirect_stderr(io.StringIO()),
            redirect_stdout(io.StringIO()) as stdout,
        ):
            self.assertEqual(main(arguments), 1)
            self.assertEqual(stdout.getvalue(), "")
        wait.assert_called_once_with(pending)

    def test_cli_observes_exit_on_same_thread_despite_interrupt_or_transient_poll_error(
        self,
    ) -> None:
        worker = Worker([])
        pending = UnconfirmedWorkerExitError(cast(WindowsReadWorker, worker))
        with (
            patch.object(
                ownership,
                "confirm_retained_exit",
                side_effect=[OSError("poll unavailable"), False, True],
            ) as confirm,
            patch(
                "aspex_manager.original_data_backup.time.sleep",
                side_effect=[KeyboardInterrupt(), None],
            ) as sleep,
            redirect_stderr(io.StringIO()),
        ):
            runner.wait_for_retained_exit(pending)
        self.assertEqual(confirm.call_count, 3)
        for observed in confirm.call_args_list:
            self.assertEqual(observed.args, (pending,))
        self.assertEqual(sleep.call_count, 2)
        self.assertFalse(worker.opened)
        self.assertEqual(worker.close_calls, 0)
        worker._exit_confirmed = True
        with (
            patch.object(ownership, "confirm_retained_exit", side_effect=OSError("local close")),
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(OSError, "local close"),
        ):
            runner.wait_for_retained_exit(pending)
