"""Lossless semantic reconstruction and rejection of stale stop references."""

import copy
import unittest

from finalizer.event_codec import PRECEDING, REFERENCE, Decoder, Encoder


class EventReferences(unittest.TestCase):
    def fixture(self) -> list[dict[str, object]]:
        registers = {f"r{i}": i * 4 for i in range(16)} | {"cpsr": 0x13}
        return [
            {
                "kind": "stop",
                "wire_seq": 38,
                "registers": registers,
                "thread": 123,
                "allocation_count": 4,
            },
            {
                "kind": "original_io_point",
                "wire_seq": 44,
                "name": "io_fs_give",
                "registers": registers,
                "thread": 123,
                "mutexes": {"raw": "private original bytes"},
            },
            {
                "kind": "original_io_return",
                "wire_seq": 46,
                "registers": registers,
                "thread": 123,
                "entry_wire_seq": 9,
            },
            {
                "kind": "unowned_original_call",
                "wire_seq": 48,
                "name": "read_original",
                "registers": registers,
                "thread": 123,
            },
            {
                "kind": "single_step",
                "wire_seq": 54,
                "address": 60,
                "response": "T05",
                "after_pc": 62,
            },
        ]

    def test_every_event_field_and_wire_sequence_roundtrips_without_source_mutation(self) -> None:
        rows = self.fixture()
        original = copy.deepcopy(rows)
        encoder = Encoder()
        encoded = [item for row in rows for item in encoder.push(row)] + encoder.finish()
        self.assertEqual(len(encoded), len(rows) - 1)
        self.assertIn(PRECEDING, encoded[-1])
        decoder = Decoder(allow_compact=True)
        self.assertEqual([item for row in encoded for item in decoder.push(row)], original)
        self.assertEqual(rows, original)

    def test_pending_unowned_is_flushed_before_another_stop_or_at_close(self) -> None:
        rows = self.fixture()
        for end in ([], [dict(rows[0], wire_seq=100)]):
            encoder = Encoder()
            source = rows[:4] + end
            encoded = [item for row in source for item in encoder.push(row)] + encoder.finish()
            decoder = Decoder(allow_compact=True)
            self.assertEqual([item for row in encoded for item in decoder.push(row)], source)
            self.assertEqual(encoder.finish(), [])

    def test_stale_forward_ambiguous_and_nonreference_stages_are_rejected(self) -> None:
        stop = self.fixture()[0]
        for extra in (
            {REFERENCE: 37},
            {REFERENCE: 39},
            {REFERENCE: 38, "thread": 123},
            {REFERENCE: 38, "registers": {}},
            {REFERENCE: 38, "wire_seq": 20},
        ):
            decoder = Decoder(allow_compact=True)
            decoder.push(stop)
            bad = {"kind": "original_io_point", "wire_seq": 44, **extra}
            with self.assertRaises(ValueError):
                decoder.push(bad)
        decoder = Decoder(allow_compact=False)
        decoder.push(stop)
        with self.assertRaises(ValueError):
            decoder.push({"kind": "original_io_point", "wire_seq": 44, REFERENCE: 38})

    def test_changed_registers_cannot_be_replaced_by_an_earlier_stop(self) -> None:
        rows = self.fixture()
        encoder = Encoder()
        encoder.push(rows[0])
        rows[1]["registers"] = {"r13": 0}
        with self.assertRaisesRegex(ValueError, "actual stop"):
            encoder.push(rows[1])

    def test_reference_kind_and_adjacent_container_are_strict(self) -> None:
        stop = self.fixture()[0]
        reference = {"kind": "unowned_original_call", "wire_seq": 48, REFERENCE: 38}
        for bad in (
            {"kind": "single_step", "wire_seq": 54, REFERENCE: 38},
            {"kind": "original_io_return", "wire_seq": 54, PRECEDING: reference},
            {
                "kind": "single_step",
                "wire_seq": 54,
                PRECEDING: dict(reference, kind="original_io_point"),
            },
            {
                "kind": "single_step",
                "wire_seq": 54,
                PRECEDING: dict(reference, wire_seq=55),
            },
            {
                "kind": "single_step",
                "wire_seq": 54,
                PRECEDING: dict(reference, **{PRECEDING: reference}),
            },
        ):
            decoder = Decoder(allow_compact=True)
            decoder.push(stop)
            with self.assertRaises(ValueError):
                decoder.push(bad)

    def test_full_events_pass_through_unchanged_for_content_capture(self) -> None:
        rows = self.fixture()
        decoder = Decoder(allow_compact=False)
        self.assertEqual([item for row in rows for item in decoder.push(row)], rows)


if __name__ == "__main__":
    unittest.main()
