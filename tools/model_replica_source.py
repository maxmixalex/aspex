"""Verify an explicit, model-only three-replica erase/full-program source.

Historical V1 receipts are not converted. The mechanism qualification describes
its own tested payload; every later payload needs these three actual closed
stages and their sealed USB transactions. This module grants no physical access.
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from tools.json_data import int_value, object_value, str_value
from tools.model_mapper_scope import review_mapper_checkpoint
from tools.usb_journal import events, load_session
from tools.windows_updater import logical_table

SCHEMA = "aspex.model-replica-install-source.v1"
ORDER = (0x70, 0x60, 0x50)
CAPACITY = 7471104
SECTOR = 2048
NAND_BYTES = 138412032
MAX_JSON = 2 * 1024 * 1024
MAPPER_UPDATER_SHA256 = "471915a767d1cbe4f9c1f0f919fef84984862eeb3568094c3173d09280c062b2"
SCOPE = "qualified mechanism only; this candidate is proved by the referenced three stages"
JSON = dict[str, Any]


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _hash(value: object) -> str:
    _require(
        isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None,
        "Invalid SHA256 binding",
    )
    return str(value)


def _identity(path: Path) -> tuple[int, int, int, int, int]:
    s = path.stat()
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def _json(path: Path) -> JSON:
    _require(0 < path.stat().st_size <= MAX_JSON, "Unbounded JSON source")
    value = json.loads(path.read_bytes())
    _require(isinstance(value, dict), "Expected source object")
    return dict(value)


def _reference(path: Path) -> JSON:
    _require(path.is_file() and not path.is_symlink(), "Expected regular source file")
    before = _identity(path)
    result = {"path": str(path.resolve()), "bytes": before[2], "sha256": _digest(path)}
    _require(_identity(path) == before, "Source changed while hashing")
    return result


class _Files:
    def __init__(self) -> None:
        self.states: dict[Path, tuple[int, int, int, int, int]] = {}

    def open(self, ref: JSON) -> Path:
        _require(set(ref) == {"path", "bytes", "sha256"}, "Incomplete file reference")
        path = Path(ref["path"])
        _require(path.is_file() and not path.is_symlink(), "Source is not a regular file")
        state = _identity(path)
        _require(
            type(ref["bytes"]) is int
            and state[2] == ref["bytes"]
            and _digest(path) == _hash(ref["sha256"]),
            "Referenced source changed",
        )
        _require(_identity(path) == state, "Source changed while reading")
        self.states[path] = state
        return path

    def unchanged(self) -> None:
        _require(
            all(_identity(p) == s for p, s in self.states.items()),
            "An input changed during source validation",
        )


def _qualification(q: JSON) -> None:
    _require(
        q.get("schema") == "aspex.model.full-system-replicas-qualification.v2"
        and q.get("order") == list(ORDER)
        and q.get("capacity_bytes") == CAPACITY
        and q.get("physical_acceptance_proven") is False
        and q.get("physical_write_authorized") is False,
        "Complete model mechanism qualification required",
    )
    for name in (
        "model_binary_sha256",
        "model_source_lock_sha256",
        "updater_sha256",
        "source_rewrite_sha256",
        "target_sb_sha256",
        "logical_table_sha256",
    ):
        _hash(q[name])
    _require(
        len(q["stages"]) == 3 and bool(q["model_limitations"]),
        "Qualification lacks stages or model limitations",
    )
    previous = q["initial_nand_sha256"]
    current = dict(q["before_full_sha256"])
    for tag, stage in zip(ORDER, q["stages"], strict=True):
        key = f"{tag:02x}"
        _require(
            stage["selected_tag"] == tag
            and stage["source_nand_sha256"] == previous
            and stage["model_exit_code"] == 0
            and stage["programmed_sectors"] == CAPACITY // SECTOR
            and stage["unexplained_outside_changed_pages"] == []
            and stage["target_full_sha256"] == q["after_full_sha256"][key]
            and stage["protected_peer_full_sha256"]
            == {k: v for k, v in current.items() if k != key},
            "Qualified mechanism has an incomplete stage chain",
        )
        for name in (
            "actual_sequence_completed",
            "erase_confirmed_by_full_read",
            "target_full_readback_matches",
            "protected_peers_full_readback_match",
            "original_inputs_unchanged",
            "outside_scope_review_passed",
        ):
            _require(stage.get(name) is True, "Unqualified rewrite boundary: " + name)
        previous = _hash(stage["closed_nand_sha256"])
        current[key] = q["after_full_sha256"][key]
    _require(previous == q["closed_nand_sha256"], "Qualification final medium differs")


def _commands(
    table: bytes, selected: int, images: dict[int, bytes]
) -> Iterator[tuple[bytes, bytes, bool]]:
    drives = {d.tag: d for d in logical_table(table) if d.tag in ORDER}
    _require(
        set(drives) == set(ORDER) and all(d.capacity == CAPACITY for d in drives.values()),
        "Unknown system-drive geometry",
    )

    def metadata() -> Iterator[tuple[bytes, bytes, bool]]:
        count = int.from_bytes(table[:2], "big")
        _require(1 <= count <= 8, "Invalid logical table count")
        yield bytes.fromhex("c00500").ljust(16, b"\0"), count.to_bytes(2, "big"), False
        yield bytes([0xC0, 5, count]).ljust(16, b"\0"), table, False
        for tag in ORDER:
            yield (
                bytes([0xC0, 0x12, drives[tag].number]).ljust(16, b"\0"),
                SECTOR.to_bytes(4, "big"),
                False,
            )

    def blocks(tag: int, data: bytes, writing: bool = False) -> Iterator[tuple[bytes, bytes, bool]]:
        for start in range(0, CAPACITY // SECTOR, 4):
            count = min(4, CAPACITY // SECTOR - start)
            cdb = (
                bytes([0xC1 if writing else 0xC0, 0x23 if writing else 0x13, drives[tag].number])
                + struct.pack(">QI", start, count)
                + b"\0"
            )
            yield cdb, data[start * SECTOR : (start + count) * SECTOR], writing

    yield from metadata()
    for tag in ORDER:
        if tag != selected:
            yield from blocks(tag, images[tag])
    yield from metadata()
    yield bytes([0xC1, 0x2F, selected]).ljust(16, b"\0"), b"", True
    yield from blocks(selected, b"\xff" * CAPACITY)
    yield from blocks(selected, images[selected], True)
    yield from blocks(selected, images[selected])
    for tag in ORDER:
        if tag != selected:
            yield from blocks(tag, images[tag])
    yield from metadata()


def _bot(event: JSON, cdb: bytes, data: bytes, writing: bool) -> None:
    cbw, csw = bytes.fromhex(event["cbw_hex"]), bytes.fromhex(event["csw_hex"])
    _require(len(cbw) == 31 and len(csw) == 13, "Malformed BOT evidence")
    signature, tag, length, flags, lun, cdb_bytes = struct.unpack("<IIIBBB", cbw[:15])
    sig, echoed, residue, status = struct.unpack("<IIIB", csw)
    _require(
        signature == 0x43425355
        and sig == 0x53425355
        and echoed == tag
        and residue == 0
        and status == 0
        and lun == 0
        and length == len(data)
        and flags == (0 if writing else 0x80)
        and cdb_bytes == len(cdb)
        and cbw[15 : 15 + len(cdb)] == cdb
        and cbw[15 + len(cdb) :] == b"\0" * (16 - len(cdb))
        and event["cdb_hex"] == cdb.hex()
        and event["requested_bytes"] == len(data)
        and event["direction"] == ("OUT" if writing else "IN")
        and event["response_bytes"] == (0 if writing else len(data))
        and event["response_sha256"] == _sha(b"" if writing else data)
        and event["csw"] == {"signature": "0x53425355", "tag": tag, "residue": 0, "status": 0},
        "USB command, complete response or successful BOT completion differs",
    )


def _wire(directory: Path, report: JSON, table: bytes, tag: int, images: dict[int, bytes]) -> int:
    session = load_session(directory, report["usb_log"])
    _require(
        session.get("first_failure") is None
        and session.get("completed_operation") == "one-replica-full-install-stage"
        and session.get("replica_stage") == report["replica_stage"]
        and session.get("c031_issued") is False
        and session.get("physical_device_test") is False
        and session.get("guest_code_patch") is False
        and session.get("gdb_physical_memory_mode_restored") == "OK",
        "USB session did not close the exact model-only stage",
    )
    programmed = 0
    # Reuse the existing bounded, sealed, sequence/hash-validating event reader.
    for staging in events(directory, session, "staging"):
        if staging.get("direction") == "OUT" and int_value(staging["length"]) >= SECTOR:
            length = int_value(staging["length"])
            _require(
                length in (SECTOR, 2 * SECTOR, 4 * SECTOR) and programmed + length <= CAPACITY,
                "Extra outgoing system payload",
            )
            data = images[tag][programmed : programmed + length]
            _require(
                staging["data_sha256"] == _sha(data)
                and staging.get("restored_before_cpu_resume") is True
                and staging["before_sha256"] == staging["after_sha256"],
                "Program payload or restored host staging differs",
            )
            programmed += length
    _require(programmed == CAPACITY, "Program data is missing")
    expected = iter(_commands(table, tag, images))
    pending: tuple[bytes, bytes, bool] | None = next(expected)
    count = 0
    for event in events(directory, session, "transactions"):
        if "cdb_hex" not in event:
            _require(
                count == 0 and event.get("kind") == "control",
                "Unexpected control transaction during rewrite",
            )
            continue
        cdb = bytes.fromhex(str_value(event["cdb_hex"]))
        if count == 0 and cdb == bytes.fromhex("120000002400"):
            _bot(event, cdb, bytes.fromhex(str_value(event["response_hex"])), False)
            continue
        if pending is None:
            raise ValueError("Extra transaction after complete rewrite")
        actual, data, writing = pending
        _bot(event, actual, data, writing)
        count += 1
        pending = next(expected, None)
    _require(pending is None, "Blank/program/full readback sequence is incomplete")
    return count


_NAMES = {
    "report": "run/run.json",
    "completion": "completion.json",
    "stage_result": "run/stage-result.json",
    "scope": "closed-review.json",
    "plan": "run/rewrite-attempt/plan.json",
    "complete": "run/rewrite-attempt/complete.json",
    "erase": "run/rewrite-attempt/erase-issued.json",
    "blank": "run/rewrite-attempt/erase-verified.json",
    "program": "run/rewrite-attempt/program-started.json",
    "peers": "run/rewrite-attempt/peers-verified.json",
}


def _initialized_mapper_scope(
    paths: dict[str, Path], refs: JSON, scope: JSON, mapper: JSON
) -> None:
    """Bind the retained initialization and raw delta without relabelling either."""
    _require(
        {"scope_initialization", "scope_delta"} <= set(paths),
        "Initialized mapper requires its retained initialization and delta",
    )
    init = _json(paths["scope_initialization"])
    delta = _json(paths["scope_delta"])
    _require(
        mapper["initialization_sha256"] == refs["scope_initialization"]["sha256"]
        and init["source_nand_sha256"] == mapper["source_sha256"]
        and init["initialized_sha256"] == mapper["initialized_sha256"]
        and init["native_initialization_is_not_host_rewrite"] is True
        and scope.get("initialization_sha256", refs["scope_initialization"]["sha256"])
        == refs["scope_initialization"]["sha256"]
        and scope.get("scope_sha256", refs["scope_delta"]["sha256"])
        == refs["scope_delta"]["sha256"]
        and scope.get("all_mapped_user_blocks_raw_unchanged") is False
        and scope.get("all_outside_selected_pages_data_and_oob_compared") is True
        and scope.get("compared_nand_pages") == NAND_BYTES // 2112
        and scope.get("physical_admission") is False,
        "Initialized mapper does not bind the original strict scope",
    )
    overlays = {row["page"]: bytes.fromhex(row["after_hex"]) for row in init["changed_pages"]}
    _require(
        len(overlays) == len(init["changed_pages"])
        and [
            {
                "page": row["page"],
                "before_sha256": row["before_sha256"],
                "after_sha256": _sha(overlays[row["page"]]),
            }
            for row in init["changed_pages"]
        ]
        == mapper["reinitialized_metadata_pages"],
        "Retained initialization page identities differ",
    )
    changed, data_changed, oob_changed, outside = [], [], [], []
    source_changes = 0
    initialized_hash = hashlib.sha256()
    start, end = mapper["selected_pages"]
    with paths["source_nand"].open("rb") as left, paths["closed_nand"].open("rb") as right:
        for page in range(NAND_BYTES // 2112):
            original, closed = left.read(2112), right.read(2112)
            before = overlays.get(page, original)
            _require(
                len(original) == len(before) == len(closed) == 2112,
                "Incomplete raw mapper page",
            )
            initialized_hash.update(before)
            source_changes += original != closed
            if before != closed:
                changed.append(page)
                if not start <= page < end:
                    outside.append(
                        {
                            "page": page,
                            "before_sha256": _sha(before),
                            "after_sha256": _sha(closed),
                            "before_hex": before.hex(),
                            "after_hex": closed.hex(),
                        }
                    )
            if before[:2048] != closed[:2048]:
                data_changed.append(page)
            if before[2048:] != closed[2048:]:
                oob_changed.append(page)
    _require(
        initialized_hash.hexdigest() == mapper["initialized_sha256"]
        and scope.get("changed_pages") == source_changes
        and [{k: row[k] for k in ("page", "before_sha256", "after_sha256")} for row in outside]
        == [
            {k: row[k] for k in ("page", "before_sha256", "after_sha256")}
            for row in mapper["new_metadata_pages"]
        ]
        and delta
        == {
            "selected_pages": mapper["selected_pages"],
            "changed_pages": changed,
            "data_changed_pages": data_changed,
            "oob_changed_pages": oob_changed,
            "outside": outside,
            "outside_unchanged": False,
            "semantic_review_needed": True,
            "physical_admission": False,
        },
        "Retained initialized raw delta differs from the actual media",
    )


def create_source(
    stages: Sequence[Path], construction: Path, model_qualification: Path, output: Path
) -> JSON:
    """Publish a new explicit receipt from already closed actual source files."""
    _require(len(stages) == 3 and not output.exists(), "New receipt and three stages required")
    rows = []
    for directory in stages:
        refs = {name: _reference(directory / rel) for name, rel in _NAMES.items()}
        report = _json(directory / _NAMES["report"])
        completion = _json(directory / _NAMES["completion"])
        result = report["replica_stage"]["rewrite_result"]
        refs["source_nand"] = _reference(Path(completion["source_nand"]))
        refs["closed_nand"] = _reference(Path(report["nand"]["path"]))
        refs["model_receipt"] = _reference(Path(report["qemu_identity"]["receipt"]["path"]))
        refs["target"] = _reference(directory / "run/rewrite-attempt/target-full.bin")
        for key in result["protected_peers"]:
            refs["peer_" + key] = _reference(directory / f"run/rewrite-attempt/peer-{key}-full.bin")
        session_path = directory / "run" / report["usb_log"]["path"]
        refs["usb_session"] = _reference(session_path)
        session = load_session(directory / "run", report["usb_log"])
        refs["usb_events"] = _reference(
            directory / "run" / str_value(object_value(session["event_log"])["path"])
        )
        mapper = directory / "native-mapper-review.json"
        if mapper.exists():
            refs["native_mapper"] = _reference(mapper)
        scope = _json(directory / "closed-review.json")
        if "initialization_sha256" in scope or (
            mapper.exists() and "initialization_sha256" in _json(mapper)
        ):
            refs["scope_initialization"] = _reference(directory / "run/native-initialization.json")
            refs["scope_delta"] = _reference(directory / "run/nand-scope.json")
        rows.append(refs)
    record = {
        "schema": SCHEMA,
        "model_only": True,
        "physical_write_authorized": False,
        "qualification_scope": SCOPE,
        "construction": _reference(construction),
        "model_qualification": _reference(model_qualification),
        "stages": rows,
    }
    candidate = _json(construction)["target"]["image_sha256"]
    # Validate before publishing; no unverified aggregate is made to look complete.
    _validate(record, candidate, None, None, None, False)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")
    return record


def validate_source(
    report: Path,
    *,
    candidate_sha256: str,
    model_sha256: str | None = None,
    source_sha256: str | None = None,
    stopped_nand: Path | None = None,
    zero_write: bool = False,
) -> JSON:
    """Return original input and final closed identities, never V1-shaped facts."""
    before = _identity(report)
    result = _validate(
        _json(report), candidate_sha256, model_sha256, source_sha256, stopped_nand, zero_write
    )
    result["receipt_sha256"] = _digest(report)
    _require(_identity(report) == before, "Aggregate changed during validation")
    return result


def _validate(
    record: JSON,
    candidate_sha: str,
    model_sha: str | None,
    source_sha: str | None,
    stopped_nand: Path | None,
    zero_write: bool,
) -> JSON:
    _require(not zero_write, "Erase/full-program proof is not zero-System-write verification")
    _require(
        set(record)
        == {
            "schema",
            "model_only",
            "physical_write_authorized",
            "qualification_scope",
            "construction",
            "model_qualification",
            "stages",
        }
        and record["schema"] == SCHEMA
        and record["model_only"] is True
        and record["physical_write_authorized"] is False
        and record["qualification_scope"] == SCOPE
        and len(record["stages"]) == 3,
        "Explicit three-stage model source required",
    )
    files = _Files()
    construction = _json(files.open(record["construction"]))
    q = _json(files.open(record["model_qualification"]))
    _qualification(q)
    _require(
        construction["schema"] == "aspex.firmware.full-replica-plan.v1"
        and construction["capacity_bytes"] == CAPACITY
        and construction["sector_bytes"] == SECTOR
        and construction["target"]["image_sha256"] == _hash(candidate_sha)
        and construction["physical_device_admission"] is False
        and construction["device_writes_performed"] is False,
        "Construction does not bind this candidate and exact capacity",
    )
    replicas = {r["tag"]: r for r in construction["replicas"]}
    _require(
        set(replicas) == set(ORDER)
        and len(construction["replicas"]) == 3
        and all(r["capacity_bytes"] == CAPACITY for r in replicas.values()),
        "Construction requires all distinct replicas",
    )
    current = {f"{tag:02x}": replicas[tag]["preimage_sha256"] for tag in ORDER}
    target_hashes = {f"{tag:02x}": replicas[tag]["image_sha256"] for tag in ORDER}
    previous = source_sha
    initial = None
    first_identity: JSON | None = None
    counts = []
    mapper_stages = []
    for index, (tag, refs) in enumerate(zip(ORDER, record["stages"], strict=True)):
        expected_refs = set(_NAMES) | {
            "source_nand",
            "closed_nand",
            "model_receipt",
            "target",
            "usb_session",
            "usb_events",
        }
        expected_refs |= {"peer_" + f"{peer:02x}" for peer in ORDER if peer != tag}
        if "scope_initialization" in refs:
            expected_refs |= {"scope_initialization", "scope_delta"}
        if "native_mapper" in refs:
            expected_refs.add("native_mapper")
        _require(set(refs) == expected_refs, "Incomplete or extra stage source references")
        paths = {name: files.open(ref) for name, ref in refs.items()}
        values = {name: _json(paths[name]) for name in _NAMES}
        run, completion, stage = (values[n] for n in ("report", "completion", "stage_result"))
        result = stage["rewrite_result"]
        medium, deploy = run["nand"], run["deployment"]
        key = f"{tag:02x}"
        if previous is None:
            previous = run["seed_sha256"]
        if initial is None:
            initial = previous
        _require(
            run["schema"] == "aspex.private.runtime-replica-stage.v1"
            and run["status"] == "replica-stage-completed-and-readback-verified"
            and run.get("error") is None
            and run["exit_code"] == 0
            and run["process_exit_before_cleanup"] == 0
            and run["seed_unchanged"] is True
            and run["physical_device_test"] is False
            and run["data_volume_formatted"] is False
            and run["input_seed_overwritten"] is False
            and run["candidate_sha256"] == candidate_sha
            and run["qemu_sha256"] == q["model_binary_sha256"]
            and run["updater_sha256"] == q["updater_sha256"]
            and (model_sha is None or run["qemu_sha256"] == model_sha)
            and run["seed_sha256"] == medium["before_sha256"] == previous
            and refs["source_nand"]["sha256"] == previous
            and refs["closed_nand"]["sha256"] == medium["after_sha256"]
            and medium["bytes"]
            == refs["source_nand"]["bytes"]
            == refs["closed_nand"]["bytes"]
            == NAND_BYTES,
            "Stage is not the exact unchanged input and normally closed output",
        )
        identity, build = run["qemu_identity"], _json(paths["model_receipt"])
        _require(
            identity["model_revision"] == build["model_revision"] == "nand-program-bits-v5"
            and build["completed"] is True
            and build["fresh_objects"] is True
            and build["binary_sha256"] == run["qemu_sha256"]
            and identity["binary_sha256"] == run["qemu_sha256"]
            and identity["receipt"]["sha256"] == refs["model_receipt"]["sha256"]
            and identity["source_lock_sha256"]
            == build["source_lock_sha256"]
            == q["model_source_lock_sha256"],
            "Not the qualified v5 model",
        )
        _require(
            identity["vendor_manifest_sha256"] == q["model_source_lock_sha256"],
            "Model vendor manifest differs",
        )
        if first_identity is None:
            first_identity = identity
        _require(identity == first_identity, "Stage model build identity changed")
        _require(
            completion["exit"] == completion["qemu_exit"] == 0
            and completion["source_unchanged"] is True
            and completion["source_nand_sha256"] == previous
            and completion["closed_nand_sha256"] == medium["after_sha256"]
            and completion["run_sha256"] == refs["report"]["sha256"]
            and completion["stage_result_sha256"] == refs["stage_result"]["sha256"]
            and stage == run["replica_stage"]
            and stage["selected_tag"] == tag
            and result == values["complete"]
            and result["selected_tag"] == tag
            and result["revision"]
            == construction["target"]["revision"]
            == construction["base"]["revision"]
            and result["status"] == "model-replica-rewritten-and-verified"
            and result["schema"] == "aspex.model-system-rewrite.v1"
            and result["model_only"] is True
            and result["physical_write_authorized"] is False
            and result["physical_acceptance_proven"] is False
            and result["model_process_closed"] is False
            and result["c031_issued"] is False,
            "Stage receipts, order or independent closure disagree",
        )
        _require(
            run["all_three_candidate_replicas_verified"] is (index == 2)
            and completion["all_three_candidate_replicas_verified"] is (index == 2)
            and deploy["stage_is_not_complete_install"] is (index != 2)
            and deploy["source_nand_sha256"] == previous
            and deploy["construction_sha256"] == record["construction"]["sha256"],
            "Partial stage mislabeled as complete installation",
        )
        if index:
            prior = record["stages"][index - 1]
            _require(
                deploy["predecessor"]["sha256"] == prior["completion"]["sha256"],
                "Predecessor completion binding differs",
            )
        else:
            _require(deploy["predecessor"] is None, "Unexpected preceding stage")
        bindings = result["bindings"]
        _require(
            bindings["model_binary_sha256"] == run["qemu_sha256"]
            and bindings["model_source_lock_sha256"] == q["model_source_lock_sha256"]
            and bindings["source_nand_sha256"] == previous
            and bindings["input_receipt_sha256"] == record["construction"]["sha256"],
            "Rewrite input bindings differ",
        )
        table = bytes.fromhex(result["logical_table_hex"])
        _require(
            _sha(table) == construction["logical_table_sha256"] == q["logical_table_sha256"],
            "Logical-drive table changed",
        )
        drivers = {d.tag: d for d in logical_table(table) if d.tag in ORDER}
        _require(
            result["selected_drive"] == drivers[tag].number
            and replicas[tag]["drive"] == drivers[tag].number,
            "Selected drive differs from registered tag",
        )
        data = paths["target"].read_bytes()
        target = result["target"]
        extent = construction["target"]["image_bytes"]
        _require(
            len(data) == CAPACITY
            and 0 < extent <= CAPACITY
            and refs["target"]["sha256"] == target_hashes[key] == target["full_sha256"]
            and _sha(data[:extent]) == target["image_sha256"] == candidate_sha
            and target["image_bytes"] == extent
            and target["capacity_bytes"] == CAPACITY
            and _sha(data[extent:])
            == target["tail_sha256"]
            == replicas[tag]["preserved_suffix_sha256"],
            "Target image or suffix differs",
        )
        expected_peers = {k: v for k, v in current.items() if k != key}
        peers = result["protected_peers"]
        _require(
            set(peers) == set(expected_peers)
            and {k: v["full_sha256"] for k, v in peers.items()} == expected_peers
            and values["peers"] == peers,
            "Protected peer identity changed",
        )
        images = {tag: data}
        for peer in ORDER:
            if peer == tag:
                continue
            pkey = f"{peer:02x}"
            pdata = paths["peer_" + pkey].read_bytes()
            p = peers[pkey]
            expected_prefix = (
                construction["target"] if peer in ORDER[:index] else construction["base"]
            )
            _require(
                len(pdata) == CAPACITY
                and refs["peer_" + pkey]["sha256"] == expected_peers[pkey]
                and p["capacity_bytes"] == CAPACITY
                and p["image_bytes"] == expected_prefix["image_bytes"]
                and p["image_sha256"] == expected_prefix["image_sha256"]
                and _sha(pdata[: p["image_bytes"]]) == p["image_sha256"]
                and _sha(pdata[p["image_bytes"] :]) == p["tail_sha256"],
                "Protected peer bytes or extent differ",
            )
            images[peer] = pdata
        current[key] = target_hashes[key]
        _require(
            stage["expected_full_images"] == deploy["expected_full_images"] == current
            and result["programmed_sectors"] == CAPACITY // SECTOR
            and result["target_full_readback_matches"] is True
            and result["protected_peers_full_readback_match"] is True
            and values["blank"] == {"capacity_bytes": CAPACITY}
            and values["program"] == {"first_sector": 0}
            and values["erase"] == {"cdb_hex": bytes([0xC1, 0x2F, tag]).ljust(16, b"\0").hex()}
            and set(values["plan"])
            == set(result)
            - {
                "status",
                "programmed_sectors",
                "target_full_readback_matches",
                "protected_peers_full_readback_match",
                "c031_issued",
                "model_process_closed",
                "physical_acceptance_proven",
            }
            and all(result.get(k) == v for k, v in values["plan"].items()),
            "Erase, complete program or complete readback receipt differs",
        )
        scope = values["scope"]
        _require(
            scope["source_sha256"] == previous and scope["closed_sha256"] == medium["after_sha256"],
            "Actual stage input/output scope was not preserved",
        )
        if "native_mapper" in refs:
            _require(
                run["updater_sha256"] == MAPPER_UPDATER_SHA256,
                "Native mapper selector requires the reviewed original updater",
            )
            mapper = review_mapper_checkpoint(
                paths["source_nand"],
                paths["closed_nand"],
                tag,
                initialization=paths.get("scope_initialization"),
            )
            _require(
                _json(paths["native_mapper"]) == mapper
                and mapper["source_sha256"] == previous
                and mapper["closed_sha256"] == medium["after_sha256"]
                and scope["outside_selected_pages_vs_source"] == mapper["outside_pages"],
                "Native mapper scope is not the independently recomputed checkpoint",
            )
            if "initialization_sha256" in mapper:
                _initialized_mapper_scope(paths, refs, scope, mapper)
            elif "scope_initialization" in refs:
                init, delta = _json(paths["scope_initialization"]), _json(paths["scope_delta"])
                expected_outside = {
                    row["page"]: (row["before_sha256"], row["after_sha256"])
                    for row in mapper["new_metadata_pages"]
                }
                _require(
                    scope["initialization_sha256"] == refs["scope_initialization"]["sha256"]
                    and scope["scope_sha256"] == refs["scope_delta"]["sha256"]
                    and init["source_nand_sha256"] == previous
                    and init["native_initialization_is_not_host_rewrite"] is True
                    and init["changed_pages"] == []
                    and delta["selected_pages"] == mapper["selected_pages"]
                    and {
                        row["page"]: (row["before_sha256"], row["after_sha256"])
                        for row in delta["outside"]
                    }
                    == expected_outside,
                    "Mapper checkpoint does not match its retained raw scope",
                )
            mapper_stages.append(tag)
        else:
            _require(
                scope["outside_selected_pages_vs_source"] == [],
                "Unexplained changes outside the selected System replica",
            )
            if "scope_initialization" in refs:
                init, delta = _json(paths["scope_initialization"]), _json(paths["scope_delta"])
                _require(
                    scope["initialization_sha256"] == refs["scope_initialization"]["sha256"]
                    and scope["scope_sha256"] == refs["scope_delta"]["sha256"]
                    and init["source_nand_sha256"] == previous
                    and init["native_initialization_is_not_host_rewrite"] is True,
                    "Derived scope inputs differ",
                )
                start, end = delta["selected_pages"]
                _require(
                    0 <= start < end <= 65536 and end - start == CAPACITY // SECTOR,
                    "Invalid selected raw-page range",
                )
                initial_outside = {
                    x["page"]: x for x in init["changed_pages"] if not start <= x["page"] < end
                }
                final_outside = {x["page"]: x for x in delta["outside"]}
                _require(
                    set(final_outside)
                    == set(initial_outside)
                    == {p for p in delta["changed_pages"] if not start <= p < end},
                    "Unexplained derived outside page",
                )
                for page, old in initial_outside.items():
                    new = final_outside[page]
                    _require(
                        _sha(bytes.fromhex(old["after_hex"])) == new["before_sha256"]
                        and old["before_sha256"] == new["after_sha256"],
                        "Derived outside page did not return to its exact source",
                    )
            else:
                _require(
                    scope.get("all_mapped_user_blocks_raw_unchanged") is True
                    and scope.get("direct_raw_full_images") == current,
                    "Complete direct scope review required",
                )
        _require(
            paths["usb_session"].parent == paths["report"].parent
            and paths["usb_session"].name == run["usb_log"]["path"],
            "USB session does not belong to stage",
        )
        session = load_session(paths["report"].parent, run["usb_log"])
        _require(
            paths["usb_events"].parent == paths["report"].parent
            and paths["usb_events"].name == str_value(object_value(session["event_log"])["path"]),
            "USB event stream does not belong to stage",
        )
        counts.append(_wire(paths["report"].parent, run, table, tag, images))
        previous = medium["after_sha256"]
    _require(current == target_hashes, "Not all replicas contain the new full images")
    if stopped_nand is not None:
        _require(
            stopped_nand.is_file()
            and not stopped_nand.is_symlink()
            and stopped_nand.stat().st_size == NAND_BYTES
            and _digest(stopped_nand) == previous,
            "Stopped NAND differs from final closure",
        )
    files.unchanged()
    return {
        "schema": SCHEMA,
        "source_nand_sha256": initial,
        "final_nand_sha256": previous,
        "candidate_sha256": candidate_sha,
        "base_image_sha256": construction["base"]["image_sha256"],
        "model_identity": first_identity,
        "model_source_lock_sha256": q["model_source_lock_sha256"],
        "model_sha256": q["model_binary_sha256"],
        "raw_sha256": previous,
        "raw_bytes": NAND_BYTES,
        "full_replica_sha256": current,
        "verified_command_counts": counts,
        "model_only": True,
        "physical_write_authorized": False,
        "qualification_scope": SCOPE,
        "mechanism_qualification_sha256": record["model_qualification"]["sha256"],
        "mechanism_tested_candidate_sha256": q["target_sb_sha256"],
        "this_candidate_proven_by_actual_stages": True,
        "native_mapper_checkpoint_tags": mapper_stages,
    }
