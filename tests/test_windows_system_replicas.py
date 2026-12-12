"""V2 full-replica lifecycle and power-loss tests using bitwise NAND semantics."""

from __future__ import annotations

import struct
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import cast
from unittest.mock import patch

from firmware import replica_image
from firmware.compatibility import FirmwareIdentity
from tests.test_windows_replica_rewrite import directory as journal_directory
from tools import windows_system_replicas as v2
from tools.model_deploy_journal import JournalDirectory, canonical, sha
from tools.windows_replica_rewrite import Mutation
from tools.windows_replica_rewrite_admission import Admission
from tools.windows_replica_rewrite_native import _require_admission

SECTOR = 2048
CAPACITY = 8 * SECTOR
ORIGINAL = b"S" * (2 * SECTOR)
TARGET = b"T" * (3 * SECTOR)
BINDINGS = {
    "backup_raw_sha256": "1" * 64,
    "full_capture_sha256": "2" * 64,
    "target_proof_sha256": "3" * 64,
    "original_replica_receipt_sha256": "4" * 64,
}


def identity(data: bytes, **_kwargs: object) -> FirmwareIdentity:
    return cast(
        FirmwareIdentity,
        {
            "revision": 17818,
            "profile": "fixture",
            "profile_sha256": "5" * 64,
            "exact_original_image": data == ORIGINAL,
            "image_sha256": sha(data),
        },
    )


@contextmanager
def inputs() -> Iterator[tuple[bytes, dict[int, bytes]]]:
    table = len(v2.ORDER).to_bytes(2, "big") + b"".join(
        bytes([tag, 1, tag]) + CAPACITY.to_bytes(8, "big") for tag in v2.ORDER
    )
    originals = {
        tag: ORIGINAL + b"\xff" * SECTOR + bytes([tag]) * (CAPACITY - len(TARGET))
        for tag in v2.ORDER
    }
    with (
        patch.object(replica_image, "CAPACITY_BYTES", CAPACITY),
        patch.object(replica_image, "check", side_effect=identity),
        patch.object(v2, "check", side_effect=identity),
    ):
        yield table, originals


def make_plan(table: bytes, originals: dict[int, bytes]) -> v2.SystemPlan:
    return v2.prepare(
        ORIGINAL,
        TARGET,
        table,
        originals,
        original_sb=ORIGINAL,
        originals=originals,
        operation="install",
        input_bindings=BINDINGS,
    )


class Media:
    """One shared NAND media set, with distinct transport owners per attempt."""

    def __init__(self, plan: v2.SystemPlan) -> None:
        self.plan = plan
        self.data = {tag: bytearray(data) for tag, data in plan.before}
        self.mutations: list[tuple[str, int, int]] = []
        self.fail_after_program: int | None = None
        self.corrupt_peer: int | None = None
        self.blank_failure = False
        self.close_failure = False
        self.finished = False
        self.closed = False
        self.directory: JournalDirectory | None = None
        self.intent_step = 0
        self.after_mutation = False

    def new_owner(self, directory: JournalDirectory) -> Media:
        self.directory = directory
        self.intent_step = 0
        self.closed = self.finished = self.after_mutation = False
        return self

    def read(self, cdb: bytes, length: int) -> bytes:
        if cdb[:2] == b"\xc0\x05":
            return self.plan.table[:2] if cdb[2] == 0 else self.plan.table
        if cdb[:2] == b"\xc0\x12":
            return SECTOR.to_bytes(4, "big")
        if cdb[:2] != b"\xc0\x13":
            raise AssertionError("Unexpected read")
        tag = cdb[2]
        start, count = struct.unpack_from(">QI", cdb, 3)
        self_test = len(self.data[tag][start * SECTOR : (start + count) * SECTOR])
        assert self_test == length
        return bytes(self.data[tag][start * SECTOR : (start + count) * SECTOR])

    def mutate(self, mutation: Mutation) -> None:
        assert self.directory is not None
        assert self.directory.read(f"intent-{self.intent_step:08d}.json") == mutation.raw
        self.intent_step += 1
        tag = mutation.cdb[2]
        if mutation.cdb[:2] == b"\xc1\x2f":
            assert mutation.payload == b""
            self.data[tag][:] = b"\xff" * CAPACITY
            if self.blank_failure:
                self.data[tag][-1] = 0
            self.mutations.append(("erase", tag, 0))
        elif mutation.cdb[:2] == b"\xc1\x23":
            start, count = struct.unpack_from(">QI", mutation.cdb, 3)
            assert len(mutation.payload) == count * SECTOR
            current = self.data[tag][start * SECTOR : (start + count) * SECTOR]
            self.data[tag][start * SECTOR : (start + count) * SECTOR] = bytes(
                a & b for a, b in zip(current, mutation.payload, strict=True)
            )
            self.mutations.append(("program", tag, start))
            if self.fail_after_program == start:
                self.fail_after_program = None
                raise OSError("Lost completion after actual NAND programming")
        else:
            raise AssertionError("No C031, format or raw mutation is supported")
        if self.corrupt_peer is not None and mutation.cdb[:2] == b"\xc1\x23":
            self.data[self.corrupt_peer][0] ^= 1
            self.corrupt_peer = None
        self.after_mutation = True

    def finish(self) -> None:
        self.finished = True

    def close(self) -> None:
        if self.close_failure:
            raise OSError("Worker exit not confirmed")
        self.closed = True


class SystemReplicaTests(unittest.TestCase):
    def run_one(
        self,
        transaction: v2.Transaction,
        media: Media,
        path: Path,
        number: int,
        *,
        restart: bool = False,
    ) -> dict[str, object]:
        with journal_directory(path / f"attempt-{number}", create=True) as directory:
            return v2.execute_replica(
                transaction,
                directory,
                media.new_owner(directory),
                attempt=f"{number:032x}",
                restart_admission_sha256="a" * 64 if restart else None,
                previous_worker_exit_sha256="b" * 64 if restart else None,
            )

    def test_all_three_full_replicas_in_order_and_reopen(self) -> None:
        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            plan = make_plan(table, originals)
            path = Path(tmp)
            with journal_directory(path / "job", create=True) as directory:
                transaction = v2.Transaction.create(directory, plan)
                media = Media(plan)
                for number, tag in enumerate(v2.ORDER, 1):
                    result = self.run_one(transaction, media, path, number)
                    self.assertEqual(result["selected_tag"], tag)
                    self.assertTrue(media.closed)
                    self.assertEqual(transaction.state.cursor, number)
                    self.assertEqual(v2.Transaction.load(directory, plan).state, transaction.state)
                self.assertEqual(
                    [tag for kind, tag, _ in media.mutations if kind == "erase"], list(v2.ORDER)
                )
                self.assertEqual(
                    dict(plan.after), {tag: bytes(data) for tag, data in media.data.items()}
                )
                self.assertEqual(dict(plan.originals), originals)
                with self.assertRaises(ValueError):
                    self.run_one(transaction, media, path, 4)

    def test_interrupted_program_restarts_erase_from_zero(self) -> None:
        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            plan = make_plan(table, originals)
            path = Path(tmp)
            with journal_directory(path / "job", create=True) as directory:
                transaction = v2.Transaction.create(directory, plan)
                media = Media(plan)
                media.fail_after_program = 0
                with self.assertRaises(OSError):
                    self.run_one(transaction, media, path, 1)
                self.assertTrue(transaction.state.pending)
                self.assertEqual(transaction.state.cursor, 0)
                self.assertEqual(media.mutations, [("erase", 0x70, 0), ("program", 0x70, 0)])
                with self.assertRaises(ValueError):
                    self.run_one(transaction, media, path, 2)
                reopened = v2.Transaction.load(directory, plan)
                self.run_one(reopened, media, path, 3, restart=True)
                self.assertEqual(media.mutations[2:4], [("erase", 0x70, 0), ("program", 0x70, 0)])
                self.assertEqual(reopened.state.cursor, 1)
                self.assertEqual(bytes(media.data[0x50]), originals[0x50])
                self.assertEqual(bytes(media.data[0x60]), originals[0x60])

    def test_failed_blank_read_never_programs(self) -> None:
        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            plan = make_plan(table, originals)
            with journal_directory(path / "job", create=True) as directory:
                transaction = v2.Transaction.create(directory, plan)
                media = Media(plan)
                media.blank_failure = True
                with self.assertRaises(OSError):
                    self.run_one(transaction, media, path, 1)
                self.assertEqual(media.mutations, [("erase", 0x70, 0)])
                self.assertTrue(transaction.state.pending)

    def test_changed_selected_or_peer_before_erase_rejects(self) -> None:
        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            plan = make_plan(table, originals)
            for tag in v2.ORDER:
                with (
                    self.subTest(tag=tag),
                    journal_directory(path / f"job-{tag}", create=True) as directory,
                ):
                    transaction = v2.Transaction.create(directory, plan)
                    media = Media(plan)
                    media.data[tag][-1] ^= 1
                    with self.assertRaises(OSError):
                        self.run_one(transaction, media, path, tag)
                    self.assertEqual(media.mutations, [])
                    self.assertEqual(transaction.state.generation, 0)

    def test_postwrite_peer_damage_stops_before_next_replica(self) -> None:
        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            plan = make_plan(table, originals)
            with journal_directory(path / "job", create=True) as directory:
                transaction = v2.Transaction.create(directory, plan)
                media = Media(plan)
                media.corrupt_peer = 0x60
                with self.assertRaises(OSError):
                    self.run_one(transaction, media, path, 1)
                self.assertEqual(transaction.state.cursor, 0)
                self.assertTrue(transaction.state.pending)
                self.assertFalse(any(tag != 0x70 for _, tag, _ in media.mutations))

    def test_restoration_uses_full_original_not_short_sb_with_aspex_suffix(self) -> None:
        with inputs() as (table, originals):
            installed = make_plan(table, originals)
            restore = v2.prepare(
                TARGET,
                ORIGINAL,
                table,
                dict(installed.after),
                original_sb=ORIGINAL,
                originals=originals,
                operation="restore-original",
                input_bindings=BINDINGS,
            )
            self.assertEqual(dict(restore.after), originals)
            for tag in v2.ORDER:
                wrong = ORIGINAL + dict(installed.after)[tag][len(ORIGINAL) :]
                self.assertNotEqual(wrong, originals[tag])
            restore.validate()

    def test_growth_requires_exact_independent_binding(self) -> None:
        with inputs() as (table, initial):
            originals = dict(initial)
            item = bytearray(originals[0x50])
            item[len(ORIGINAL)] = 0x11
            originals[0x50] = bytes(item)
            with self.assertRaises(ValueError):
                make_plan(table, originals)
            growth = replica_image.GrowthReplacement(
                len(ORIGINAL),
                len(TARGET),
                sha(originals[0x50][len(ORIGINAL) : len(TARGET)]),
                sha(TARGET),
            )
            with self.assertRaises(ValueError):
                v2.prepare(
                    ORIGINAL,
                    TARGET,
                    table,
                    originals,
                    original_sb=ORIGINAL,
                    originals=originals,
                    operation="install",
                    input_bindings=BINDINGS,
                    growth_replacements={0x50: growth},
                )
            bound = dict(BINDINGS, growth_review_sha256="9" * 64)
            value = v2.prepare(
                ORIGINAL,
                TARGET,
                table,
                originals,
                original_sb=ORIGINAL,
                originals=originals,
                operation="install",
                input_bindings=bound,
                growth_replacements={0x50: growth},
            )
            value.validate()
            self.assertEqual(dict(value.after)[0x50][len(TARGET) :], originals[0x50][len(TARGET) :])

    def test_short_or_mismatched_original_archive_rejected(self) -> None:
        with inputs() as (table, originals):
            bad = dict(originals)
            bad[0x50] = bad[0x50][:-SECTOR]
            with self.assertRaises(ValueError):
                make_plan(table, bad)
            plan = make_plan(table, originals)
            with self.assertRaises(ValueError):
                replace(plan, originals=((0x50, b"bad"),)).validate()

    def test_legacy_transaction_or_unknown_generation_rejected(self) -> None:
        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            plan = make_plan(table, originals)
            with journal_directory(Path(tmp) / "legacy", create=True) as directory:
                directory.publish("job.json", canonical({"schema": "aspex.v1"}))
                with self.assertRaises(ValueError):
                    v2.Transaction.create(directory, plan)
            with journal_directory(Path(tmp) / "job", create=True) as directory:
                v2.Transaction.create(directory, plan)
                directory.publish("state-00000002.json", b"{}")
                with self.assertRaises(ValueError):
                    v2.Transaction.load(directory, plan)

    def test_repeated_attempt_and_unclosed_completion_rejected(self) -> None:
        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            plan = make_plan(table, originals)
            with journal_directory(Path(tmp) / "job", create=True) as directory:
                transaction = v2.Transaction.create(directory, plan)
                transaction.begin("1" * 32)
                with self.assertRaises(ValueError):
                    transaction.begin(
                        "1" * 32,
                        restart_admission_sha256="a" * 64,
                        previous_worker_exit_sha256="b" * 64,
                    )
                with self.assertRaises(ValueError):
                    transaction.verified(
                        canonical(
                            {
                                "transaction_sha256": plan.digest,
                                "state_sha256": transaction.state.digest,
                                "attempt": "1" * 32,
                                "selected_tag": 0x70,
                                "sequence_complete": True,
                                "worker_closed": False,
                            }
                        )
                    )

    def test_public_native_v2_does_not_accept_old_or_single70_permissions(self) -> None:
        from unittest.mock import Mock

        with inputs() as (table, originals):
            phase = make_plan(table, originals).phase(0, "a" * 64, pending=False)
            for value in [
                None,
                b'{"schema":"aspex.windows.deployment-admission.v1"}',
                b'{"schema":"aspex.windows.single-replica-stock-recovery-permit.v1"}',
            ]:
                with self.subTest(value=value), self.assertRaises(TypeError):
                    v2.open_native_v2(
                        phase,
                        admission=value,  # type: ignore[arg-type]
                        directory=Mock(),
                        source_check=Mock(),
                        pending_check=Mock(),
                        trace=Mock(),
                    )

    def test_single70_native_admission_rejects_generalized_phase_before_validation(self) -> None:
        with inputs() as (table, originals):
            plan = make_plan(table, originals).phase(1, "a" * 64, pending=False)
            # No real Admission can authorize this phase. The constructor gate
            # checks the scope before parsing even an object of the right class.
            admission = object.__new__(Admission)
            with self.assertRaises(ValueError):
                _require_admission(admission, plan, None, "a" * 64, "b" * 32)  # type: ignore[arg-type]

    def test_second_replica_restart_protects_completed_target_and_original_peer(self) -> None:
        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            plan = make_plan(table, originals)
            with journal_directory(path / "job", create=True) as directory:
                transaction = v2.Transaction.create(directory, plan)
                media = Media(plan)
                self.run_one(transaction, media, path, 1)
                media.fail_after_program = 0
                with self.assertRaises(OSError):
                    self.run_one(transaction, media, path, 2)
                self.assertEqual(transaction.state.cursor, 1)
                self.assertEqual(bytes(media.data[0x70]), dict(plan.after)[0x70])
                self.assertEqual(bytes(media.data[0x50]), originals[0x50])
                start = len(media.mutations)
                self.run_one(transaction, media, path, 3, restart=True)
                self.assertEqual(
                    media.mutations[start : start + 2], [("erase", 0x60, 0), ("program", 0x60, 0)]
                )
                self.run_one(transaction, media, path, 4)
                self.assertEqual(transaction.state.cursor, 3)

    def test_full_restoration_executes_all_archived_original_bytes(self) -> None:
        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            installed = make_plan(table, originals)
            restored = v2.prepare(
                TARGET,
                ORIGINAL,
                table,
                dict(installed.after),
                original_sb=ORIGINAL,
                originals=originals,
                operation="restore-original",
                input_bindings=BINDINGS,
            )
            path = Path(tmp)
            with journal_directory(path / "job", create=True) as directory:
                transaction = v2.Transaction.create(directory, restored)
                media = Media(restored)
                for number in range(1, 4):
                    self.run_one(transaction, media, path, number)
                self.assertEqual({tag: bytes(data) for tag, data in media.data.items()}, originals)

    def test_completed_attempt_identifier_cannot_be_reused_on_next_replica(self) -> None:
        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            plan = make_plan(table, originals)
            path = Path(tmp)
            with journal_directory(path / "job", create=True) as directory:
                transaction = v2.Transaction.create(directory, plan)
                media = Media(plan)
                self.run_one(transaction, media, path, 1)
                with self.assertRaises(ValueError):
                    transaction.preview_begin(f"{1:032x}")
                self.assertEqual(transaction.state.cursor, 1)

    def test_unconfirmed_close_does_not_advance_or_repeat_close(self) -> None:
        from tools.windows_updater_worker import UnconfirmedWorkerExitError

        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            plan = make_plan(table, originals)
            path = Path(tmp)
            with journal_directory(path / "job", create=True) as directory:
                transaction = v2.Transaction.create(directory, plan)
                media = Media(plan)
                error = UnconfirmedWorkerExitError.__new__(UnconfirmedWorkerExitError)
                with patch.object(media, "close", side_effect=error) as close:
                    with self.assertRaises(UnconfirmedWorkerExitError):
                        self.run_one(transaction, media, path, 1)
                    self.assertEqual(close.call_count, 1)
                self.assertEqual(transaction.state.cursor, 0)
                self.assertTrue(transaction.state.pending)

    def test_manager_v2_route_never_falls_back_to_legacy_writer(self) -> None:
        from aspex_manager import deployment

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            config = path / "config.json"
            config.write_bytes(canonical({"schema": "aspex.windows.system-replicas-config.v2"}))
            with patch.object(deployment, "deploy") as legacy, self.assertRaises(ValueError):
                deployment.run(
                    config,
                    path / "permit",
                    "1" * 64,
                    path / "backup",
                    path / "job",
                    path / "trace",
                    job_sha256="2" * 64,
                )
            legacy.assert_not_called()

    def test_manager_rejects_restart_before_constructing_owner(self) -> None:
        from contextlib import ExitStack
        from unittest.mock import Mock

        from aspex_manager import system_replicas

        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            plan = make_plan(table, originals)
            with (
                journal_directory(path / "job", create=True) as directory,
                journal_directory(path / "attempt", create=True) as attempt,
                ExitStack() as owners,
            ):
                transaction = v2.Transaction.create(directory, plan)
                transaction.begin("1" * 32)
                factory = Mock()
                with self.assertRaises(ValueError):
                    system_replicas.execute_owned(
                        transaction,
                        owners=owners,
                        retained=(directory, attempt),
                        attempt_directory=attempt,
                        transport_factory=factory,
                        attempt="2" * 32,
                    )
                factory.assert_not_called()

    def test_update_retains_first_install_originals_for_later_full_restore(self) -> None:
        with inputs() as (table, originals), tempfile.TemporaryDirectory() as tmp:
            installed = make_plan(table, originals)
            next_sb = b"U" * len(TARGET)
            update = v2.prepare(
                TARGET,
                next_sb,
                table,
                dict(installed.after),
                original_sb=ORIGINAL,
                originals=originals,
                operation="update",
                input_bindings=BINDINGS,
            )
            path = Path(tmp)
            with journal_directory(path / "job", create=True) as directory:
                transaction = v2.Transaction.create(directory, update)
                media = Media(update)
                for number in range(1, 4):
                    self.run_one(transaction, media, path, number)
                self.assertEqual(dict(update.originals), originals)
                restored = v2.prepare(
                    next_sb,
                    ORIGINAL,
                    table,
                    dict(update.after),
                    original_sb=ORIGINAL,
                    originals=originals,
                    operation="restore-original",
                    input_bindings=BINDINGS,
                )
                self.assertEqual(dict(restored.after), originals)

    def test_original_to_original_is_not_an_installation(self) -> None:
        with inputs() as (table, originals), self.assertRaises(ValueError):
            v2.prepare(
                ORIGINAL,
                ORIGINAL,
                table,
                originals,
                original_sb=ORIGINAL,
                originals=originals,
                operation="install",
                input_bindings=BINDINGS,
            )
