"""Synthetic journal crash contracts; no firmware, model process or physical USB."""

from __future__ import annotations

import io
import json
import os
import struct
import sys
import tempfile
import unittest
from collections.abc import Callable, Iterator
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from typing import cast
from unittest.mock import patch

from firmware.compatibility import FirmwareIdentity, load_profile, profile_path
from firmware.delta_image import SECTOR_BYTES, DeltaPlan
from firmware.layout import image_layout
from tools import model_deploy
from tools import model_deploy_journal as journal
from tools.usb_updater import ScsiEvent

BINDINGS = {"model": "1" * 64, "updater": "2" * 64, "source": "3" * 64}
SEED = {"source_sha256": "4" * 64, "copied_nand_sha256": "5" * 64}
PROOF = journal.TargetProof(b'{"schema":"synthetic"}', b"synthetic Bootstrap receipt")


def synthetic_plan(base: bytes, target: bytes) -> DeltaPlan:
    # Only compatibility classification is stubbed. Arithmetic and byte
    # identities below and throughout the journal are production code.
    return cast(
        DeltaPlan,
        {
            "base": {"exact_original_image": False, "image_sha256": journal.sha(base)},
            "target": {"exact_original_image": False, "image_sha256": journal.sha(target)},
            "span_sectors": (max(len(base), len(target)) + SECTOR_BYTES - 1) // SECTOR_BYTES,
        },
    )


class Media:
    def __init__(self, job: journal.BoundJob) -> None:
        self.job = job
        self.table = job.table
        self.media = {tag: bytearray(data) for tag, data in job.before.items()}
        self.last_response = b""
        self.log: dict[str, object] = {}
        self.compact = False
        self.delay = 0.0
        self.writes: list[journal.Batch] = []
        self.events: list[tuple[int, int, int, int]] = []
        self.fail_write = -1
        self.cut = 0
        self.status = 0
        self.residue = 0
        self.bad_readback = False
        self.sector_size = SECTOR_BYTES

    def save(self, *, force: bool = False) -> None:
        pass

    def scsi(
        self,
        cdb: bytes,
        length: int = 0,
        data: bytes | None = None,
        timeout: float = 3,
        allow_failure: bool = False,
    ) -> ScsiEvent:
        operation = int.from_bytes(cdb[:2], "big")
        self.last_response = b""
        if operation == 0xC005:
            self.last_response = self.table[:2] if length == 2 else self.table
        elif operation == 0xC012:
            self.last_response = self.sector_size.to_bytes(4, "big")
        elif operation in (0xC013, 0xC123):
            drive = cdb[2]
            start, count = struct.unpack_from(">QI", cdb, 3)
            tag = next(tag for tag, number in self.job.drives.items() if number == drive)
            self.events.append((operation, tag, start, count))
            first, last = start * SECTOR_BYTES, (start + count) * SECTOR_BYTES
            if operation == 0xC013:
                self.last_response = bytes(self.media[tag][first:last])
                if self.bad_readback and self.writes:
                    self.last_response = bytes([self.last_response[0] ^ 1]) + self.last_response[1:]
            else:
                assert data is not None and len(data) == last - first
                self.writes.append(journal.Batch(tag, drive, start, count))
                if len(self.writes) - 1 == self.fail_write:
                    self.media[tag][first : first + self.cut] = data[: self.cut]
                    raise OSError("injected interrupted C123")
                self.media[tag][first:last] = data
        else:
            raise AssertionError(f"Unexpected command {operation:x}")
        return {
            "kind": "synthetic",
            "cdb_hex": cdb.hex(),
            "cbw_hex": "",
            "requested_bytes": length,
            "direction": "in" if data is None else "out",
            "before": {},
            "csw": {"signature": "USBS", "tag": 1, "residue": self.residue, "status": self.status},
        }


def fixture_bytes() -> tuple[bytes, bytes, bytes, dict[int, bytes]]:
    base = bytes((i * 37 + i // 251) % 256 for i in range(11 * SECTOR_BYTES + 137))
    target = bytearray(base)
    for sector in (1, 2, 3, 4, 6, 8):
        for i in range(sector * SECTOR_BYTES, (sector + 1) * SECTOR_BYTES):
            target[i] ^= 0xA7
    span = 12 * SECTOR_BYTES
    before = {
        tag: base + (b"\xff" if tag == 0x50 else bytes([tag])) * (span - len(base))
        for tag in journal.TAGS
    }
    table = (
        struct.pack(">H", 4)
        + b"".join(
            struct.pack(">BBBQ", drive, 1, tag, span + 4 * SECTOR_BYTES)
            for drive, tag in enumerate(journal.TAGS)
        )
        + struct.pack(">BBBQ", 4, 0, 0x0A, 100000)
    )
    return base, bytes(target), table, before


@contextmanager
def fixture() -> Iterator[tuple[Path, journal.Journal, Media, bytes, bytes]]:
    base, target, table, before = fixture_bytes()
    with (
        tempfile.TemporaryDirectory() as temporary,
        patch.object(journal, "plan", synthetic_plan),
        patch.object(journal, "validate_target_proof", return_value=None),
    ):
        path = Path(temporary) / "journal"
        with journal.Directory(path, create=True) as directory:
            record = journal.Journal.create(
                directory, base, target, table, before, BINDINGS, SEED, PROOF
            )
            yield path, record, Media(record.job), base, target


def reload_record(record: journal.Journal, base: bytes, target: bytes) -> journal.Journal:
    return journal.Journal.load(record.directory, base, target, BINDINGS, record.job.digest)


class JournalTests(unittest.TestCase):
    def test_new_job_durable_publication_or_log_failure_resumes_fresh(self) -> None:
        for failure in ("published-start", "forced-log"):
            with self.subTest(failure=failure), fixture() as (path, _, media, base, target):
                with journal.Directory(path.parent / "fresh", create=True) as directory:
                    publish = directory.publish

                    def interrupted_publish(
                        name: str,
                        data: bytes,
                        saved: Callable[[str, bytes], None] = publish,
                        mode: str = failure,
                    ) -> None:
                        saved(name, data)
                        if mode == "published-start" and name == "state-00000000.json":
                            raise OSError("failure after durable start publication")

                    def interrupted_save(*, force: bool = False, mode: str = failure) -> None:
                        if mode == "forced-log" and force:
                            raise OSError("failure saving host progress")

                    with (
                        patch.object(directory, "publish", interrupted_publish),
                        patch.object(media, "save", interrupted_save),
                        redirect_stdout(io.StringIO()),
                        self.assertRaises(OSError),
                    ):
                        journal.create_and_execute(
                            media, directory, base, target, BINDINGS, SEED, PROOF
                        )
                    self.assertEqual(media.writes, [])
                    identity = journal.sha(directory.read("job.json"))
                    if failure == "forced-log":
                        self.assertEqual(media.log["journal_job_sha256"], identity)
                    loaded = journal.Journal.load(directory, base, target, BINDINGS, identity)
                    self.assertEqual(loaded.state.generation, 0)
                    with patch.object(journal, "read_extent", wraps=journal.read_extent) as reads:
                        journal.execute(media, loaded)
                    self.assertEqual(
                        [
                            (call.args[1], call.args[2], call.args[3])
                            for call in reads.call_args_list[:3]
                        ],
                        [(loaded.job.drives[tag], 0, 12) for tag in journal.TAGS],
                    )
                    self.assertTrue(loaded.state.complete)

    def test_new_job_reuses_only_its_own_complete_inventory(self) -> None:
        with fixture() as (path, template, media, base, target):
            with (
                journal.Directory(path.parent / "fresh", create=True) as directory,
                patch.object(journal, "read_extent", wraps=journal.read_extent) as reads,
                patch.object(media, "scsi", wraps=media.scsi) as scsi,
                redirect_stdout(io.StringIO()),
            ):
                record = journal.create_and_execute(
                    media, directory, base, target, BINDINGS, SEED, PROOF
                )
            full_reads = [call.args[1] for call in reads.call_args_list if call.args[2:] == (0, 12)]
            self.assertEqual(
                full_reads,
                [
                    template.job.drives[tag]
                    for tag in (*journal.TAGS, 0x70, 0x60, 0x70, 0x50, 0x70, 0x60)
                ],
            )
            operations = [int.from_bytes(call.args[0][:2], "big") for call in scsi.call_args_list]
            self.assertEqual(operations.count(0xC005), 4)
            self.assertEqual(operations.count(0xC012), 6)
            self.assertTrue(record.state.complete)
            self.assertEqual(media.writes, list(record.job.batches))
            last_write = max(i for i, event in enumerate(media.events) if event[0] == 0xC123)
            for tag in journal.TAGS:
                sectors = {
                    sector
                    for event in media.events[last_write + 1 :]
                    if event[:2] == (0xC013, tag)
                    for sector in range(event[2], event[2] + event[3])
                }
                self.assertEqual(sectors, set(range(12)))
                self.assertEqual(bytes(media.media[tag]), record.job.desired)

            legacy = Media(template.job)
            with (
                journal.Directory(path.parent / "old-sequence", create=True) as directory,
                patch.object(journal, "read_extent", wraps=journal.read_extent) as legacy_reads,
            ):
                table, before = journal.inventory(legacy, len(template.job.desired))
                old_record = journal.Journal.create(
                    directory, base, target, table, before, BINDINGS, SEED, PROOF
                )
                journal.execute(legacy, old_record)
            old_full_reads = [
                call.args[1] for call in legacy_reads.call_args_list if call.args[2:] == (0, 12)
            ]
            self.assertEqual(old_full_reads, list(template.job.drives.values()) + full_reads)
            self.assertEqual(len(old_full_reads) - len(full_reads), 3)

    def test_new_job_rechecks_table_geometry_and_csw_after_publication(self) -> None:
        for change in ("table", "geometry", "csw"):
            with self.subTest(change=change), fixture() as (path, _, media, base, target):
                with journal.Directory(path.parent / "fresh", create=True) as directory:
                    publish = directory.publish

                    def changed_after_publication(
                        name: str,
                        data: bytes,
                        saved: Callable[[str, bytes], None] = publish,
                        mode: str = change,
                    ) -> None:
                        saved(name, data)
                        if name == "state-00000000.json":
                            if mode == "table":
                                media.table = media.table[:-1] + bytes([media.table[-1] ^ 1])
                            elif mode == "geometry":
                                media.sector_size = 512
                            else:
                                media.status = 1

                    progress = io.StringIO()
                    with (
                        patch.object(directory, "publish", changed_after_publication),
                        redirect_stdout(progress),
                        self.assertRaises((ValueError, RuntimeError)),
                    ):
                        journal.create_and_execute(
                            media, directory, base, target, BINDINGS, SEED, PROOF
                        )
                    identity = journal.sha(directory.read("job.json"))
                    self.assertEqual(media.log["journal_job_sha256"], identity)
                    self.assertEqual(
                        json.loads(progress.getvalue())["journal_job_sha256"], identity
                    )
                    self.assertEqual(media.writes, [])
                    self.assertNotIn("preflight_complete_before_writes", media.log)

    def test_new_job_failure_retains_identity_and_resume_reads_all_replicas(self) -> None:
        with fixture() as (path, _, media, base, target):
            with journal.Directory(path.parent / "fresh", create=True) as directory:
                media.fail_write, media.cut = 0, 37
                with redirect_stdout(io.StringIO()), self.assertRaises(OSError):
                    journal.create_and_execute(
                        media, directory, base, target, BINDINGS, SEED, PROOF
                    )
                identity = journal.sha(directory.read("job.json"))
                self.assertEqual(media.log["journal_job_sha256"], identity)
                loaded = journal.Journal.load(directory, base, target, BINDINGS, identity)
                self.assertTrue(loaded.state.pending)
                media.fail_write = -1
                with patch.object(journal, "read_extent", wraps=journal.read_extent) as reads:
                    journal.execute(media, loaded)
                self.assertEqual(
                    [
                        (call.args[1], call.args[2], call.args[3])
                        for call in reads.call_args_list[:3]
                    ],
                    [(loaded.job.drives[tag], 0, 12) for tag in journal.TAGS],
                )
                self.assertTrue(loaded.state.complete)

    def test_new_job_write_invalidates_all_replica_readbacks(self) -> None:
        with fixture() as (path, template, media, base, target):
            scsi = media.scsi
            corrupted = False

            def corrupt_other_drive(
                cdb: bytes,
                length: int = 0,
                data: bytes | None = None,
                timeout: float = 3,
                allow_failure: bool = False,
            ) -> ScsiEvent:
                nonlocal corrupted
                event = scsi(cdb, length, data, timeout, allow_failure)
                if data is not None and cdb[2] == template.job.drives[0x60] and not corrupted:
                    media.media[0x70][19] ^= 1
                    corrupted = True
                return event

            with (
                journal.Directory(path.parent / "fresh", create=True) as directory,
                patch.object(media, "scsi", corrupt_other_drive),
                redirect_stdout(io.StringIO()),
                self.assertRaisesRegex(RuntimeError, "Completed replica changed"),
            ):
                journal.create_and_execute(media, directory, base, target, BINDINGS, SEED, PROOF)
            self.assertTrue(corrupted)
            self.assertTrue(all(batch.tag != 0x50 for batch in media.writes))

    def test_normal_transfer_and_completed_resume(self) -> None:
        with fixture() as (path, record, media, base, target):
            originals = {
                name: (path / name).read_bytes()
                for name in (
                    "base.bin",
                    "target.bin",
                    "before-50.bin",
                    "before-60.bin",
                    "before-70.bin",
                )
            }
            journal.execute(media, record)
            self.assertTrue(record.state.complete)
            self.assertEqual(media.writes, list(record.job.batches))
            self.assertEqual(len(media.log["firmware_transfers"]), 3)  # type: ignore[arg-type]
            self.assertEqual(media.log["logical_table_hex"], record.job.table.hex())
            for tag in journal.TAGS:
                self.assertEqual(bytes(media.media[tag]), record.job.desired)
            self.assertEqual(
                [batch.tag for batch in media.writes],
                sorted([batch.tag for batch in media.writes], reverse=True),
            )
            before_writes = len(media.writes)
            # A resumed controller starts a new session log, not a cached table.
            media.log.clear()
            journal.execute(media, reload_record(record, base, target))
            self.assertEqual(media.log["logical_table_hex"], record.job.table.hex())
            self.assertEqual(len(media.writes), before_writes)
            for name, value in originals.items():
                self.assertEqual((path / name).read_bytes(), value)

    def test_completed_resume_rejects_changed_table_or_target_without_writes(self) -> None:
        for change in ("table", "target"):
            with self.subTest(change=change), fixture() as (_, record, media, base, target):
                journal.execute(media, record)
                media.writes.clear()
                if change == "table":
                    media.table = media.table[:-1] + bytes([media.table[-1] ^ 1])
                else:
                    media.media[0x50][SECTOR_BYTES + 7] ^= 1
                with self.assertRaises(ValueError):
                    journal.execute(media, reload_record(record, base, target))
                self.assertEqual(media.writes, [])

    def test_completed_resume_reads_every_replica_once(self) -> None:
        with fixture() as (_, record, media, base, target):
            journal.execute(media, record)
            media.events.clear()
            with patch.object(journal, "read_extent", wraps=journal.read_extent) as reads:
                journal.execute(media, reload_record(record, base, target))
            self.assertEqual(
                [(call.args[1], call.args[2], call.args[3]) for call in reads.call_args_list],
                [(record.job.drives[tag], 0, 12) for tag in journal.TAGS],
            )
            self.assertTrue(all(event[0] == 0xC013 for event in media.events))

    def test_two_verified_replicas_resume_without_duplicate_full_reads(self) -> None:
        with fixture() as (_, record, media, base, target):
            for batch in record.job.batches:
                if batch.tag == 0x50:
                    break
                record.append("intent")
                journal.repair_pending(media, record.job, batch)
                record.append("verified")
            media.events.clear()
            loaded = reload_record(record, base, target)
            with patch.object(journal, "read_extent", wraps=journal.read_extent) as reads:
                journal.execute(media, loaded)
            full_reads = [call.args[1] for call in reads.call_args_list if call.args[2:] == (0, 12)]
            self.assertEqual(
                full_reads,
                [record.job.drives[tag] for tag in (*journal.TAGS, 0x50, 0x70, 0x60)],
            )
            self.assertTrue(loaded.state.complete)
            last_write = max(i for i, event in enumerate(media.events) if event[0] == 0xC123)
            for tag in journal.TAGS:
                read_sectors = {
                    sector
                    for event in media.events[last_write + 1 :]
                    if event[:2] == (0xC013, tag)
                    for sector in range(event[2], event[2] + event[3])
                }
                self.assertEqual(read_sectors, set(range(12)))

    def test_any_write_invalidates_other_replica_readbacks(self) -> None:
        for writer, victim, failure in (
            (0x60, 0x70, "Completed replica changed before the next replica"),
            (0x50, 0x60, "Final complete target readback failed"),
        ):
            with self.subTest(writer=writer), fixture() as (_, record, media, _, _):
                scsi = media.scsi
                corrupted = False

                def cross_drive_fault(
                    cdb: bytes,
                    length: int = 0,
                    data: bytes | None = None,
                    timeout: float = 3,
                    allow_failure: bool = False,
                    saved_scsi: Callable[..., ScsiEvent] = scsi,
                    writer_drive: int = record.job.drives[writer],
                    victim_tag: int = victim,
                ) -> ScsiEvent:
                    nonlocal corrupted
                    event = saved_scsi(cdb, length, data, timeout, allow_failure)
                    if data is not None and cdb[2] == writer_drive and not corrupted:
                        media.media[victim_tag][19] ^= 1
                        corrupted = True
                    return event

                with (
                    patch.object(media, "scsi", cross_drive_fault),
                    self.assertRaisesRegex(RuntimeError, failure),
                ):
                    journal.execute(media, record)
                self.assertTrue(corrupted)
                self.assertFalse(record.state.complete)
                if writer == 0x60:
                    self.assertTrue(all(batch.tag != 0x50 for batch in media.writes))

    def test_every_batch_interruption_resumes_only_durable_pending(self) -> None:
        with fixture() as (_, template, _, _, _):
            count = len(template.job.batches)
        for index in range(count):
            with self.subTest(batch=index), fixture() as (_, record, media, base, target):
                media.fail_write, media.cut = index, 1013
                with self.assertRaises(OSError):
                    journal.execute(media, record)
                loaded = reload_record(record, base, target)
                self.assertEqual((loaded.state.cursor, loaded.state.pending), (index, True))
                media.fail_write = -1
                media.writes.clear()
                journal.execute(media, loaded)
                self.assertEqual(media.writes, list(loaded.job.batches[index:]))
                self.assertTrue(loaded.state.complete)

    def test_every_byte_boundary_in_a_four_sector_write(self) -> None:
        with fixture() as (_, record, _, _, _):
            record.append("intent")
            batch = record.job.batches[0]
            self.assertEqual(batch.count, 4)
            start, end = batch.start * SECTOR_BYTES, (batch.start + batch.count) * SECTOR_BYTES
            payload = record.job.desired[start:end]
            # Exercise production classification and repair for every possible
            # prefix completion. Durable publication/chain loading is tested
            # separately at every state boundary with real fsync/link files.
            for cut in range(len(payload) + 1):
                media = Media(record.job)
                media.media[batch.tag][start : start + cut] = payload[:cut]
                journal.validate_media(
                    record.job,
                    record.state,
                    {tag: bytes(data) for tag, data in media.media.items()},
                )
                wrote = journal.repair_pending(media, record.job, batch)
                self.assertEqual(wrote, cut != len(payload))
                self.assertEqual(bytes(media.media[batch.tag][start:end]), payload)
                self.assertEqual(media.writes, [batch] if wrote else [])

    def test_outside_pending_verified_future_and_unchanged_bytes_refuse(self) -> None:
        for tag, offset in (
            (0x70, 0),
            (0x70, 7 * SECTOR_BYTES),
            (0x60, SECTOR_BYTES),
            (0x50, 11 * SECTOR_BYTES + 200),
        ):
            with self.subTest(tag=tag, offset=offset), fixture() as (_, record, media, _, _):
                record.append("intent")
                media.media[tag][offset] ^= 1
                with self.assertRaises(ValueError):
                    journal.execute(media, record)
                self.assertEqual(media.writes, [])
        with fixture() as (_, record, media, base, target):
            record.append("intent")
            journal.repair_pending(media, record.job, record.job.batches[0])
            record.append("verified")
            media.writes.clear()
            media.media[0x70][SECTOR_BYTES + 1] ^= 1
            with self.assertRaises(ValueError):
                journal.execute(media, reload_record(record, base, target))
            self.assertEqual(media.writes, [])

    def test_unknown_mixed_image_without_pending_is_not_a_new_base(self) -> None:
        with fixture() as (_, record, media, _, _):
            media.media[0x70][:] = record.job.desired
            with self.assertRaises(ValueError):
                journal.execute(media, record)
            self.assertEqual(media.writes, [])

    def test_pending_already_target_is_verified_without_replay(self) -> None:
        with fixture() as (_, record, media, base, target):
            record.append("intent")
            journal.repair_pending(media, record.job, record.job.batches[0])
            media.writes.clear()
            journal.execute(media, reload_record(record, base, target))
            self.assertEqual(media.writes, list(record.job.batches[1:]))

    def test_fault_after_each_durable_generation_retains_and_resumes(self) -> None:
        with fixture() as (_, template, _, _, _):
            generations = 2 * len(template.job.batches) + 1
        for generation in range(1, generations + 1):
            with (
                self.subTest(generation=generation),
                fixture() as (path, record, media, base, target),
            ):
                publish = record.directory.publish

                def fail_after(
                    name: str,
                    data: bytes,
                    saved_publish: Callable[[str, bytes], None] = publish,
                    saved_generation: int = generation,
                ) -> None:
                    saved_publish(name, data)
                    if name == f"state-{saved_generation:08d}.json":
                        raise OSError("injected post-publication failure")

                with (
                    patch.object(record.directory, "publish", fail_after),
                    self.assertRaises(OSError),
                ):
                    journal.execute(media, record)
                retained = (path / f"state-{generation:08d}.json").read_bytes()
                loaded = reload_record(record, base, target)
                journal.execute(media, loaded)
                self.assertTrue(loaded.state.complete)
                self.assertEqual((path / f"state-{generation:08d}.json").read_bytes(), retained)

    def test_failure_before_intent_sends_no_write(self) -> None:
        with fixture() as (_, record, media, _, _):
            with patch.object(record.directory, "publish", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    journal.execute(media, record)
            self.assertEqual(media.writes, [])
            self.assertFalse(record.state.pending)

    def test_readback_failure_keeps_pending_and_stops_replica_progress(self) -> None:
        with fixture() as (_, record, media, base, target):
            media.bad_readback = True
            with self.assertRaises(RuntimeError):
                journal.execute(media, record)
            loaded = reload_record(record, base, target)
            self.assertEqual((loaded.state.cursor, loaded.state.pending), (0, True))
            self.assertEqual(media.writes, [record.job.batches[0]])
            media.bad_readback = False
            media.writes.clear()
            journal.execute(media, loaded)
            self.assertEqual(media.writes, list(record.job.batches[1:]))

    def test_table_geometry_and_command_failures_are_prewrite(self) -> None:
        for change in ("table", "sector", "status", "residue"):
            with self.subTest(change=change), fixture() as (_, record, media, _, _):
                if change == "table":
                    media.table = media.table[:-1] + bytes([media.table[-1] ^ 1])
                elif change == "sector":
                    media.sector_size = 512
                elif change == "status":
                    media.status = 1
                else:
                    media.residue = 1
                with self.assertRaises((RuntimeError, ValueError)):
                    journal.execute(media, record)
                self.assertEqual(media.writes, [])

    def test_record_chain_rejects_tampering_gaps_and_derived_batch_changes(self) -> None:
        for change in ("previous", "batch", "cursor", "gap", "action", "extra", "bool"):
            with self.subTest(change=change), fixture() as (path, record, _, base, target):
                record.append("intent")
                name = path / "state-00000001.json"
                value = json.loads(name.read_bytes())
                if change == "gap":
                    name.rename(path / "state-00000002.json")
                elif change == "extra":
                    (path / "unknown.json").write_bytes(b"{}")
                else:
                    if change == "previous":
                        value["previous_sha256"] = "f" * 64
                    elif change == "batch":
                        value["batch"]["start"] += 1
                    elif change == "cursor":
                        value["cursor"] += 1
                    elif change == "bool":
                        value["pending"] = 1
                    else:
                        value["action"] = "verified"
                    name.write_bytes(journal.canonical(value))
                with self.assertRaises(ValueError):
                    reload_record(record, base, target)

    def test_changed_job_artifact_binding_and_resume_identity_refuse(self) -> None:
        for change in (
            "base",
            "target",
            "before",
            "proof",
            "bootstrap-proof",
            "job",
            "source",
            "identity",
        ):
            with self.subTest(change=change), fixture() as (path, record, _, base, target):
                bindings = dict(BINDINGS)
                expected = record.job.digest
                if change in ("base", "target", "before", "proof", "bootstrap-proof"):
                    name = {
                        "base": "base.bin",
                        "target": "target.bin",
                        "before": "before-50.bin",
                        "proof": "target-image-receipt.json",
                        "bootstrap-proof": "target-bootstrap-receipt.json",
                    }[change]
                    original = (path / name).read_bytes()
                    (path / name).write_bytes(bytes([original[0] ^ 1]) + original[1:])
                elif change == "job":
                    value = json.loads((path / "job.json").read_bytes())
                    value["batches"][0]["count"] = 3
                    altered = journal.canonical(value)
                    (path / "job.json").write_bytes(altered)
                    expected = journal.sha(
                        altered
                    )  # Even a new caller anchor cannot change arithmetic.
                elif change == "source":
                    bindings["source"] = "6" * 64
                else:
                    expected = "f" * 64
                with self.assertRaises(ValueError):
                    journal.Journal.load(record.directory, base, target, bindings, expected)

    def test_exact_stock_target_is_refused_before_publication(self) -> None:
        with fixture() as (path, record, _, base, target):
            proposed = synthetic_plan(base, target)
            proposed["target"]["exact_original_image"] = True
            with (
                patch.object(journal, "plan", return_value=proposed),
                self.assertRaises(ValueError),
            ):
                journal.bind_job(
                    base, target, record.job.table, record.job.before, BINDINGS, SEED, PROOF
                )
            self.assertEqual(len(list(path.glob("state-*.json"))), 1)

    def test_no_generation_overwrite_and_real_exclusive_lock(self) -> None:
        with fixture() as (path, record, _, _, _):
            original = (path / "state-00000000.json").read_bytes()
            with self.assertRaises(FileExistsError):
                record.directory.publish("state-00000000.json", b"replacement")
            self.assertEqual((path / "state-00000000.json").read_bytes(), original)
            with self.assertRaises(BlockingIOError):
                journal.Directory(path, create=False)
            with self.assertRaises(FileExistsError):
                journal.Directory(path, create=True)

    def test_symlinks_and_public_directory_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "real").mkdir()
            (root / "link").symlink_to(root / "real", target_is_directory=True)
            with self.assertRaises(OSError):
                journal.Directory(root / "link" / "new", create=True)
            with self.assertRaises(ValueError):
                journal.Directory(root / "real", create=False)
        for filename in (".lock", "job.json", "before-50.bin", "state-00000000.json"):
            with self.subTest(filename=filename), fixture() as (path, record, _, base, target):
                record.directory.close()
                original = path / filename
                moved = path.parent / "outside"
                original.rename(moved)
                original.symlink_to(moved)
                with self.assertRaises(OSError):
                    with journal.Directory(path, create=False) as directory:
                        journal.Journal.load(directory, base, target, BINDINGS, record.job.digest)

    def test_fsync_failures_never_send_write_without_published_intent(self) -> None:
        for fail_at in range(1, 4):
            with self.subTest(fail_at=fail_at), fixture() as (path, record, media, base, target):
                real_fsync = os.fsync
                calls = 0

                def failing_fsync(
                    fd: int,
                    saved_fail: int = fail_at,
                    saved_fsync: Callable[[int], None] = real_fsync,
                ) -> None:
                    nonlocal calls
                    calls += 1
                    if calls == saved_fail:
                        raise OSError("injected fsync failure")
                    saved_fsync(fd)

                with (
                    patch("tools.model_deploy_journal.os.fsync", failing_fsync),
                    self.assertRaises(OSError),
                ):
                    journal.execute(media, record)
                self.assertEqual(media.writes, [])
                loaded = reload_record(record, base, target)
                self.assertEqual(loaded.state.pending, fail_at != 1)
                journal.execute(media, loaded)
                self.assertTrue(loaded.state.complete)
                self.assertTrue((path / "state-00000000.json").exists())

    def test_verified_and_terminal_fsync_failures_preserve_safe_resume(self) -> None:
        with fixture() as (_, template, _, _, _):
            terminal_start = 6 * len(template.job.batches)
        for fail_at in (4, 5, 6, terminal_start + 1, terminal_start + 2, terminal_start + 3):
            with self.subTest(fail_at=fail_at), fixture() as (_, record, media, base, target):
                original_fsync = os.fsync
                calls = 0

                def fail_fsync(
                    fd: int,
                    saved_fail: int = fail_at,
                    saved_fsync: Callable[[int], None] = original_fsync,
                ) -> None:
                    nonlocal calls
                    calls += 1
                    if calls == saved_fail:
                        raise OSError("injected verified/terminal fsync failure")
                    saved_fsync(fd)

                with (
                    patch("tools.model_deploy_journal.os.fsync", fail_fsync),
                    self.assertRaises(OSError),
                ):
                    journal.execute(media, record)
                loaded = reload_record(record, base, target)
                media.writes.clear()
                journal.execute(media, loaded)
                self.assertTrue(loaded.state.complete)
                expected = [] if fail_at > terminal_start else list(record.job.batches[1:])
                self.assertEqual(media.writes, expected)

    def test_unpublished_temporary_intent_never_authorizes_mixed_bytes(self) -> None:
        with fixture() as (path, record, media, base, target):
            with (
                patch("tools.model_deploy_journal.os.fsync", side_effect=OSError("before link")),
                self.assertRaises(OSError),
            ):
                record.append("intent")
            self.assertTrue(list(path.glob(".tmp-*")))
            loaded = reload_record(record, base, target)
            self.assertFalse(loaded.state.pending)
            start = loaded.job.batches[0].start * SECTOR_BYTES
            media.media[0x70][start : start + 31] = loaded.job.desired[start : start + 31]
            with self.assertRaises(ValueError):
                journal.execute(media, loaded)
            self.assertEqual(media.writes, [])

    def test_arbitrary_pending_bytes_are_repaired_without_touching_other_sectors(self) -> None:
        with fixture() as (_, record, media, _, _):
            record.append("intent")
            batch = record.job.batches[0]
            start, end = batch.start * SECTOR_BYTES, (batch.start + batch.count) * SECTOR_BYTES
            media.media[batch.tag][start:end] = bytes(
                (i * 71 + 19) % 256 for i in range(end - start)
            )
            before = bytes(media.media[batch.tag])
            journal.validate_media(
                record.job, record.state, {tag: bytes(data) for tag, data in media.media.items()}
            )
            self.assertTrue(journal.repair_pending(media, record.job, batch))
            self.assertEqual(media.writes, [batch])
            self.assertEqual(bytes(media.media[batch.tag][:start]), before[:start])
            self.assertEqual(bytes(media.media[batch.tag][end:]), before[end:])

    def test_published_record_is_reopened_before_write(self) -> None:
        with fixture() as (_, record, media, _, _):
            read = record.directory.read

            def changed_read(name: str) -> bytes:
                data = read(name)
                return data + b" " if name == "state-00000001.json" else data

            with (
                patch.object(record.directory, "read", changed_read),
                self.assertRaises(ValueError),
            ):
                journal.execute(media, record)
            self.assertEqual(media.writes, [])
            self.assertFalse(record.state.pending)

    def test_write_status_and_short_response_leave_pending(self) -> None:
        for fault in ("status", "residue", "short", "read-residue"):
            with self.subTest(fault=fault), fixture() as (_, record, media, base, target):
                scsi = media.scsi

                def fail_command(
                    cdb: bytes,
                    length: int = 0,
                    data: bytes | None = None,
                    timeout: float = 3,
                    allow_failure: bool = False,
                    saved: Callable[..., ScsiEvent] = scsi,
                    saved_fault: str = fault,
                ) -> ScsiEvent:
                    event = saved(cdb, length, data, timeout, allow_failure)
                    if data is not None and saved_fault in ("status", "residue"):
                        event["csw"][saved_fault] = 1  # type: ignore[literal-required]
                    if data is None and media.writes:
                        if saved_fault == "short":
                            media.last_response = media.last_response[:-1]
                        elif saved_fault == "read-residue":
                            event["csw"]["residue"] = 1
                    return event

                with patch.object(media, "scsi", fail_command), self.assertRaises(RuntimeError):
                    journal.execute(media, record)
                loaded = reload_record(record, base, target)
                self.assertEqual((loaded.state.cursor, loaded.state.pending), (0, True))
                self.assertEqual(media.writes, [record.job.batches[0]])

    def test_no_change_job_requires_started_state_and_all_full_reads(self) -> None:
        base, _, table, _ = fixture_bytes()
        before = {tag: base.ljust(12 * SECTOR_BYTES, b"\xff") for tag in journal.TAGS}
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch.object(journal, "plan", synthetic_plan),
            patch.object(journal, "validate_target_proof", return_value=None),
        ):
            with journal.Directory(Path(temporary) / "journal", create=True) as directory:
                record = journal.Journal.create(
                    directory, base, base, table, before, BINDINGS, SEED, PROOF
                )
                self.assertEqual(record.job.batches, ())
                blank = journal.Journal(directory, record.job)
                with self.assertRaises(ValueError):
                    blank.transition("complete")
                media = Media(record.job)
                journal.execute(media, record)
                self.assertTrue(record.state.complete)
                self.assertEqual(media.writes, [])
                self.assertEqual(reload_record(record, base, base).state, record.state)

    def test_cli_requires_explicit_resume_identity_and_refuses_stock(self) -> None:
        for flags in (
            ["--journal-resume", "journal"],
            ["--journal-sha256", "f" * 64],
            ["--journal-create", "journal", "--journal-sha256", "f" * 64],
        ):
            with (
                self.subTest(flags=flags),
                patch.object(
                    sys,
                    "argv",
                    [
                        "model_deploy",
                        "--base",
                        "absent",
                        "--target",
                        "absent",
                        "--updater",
                        "absent",
                        "--binary",
                        "absent",
                        "--seed",
                        "absent",
                        "--out",
                        "absent",
                        *flags,
                    ],
                ),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                model_deploy.main()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base, target, _, _ = fixture_bytes()
            (root / "base").write_bytes(base)
            (root / "target").write_bytes(target)
            proposed = synthetic_plan(base, target)
            proposed["target"]["exact_original_image"] = True
            argv = [
                "model_deploy",
                "--base",
                str(root / "base"),
                "--target",
                str(root / "target"),
                "--updater",
                "absent",
                "--binary",
                "absent",
                "--seed",
                "absent",
                "--out",
                str(root / "out"),
                "--journal-create",
                str(root / "journal"),
            ]
            with (
                patch.object(sys, "argv", argv),
                patch.object(model_deploy, "plan", return_value=proposed),
                patch.object(model_deploy, "install") as install,
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                model_deploy.main()
            install.assert_not_called()
            self.assertFalse((root / "journal").exists())

    def test_missing_initial_generation_refuses_before_any_write(self) -> None:
        for leave_later in (False, True):
            with (
                self.subTest(leave_later=leave_later),
                fixture() as (path, record, media, base, target),
            ):
                if leave_later:
                    record.append("intent")
                (path / "state-00000000.json").unlink()
                with self.assertRaises(ValueError):
                    loaded = reload_record(record, base, target)
                    journal.execute(media, loaded)
                self.assertEqual(media.writes, [])

    def test_failure_after_tag_verified_requires_exact_target_before_next_tag(self) -> None:
        for corrupt in (False, True):
            with self.subTest(corrupt=corrupt), fixture() as (_, record, media, base, target):
                first_tag_count = sum(batch.tag == 0x70 for batch in record.job.batches)
                append = record.append

                def interrupt_verified(
                    action: str,
                    saved_append: Callable[[str], None] = append,
                    saved_record: journal.Journal = record,
                    saved_count: int = first_tag_count,
                ) -> None:
                    saved_append(action)
                    if saved_record.state.cursor == saved_count and not saved_record.state.pending:
                        raise OSError("after verified, before whole-tag readback")

                with patch.object(record, "append", interrupt_verified), self.assertRaises(OSError):
                    journal.execute(media, record)
                media.writes.clear()
                if corrupt:
                    media.media[0x70][SECTOR_BYTES + 19] ^= 1
                loaded = reload_record(record, base, target)
                if corrupt:
                    with self.assertRaises(ValueError):
                        journal.execute(media, loaded)
                    self.assertEqual(media.writes, [])
                else:
                    journal.execute(media, loaded)
                    self.assertEqual(media.writes, list(record.job.batches[first_tag_count:]))

    def test_complete_replica_readback_happens_before_next_tag(self) -> None:
        with fixture() as (_, record, media, _, _):
            journal.execute(media, record)
            for tag in (0x60, 0x50):
                first_write = next(
                    i
                    for i, event in enumerate(media.events)
                    if event[0] == 0xC123 and event[1] == tag
                )
                prior_tag = tag + 0x10
                prior_write = max(
                    i
                    for i, event in enumerate(media.events[:first_write])
                    if event[0] == 0xC123 and event[1] == prior_tag
                )
                read_sectors = {
                    sector
                    for event in media.events[prior_write + 1 : first_write]
                    if event[:2] == (0xC013, prior_tag)
                    for sector in range(event[2], event[2] + event[3])
                }
                self.assertEqual(read_sectors, set(range(12)))


def proof_fixture(
    revision: int = 19148,
) -> tuple[bytes, FirmwareIdentity, journal.TargetProof, dict[str, bytes]]:
    target = b"synthetic SB target, not an executable firmware image"
    profile = load_profile(revision)
    binding = image_layout(revision)
    identity = cast(
        FirmwareIdentity,
        {
            "revision": revision,
            "exact_original_image": False,
            "profile_sha256": journal.sha(profile_path(revision).read_bytes()),
            "verified_integration_variants": [
                {
                    "role": item["role"],
                    "virtual_address": item["virtual_address"],
                    "bytes": len(bytes.fromhex(item["after_hex"])),
                    "variant": "aspex",
                }
                for item in profile["integration_patches"]
            ],
        },
    )
    addon = bytes((i * 13 + 41) % 256 for i in range(256))
    hvmi = bytearray(binding.addon_address - binding.hvmi_base) + bytearray(addon)
    entries = {
        "aspex_identifier_entry": binding.addon_address,
        "aspex_rebind_entry": binding.addon_address + 32,
    }
    for name, va, prefix in (
        ("aspex_identifier_entry", binding.identifier_entry, bytes.fromhex("004b1847")),
        ("aspex_rebind_entry", binding.rebind_entry, bytes.fromhex("014b1847c046")),
    ):
        veneer = prefix + struct.pack("<I", entries[name])
        hvmi[va - binding.hvmi_base : va - binding.hvmi_base + len(veneer)] = veneer
    sources = {
        relative: journal.sha((journal.ROOT / relative).read_bytes())
        for relative in (
            "bootstrap/build.py",
            "bootstrap/src/gateway.c",
            "bootstrap/src/runtime.c",
            "bootstrap/src/startup.S",
            "integration/entry.S",
            "integration/layout.ld",
            "catalog/tools/build_hooks.py",
        )
    }
    bootstrap = journal.canonical(
        {
            "schema": "aspex.bootstrap.build.v1",
            "stock_revision": revision,
            "compatibility_profile_sha256": identity["profile_sha256"],
            "runtime_linked": False,
            "applications_linked": [],
            "original_firmware_sha256": profile["original_sb_sha256"],
            "sources": sources,
            "binary_bytes": len(addon),
            "binary_sha256": journal.sha(addon),
            "entry_points": entries,
        }
    )
    image: dict[str, object] = {
        "schema": "aspex.runtime.stock-image.v1",
        "stock_revision": revision,
        "status": "built-and-verified",
        "candidate_sha256": journal.sha(target),
        "original_sha256": profile["original_sb_sha256"],
        "build_receipt_sha256": journal.sha(bootstrap),
        "candidate_compatibility": identity,
        "compatibility_profile_sha256": identity["profile_sha256"],
        "appended_va": binding.addon_address,
        "addon_end": binding.addon_address + len(addon),
        "addon_bytes": len(addon),
        "addon_sha256": journal.sha(addon),
    }
    for field, relative in (
        ("builder_sha256", "firmware/build_image.py"),
        ("gate_sha256", "firmware/sb_gate.py"),
        ("host_load_resolver_sha256", "firmware/host_load.py"),
        ("compatibility_checker_sha256", "firmware/compatibility.py"),
    ):
        image[field] = journal.sha((journal.ROOT / relative).read_bytes())
    return (
        target,
        identity,
        journal.TargetProof(journal.canonical(image), bootstrap),
        {"hvmi": bytes(hvmi)},
    )


class TargetProofTests(unittest.TestCase):
    def test_wrong_revision_or_profile_is_rejected_before_image_use(self) -> None:
        for revision in (17818, 19148):
            for field in ("image", "bootstrap", "profile"):
                target, identity, proof, sections = proof_fixture(revision)
                image = json.loads(proof.image_receipt)
                bootstrap = json.loads(proof.bootstrap_receipt)
                other = 17818 if revision == 19148 else 19148
                if field == "image":
                    image["stock_revision"] = other
                elif field == "bootstrap":
                    bootstrap["stock_revision"] = other
                    image["build_receipt_sha256"] = journal.sha(journal.canonical(bootstrap))
                else:
                    identity["profile_sha256"] = "a" * 64
                forged = journal.TargetProof(journal.canonical(image), journal.canonical(bootstrap))
                with (
                    self.subTest(revision=revision, field=field),
                    patch("firmware.sb_gate.inspect", return_value=sections),
                    self.assertRaises(ValueError),
                ):
                    journal.validate_target_proof(target, identity, forged)

    def test_recognized_receipts_match_actual_append_and_both_veneers(self) -> None:
        for revision in (17818, 19148):
            target, identity, proof, sections = proof_fixture(revision)
            with (
                self.subTest(revision=revision),
                patch("firmware.sb_gate.inspect", return_value=sections),
            ):
                journal.validate_target_proof(target, identity, proof)

    def test_stock_original_variant_unknown_family_and_mismatched_bytes_refuse(self) -> None:
        for change in (
            "stock",
            "variant",
            "missing-variant",
            "family",
            "runtime",
            "source",
            "builder",
            "receipt-link",
            "target-hash",
            "addon",
            "entry",
            "veneer",
            "range",
            "missing-source",
        ):
            with self.subTest(change=change):
                target, identity, proof, sections = proof_fixture()
                image = json.loads(proof.image_receipt)
                bootstrap = json.loads(proof.bootstrap_receipt)
                if change == "stock":
                    identity["exact_original_image"] = True
                elif change == "variant":
                    identity["verified_integration_variants"][0]["variant"] = "original"
                elif change == "missing-variant":
                    identity["verified_integration_variants"].pop()
                elif change == "family":
                    bootstrap["schema"] = "aspex.finalizer.diagnostic.v1"
                elif change == "runtime":
                    bootstrap["runtime_linked"] = True
                elif change == "source":
                    bootstrap["sources"]["bootstrap/src/runtime.c"] = "f" * 64
                elif change == "builder":
                    image["builder_sha256"] = "f" * 64
                elif change == "target-hash":
                    image["candidate_sha256"] = "f" * 64
                elif change == "addon":
                    sections["hvmi"] = sections["hvmi"][:-1] + bytes([sections["hvmi"][-1] ^ 1])
                elif change == "entry":
                    bootstrap["entry_points"]["aspex_identifier_entry"] += 4
                elif change == "range":
                    bootstrap["entry_points"]["aspex_identifier_entry"] = journal.BOOTSTRAP_VA - 4
                elif change == "veneer":
                    data = bytearray(sections["hvmi"])
                    data[0x12F446 - journal.HVMI_BASE] ^= 1
                    sections["hvmi"] = bytes(data)
                elif change == "missing-source":
                    bootstrap["sources"].pop("catalog/tools/build_hooks.py")
                raw_bootstrap = journal.canonical(bootstrap)
                image["build_receipt_sha256"] = journal.sha(raw_bootstrap)
                if change == "receipt-link":
                    image["build_receipt_sha256"] = "f" * 64
                changed = journal.TargetProof(journal.canonical(image), raw_bootstrap)
                with (
                    patch("firmware.sb_gate.inspect", return_value=sections),
                    self.assertRaises(ValueError),
                ):
                    journal.validate_target_proof(target, identity, changed)


if __name__ == "__main__":
    unittest.main()
