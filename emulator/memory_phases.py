"""Offline phase accounting; pool observations never become a heap quota.

Input records are private stopped observations. This module replays the bounded
snapshot decoder and allocator journals; it does not run a guest or infer an
unobserved phase, allocation, cache eviction, or physical-memory peak.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from emulator.memory_snapshot import MemoryIdentity, capture
from tools.json_data import int_value, list_value, object_value, str_value

PAGE_BYTES = 4096
POOL_LAYOUT = ((0, 75, 0, 16, 16), (2, 75, 32, 48, 16), (4, 64, 64, 72, 8))


def _extent(record: dict[str, object]) -> bytes:
    data = bytes.fromhex(str_value(record["hex"]))
    if (
        len(data) != int_value(record["bytes"])
        or hashlib.sha256(data).hexdigest() != record["sha256"]
    ):
        raise ValueError("Snapshot extent length/hash differs")
    return data


def _largest_clear_run(bits: int, pages: int) -> int:
    maximum = current = 0
    for index in range(pages):
        current = 0 if bits & (1 << index) else current + 1
        maximum = max(maximum, current)
    return maximum


def _pools(bitmaps: bytes, descriptors: dict[int, bytes]) -> list[dict[str, object]]:
    if len(bitmaps) != 80:
        raise ValueError("Expected the complete fixed bitmap extent")
    result: list[dict[str, object]] = []
    for index, pages, primary, secondary, size in POOL_LAYOUT:
        descriptor = descriptors[index]
        if len(descriptor) != 28:
            raise ValueError("Short class descriptor")
        first, second = struct.unpack_from("<2I", descriptor)
        highest, free, unlocked = struct.unpack_from("<3H", descriptor, 16)
        if (first, second, highest + 1) != (0x1D1B4 + primary, 0x1D1B4 + secondary, pages):
            raise ValueError("Class descriptor has another bitmap owner")
        mask = (1 << pages) - 1
        allocated = int.from_bytes(bitmaps[primary : primary + size], "little") & mask
        locked = int.from_bytes(bitmaps[secondary : secondary + size], "little") & mask
        if free != pages - allocated.bit_count() or unlocked != pages - locked.bit_count():
            raise ValueError("Pool count disagrees with its bitmap")
        if locked & ~allocated:
            raise ValueError("A locked page is marked free")
        row: dict[str, object] = {
            "class": index,
            "kind": "physical" if index == 0 else "virtual",
            "pages": pages,
            "primary_free_pages": free,
            "not_locked_pages": unlocked,
            "locked_pages": locked.bit_count(),
            "allocated_unlocked_pages": (allocated & ~locked).bit_count(),
        }
        if index == 0:
            row["allocated_unlocked_indices"] = [
                page for page in range(pages) if allocated & ~locked & (1 << page)
            ]
        else:
            row["largest_free_run_pages"] = _largest_clear_run(allocated, pages)
        result.append(row)
    return result


def summarize_snapshot(value: object) -> dict[str, object]:
    """Re-run the maintained address adapter over the captured read transcript."""
    snapshot = object_value(value)
    if (
        snapshot.get("schema") != "aspex.original-memory-checkpoint.v1"
        or snapshot.get("stopped") is not True
    ):
        raise ValueError("A stopped memory_snapshot checkpoint is required")
    identity_data = object_value(snapshot["identity"])
    identity = MemoryIdentity(
        int_value(identity_data["firmware_revision"]),
        str_value(identity_data["original_kernel_sha256"]),
        str_value(identity_data["original_hvmi_sha256"]),
        str_value(identity_data["current_image_sha256"]),
        str_value(identity_data["runtime_sha256"]),
        int_value(identity_data["primary_ram_bytes"]),
    )
    extents = [object_value(item) for item in list_value(snapshot["reads"])]
    cursor = 0

    def replay(address: int, size: int) -> bytes:
        nonlocal cursor
        if cursor >= len(extents):
            raise ValueError("Missing captured read")
        item = extents[cursor]
        cursor += 1
        if (item["address"], item["bytes"]) != (address, size):
            raise ValueError("Captured read does not follow the bounded address adapter")
        return _extent(item)

    decoded = capture(replay, identity=identity, stopped=True)
    if decoded["complete"] is not True or cursor != len(extents):
        raise ValueError("Incomplete or incompatible bounded snapshot")
    for key in ("complete", "errors", "classes", "pager", "allocation_regions_available"):
        if decoded[key] != snapshot[key]:
            raise ValueError(f"Snapshot summary differs from its reads: {key}")
    by_label = {str_value(item["label"]): _extent(item) for item in extents}
    pools = _pools(
        by_label["fixed-page-bitmaps"],
        {index: by_label[f"class-{index}-descriptor"] for index in (0, 2, 4)},
    )
    physical = pools[0]
    unlocked = list_value(physical["allocated_unlocked_indices"])
    pager = object_value(decoded["pager"])
    begin, end, sector = (int_value(pager[key]) for key in ("begin", "end", "sector_bytes"))
    candidates = []
    for index, item in enumerate(list_value(pager["cache_records"])):
        record = object_value(item)
        table, relative, virtual, flags = [int_value(x) for x in list_value(record["words"])]
        # Flags 9 are the observed completed fixed-image cache state. A matching
        # unlocked record is only a candidate, not a promise that reclaim works.
        if (
            index in unlocked
            and table != 0xFFFFFFFF
            and flags == 9
            and begin <= virtual < end
            and virtual % PAGE_BYTES == 0
            and relative == ((virtual - begin) // PAGE_BYTES) * (PAGE_BYTES // sector)
        ):
            candidates.append(index)
    physical["fixed_image_cache_candidate_indices"] = candidates
    physical["fixed_image_cache_candidate_pages"] = len(candidates)
    return {
        "observation": "stopped-pool-and-fixed-pager",
        "identity": identity_data,
        "pools": pools,
        "active_pager_requests": sum(
            int_value(object_value(queue)["active_count"]) for queue in list_value(pager["queues"])
        ),
        "captured_read_bytes": sum(int_value(item["bytes"]) for item in extents),
        "reclaim_guaranteed": False,
        "heap_quota_derived": False,
    }


def summarize_legacy_heap(value: object) -> dict[str, object]:
    """Decode the older bounded pool-only observation without inventing a pager."""
    heap = object_value(value)
    descriptors = {}
    for item in list_value(heap["pools"]):
        row = object_value(item)
        index = int_value(row["pool"])
        if index in (0, 2, 4):
            pointer = int_value(row["pointer"])
            if not 0 < pointer <= 0x80000 - 28 or pointer % 4:
                raise ValueError("Legacy descriptor outside primary RAM")
            descriptors[index] = bytes.fromhex(str_value(row["descriptor_hex"]))
    return {
        "observation": "stopped-pools-only",
        "pools": _pools(bytes.fromhex(str_value(heap["fixed_bitmaps_hex"])), descriptors),
        "pager": "not-observed",
        "allocation_counter": int_value(heap["allocation_count"]),
        "reclaim_guaranteed": False,
        "heap_quota_derived": False,
    }


@dataclass(frozen=True)
class AllocationEvent:
    sequence: int
    pointer: int
    bytes: int
    allocate: bool
    source: str
    call_id: int
    scope: int = 0


def allocation_events(call: dict[str, object], layer: str) -> list[AllocationEvent]:
    """One accounting layer at a time: never sum API payloads with backing blocks."""
    if layer not in ("stock", "api"):
        raise ValueError("Unknown allocator accounting layer")
    name = str_value(call["name"])
    allocators = (
        {"bootstrap_stock_allocate", "ax_stock_allocate"}
        if layer == "stock"
        else {"ax_app_mem_alloc"}
    )
    releasers = (
        {"bootstrap_stock_release", "ax_stock_release"} if layer == "stock" else {"ax_app_mem_free"}
    )
    if name not in allocators | releasers:
        return []
    entry, returned = object_value(call["entry"]), object_value(call["return"])
    arguments, result = object_value(entry["registers"]), object_value(returned["registers"])
    scope = 0 if layer == "stock" else int_value(arguments["r0"])
    allocate = name in allocators
    pointer = (
        int_value(result["r0"])
        if allocate
        else int_value(arguments["r0" if layer == "stock" else "r1"])
    )
    if not allocate and layer != "stock" and int_value(call["return_signed"]) != 0:
        return []
    return [
        AllocationEvent(
            int_value(returned["wire_seq"]),
            pointer,
            int_value(arguments["r0" if layer == "stock" else "r1"]) if allocate else 0,
            allocate,
            name,
            int_value(call["id"]),
            scope,
        )
    ]


def summarize_allocations(
    events: list[AllocationEvent], start: int = 0, end: int = 2**63, *, scope: int | None = None
) -> dict[str, object]:
    """Observed returned ownership, excluding failed requests and unknown owners.

    Small original blocks may share physical pages. Requested-byte totals cannot
    be rounded per block and called a physical-page footprint.
    """
    live: dict[tuple[int, int], AllocationEvent] = {}
    unknown_releases = failures = peak = peak_sequence = initial = 0
    allocations = releases = 0
    failed: list[dict[str, object]] = []
    for event in sorted(events, key=lambda item: item.sequence):
        if event.sequence > end:
            break
        if scope is not None and event.scope != scope:
            continue
        key = (event.scope, event.pointer)
        inside = event.sequence >= start
        if event.allocate:
            if not event.pointer:
                failures += int(inside)
                if inside:
                    failed.append(
                        {
                            "sequence": event.sequence,
                            "request_bytes": event.bytes,
                            "call_id": event.call_id,
                            "source": event.source,
                            "scope": event.scope,
                        }
                    )
                continue
            if event.bytes <= 0 or key in live:
                raise ValueError("Allocation owner is empty or overlaps an unreleased generation")
            live[key] = event
            allocations += int(inside)
        elif event.pointer:
            if key in live:
                del live[key]
                releases += int(inside)
            else:
                unknown_releases += int(inside)
        total = sum(item.bytes for item in live.values())
        if event.sequence < start:
            initial = total
            peak = total
            peak_sequence = start
        elif total > peak:
            peak, peak_sequence = total, event.sequence
    return {
        "start_sequence": start,
        "end_sequence": end,
        "initial_observed_live_requested_bytes": initial,
        "peak_observed_live_requested_bytes": peak,
        "peak_sequence": peak_sequence,
        "final_observed_live_requested_bytes": sum(item.bytes for item in live.values()),
        "final_observed_live_blocks": len(live),
        "successful_allocations": allocations,
        "matched_releases": releases,
        "failed_requests": failures,
        "failed_request_details": failed,
        "releases_without_observed_allocation": unknown_releases,
        "remaining_observed_owners": [
            {
                "pointer": item.pointer,
                "request_bytes": item.bytes,
                "scope": item.scope,
                "call_id": item.call_id,
                "allocation_return_sequence": item.sequence,
                "source": item.source,
            }
            for item in live.values()
        ],
        "physical_pages_inferred": False,
        "all_original_os_owners_observed": False,
    }


def summarize_failure_samples(
    phases: list[dict[str, object]],
    stock: list[AllocationEvent],
    api: list[AllocationEvent],
    bounds: dict[int, tuple[int, int, int]],
    intervals: list[dict[str, object]],
    evaluations: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Bind sampled NULL stock returns to enclosing API and evaluator calls.

    Bounds are (entry sequence, return sequence, original thread). Failed
    stock requests need no invented page rounding or guessed allocator status.
    A physical checkpoint is reported only when bound to that exact return.
    """
    failures = {event.call_id: event for event in stock if event.allocate and not event.pointer}
    api_failures = [event for event in api if event.allocate and not event.pointer]
    by_evaluation = {int_value(item["call_id"]): item for item in evaluations}
    result: list[dict[str, object]] = []
    seen: set[int] = set()
    for phase in phases:
        call_id = int_value(phase.get("ledger_return_call_id", 0))
        if call_id not in failures or call_id in seen:
            continue
        failure = failures[call_id]
        start, end, thread = bounds[call_id]
        if end != failure.sequence or int_value(phase["ledger_sequence"]) != end:
            raise ValueError("Failure snapshot belongs to another ownership boundary")
        seen.add(call_id)
        parents = [
            event
            for event in api_failures
            if bounds[event.call_id][0] <= start < end <= bounds[event.call_id][1]
            and bounds[event.call_id][2] == thread
        ]
        if len(parents) > 1:
            raise ValueError("Ambiguous nested API allocation failure")
        parent = parents[0] if parents else None
        engines = [
            item
            for item in intervals
            if item["name"] == "cas_phase_engine"
            and int_value(item["start"]) <= start < end <= int_value(item["end"])
        ]
        if len(engines) > 1:
            raise ValueError("Ambiguous evaluator ownership at allocation failure")
        engine = engines[0] if engines else None
        account = summarize_allocations(stock, end, end)
        live = [object_value(item) for item in list_value(account["remaining_observed_owners"])]
        temporary = [
            item
            for item in live
            if engine is not None
            and int_value(item["allocation_return_sequence"]) >= int_value(engine["start"])
        ]
        memory = object_value(phase["memory"])
        pools = [
            {
                key: value
                for key, value in object_value(item).items()
                if not isinstance(value, (dict, list))
            }
            for item in list_value(memory["pools"])
        ]
        result.append(
            {
                "stock_call_id": call_id,
                "stock_request_bytes": failure.bytes,
                "stock_result": "NULL",
                "stock_return_sequence": end,
                "sample_before_sequence": phase["wire_seq_before"],
                "sample_after_sequence": phase["wire_seq_after"],
                "original_status_code_observed": False,
                "api_call_id": parent.call_id if parent else None,
                "api_request_bytes": parent.bytes if parent else None,
                "nested_request_difference_bytes": failure.bytes - parent.bytes if parent else None,
                "api_scope_payload_at_failure": summarize_allocations(
                    api, end, end, scope=parent.scope
                )
                if parent
                else None,
                "evaluation": by_evaluation.get(int_value(engine["call_id"])) if engine else None,
                "pool_observations": pools,
                "observed_live_stock_requested_bytes": account[
                    "final_observed_live_requested_bytes"
                ],
                "observed_live_stock_owners": live,
                "live_stock_owners_created_inside_evaluator": temporary,
                "live_stock_requested_bytes_created_inside_evaluator": sum(
                    int_value(item["request_bytes"]) for item in temporary
                ),
                "physical_pages_assigned_to_each_block": False,
                "reserve_or_fragmentation_cause_proven_by_return_trace": False,
            }
        )
    return result
