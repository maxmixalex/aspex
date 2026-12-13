"""Offline Windows recovery draft: immutable old V1 and full-capacity attempts."""

from __future__ import annotations

import json
import struct
import sys
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import cast
from unittest.mock import patch

from firmware.compatibility import FirmwareIdentity
from tests import test_windows_physical_transaction as physical
from tests.test_model_deploy_journal import fixture_bytes
from tools import windows_replica_rewrite as draft
from tools.model_deploy_journal import Directory, JournalDirectory, canonical
from tools.windows_transaction_directory import WindowsDirectory
from tools.windows_updater_worker import WindowsReadWorker

SECTOR = 2048


def initial_bytes() -> tuple[bytes, bytes, bytes, dict[int, bytes]]:
    base, target, table, before = fixture_bytes()
    changed = bytearray(target)
    changed[0] ^= 1
    return base, bytes(changed), table, before


def snapshot(path: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in path.iterdir() if p.name != ".lock"}


def directory(path: Path, *, create: bool) -> Directory | WindowsDirectory:
    return (
        WindowsDirectory(path, create=create)
        if sys.platform == "win32"
        else Directory(path, create=create)
    )


@contextmanager
def fixture(
    *,
    pending: bool = True,
) -> Iterator[tuple[draft.LockedSource, draft.RecoveryPlan, Path, dict[int, bytes]]]:
    with (
        patch.object(physical, "fixture_bytes", side_effect=initial_bytes),
        physical.fixture() as values,
    ):
        record, _media, base, target, path = values
        if pending:
            record.append("intent")
        job_hash, state_hash = record.job.digest, record.state.digest
        bindings = dict(physical.BINDINGS)
        full = {
            tag: data + bytes([tag ^ 0x3C]) * (4 * SECTOR)
            for tag, data in record.job.before.items()
        }
        record.directory.close()
        inputs = {
            "original_raw_sha256": bindings["backup_raw_sha256"],
            "full_capacity_input_receipt_sha256": "6" * 64,
            "model_binary_sha256": "7" * 64,
            "model_source_lock_sha256": "8" * 64,
        }
        identity = cast(FirmwareIdentity, {"exact_original_image": True})
        with (
            patch.object(draft, "WindowsDirectory", side_effect=directory),
            patch.object(draft, "check", return_value=identity),
            patch.object(draft, "declared_extent", return_value=len(base)),
            draft.hold_source(
                path / "journal",
                base=base,
                old_target=target,
                bindings=bindings,
                job_sha256=job_hash,
                state_sha256=state_hash,
            ) as source,
        ):
            plan = draft.prepare_draft(
                source,
                target=full[0x70],
                peers={0x50: full[0x50], 0x60: full[0x60]},
                revision=17818,
                input_bindings=inputs,
            )
            yield source, plan, path, full


class Media:
    def __init__(self, plan: draft.RecoveryPlan, directory: JournalDirectory) -> None:
        self.plan, self.directory = plan, directory
        self.data = {
            0x70: bytearray(b"\0" * len(plan.target)),
            **{tag: bytearray(data) for tag, data in plan.peers},
        }
        self.erases = 0
        self.writes: list[tuple[int, int]] = []
        self.blank_reads: set[int] = set()
        self.fail_after_write = False
        self.fail_erase = False
        self.corrupt_blank = False
        self.corrupt_peer = False
        self.guard: draft.IntentChain | None = None
        self.reads: list[bytes] = []

    def read(self, cdb: bytes, length: int) -> bytes:
        self.reads.append(cdb)
        if cdb[:2] == b"\xc0\x05":
            return self.plan.table if cdb[2] else self.plan.table[:2]
        if cdb[:2] == b"\xc0\x12":
            return SECTOR.to_bytes(4, "big")
        assert cdb[:2] == b"\xc0\x13"
        drive = next(drive for drive in self.plan.drives if drive.number == cdb[2])
        start, count = struct.unpack(">QI", cdb[3:15])
        assert 1 <= count <= 4 and length == count * SECTOR
        if drive.tag == 0x70 and self.erases and not self.writes:
            self.blank_reads.update(range(start, start + count))
        return bytes(self.data[drive.tag][start * SECTOR : (start + count) * SECTOR])

    def mutate(self, mutation: draft.Mutation) -> None:
        record = json.loads(mutation.raw)
        assert self.directory.read(f"intent-{record['step']:08d}.json") == mutation.raw
        if self.guard is None:
            self.guard = draft.IntentChain(self.plan, record["attempt"])
        self.guard.consume(mutation)
        if mutation.cdb[:2] == b"\xc1\x2f":
            assert mutation.cdb[2] == 0x70 and not mutation.payload
            assert "peers-verified.json" in self.directory.names()
            self.erases += 1
            if self.fail_erase:
                raise OSError("Unknown erase completion")
            self.data[0x70][:] = b"\xff" * len(self.plan.target)
            self.writes.clear()
            self.blank_reads.clear()
            if self.corrupt_blank:
                self.data[0x70][-1] = 0
        else:
            assert mutation.cdb[:2] == b"\xc1\x23"
            assert mutation.cdb[2] == self.plan.drive(0x70).number
            assert self.blank_reads == set(range(len(self.plan.target) // SECTOR))
            assert "erased-verified.json" in self.directory.names()
            start, count = struct.unpack(">QI", mutation.cdb[3:15])
            assert start == sum(count for _, count in self.writes)
            begin, end = start * SECTOR, (start + count) * SECTOR
            self.data[0x70][begin:end] = bytes(
                old & new
                for old, new in zip(self.data[0x70][begin:end], mutation.payload, strict=True)
            )
            self.writes.append((start, count))
            if self.corrupt_peer:
                self.data[0x60][-1] = 0
            if self.fail_after_write:
                raise OSError("Lost program response")


class RecoveryDraftTests(unittest.TestCase):
    def test_unvalidated_native_entry_rejected_before_owner_creation(self) -> None:
        with fixture() as (_source, plan, _path, _full):
            with patch.object(WindowsReadWorker, "__init__") as native:
                for qualification, permission in (
                    (None, None),
                    (b"{}", b"{}"),
                    (b'{"qualified":true}', b'{"authorized":true}'),
                ):
                    with self.assertRaises(ValueError):
                        draft.WindowsReplicaRewriteWorker(
                            plan, model_qualification=qualification, recovery_admission=permission
                        )
                native.assert_not_called()

    def test_old_journal_lock_and_all_bytes_remain_intact(self) -> None:
        with fixture() as (source, plan, path, _full):
            before = snapshot(path / "journal")
            with self.assertRaises(OSError):
                directory(path / "journal", create=False)
            with directory(path / "attempt", create=True) as output:
                media = Media(plan, output)
                result = draft._exercise_attempt(source, plan, output, media)
                self.assertTrue(result["offline_exercise_complete"])
                self.assertFalse(result["physical_execution"])
                self.assertEqual(media.erases, 1)
                self.assertEqual(media.writes, [(0, 4), (4, 4), (8, 4), (12, 4)])
                self.assertEqual(bytes(media.data[0x70]), plan.target)
                for tag, data in plan.peers:
                    self.assertEqual(bytes(media.data[tag]), data)
            self.assertEqual(snapshot(path / "journal"), before)
            self.assertEqual(source.journal.state.generation, 1)
            self.assertTrue(source.journal.state.pending)

    def test_only_actual_first_pending_scope_is_accepted(self) -> None:
        with self.assertRaisesRegex(ValueError, "first interrupted"):
            with fixture(pending=False):
                self.fail("Initial unwritten journal was accepted")

    def test_full_capacity_tail_and_prefix_cannot_be_substituted(self) -> None:
        with fixture() as (source, plan, _path, full):
            inputs = json.loads(plan.raw)["input_bindings"]
            changed_tail = bytearray(plan.target)
            changed_tail[len(source.base)] ^= 1
            cases = [
                (bytes(changed_tail), dict(plan.peers), inputs),
                (plan.target[:-SECTOR], dict(plan.peers), inputs),
                (plan.target, {0x50: full[0x50]}, inputs),
                (plan.target, {0x50: full[0x50][:-SECTOR], 0x60: full[0x60]}, inputs),
                (
                    plan.target,
                    {0x50: bytes([full[0x50][0] ^ 1]) + full[0x50][1:], 0x60: full[0x60]},
                    inputs,
                ),
                (plan.target, dict(plan.peers), {**inputs, "original_raw_sha256": "9" * 64}),
                (plan.target, dict(plan.peers), {**inputs, "model_binary_sha256": "0" * 64}),
            ]
            for target, peers, bindings in cases:
                with self.subTest(target_bytes=len(target)), self.assertRaises(ValueError):
                    draft.prepare_draft(
                        source, target=target, peers=peers, revision=17818, input_bindings=bindings
                    )
            with patch.object(draft, "check", return_value={"exact_original_image": False}):
                with self.assertRaisesRegex(ValueError, "exact original"):
                    draft.prepare_draft(
                        source,
                        target=plan.target,
                        peers=dict(plan.peers),
                        revision=17818,
                        input_bindings=inputs,
                    )

    def test_every_mutation_has_exact_nonreusable_intent(self) -> None:
        with fixture() as (_source, plan, _path, _full):
            chain = draft.IntentChain(plan, "a" * 32)
            erase = chain.next()
            self.assertEqual(erase.cdb[:3], b"\xc1\x2f\x70")
            with self.assertRaises(ValueError):
                chain.consume(replace(erase, cdb=b"\xc1\x2f\x60" + bytes(13)))
            chain.consume(erase)
            with self.assertRaises(ValueError):
                chain.consume(erase)
            write = chain.next()
            with self.assertRaises(ValueError):
                chain.consume(replace(write, payload=write.payload[:-1]))
            other = draft.IntentChain(plan, "b" * 32)
            with self.assertRaises(ValueError):
                other.consume(write)
            chain.consume(write)
            self.assertEqual(json.loads(chain.next().raw)["start_sector"], 4)

    def test_changed_old_journal_stops_before_reads_or_mutations(self) -> None:
        with fixture() as (source, plan, path, _full):
            name = path / "journal" / "state-00000001.json"
            original = name.read_bytes()
            name.write_bytes(original + b" ")
            try:
                with directory(path / "attempt", create=True) as output:
                    media = Media(plan, output)
                    with self.assertRaisesRegex(OSError, "journal changed"):
                        draft._exercise_attempt(source, plan, output, media)
                    self.assertEqual(media.reads, [])
                    self.assertEqual(media.erases, 0)
            finally:
                name.write_bytes(original)

    def test_forged_plan_cannot_change_protected_or_selected_scope(self) -> None:
        with fixture() as (source, plan, path, _full):
            raw = json.loads(plan.raw)
            raw["selected_tag"] = 0x60
            with directory(path / "attempt", create=True) as output:
                media = Media(plan, output)
                with self.assertRaisesRegex(ValueError, "plan differs"):
                    draft._exercise_attempt(
                        source, replace(plan, raw=canonical(raw)), output, media
                    )
                self.assertEqual(media.reads, [])

    def test_peer_tail_change_prevents_erase(self) -> None:
        with fixture() as (source, plan, path, _full):
            with directory(path / "attempt", create=True) as output:
                media = Media(plan, output)
                media.data[0x50][-1] ^= 1
                with self.assertRaisesRegex(OSError, "tag50"):
                    draft._exercise_attempt(source, plan, output, media)
                self.assertEqual(media.erases, 0)

    def test_marker_failure_prevents_erase(self) -> None:
        with fixture() as (source, plan, path, _full):
            with directory(path / "attempt", create=True) as output:
                media = Media(plan, output)
                original = output.publish

                def publish(name: str, data: bytes) -> None:
                    if name == "intent-00000000.json":
                        raise OSError("durability failed")
                    original(name, data)

                with patch.object(output, "publish", side_effect=publish):
                    with self.assertRaisesRegex(OSError, "durability"):
                        draft._exercise_attempt(source, plan, output, media)
                self.assertEqual(media.erases, 0)

    def test_unknown_erase_and_nonblank_read_never_program(self) -> None:
        for fault in ("fail_erase", "corrupt_blank"):
            with self.subTest(fault=fault), fixture() as (source, plan, path, _full):
                with directory(path / "attempt", create=True) as output:
                    media = Media(plan, output)
                    setattr(media, fault, True)
                    with self.assertRaises(OSError):
                        draft._exercise_attempt(source, plan, output, media)
                    self.assertEqual(media.writes, [])
                    self.assertNotIn("exercise-complete.json", output.names())

    def test_program_loss_requires_new_attempt_and_fresh_erase(self) -> None:
        with fixture() as (source, plan, path, _full):
            before = snapshot(path / "journal")
            with directory(path / "attempt", create=True) as output:
                media = Media(plan, output)
                media.fail_after_write = True
                with self.assertRaisesRegex(OSError, "Lost program"):
                    draft._exercise_attempt(source, plan, output, media)
                failure = json.loads(output.read("failure.json"))
                self.assertEqual(failure["consumed_intents"], 2)
                self.assertTrue(failure["restart_requires_fresh_erase"])
                with self.assertRaisesRegex(ValueError, "new, empty"):
                    draft._exercise_attempt(source, plan, output, media)
                self.assertEqual(media.erases, 1)
            with directory(path / "new-attempt", create=True) as output:
                media.directory = output
                media.guard = None
                media.fail_after_write = False
                draft._exercise_attempt(source, plan, output, media)
                self.assertEqual(media.erases, 2)
                self.assertEqual(bytes(media.data[0x70]), plan.target)
            self.assertEqual(snapshot(path / "journal"), before)

    def test_post_program_peer_change_prevents_completion(self) -> None:
        with fixture() as (source, plan, path, _full):
            with directory(path / "attempt", create=True) as output:
                media = Media(plan, output)
                media.corrupt_peer = True
                with self.assertRaisesRegex(OSError, "tag60"):
                    draft._exercise_attempt(source, plan, output, media)
                self.assertNotIn("exercise-complete.json", output.names())

    def test_program_intent_publication_failure_never_programs(self) -> None:
        with fixture() as (source, plan, path, _full):
            with directory(path / "attempt", create=True) as output:
                media = Media(plan, output)
                original = output.publish

                def publish(name: str, data: bytes) -> None:
                    if name == "intent-00000001.json":
                        raise OSError("Program intent durability failed")
                    original(name, data)

                with patch.object(output, "publish", side_effect=publish):
                    with self.assertRaisesRegex(OSError, "Program intent"):
                        draft._exercise_attempt(source, plan, output, media)
                self.assertEqual(media.erases, 1)
                self.assertEqual(media.writes, [])
                self.assertNotIn("exercise-complete.json", output.names())


if __name__ == "__main__":
    unittest.main()
