"""Reject invented capacity, mixed allocation layers and corrupt phase evidence."""

from __future__ import annotations

import copy
import gzip
import hashlib
import json
import struct
import tempfile
import unittest
from pathlib import Path

from emulator.memory_phases import (
    AllocationEvent,
    allocation_events,
    summarize_allocations,
    summarize_failure_samples,
    summarize_snapshot,
)
from tests import test_memory_snapshot
from tools.json_data import list_value, object_value
from tools.summarize_memory_phases import (
    MAX_JOURNAL_BYTES,
    bind_return_sample,
    interval_category,
    journal,
    unsampled_event,
)


class MemoryPhaseAccounting(unittest.TestCase):
    def test_retirement_without_snapshot_is_not_a_physical_measurement(self) -> None:
        event = {"kind": "cas_supervisor_retired", "allocation": 0x60000, "wire_seq": 100}
        result = unsampled_event(event)
        self.assertIs(result["physical_sample_observed"], False)
        self.assertNotIn("memory", result)
        self.assertEqual(result["allocation"], 0x60000)
        event["memory"] = None
        with self.assertRaises(ValueError):
            unsampled_event(event)
        skipped = unsampled_event(
            {
                "kind": "memory_phase_skipped",
                "phase": "cas_phase_engine-return",
                "reason": "disabled-for-this-workload",
                "wire_seq": 101,
            }
        )
        self.assertEqual(skipped["reason"], "disabled-for-this-workload")
        self.assertNotIn("allocation", skipped)
        self.assertIs(skipped["physical_sample_observed"], False)

    def test_explicit_maintenance_owner_is_not_a_shell_interval(self) -> None:
        self.assertEqual(interval_category({"name": "ax_module_load"}), "shell")
        for name in ("ax_module_load", "ax_module_unload"):
            self.assertEqual(
                interval_category({"name": name, "private_module_owner": {"kind": "maintenance"}}),
                "maintenance",
            )
        self.assertEqual(
            interval_category(
                {"name": "ax_module_load_prefix", "private_module_owner": {"kind": "shell"}}
            ),
            "shell",
        )
        self.assertEqual(
            interval_category(
                {
                    "name": "ax_module_load_prefix",
                    "return_signed": -9,
                    "private_source": {"kind": "shell"},
                }
            ),
            "shell",
        )
        with self.assertRaisesRegex(ValueError, "missing"):
            interval_category({"name": "ax_module_load_prefix"})
        for name, kind in (("ax_module_load_prefix", "maintenance"), ("ax_module_load", "unknown")):
            with self.subTest(name=name, kind=kind), self.assertRaisesRegex(ValueError, "owner"):
                interval_category({"name": name, "private_module_owner": {"kind": kind}})

    def snapshot(self) -> dict[str, object]:
        fixture = test_memory_snapshot.MemorySnapshot()
        fixture.setUp()
        # A real three-free-page bitmap, unlike the decoder-only fixture which
        # intentionally does not assert correspondence of the primary bitmap.
        for address, pages, size in ((0x1D1B4, 75, 16), (0x1D1D4, 75, 16), (0x1D1F4, 64, 8)):
            fixture.ram[address : address + size] = ((1 << (pages - 3)) - 1).to_bytes(
                size, "little"
            )
        struct.pack_into("<4I", fixture.ram, 0x230E0 + 20 * 16, 0x1000, 0, 0xE8000, 9)
        return fixture.take()

    def test_free_unlocked_and_cache_candidates_are_separate(self) -> None:
        summary = summarize_snapshot(self.snapshot())
        physical = object_value(list_value(summary["pools"])[0])
        self.assertEqual(physical["primary_free_pages"], 3)
        self.assertEqual(physical["not_locked_pages"], 55)
        self.assertEqual(physical["allocated_unlocked_pages"], 52)
        self.assertEqual(physical["fixed_image_cache_candidate_pages"], 1)
        self.assertFalse(summary["reclaim_guaranteed"])
        self.assertFalse(summary["heap_quota_derived"])
        virtual = object_value(list_value(summary["pools"])[1])
        self.assertEqual(virtual["largest_free_run_pages"], 3)

    def test_replay_rejects_changed_summary_extent_and_identity(self) -> None:
        snapshot = self.snapshot()
        altered = copy.deepcopy(snapshot)
        object_value(list_value(altered["classes"])[0])["primary_free_count"] = 4
        with self.assertRaisesRegex(ValueError, "differs from its reads"):
            summarize_snapshot(altered)
        altered = copy.deepcopy(snapshot)
        object_value(list_value(altered["reads"])[0])["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            summarize_snapshot(altered)
        altered = copy.deepcopy(snapshot)
        object_value(altered["identity"])["primary_ram_bytes"] = 1024 * 1024
        with self.assertRaises(ValueError):
            summarize_snapshot(altered)

    def test_primary_count_must_match_bitmap_even_if_adapter_accepted_it(self) -> None:
        fixture = test_memory_snapshot.MemorySnapshot()
        fixture.setUp()
        self.assertTrue(fixture.take()["complete"])
        with self.assertRaisesRegex(ValueError, "count disagrees"):
            summarize_snapshot(fixture.take())

    def test_journal_layers_reuse_failures_and_unknown_owners(self) -> None:
        events = [
            AllocationEvent(10, 0x1000, 100, True, "allocate", 1),
            AllocationEvent(20, 0, 1000, True, "allocate", 2),
            AllocationEvent(30, 0x1000, 0, False, "release", 3),
            AllocationEvent(40, 0x1000, 80, True, "allocate", 4),
            AllocationEvent(50, 0x2000, 0, False, "release", 5),
        ]
        summary = summarize_allocations(list(reversed(events)), 15, 50)
        self.assertEqual(summary["initial_observed_live_requested_bytes"], 100)
        self.assertEqual(summary["peak_observed_live_requested_bytes"], 100)
        self.assertEqual(summary["final_observed_live_requested_bytes"], 80)
        self.assertEqual(summary["failed_requests"], 1)
        self.assertEqual(summary["releases_without_observed_allocation"], 1)
        self.assertFalse(summary["physical_pages_inferred"])
        self.assertFalse(summary["all_original_os_owners_observed"])
        with self.assertRaisesRegex(ValueError, "overlaps"):
            summarize_allocations(
                [*events[:1], AllocationEvent(20, 0x1000, 80, True, "allocate", 2)]
            )

    def test_failed_api_free_keeps_owner_and_void_release_has_no_status(self) -> None:
        call: dict[str, object] = {
            "id": 1,
            "name": "ax_app_mem_free",
            "return_signed": -11,
            "entry": {"registers": {"r0": 0x2000, "r1": 0x3000}},
            "return": {"registers": {"r0": 0xFFFFFFF5}, "wire_seq": 8},
        }
        self.assertEqual(allocation_events(call, "api"), [])
        call["name"] = "ax_stock_release"
        self.assertEqual(allocation_events(call, "stock")[0].pointer, 0x2000)

    def test_scope_payloads_are_not_added_to_the_backing_layer(self) -> None:
        call: dict[str, object] = {
            "id": 1,
            "name": "ax_app_mem_alloc",
            "entry": {"registers": {"r0": 0x2000, "r1": 64}},
            "return": {"registers": {"r0": 0x3000}, "wire_seq": 8},
        }
        self.assertEqual(allocation_events(call, "stock"), [])
        events = allocation_events(call, "api")
        self.assertEqual(
            summarize_allocations(events, scope=0x2000)["final_observed_live_requested_bytes"], 64
        )
        self.assertEqual(
            summarize_allocations(events, scope=0x4000)["final_observed_live_requested_bytes"], 0
        )

    def test_stopped_release_precedes_its_observer_call_record(self) -> None:
        sample: dict[str, object] = {
            "captured_at_actual_return": True,
            "call_id": 4,
            "pc": 0x1234,
            "sp": 0x5678,
            "wire_seq_before": 10,
            "wire_seq_after": 20,
        }
        call: dict[str, object] = {
            "id": 4,
            "return": {"wire_seq": 23, "registers": {"r15": 0x1234, "r13": 0x5678}},
        }
        binding = bind_return_sample(sample, call)
        self.assertEqual(binding["ledger_sequence"], 23)
        events = [
            AllocationEvent(3, 0x1000, 74575, True, "allocate", 1),
            AllocationEvent(23, 0x1000, 0, False, "release", 4),
        ]
        self.assertEqual(
            summarize_allocations(events, 10, 10)["final_observed_live_requested_bytes"], 74575
        )
        self.assertEqual(
            summarize_allocations(events, 23, 23)["final_observed_live_requested_bytes"], 0
        )
        for field, value in (("pc", 0x1238), ("sp", 0), ("call_id", 5), ("wire_seq_after", 24)):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "completed call"):
                bind_return_sample({**sample, field: value}, call)

    def test_completed_journal_requires_exact_hash_count_and_byte_budget(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            raw = (json.dumps({"name": "one"}) + "\n").encode()
            (folder / "calls.jsonl.gz").write_bytes(gzip.compress(raw))
            metadata: dict[str, object] = {
                "path": "/old/archive/calls.jsonl.gz",
                "record_count": 1,
                "uncompressed_json_bytes": len(raw),
                "uncompressed_json_sha256": hashlib.sha256(raw).hexdigest(),
            }
            self.assertEqual(list(journal(folder, metadata)), [{"name": "one"}])
            metadata["uncompressed_json_sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "complete receipt"):
                list(journal(folder, metadata))
            metadata["uncompressed_json_bytes"] = MAX_JOURNAL_BYTES + 1
            with self.assertRaisesRegex(ValueError, "audit budget"):
                list(journal(folder, metadata))

    def test_failed_request_pairs_exact_return_and_same_thread(self) -> None:
        stock = [
            AllocationEvent(5, 0x60000, 96847, True, "ax_stock_allocate", 1),
            AllocationEvent(15, 0x70000, 4183, True, "ax_stock_allocate", 2),
            AllocationEvent(30, 0, 8279, True, "ax_stock_allocate", 4),
        ]
        api = [AllocationEvent(32, 0, 8263, True, "ax_app_mem_alloc", 3, 0x1000)]
        phase: dict[str, object] = {
            "ledger_return_call_id": 4,
            "ledger_sequence": 30,
            "wire_seq_before": 25,
            "wire_seq_after": 28,
            "memory": {"pools": [{"class": 0, "primary_free_pages": 2, "not_locked_pages": 6}]},
        }
        bounds = {3: (20, 32, 7), 4: (22, 30, 7)}
        intervals: list[dict[str, object]] = [
            {"name": "cas_phase_engine", "call_id": 9, "start": 10, "end": 40}
        ]
        evaluation: dict[str, object] = {"call_id": 9, "heap_budget_bytes": 49152, "status": 2}

        def summarize() -> list[dict[str, object]]:
            return summarize_failure_samples([phase], stock, api, bounds, intervals, [evaluation])

        observed = summarize()[0]
        self.assertEqual(observed["api_call_id"], 3)
        self.assertEqual(observed["nested_request_difference_bytes"], 16)
        self.assertEqual(observed["live_stock_requested_bytes_created_inside_evaluator"], 4183)
        self.assertEqual(observed["evaluation"], evaluation)
        self.assertFalse(observed["physical_pages_assigned_to_each_block"])
        self.assertFalse(observed["reserve_or_fragmentation_cause_proven_by_return_trace"])
        bounds[3] = (20, 32, 8)
        self.assertIsNone(summarize()[0]["api_call_id"])
        bounds[3] = (23, 32, 7)
        self.assertIsNone(summarize()[0]["api_call_id"])
        phase["ledger_sequence"] = 31
        with self.assertRaisesRegex(ValueError, "another ownership boundary"):
            summarize()


if __name__ == "__main__":
    unittest.main()
