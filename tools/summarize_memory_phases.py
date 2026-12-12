#!/usr/bin/env python3
"""Audit existing bounded private journals and keep phase memory layers separate."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import struct
import sys
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from emulator.memory_phases import (
    AllocationEvent,
    allocation_events,
    summarize_allocations,
    summarize_failure_samples,
    summarize_legacy_heap,
    summarize_snapshot,
)
from tools.json_data import decode_object, int_value, load_object, object_value, str_value

MAX_JOURNAL_BYTES = 64 * 1024 * 1024
MAX_RECORD_BYTES = 2 * 1024 * 1024
MAX_RECORDS = 200000
PHASES = (
    "original-ui",
    "bootstrap-core-load",
    "shell",
    "maintenance",
    "application-load",
    "cas-ui",
    "cas-engine",
    "cas-paged-backing",
    "application-release",
    "usb",
    "core-release",
)


def journal(folder: Path, value: object) -> Iterator[dict[str, object]]:
    metadata = object_value(value)
    path = folder / Path(str_value(metadata["path"])).name
    expected_count = int_value(metadata["record_count"])
    expected_bytes = int_value(metadata["uncompressed_json_bytes"])
    if not 0 <= expected_count <= MAX_RECORDS or not 0 <= expected_bytes <= MAX_JOURNAL_BYTES:
        raise ValueError("Journal exceeds the offline audit budget")
    if (
        metadata.get("failed") is True
        or metadata.get("fsynced_record_count", expected_count) != expected_count
    ):
        raise ValueError("Journal is failed or not completely persisted")
    count = size = 0
    digest = hashlib.sha256()
    with gzip.open(path, "rb") as stream:
        while raw := stream.readline(MAX_RECORD_BYTES + 1):
            count += 1
            size += len(raw)
            if len(raw) > MAX_RECORD_BYTES or size > expected_bytes or count > expected_count:
                raise ValueError("Journal length/count exceeds its completed receipt")
            digest.update(raw)
            yield decode_object(raw, str(path))
    if (count, size, digest.hexdigest()) != (
        expected_count,
        expected_bytes,
        str_value(metadata["uncompressed_json_sha256"]),
    ):
        raise ValueError("Journal does not match its complete receipt")


def _phase(value: object, source: str, *, name: str | None = None) -> dict[str, object]:
    item = object_value(value)
    return {
        "phase": name or str_value(item["phase"]),
        "source": source,
        "wire_seq_before": int_value(item["wire_seq_before"]),
        "wire_seq_after": int_value(item["wire_seq_after"]),
        "memory": summarize_snapshot(item["snapshot"]),
        "scope": {
            key: field
            for key, field in object_value(item.get("scope", {})).items()
            if key
            in (
                "address",
                "app_id",
                "owned_bytes",
                "files",
                "blocks",
                "threads",
                "mutexes",
                "child_scopes",
                "cleanup_error",
            )
        },
        "expected_module_owned_bytes": item.get("expected_module_owned_bytes"),
    }


def unsampled_event(event: dict[str, object]) -> dict[str, object]:
    """Keep observed lifecycle events distinct from absent physical samples."""
    kind = str_value(event["kind"])
    if kind == "cas_supervisor_retired" and "memory" not in event:
        return {
            "phase": "application-returned-before-image-release",
            "source": "events:cas_supervisor_retired",
            "wire_seq": int_value(event["wire_seq"]),
            "allocation": int_value(event["allocation"]),
            "reason": "No physical sample attached to this lifecycle event",
            "physical_sample_observed": False,
        }
    if kind == "memory_phase_skipped":
        return {
            "phase": str_value(event["phase"]),
            "source": "events:memory_phase_skipped",
            "wire_seq": int_value(event["wire_seq"]),
            "reason": str_value(event["reason"]),
            "physical_sample_observed": False,
        }
    raise ValueError("Event does not explicitly lack a physical sample")


def bind_return_sample(value: object, call: dict[str, object]) -> dict[str, object]:
    """Bind a stopped sample to a return recorded after observer-only reads.

    The CPU has returned before the physical snapshot, while CatalogObserver
    writes the completed call record afterward. Keep both wire positions and
    include this call's returned ownership exactly once in the ledger.
    """
    sample = object_value(value)
    returned = object_value(call["return"])
    registers = object_value(returned["registers"])
    if (
        sample.get("captured_at_actual_return") is not True
        or sample["pc"] != registers["r15"]
        or sample["sp"] != registers["r13"]
        or not int_value(sample["wire_seq_before"])
        <= int_value(sample["wire_seq_after"])
        <= int_value(returned["wire_seq"])
        or sample.get("call_id", call["id"]) != call["id"]
    ):
        raise ValueError("Stopped return sample does not match its completed call")
    return {
        "ledger_return_call_id": call["id"],
        "ledger_sequence": returned["wire_seq"],
        "ledger_boundary": "Same CPU return; completed-call record follows stopped observer reads",
    }


def interval_category(call: dict[str, object]) -> str | None:
    """Keep independent maintenance and prefix Shell owners distinct.

    Historical two-image journals used ax_module_load only for Shell. The
    three-image observer supplies the exact loaded owner on load/unload return;
    its explicit identity takes precedence over that legacy function label.
    """
    name = str_value(call["name"])
    if name in ("ax_module_load", "ax_module_load_prefix", "ax_module_unload"):
        owner = object_value(call.get("private_module_owner", call.get("private_source", {})))
        if owner:
            kind = str_value(owner["kind"])
            if kind not in ("shell", "maintenance") or (
                name == "ax_module_load_prefix" and kind != "shell"
            ):
                raise ValueError("Module interval has an incompatible explicit image owner")
            return kind
        if name == "ax_module_load_prefix":
            raise ValueError("Prefix load is missing its explicit Shell owner")
        return "shell"
    return {
        "cas_phase_ui": "cas-ui",
        "cas_phase_engine": "cas-engine",
        "axl_invoke": "application-load",
        "finish_image": "application-release",
        "ax_usb_msc_start": "usb",
        "ax_usb_msc_stop": "usb",
        "bootstrap_unload": "core-release",
    }.get(name)


def summarize_run(folder: Path) -> dict[str, object]:
    report = load_object(folder / "report.json")
    if report.get("completed") is not True:
        raise ValueError("Only a completed run can supply this acceptance summary")
    result: dict[str, object] = {
        "run": str(folder),
        "report_sha256": hashlib.sha256((folder / "report.json").read_bytes()).hexdigest(),
        "inputs": report["inputs"],
        "physical_device": False,
        "normal_off_completed": report.get("normal_off_completed") is True,
        "normal_off_provenance": "Run report claim; original save-profile/wire acceptance remains a separate audit",
        "audit_scope": "Completed journal hashes and bounded snapshot replay; does not reexecute the guest or independently replay the full RSP wire.",
    }
    if report.get("physical_device") is not False:
        raise ValueError("This adapter summarizes source-model observations only")
    phases: list[dict[str, object]] = []
    coverage: dict[str, list[str]] = {name: [] for name in PHASES}
    if report.get("schema") == "aspex.private.natural-pager-fill.v1":
        for key, name in (
            ("memory_at_fill", "original-fixed-pager-fill-entry"),
            ("memory_after_fill", "original-fixed-pager-fill-complete"),
            ("memory_original_home_before_aspex", "post-boot-original-ui-home-not-verified"),
        ):
            phases.append(
                {
                    "phase": name,
                    "source": "report.json:" + key,
                    "memory": summarize_snapshot(report[key]),
                }
            )
        coverage["original-ui"].append("Pool snapshot; historical Home label is unverified")
        result.update(
            phases=phases,
            phase_coverage=coverage,
            runtime_identity_role="configured source bank, not an observed Core allocation",
        )
        return result
    observation = load_object(folder / "observations.json")
    if (
        observation.get("finalized") is not True
        or int_value(observation["pending_count"])
        or observation.get("processing_failed")
    ):
        raise ValueError("Observation has incomplete or failed calls")
    stock: list[AllocationEvent] = []
    api: list[AllocationEvent] = []
    intervals: list[dict[str, object]] = []
    owners: list[dict[str, object]] = []
    evaluations: list[dict[str, object]] = []
    notebook: list[dict[str, object]] = []
    unsampled: list[dict[str, object]] = []
    return_samples: dict[int, tuple[dict[str, object], dict[str, object]]] = {}
    allocation_bounds: dict[int, tuple[int, int, int]] = {}
    for call in journal(folder, observation["calls"]):
        stock.extend(allocation_events(call, "stock"))
        api.extend(allocation_events(call, "api"))
        name = str_value(call["name"])
        call_id = int_value(call["id"])
        source = f"calls:{call_id}:{name}"
        entry, returned = object_value(call["entry"]), object_value(call["return"])
        if name in ("ax_app_mem_alloc", "ax_stock_allocate", "bootstrap_stock_allocate"):
            allocation_bounds[call_id] = (
                int_value(entry["wire_seq"]),
                int_value(returned["wire_seq"]),
                int_value(entry["thread"]),
            )
        for key in ("phase_memory_entry", "phase_memory_return"):
            if key in call:
                phase = _phase(call[key], source + ":" + key)
                if object_value(call[key]).get("captured_at_actual_return") is True:
                    phase.update(bind_return_sample(call[key], call))
                phases.append(phase)
        if "memory_sampled_return" in call:
            sample = object_value(call["memory_sampled_return"])
            return_samples[call_id] = sample, bind_return_sample(sample, call)
        category = interval_category(call)
        if category:
            coverage[category].append(source)
            intervals.append(
                {
                    "name": name,
                    "call_id": call_id,
                    "category": category,
                    "start": int_value(entry["wire_seq"]),
                    "end": int_value(returned["wire_seq"]),
                    "return_signed": call["return_signed"],
                }
            )
        if "cas_evaluation_after_hex" in call:
            raw = bytes.fromhex(str_value(call["cas_evaluation_after_hex"]))
            if len(raw) != 48:
                raise ValueError("Unsupported CAS evaluation result layout")
            words = struct.unpack("<12I", raw)
            evaluations.append(
                {
                    "call_id": call_id,
                    "heap_budget_bytes": words[5],
                    "work_limit": words[6],
                    "status": struct.unpack_from("<i", raw, 28)[0],
                    "live_bytes_at_return": words[9],
                    "reported_peak_bytes": words[10],
                    "reported_work": words[11],
                    "physical_peak_observed": False,
                }
            )
    for event in journal(folder, observation["events"]):
        kind = str_value(event["kind"])
        if kind == "cas_supervisor_retired" and "memory" not in event:
            unsampled.append(unsampled_event(event))
        elif kind == "cas_supervisor_retired":
            phases.append(
                _phase(
                    event["memory"],
                    "events:cas_supervisor_retired",
                    name="application-returned-before-image-release",
                )
            )
        if kind == "memory_phase_skipped":
            unsampled.append(unsampled_event(event))
        if kind == "memory_phase":
            sample = object_value(event["memory"])
            phase = _phase(sample, f"events:memory_phase:{event['wire_seq']}")
            if sample.get("captured_at_actual_return") is True:
                call_id = int_value(sample["call_id"])
                if call_id not in return_samples or sample != return_samples[call_id][0]:
                    raise ValueError("Memory event differs from its exact completed-call sample")
                phase.update(return_samples[call_id][1])
            phases.append(phase)
        if kind in (
            "shell_module_loaded",
            "maintenance_module_loaded",
            "cas_module_loaded",
            "independent_image_before_invoke",
        ):
            owner = {
                key: value
                for key, value in event.items()
                if key
                in (
                    "kind",
                    "wire_seq",
                    "allocation",
                    "allocation_bytes",
                    "image_bytes",
                    "bss_bytes",
                    "original_image_bytes",
                    "omitted_resource_bytes",
                    "original_bss_offset",
                    "resident_bss_offset",
                    "generation",
                    "file_sha256",
                    "name",
                    "base",
                    "owner",
                )
            }
            if kind == "independent_image_before_invoke":
                raw = bytes.fromhex(str_value(event["descriptor_hex"]))
                if len(raw) != 108:
                    raise ValueError("Unsupported application descriptor")
                words = struct.unpack("<27I", raw)
                owner.update(
                    allocation=words[19],
                    allocation_bytes=words[23],
                    image_bytes=words[4],
                    bss_bytes=words[8],
                    stack_bytes=words[11],
                    declared_heap_bytes=words[12],
                )
            owners.append(owner)
    for command in journal(folder, report["commands"]):
        if command.get("kind") != "command_result":
            continue
        request = object_value(command["command"])
        index = int_value(command["index"])
        if "heap" in command:
            # A command label is retained as a label, never a verified UI view.
            phases.append(
                {
                    "phase": "observed-command-checkpoint",
                    "command_index": index,
                    "command_label": request.get("label"),
                    "command_operation": request.get("op"),
                    "source": f"commands:{index}",
                    "wire_seq_before": command["wire_seq_before"],
                    "wire_seq_after": command["wire_seq_after"],
                    "memory": summarize_legacy_heap(command["heap"]),
                    "ui_identity": "Command label alone does not verify a view",
                }
            )
        cas = object_value(command.get("cas", {}))
        if "notebook_paging" in cas:
            paging = object_value(cas["notebook_paging"])
            if int_value(paging["allocated_ram_bytes"]) != int_value(
                paging["cache_bytes"]
            ) + int_value(paging["metadata_bytes"]):
                raise ValueError("Paged-library RAM statistics disagree")
            notebook.append(
                {
                    "command_index": index,
                    "wire_seq": cas["wire_seq"],
                    "library_statistics": paging,
                    "logical_bytes_are_resident_ram": False,
                    "backend_and_original_service_cost_included": False,
                }
            )
            coverage["cas-paged-backing"].append(f"commands:{index}")
    for interval in intervals:
        start, end = int_value(interval["start"]), int_value(interval["end"])
        interval["stock_requests"] = summarize_allocations(stock, start, end)
        interval["api_payloads"] = summarize_allocations(api, start, end)
    for phase in phases:
        before = int_value(phase["wire_seq_before"])
        at = int_value(phase.get("ledger_sequence", before))
        if at != before and any(
            before < event.sequence <= at and event.call_id != phase["ledger_return_call_id"]
            for event in (*stock, *api)
        ):
            raise ValueError(
                "Another ownership transition intervened after a stopped return sample"
            )
        phase["stock_requests_at_checkpoint"] = summarize_allocations(stock, at, at)
        scope = object_value(phase.get("scope", {}))
        if "address" in scope:
            account = summarize_allocations(api, at, at, scope=int_value(scope["address"]))
            phase["api_payloads_at_checkpoint"] = account
            if account["final_observed_live_requested_bytes"] != scope["owned_bytes"]:
                raise ValueError("API allocation journal differs from the stopped scope owner")
    core = object_value(report["core_release"])
    if (
        core.get("runtime_sha256")
        != object_value(object_value(report["inputs"])["runtime"])["sha256"]
    ):
        raise ValueError("Active Core identity differs from the configured source in this adapter")
    owners.append(
        {
            "kind": "core-image",
            "allocation": core["allocation"],
            "allocation_bytes": core["bytes"],
            "runtime_sha256": core["runtime_sha256"],
            "allocation_return_wire_seq": core["allocation_return_wire_seq"],
            "release_return": core["release_return"],
        }
    )
    coverage["bootstrap-core-load"].append("report.json:core_release allocation provenance")
    for phase in phases:
        memory = object_value(phase["memory"])
        if "identity" in memory:
            identity = object_value(memory["identity"])
            if (
                identity["runtime_sha256"] != core["runtime_sha256"]
                or identity["current_image_sha256"]
                != object_value(object_value(report["inputs"])["firmware"])["sha256"]
            ):
                raise ValueError("Phase snapshot does not belong to this exact run")
    result.update(
        phases=sorted(phases, key=lambda item: int_value(item["wire_seq_before"])),
        phase_coverage=coverage,
        owners=owners,
        intervals=intervals,
        stock_requests=summarize_allocations(stock),
        api_payloads=summarize_allocations(api),
        cas_evaluations=evaluations,
        sampled_allocation_failures=summarize_failure_samples(
            phases, stock, api, allocation_bounds, intervals, evaluations
        ),
        paged_backing=notebook,
        unsampled_phase_events=unsampled,
        limits=[
            "Stock requests and API payloads are nested accounting layers; do not add them.",
            "Physical counts are stopped samples, not an unsampled lifetime peak.",
            "Allocated unlocked pages and fixed-image cache candidates are not a heap quota.",
            "Unknown original-OS allocations and allocator overhead remain outside the request ledger.",
            "A missing phase remains unobserved; command labels alone do not identify Home.",
        ],
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="append", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    result = {
        "schema": "aspex.private.phase-memory-budget.v1",
        "runs": [summarize_run(folder.resolve()) for folder in arguments.run],
    }
    arguments.out.parent.mkdir(parents=True, exist_ok=True)
    arguments.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"runs": len(arguments.run), "output": str(arguments.out)}))


if __name__ == "__main__":
    main()
