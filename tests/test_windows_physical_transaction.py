"""Real journal/intent engines with only the native media boundary replaced."""

from __future__ import annotations

import ctypes
import struct
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

from tests.test_model_deploy_journal import PROOF, Media, fixture_bytes, synthetic_plan
from tools import model_deploy_journal as j
from tools.usb_journal import EventJournal
from tools.windows_deploy import Host, restoration_guard
from tools.windows_deploy_admission import Admission
from tools.windows_transaction_directory import WindowsDirectory
from tools.windows_updater import Endpoint, PassThrough
from tools.windows_updater_transaction import IntentGuard, WriteIntent, write_packet, write_response

ENDPOINT = Endpoint(r"\\?\disk#vid_066f&pid_37ff#fixture", "a" * 64, "b" * 64)
BINDINGS = {
    "device_instance_sha256": ENDPOINT.instance_sha256,
    "physical_port_sha256": ENDPOINT.port_sha256,
    "storage_identity_sha256": j.sha(b"storage"),
    "backup_receipt_sha256": "c" * 64,
    "backup_raw_sha256": "d" * 64,
    "physical_profile_sha256": "e" * 64,
    "transport_source_sha256": "f" * 64,
}
BACKUP = {"raw_sha256": "d" * 64, "receipt_sha256": "c" * 64}


@contextmanager
def fixture() -> Iterator[tuple[j.Journal, Media, bytes, bytes, Path]]:
    base, target, table, before = fixture_bytes()
    with (
        tempfile.TemporaryDirectory() as temporary,
        patch.object(j, "plan", synthetic_plan),
        patch.object(j, "validate_target_proof", return_value=None),
    ):
        path = Path(temporary)
        directory_type = WindowsDirectory if sys.platform == "win32" else j.Directory
        with directory_type(path / "journal", create=True) as directory:
            record = j.Journal.create(
                directory, base, target, table, before, BINDINGS, BACKUP, PROOF, context="windows"
            )
            yield record, Media(record.job), base, target, path


class NativeBoundary:
    def __init__(self, record: j.Journal, media: Media) -> None:
        self.record, self.media = record, media
        self.guard = IntentGuard(
            record.job,
            record.state,
            record.directory.read(f"state-{record.state.generation:08d}.json"),
        )
        self.generation = record.state.generation
        self.closed = False
        self.actual_identity = b"storage"

    def endpoints(self) -> tuple[Endpoint, ...]:
        return (ENDPOINT,)

    def open(self, endpoint: Endpoint) -> int:
        assert endpoint == ENDPOINT
        return 1

    def identity(self, handle: int) -> bytes:
        assert handle == 1 and not self.closed
        return self.actual_identity

    def read(self, handle: int, cdb: bytes, length: int) -> bytes:
        assert handle == 1 and cdb[:2] in (b"\xc0\x05", b"\xc0\x12", b"\xc0\x13")
        self.media.scsi(cdb, length)
        return self.media.last_response

    def synchronize(self, handle: int) -> None:
        for generation in range(self.generation + 1, self.record.state.generation + 1):
            raw = self.record.directory.read(f"state-{generation:08d}.json")
            self.guard.advance(raw, lambda cdb, count: self.read(handle, cdb, count))
            self.generation = generation

    def write_current(self, handle: int) -> None:
        self.synchronize(handle)
        intent = WriteIntent.current(self.record)
        selected = self.guard.request(bytes.fromhex(j.sha(intent.record)))
        assert intent == selected
        self.media.scsi(intent.cdb(), len(intent.payload), intent.payload)

    def close(self, handle: int) -> None:
        assert handle == 1
        self.closed = True


class PhysicalTransactionTests(unittest.TestCase):
    def test_stock_restore_requires_bound_retained_user_archive_before_transport(self) -> None:
        fields = (
            "terminal_evidence_sha256",
            "terminal_admission_sha256",
            "terminal_usb_receipt_sha256",
            "user_archive_receipt_sha256",
            "predeployment_review_sha256",
        )
        bindings = dict.fromkeys(fields, "a" * 64)
        restored: dict[str, object] = dict(bindings)
        restored["span_bytes"] = 16384
        backup, archive = Mock(), Mock()
        with self.assertRaisesRegex(ValueError, "retained complete"):
            restoration_guard(backup, None, restored, bindings)
        without_review = {
            key: value for key, value in restored.items() if key != "predeployment_review_sha256"
        }
        with self.assertRaisesRegex(ValueError, "independently selected predeployment review"):
            restoration_guard(backup, archive, without_review, bindings, expected_span_bytes=16384)
        with self.assertRaisesRegex(ValueError, "independent physical admission"):
            restoration_guard(
                backup,
                archive,
                restored,
                {**bindings, "predeployment_review_sha256": "b" * 64},
                expected_span_bytes=16384,
            )
        archive.verify.return_value = {"receipt_sha256": "b" * 64}
        with self.assertRaisesRegex(ValueError, "retained user archive"):
            restoration_guard(backup, archive, restored, bindings, expected_span_bytes=16384)
        archive.verify.return_value = {"receipt_sha256": "a" * 64}
        for shorter in (None, 8192):
            with self.assertRaisesRegex(ValueError, "complete independently verified span"):
                restoration_guard(backup, archive, restored, bindings, expected_span_bytes=shorter)
        guard = restoration_guard(backup, archive, restored, bindings, expected_span_bytes=16384)
        archive.check.side_effect = OSError("Archive identity changed")
        with fixture() as (record, media, _, _, path):
            api = NativeBoundary(record, media)
            (path / "trace").mkdir()
            with self.assertRaisesRegex(OSError, "Archive identity changed"):
                Host(ENDPOINT, api, BINDINGS, guard, EventJournal(path / "trace"), record, api)
            self.assertFalse(media.writes)
            self.assertFalse(media.events)
        backup.check.assert_called()

    def test_finalizer_archive_guard_precedes_transport_and_remains_live(self) -> None:
        finalizer = {
            "finalizer_admission_sha256": "a" * 64,
            "user_archive_receipt_sha256": "b" * 64,
        }
        bindings = {**finalizer, "predeployment_review_sha256": "c" * 64}
        backup, archive = Mock(), Mock()
        with self.assertRaisesRegex(ValueError, "retained complete"):
            restoration_guard(backup, None, None, bindings, finalizer=finalizer)
        with self.assertRaisesRegex(ValueError, "independent physical bindings"):
            restoration_guard(
                backup,
                archive,
                None,
                {**bindings, "user_archive_receipt_sha256": "d" * 64},
                finalizer=finalizer,
            )
        archive.verify.return_value = {"receipt_sha256": "b" * 64}
        guard = restoration_guard(backup, archive, None, bindings, finalizer=finalizer)
        archive.verify.assert_called_once_with("b" * 64)
        with fixture() as (record, media, _, _, path):
            api = NativeBoundary(record, media)
            (path / "trace").mkdir()
            host = Host(ENDPOINT, api, BINDINGS, guard, EventJournal(path / "trace"), record, api)
            archive.check.side_effect = OSError("Cleanup archive changed")
            with self.assertRaisesRegex(OSError, "Cleanup archive changed"):
                host.scsi(bytes.fromhex("c005") + bytes(14), 2)
            self.assertFalse(media.events)
            self.assertFalse(media.writes)
            host.close()
        backup.check.assert_called()

    def host(self, record: j.Journal, media: Media, path: Path) -> tuple[Host, NativeBoundary]:
        api = NativeBoundary(record, media)
        (path / "trace").mkdir()
        host = Host(
            ENDPOINT, api, BINDINGS, lambda: None, EventJournal(path / "trace"), record, api
        )
        return host, api

    def test_native_completions_full_three_copies_and_explicit_context(self) -> None:
        with fixture() as (record, media, base, target, path):
            self.assertIn(b'"physical_device_write":true', record.job.data)
            self.assertIn(b'"initial_backup":', record.job.data)
            self.assertNotIn(b'"initial_seed":', record.job.data)
            host, api = self.host(record, media, path)
            try:
                j.execute(host, record)
                host.finish()
            finally:
                host.close()
            self.assertTrue(api.closed)
            self.assertTrue(record.state.complete)
            self.assertTrue(api.guard.journal.state.complete)
            self.assertEqual(media.writes, list(record.job.batches))
            for tag in j.TAGS:
                self.assertEqual(bytes(media.media[tag]), record.job.desired)
            with self.assertRaises((TypeError, ValueError)):
                j.Journal.load(record.directory, base, target, BINDINGS, record.job.digest)

    def test_torn_pending_write_is_retained_then_new_owner_reads_and_repairs(self) -> None:
        with fixture() as (record, media, base, target, path):
            media.fail_write, media.cut = 0, 117
            host, _ = self.host(record, media, path)
            with self.assertRaises(OSError):
                j.execute(host, record)
            host.close()
            self.assertTrue(record.state.pending)
            pending = record.directory.read(f"state-{record.state.generation:08d}.json")
            self.assertEqual(j.sha(pending), record.state.digest)
            loaded = j.Journal.load(
                record.directory, base, target, BINDINGS, record.job.digest, context="windows"
            )
            media.fail_write = -1
            api = NativeBoundary(loaded, media)
            (path / "resume").mkdir()
            host = Host(
                ENDPOINT, api, BINDINGS, lambda: None, EventJournal(path / "resume"), loaded, api
            )
            try:
                j.execute(host, loaded)
                host.finish()
            finally:
                host.close()
            self.assertTrue(loaded.state.complete)
            self.assertEqual(len(media.writes), len(loaded.job.batches) + 1)

    def test_duplicate_native_attempt_and_false_verified_transition_reject(self) -> None:
        with fixture() as (record, _, _, _, _):
            guard = IntentGuard(
                record.job, record.state, record.directory.read("state-00000000.json")
            )
            record.append("intent")
            raw = record.directory.read("state-00000001.json")
            guard.advance(raw, lambda cdb, size: bytes(size))
            intent = guard.request(bytes.fromhex(j.sha(raw)))
            self.assertEqual(intent, WriteIntent.current(record))
            with self.assertRaisesRegex(ValueError, "One native attempt"):
                guard.request(bytes.fromhex(j.sha(raw)))
            verified, _ = record.transition("verified")
            with self.assertRaisesRegex(OSError, "readback differs"):
                guard.advance(verified, lambda cdb, size: bytes(size))
            self.assertTrue(guard.journal.state.pending)
            self.assertEqual(guard.journal.state.cursor, 0)

    def test_record_replacement_and_foreign_target_cannot_form_write(self) -> None:
        with fixture() as (record, _, _, _, _):
            record.append("intent")
            with patch.object(record.directory, "read", return_value=b"changed"):
                with self.assertRaisesRegex(ValueError, "record changed"):
                    WriteIntent.current(record)
            intent = WriteIntent.current(record)
            altered = WriteIntent(
                intent.job_sha256,
                intent.generation,
                intent.record,
                intent.batch,
                b"x" * len(intent.payload),
            )
            with self.assertRaisesRegex(ValueError, "target bytes"):
                altered.validate(record.job)

    def test_packet_is_derived_c123_and_short_sense_or_header_mutation_reject(self) -> None:
        with fixture() as (record, _, _, _, _):
            record.append("intent")
            intent = WriteIntent.current(record)
            address = struct.pack("<IBBBB", 8, 2, 3, 4, 0)
            for defect in ("none", "short", "sense", "cdb"):
                buffer = write_packet(intent, record.job, address)
                request = buffer.raw
                header = PassThrough.from_buffer(buffer)
                self.assertEqual(bytes(header.cdb), intent.cdb())
                self.assertEqual(header.direction, 0)
                self.assertEqual(
                    buffer.raw[header.data_offset : header.data_offset + header.transfer],
                    intent.payload,
                )
                returned = len(buffer)
                if defect == "short":
                    header.transfer -= 1
                if defect == "sense":
                    ctypes.memset(ctypes.addressof(buffer) + header.sense_offset, 1, 1)
                if defect == "cdb":
                    header.cdb[2] ^= 1
                if defect == "none":
                    # DATA_OUT returns no payload echo guarantee.
                    ctypes.memset(ctypes.addressof(buffer) + header.data_offset, 0, header.transfer)
                    write_response(buffer, request, returned)
                else:
                    with self.subTest(defect=defect), self.assertRaises(OSError):
                        write_response(buffer, request, returned)

    def test_same_handle_identity_change_prevents_first_write(self) -> None:
        with fixture() as (record, media, _, _, path):
            host, api = self.host(record, media, path)
            api.actual_identity = b"other"
            with self.assertRaises(OSError):
                j.execute(host, record)
            host.close()
            self.assertEqual(media.writes, [])
            self.assertFalse(record.state.pending)

    def test_bad_independent_admission_rejects_before_native_factory(self) -> None:
        with self.assertRaisesRegex(ValueError, "independently selected"):
            Admission(b"{}", "1" * 64).inspect(ENDPOINT, BINDINGS)
