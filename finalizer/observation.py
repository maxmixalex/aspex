"""Bounded, read-only observations of the separately built early F diagnostic.

This module never starts a model or supplies a guest call, return or register.
Only real stops can complete observations; source bindings are checked first.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import struct
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from finalizer.content import BUFFER_BYTES, BUFFER_OFFSET, CONTENT_FIELDS, ContentEvidence
from finalizer.event_codec import Encoder
from finalizer.fault_chain import LockFaultEvidence, return_class
from finalizer.file_identity import FileIdentityEvidence
from finalizer.name_evidence import NameEvidence
from finalizer.pager_identity import ExpandedPageEvidence
from finalizer.profile import (
    BASE,
    ENTRY,
    ENTRY_HOOK_VA,
    EXTERNAL_CALLS,
    FILE_IDENTITY_POINTS,
    LOCK_FAULT_PC,
    LOCK_FAULT_POINTS,
    MAX_PAGE_END,
    OLD_PAGE_END,
    ORIGINAL_SHA,
    PAGER_LAYOUT_BINDINGS,
    PAGER_POINTS,
    RAW_DIRECTORY_POINTS,
    STAGE_OPEN_MODES,
    STOCK_TASK_BINDINGS,
    UPDATE_CONSTRUCTOR_RETURN,
    UPDATE_IO_POINTS,
)
from finalizer.raw_directory import RawDirectoryEvidence, RawSlot
from finalizer.stock_tasks import collect as collect_stock_tasks
from finalizer.update_io import UpdateIOEvidence
from finalizer.usb_admission import AdmissionCaptured
from finalizer.usb_admission import collect as collect_usb_admission
from firmware.compatibility import profile_bytes
from firmware.sb_gate import GateReport, inspect
from tools.model_checkpoint import digest
from tools.run_resources import atomic_json, check_reserve

ARENA_BYTES = 20480
PREFIX_BYTES = 4096
CANARY = 0x464E4341
DIRECTORY_END = 0xF030501F
STATE_FIELDS = (
    "magic",
    "phase",
    "flags",
    "fs_status",
    "cwd_status",
    "surface_status",
    "display_status",
    "keyboard_status",
    "keyboard_flags",
    "reason_status",
    "reason",
    "last_key",
    "key_count",
    "incoming_sp",
    "incoming_lr",
)
INVENTORY_FIELDS = (
    "first_status",
    "next_status",
    "close_status",
    "status",
    "handle",
    "seen",
    "owns_handle",
    "directory_end_observed",
)
OWN_POINTS = (
    "ax_fence_entry",
    "ax_fence_allocate",
    "ax_fence_run",
    "ax_fence_probe_record",
    "ax_fence_file_record",
    "ax_fence_content_record",
    "ax_fence_pass_record",
    "ax_fence_released",
    "ax_fence_park",
)


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def signed(value: int) -> int:
    return value if value < 0x80000000 else value - 0x100000000


class ReadOnlyRSP(Protocol):
    seq: int

    def regs(self) -> dict[str, int]: ...
    def reg(self, index: int) -> int: ...
    def word(self, address: int) -> int: ...
    def read(self, address: int, size: int) -> bytes: ...
    def bp(self, address: int, enabled: bool = True) -> None: ...
    def command(self, body: str) -> str: ...
    def system_registers(self) -> dict[str, str]: ...


class Bindings:
    def __init__(self, directory: Path) -> None:
        self.directory = directory.resolve(strict=True)
        self.candidate = self.directory / "aspex-finalizer-diagnostic-rev19148.sb"
        self.receipt = json.loads((self.directory / "candidate.json").read_text())
        self.path = self.directory / "observation-bindings.json"
        self.data = json.loads(self.path.read_text())
        require(self.receipt["status"] == "built-and-verified", "Incomplete candidate")
        require(
            self.receipt["stage"] == self.data["stage"] and self.data["stage"] in STAGE_OPEN_MODES,
            "Different F stage",
        )
        self.open_mode = STAGE_OPEN_MODES[self.data["stage"]]
        require(
            self.receipt.get("file_open_mode", "r")
            == self.data.get("file_open_mode", "r")
            == self.open_mode,
            "Diagnostic open mode differs",
        )
        require(self.receipt["original_sha256"] == ORIGINAL_SHA, "Original firmware pin")
        require(self.receipt["observation_bindings_sha256"] == digest(self.path), "Binding receipt")
        require(self.data["schema"] == "aspex.finalizer.observation-bindings.v1", "Binding schema")
        require(
            self.receipt["candidate_sha256"]
            == self.data["candidate_sha256"]
            == digest(self.candidate),
            "Candidate digest",
        )
        require(self.data["binary_sha256"] == self.receipt["addon_sha256"], "Addon digest")
        require(
            (self.data["arena_bytes"], self.data["prefix_bytes"], self.data["stack_bytes"])
            == (20480, 4096, 16384),
            "Arena layout",
        )
        preserve = self.receipt["image_layout"] == "preserved-original-gap"
        require(
            (
                preserve
                and self.receipt["pager_bounds_unchanged"]
                and self.receipt["pager_page_end_after"] == OLD_PAGE_END
            )
            or (
                self.receipt["image_layout"] == "f4-single-page-expansion"
                and not self.receipt["pager_bounds_unchanged"]
                and self.receipt["pager_page_end_after"] == MAX_PAGE_END
            ),
            "Unexpected image layout",
        )
        require(
            self.receipt["pager_page_end_before"] == OLD_PAGE_END
            and self.receipt["paged_coarse_tables_before"]
            == self.receipt["paged_coarse_tables_after"]
            == 6,
            "Original fixed-image pager table extent changed",
        )
        require(
            not any(
                self.receipt[key]
                for key in (
                    "runtime_linked",
                    "journal_linked",
                    "uninstall_apply_available",
                    "normal_aspex_hooks_installed",
                )
            ),
            "Unexpected linked mutation path",
        )
        self.gate: GateReport = {}
        self.sections = inspect(self.candidate.read_bytes(), self.gate)
        self.addon_end = ENTRY + self.receipt["addon_bytes"]
        addon = self.sections["hvmi"][ENTRY - BASE : self.addon_end - BASE]
        require(
            hashlib.sha256(addon).hexdigest() == self.data["binary_sha256"], "Actual embedded addon"
        )
        self.points: dict[str, dict[str, Any]] = self.data["points"]
        require(
            set(self.points)
            == (
                set(OWN_POINTS) - ({"ax_fence_content_record"} if self.open_mode == "r+" else set())
            )
            | set(EXTERNAL_CALLS)
            | {"forbidden_original_resume"},
            "Point allowlist",
        )
        require(self.points["ax_fence_entry"]["address"] == ENTRY, "F entry")
        require(
            self.points["forbidden_original_resume"]["address"] == ENTRY_HOOK_VA + 8,
            "Original continuation",
        )
        for name, point in self.points.items():
            address = point["address"]
            require(isinstance(address, int) and address % 2 == 0, "Point alignment")
            if name in OWN_POINTS:
                require(ENTRY <= address < self.addon_end, "Point outside immutable addon")
            if name in EXTERNAL_CALLS:
                require(address == EXTERNAL_CALLS[name] & ~1, "Original function address")
            require(len(bytes.fromhex(point["bytes_hex"])) == 8, "Fingerprint length")
            require(self.code(address).hex() == point["bytes_hex"], "Source fingerprint: " + name)
        require(
            self.code(self.points["ax_fence_park"]["address"])[:4] == bytes.fromhex("feffffea"),
            "Terminal park must be the exact ARM self-branch",
        )

    def code(self, address: int) -> bytes:
        return profile_bytes(
            self.sections, self.gate, BASE, "host" if address < 0x100000 else "hvmi", address, 8
        )

    def raw_directory_points(self) -> dict[str, dict[str, Any]]:
        points = {}
        for name, (address, expected) in RAW_DIRECTORY_POINTS.items():
            require(self.code(address).hex() == expected, "Raw directory source binding: " + name)
            points[name] = {"address": address, "bytes_hex": expected}
        return points

    def file_identity_points(self) -> dict[str, dict[str, Any]]:
        points = {}
        original = dict(FILE_IDENTITY_POINTS)
        if self.open_mode == "r+":
            original["file_constructor_return"] = UPDATE_CONSTRUCTOR_RETURN
        for name, (address, expected) in original.items():
            require(self.code(address).hex() == expected, "File identity source binding: " + name)
            points[name] = {"address": address, "bytes_hex": expected}
        return points

    def original_io_points(self) -> dict[str, dict[str, Any]]:
        require(self.open_mode == "r+", "Original I/O diagnostics require exact r+ stage")
        points = {}
        for name, (address, expected) in UPDATE_IO_POINTS.items():
            require(self.code(address).hex() == expected, "Original I/O source binding: " + name)
            points[name] = {"address": address, "bytes_hex": expected}
        require(
            self.data.get("original_io_points") == points,
            "Original I/O points differ from image binding",
        )
        return points

    def expanded_page_points(self) -> dict[str, dict[str, Any]]:
        points = {}
        for name, (address, expected) in (PAGER_POINTS | PAGER_LAYOUT_BINDINGS).items():
            require(self.code(address).hex() == expected, "Expanded pager source binding: " + name)
            points[name] = {
                "address": address,
                "bytes_hex": expected,
                "active_point": name in PAGER_POINTS,
            }
        return points

    def lock_fault_points(self) -> dict[str, dict[str, Any]]:
        require(self.open_mode == "r+", "Lock diagnostic requires the existing-update stage")
        for key, profile in (
            ("lock_fault_points", LOCK_FAULT_POINTS),
            ("stock_task_layout_bindings", STOCK_TASK_BINDINGS),
        ):
            expected = {}
            for name, (address, code) in profile.items():
                require(self.code(address).hex() == code, "Lock/task source binding: " + name)
                expected[name] = {"address": address, "bytes_hex": code}
            require(self.data.get(key) == expected, "Lock/task diagnostic image binding differs")
        return self.data["lock_fault_points"]  # type: ignore[no-any-return]


class Journal:
    """Streaming evidence with explicit hard bounds and a complete gzip trailer."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.raw = path.open("xb")
        self.stream = gzip.GzipFile(fileobj=self.raw, mode="wb", mtime=0, compresslevel=1)
        self.count = self.bytes = 0
        self.hash = hashlib.sha256()
        self.closed = self.failed = False
        self.kinds: Counter[str] = Counter()

    def append(self, value: dict[str, Any]) -> None:
        require(not self.closed and not self.failed, "Closed or failed journal")
        try:
            data = (json.dumps(value, separators=(",", ":")) + "\n").encode()
            require(
                len(data) <= 16384
                and self.count < 500000
                and self.bytes + len(data) <= 128 * 1024 * 1024,
                "Observation budget exhausted; run incomplete",
            )
            if self.count % 256 == 0:
                check_reserve(self.path.parent)
            require(self.stream.write(data) == len(data), "Short observation write")
            self.hash.update(data)
            self.count += 1
            self.bytes += len(data)
            self.kinds[value["kind"]] += 1
            self.stream.flush()
        except BaseException:
            self.failed = True
            raise

    def close(self) -> None:
        if not self.closed:
            try:
                self.stream.close()
                self.raw.flush()
                os.fsync(self.raw.fileno())
            except BaseException:
                self.failed = True
                raise
            finally:
                self.raw.close()
                self.closed = True

    def summary(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "records": self.count,
            "uncompressed_bytes": self.bytes,
            "uncompressed_sha256": self.hash.hexdigest(),
            "counts": dict(self.kinds),
            "closed": self.closed,
            "failed": self.failed,
            "gzip_sha256": digest(self.path) if self.closed else None,
        }


@dataclass
class Pending:
    name: str
    registers: dict[str, int]
    thread: int
    sequence: int
    allocation_count: int
    parent_sequence: int | None = None


class FenceObserver:
    def __init__(
        self,
        rsp: ReadOnlyRSP,
        bindings: Bindings,
        out: Path,
        *,
        raw_directory: bool = False,
        file_identity: bool = False,
        usb_admission_only: bool = False,
    ) -> None:
        self.r = rsp
        self.bindings = bindings
        self.out = out
        self.usb_admission_only = usb_admission_only
        self.usb_admission: dict[str, Any] | None = None
        # Verify optional original points before opening an evidence stream.
        self.raw_points = bindings.raw_directory_points() if raw_directory else {}
        self.raw_directory = RawDirectoryEvidence() if raw_directory else None
        require(
            not file_identity or raw_directory, "File identity needs raw directory observations"
        )
        self.file_points = bindings.file_identity_points() if file_identity else {}
        self.file_identity = FileIdentityEvidence(bindings.open_mode) if file_identity else None
        self.names = NameEvidence() if file_identity else None
        self.current_name: dict[str, Any] | None = None
        self.content = ContentEvidence(out) if file_identity and bindings.open_mode == "r" else None
        self.io_points = (
            bindings.original_io_points() if file_identity and bindings.open_mode == "r+" else {}
        )
        self.update_io = UpdateIOEvidence() if self.io_points else None
        self.lock_fault: LockFaultEvidence | None = None
        self.lock_points: dict[str, dict[str, Any]] = {}
        self.lock_names: dict[int, str] = {}
        self.lock_page_names: dict[int, str] = {}
        self.task_lists: dict[str, dict[str, Any]] = {}
        if self.io_points and "lock_fault_points" in bindings.data:
            self.lock_points = bindings.lock_fault_points()
            page = LOCK_FAULT_PC & ~4095
            self.lock_fault = LockFaultEvidence(
                bindings.sections["hvmi"][page - BASE : page - BASE + 4096]
            )
        self.pass_number = 0
        self.pass_summaries: list[dict[str, Any]] = []
        self.file_state: dict[str, int] | None = None
        self.page_points: dict[str, dict[str, Any]] = {}
        self.page_names: dict[int, str] = {}
        self.expanded_page: ExpandedPageEvidence | None = None
        self.text_end = ENTRY
        if file_identity and bindings.receipt["image_layout"] == "f4-single-page-expansion":
            text = next(
                section
                for section in bindings.receipt["allocated_addon_sections"]
                if section["name"] == ".text"
            )
            self.text_end = text["address"] + text["bytes"]
            require(
                text["address"] == ENTRY and self.text_end <= OLD_PAGE_END,
                "This observer requires all F instructions within the original page",
            )
            self.page_points = bindings.expanded_page_points()
            self.expanded_page = ExpandedPageEvidence(
                bindings.sections["hvmi"][OLD_PAGE_END - BASE : OLD_PAGE_END - BASE + 4096]
            )
        self.journal = Journal(out / "fence-events.jsonl.gz")
        self.event_encoder = Encoder() if bindings.open_mode == "r+" else None
        self.static = {
            bindings.points[name]["address"]: name
            for name in ("ax_fence_entry", "forbidden_original_resume", "ax_fence_park")
        }
        self.active: set[int] = set()
        self.pending: list[Pending] = []
        self.entry: dict[str, Any] | None = None
        self.arena: int | None = None
        self.allocation: dict[str, Any] | None = None
        self.guard: dict[str, Any] | None = None
        self.terminal: dict[str, int] | None = None
        self.pre_release: dict[str, Any] | None = None
        self.released = self.done = self.closed = False
        self.failed: str | None = None
        self.seen = 0
        self.last_next = 0
        self.directory_hash = hashlib.sha256()
        self.calls: Counter[str] = Counter()
        self.returns: Counter[str] = Counter()
        self.deferred: Counter[int] = Counter()
        self.f6_returned = False
        self.directory_close_returns = 0
        try:
            self.sync_points()
        except BaseException:
            self.journal.close()
            raise

    def record(self, kind: str, **fields: Any) -> None:
        event = {"kind": kind, "wire_seq": self.r.seq, **fields}
        for row in self.event_encoder.push(event) if self.event_encoder else [event]:
            self.journal.append(row)

    def sync_points(self) -> None:
        if self.expanded_page is not None and self.entry is not None:
            self.page_names = {
                self.page_points[name]["address"]: name for name in self.expanded_page.wanted()
            }
        if self.lock_fault is not None and self.entry is not None:
            self.lock_names = {
                self.lock_points[name]["address"]: name for name in self.lock_fault.wanted()
            }
            self.lock_page_names = {
                self.page_points[name]["address"]: name for name in self.lock_fault.pager_wanted()
            }
        wanted = (
            set(self.static)
            | set(self.page_names)
            | set(self.lock_names)
            | set(self.lock_page_names)
            | {call.registers["r14"] & ~1 for call in self.pending}
            | (self.update_io.wanted_returns() if self.update_io else set())
        )
        for address in sorted(self.active - wanted):
            self.r.bp(address, False)
            self.active.remove(address)
        for address in sorted(wanted - self.active):
            self.r.bp(address)
            self.active.add(address)

    def task_snapshot(self, label: str) -> None:
        require(label not in self.task_lists, "Repeated original task snapshot")
        self.task_lists[label] = collect_stock_tasks(
            self.r, lambda kind, row: self.record(kind, snapshot=label, **row)
        )

    def matches_code(self, address: int) -> bool:
        try:
            actual = self.r.read(address, 8)
        except RuntimeError as error:
            # This exact target response can precede a legitimate page fault.
            # Preserve the first stop, take one ordinary step, and retry only
            # on a later natural arrival. Transport/other errors remain fatal.
            if error.args != (("memory read", hex(address), 8, "E14"),):
                raise
            self.deferred[address] += 1
            self.record("instruction_unavailable", address=address, response="E14")
            require(self.deferred[address] <= 16, "Repeated unavailable instruction")
            return False
        require(
            actual == self.bindings.code(address),
            f"Live instruction binding differs at {address:#x}",
        )
        return True

    def handles(self, handle: int | None = None) -> dict[str, Any]:
        """Flat raw records only; no interpretation or pointer chasing inside them."""
        result: dict[str, Any] = {}
        try:
            table, count = self.r.word(0x1F87C), self.r.word(0x24068)
            result.update(
                table=table, count=count, typed_directory_flag_hex=self.r.read(0x480C, 1).hex()
            )
            if not (0x1000 <= table < 0x4000000 and table % 4 == 0 and 0 < count <= 4096):
                result["unavailable"] = "handle table outside diagnostic read bound"
                return result
            result["cwd_record_hex"] = self.r.read(table, 44).hex()
            if handle is not None and 0 <= handle < count and table + handle * 44 + 44 <= 0x4000000:
                result.update(
                    handle=handle,
                    record_address=table + handle * 44,
                    record_hex=self.r.read(table + handle * 44, 44).hex(),
                )
        except RuntimeError as error:
            result["unavailable"] = str(error)
        return result

    def arena_state(self) -> dict[str, Any]:
        require(self.arena is not None and not self.released, "No live arena")
        assert self.arena is not None
        raw = self.r.read(self.arena + 48, 92)
        state = {
            "state": dict(zip(STATE_FIELDS, struct.unpack("<15I", raw[:60]), strict=True)),
            "inventory": dict(zip(INVENTORY_FIELDS, struct.unpack("<8I", raw[60:]), strict=True)),
            "raw_hex": raw.hex(),
            "canary": self.r.word(self.arena + PREFIX_BYTES),
        }
        if self.file_identity is not None:
            state["file"] = self.read_file_state()
        return state

    def read_file_state(self) -> dict[str, int]:
        require(self.arena is not None and not self.released, "No live file-state arena")
        assert self.arena is not None
        fields = (
            "open_status",
            "close_status",
            "status",
            "handle",
            "attempted",
            "opened",
            "closed",
            "owns_handle",
        )
        return dict(
            zip(fields, struct.unpack("<8I", self.r.read(self.arena + 180, 32)), strict=True)
        )

    def exact_handle(self, handle: int) -> tuple[dict[str, Any], bytes]:
        captured = self.handles(handle)
        require(
            "record_hex" in captured and "unavailable" not in captured,
            "Original file handle record unavailable",
        )
        return captured, bytes.fromhex(captured["record_hex"])

    def complete_call(self, call: Pending, registers: dict[str, int], count: int) -> None:
        result: dict[str, Any] = {
            "name": call.name,
            "entry_wire_seq": call.sequence,
            "registers": registers,
            "return_signed": signed(registers["r0"]),
            "allocation_count_before": call.allocation_count,
            "allocation_count_after": count,
        }
        self.returns[call.name] += 1
        if call.name == "file_constructor":
            assert self.file_identity is not None
            captured, raw = self.exact_handle(call.registers["r0"])
            self.file_identity.constructed(call.registers["r0"], registers["r0"], raw)
            result.update(raw_handles=captured, parent_entry_wire_seq=call.parent_sequence)
        elif call.name == "open_readonly" and self.file_identity is not None:
            captured, opened_raw = (
                self.exact_handle(registers["r0"]) if signed(registers["r0"]) >= 0 else ({}, None)
            )
            result.update(
                raw_handles=captured,
                file_identity=self.file_identity.opened(registers["r0"], opened_raw),
            )
            if self.content is not None and signed(registers["r0"]) >= 0:
                require(self.current_name is not None, "Open has no selected raw name evidence")
                assert self.current_name is not None
                self.content.opened(result["file_identity"], self.current_name)
        elif call.name == "read_original" and self.content is not None:
            self.content.returned(registers["r0"], self.r.seq)
        elif call.name == "raw_directory_slot":
            require(
                self.raw_directory is not None and call.parent_sequence is not None,
                "Missing raw slot parent",
            )
            assert self.raw_directory is not None and call.parent_sequence is not None
            raw = self.r.read(call.registers["r2"], 32)
            token = (registers["r0"], registers["r1"])
            slot = RawSlot(
                call.registers["r0"],
                call.registers["r1"],
                raw,
                token,
                call.parent_sequence,
                self.r.seq,
            )
            self.raw_directory.add(slot)
            if self.names is not None:
                self.names.add(slot)
            result.update(
                raw_slot_hex=raw.hex(),
                token=list(token),
                index=slot.index,
                directory=slot.directory,
                parent_entry_wire_seq=call.parent_sequence,
                slot_buffer_read_wire_seq=slot.buffer_read_wire_seq,
                raw_handles=self.handles(slot.directory),
            )
        elif call.name == "allocate_status":
            result["owner"] = self.r.word(call.registers["r0"])
            result["arguments"] = [call.registers[f"r{i}"] for i in range(1, 4)]
            self.allocation = result
        elif call.name == "allocation_guard":
            result["arguments"] = [call.registers["r0"], call.registers["r1"]]
            self.guard = result
        elif call.name == "key_wait" and registers["r0"] == 5:
            self.f6_returned = True
        elif call.name in ("find_first", "find_next", "close"):
            handle = signed(registers["r0"]) if call.name == "find_first" else call.registers["r0"]
            result["raw_handles"] = self.handles(handle)
            if call.name == "close" and (
                self.file_identity is None
                or (self.raw_directory is not None and handle == self.raw_directory.directory)
            ):
                self.directory_close_returns += 1
            if self.raw_directory is not None and call.name != "close":
                if call.name == "find_first" and handle >= 0:
                    require(
                        self.raw_directory.directory == handle, "First return directory differs"
                    )
                self.raw_directory.completed_find(call.sequence, registers["r0"])
            if (
                call.name == "close"
                and self.file_identity is not None
                and self.file_identity.live is not None
                and call.registers["r0"] == self.file_identity.live["handle"]
            ):
                if self.content is not None:
                    self.content.closed(call.registers["r0"], registers["r0"])
                if self.update_io is not None:
                    result["update_io"] = self.update_io.file_closed(
                        call.sequence, self.file_identity.live, registers["r0"]
                    )
                self.file_identity.close(call.registers["r0"], registers["r0"])
        elif call.name == "release_raw" and self.arena is not None:
            require(call.registers["r0"] == self.arena, "Released a different owner")
            require(count == call.allocation_count, "Private raw release changed public count")
            self.released = True
        self.record("call_return", **result)
        if call.name == "pixel":
            self.static.pop(EXTERNAL_CALLS["pixel"] & ~1, None)

    def begin_call(self, name: str, registers: dict[str, int], thread: int, count: int) -> None:
        assert self.entry is not None
        if (
            thread != self.entry["thread"]
            or not ENTRY <= registers["r14"] & ~1 < self.bindings.addon_end
        ):
            self.record("unowned_original_call", name=name, registers=registers, thread=thread)
            return
        require(registers["r13"] % 8 == 0, "Unaligned original callback stack")
        require(len(self.pending) < 16, "Pending call bound")
        if self.arena is not None and name != "release_raw":
            require(
                self.arena + PREFIX_BYTES < registers["r13"] <= self.arena + ARENA_BYTES,
                "Original callback outside owned stack",
            )
        detail = {}
        if name == "read_original" and self.content is not None:
            assert self.arena is not None
            self.content.begin_read(
                registers["r0"], registers["r1"], registers["r2"], self.arena, self.r.seq
            )
        require(
            name != "read_original" or self.update_io is None,
            "Open/close-only probe called file read",
        )
        if name == "open_readonly" and self.file_identity is not None:
            assert self.arena is not None
            require(
                registers["r13"] <= registers["r0"] <= self.arena + ARENA_BYTES - 26,
                "Original filename outside live owned stack",
            )
            require(
                ENTRY
                <= registers["r1"]
                <= self.bindings.addon_end - len(self.file_identity.mode_bytes),
                "Mode outside immutable addon",
            )
            raw_name = self.r.read(registers["r0"], 26)
            raw_mode = self.r.read(registers["r1"], len(self.file_identity.mode_bytes))
            detail = {
                "file_identity": self.file_identity.begin_open(raw_name, raw_mode, self.r.seq)
            }
        if name == "allocate_status":
            old_sp = self.entry["registers"]["r13"]
            require(
                [registers[f"r{i}"] for i in (1, 2, 3)] == [ARENA_BYTES, 1, 2],
                "Allocator arguments",
            )
            require(
                old_sp - 1024 <= registers["r0"] <= old_sp - 4,
                "Allocator output outside entry stack",
            )
        if name == "release_raw" and self.arena is not None:
            require(
                registers["r13"] == self.entry["registers"]["r13"] & ~7,
                "Release did not switch to retained entry stack",
            )
            require(not self.pending, "Callback still owns arena at release")
            require(
                self.update_io is None or not self.update_io.pending,
                "Original I/O callback remains pending at release",
            )
            self.pre_release = self.arena_state()
            if self.update_io is not None:
                # The arena was filled with A5 before use. Read its complete
                # stack before raw release, after switching to the entry
                # stack. This is observed overwrite depth, not a worst-case
                # bound for a later resident transaction or another input.
                stack = self.r.read(self.arena + PREFIX_BYTES + 4, ARENA_BYTES - PREFIX_BYTES - 4)
                first = next((i for i, value in enumerate(stack) if value != 0xA5), len(stack))
                path = self.out / "owned-stack-before-release.bin"
                with path.open("xb") as stream:
                    require(stream.write(stack) == len(stack), "Short owned-stack evidence write")
                    stream.flush()
                    os.fsync(stream.fileno())
                self.pre_release["stack_evidence"] = {
                    "address": self.arena + PREFIX_BYTES + 4,
                    "bytes": len(stack),
                    "sha256": hashlib.sha256(stack).hexdigest(),
                    "first_overwritten_address": self.arena + PREFIX_BYTES + 4 + first
                    if first < len(stack)
                    else None,
                    "observed_overwrite_depth": len(stack) - first,
                    "worst_case_stack_bound_proven": False,
                }
            require(
                self.pre_release["inventory"]["owns_handle"] == 0
                and self.pre_release["canary"] == CANARY,
                "Release with uncertain owner or stack",
            )
            if self.file_identity is not None:
                require(
                    self.pre_release["file"]["owns_handle"] == 0
                    and self.file_identity.live is None,
                    "Release with uncertain file owner",
                )
            if self.content is not None:
                require(
                    self.content.live is None and self.content.pending is None,
                    "Release with uncertain content owner",
                )
            self.record("pre_release", **self.pre_release)
        self.calls[name] += 1
        self.pending.append(Pending(name, registers, thread, self.r.seq, count))
        self.record(
            "call_entry",
            name=name,
            entry_wire_seq=self.pending[-1].sequence,
            registers=registers,
            thread=thread,
            allocation_count=count,
            raw_handles=self.handles(registers["r0"]) if name == "close" else None,
            **detail,
        )
        if name == "release_raw" and self.lock_fault is not None:
            # Emit the source/stack-bound call before the bounded TCB walk so
            # its raw instruction remains in the verifier's 128-record tail.
            # The CPU is still stopped at the original release entry.
            self.task_snapshot("before_release")

    def directory_parent(self, thread: int) -> Pending | None:
        return next(
            (
                call
                for call in reversed(self.pending)
                if call.thread == thread and call.name in ("find_first", "find_next")
            ),
            None,
        )

    def begin_raw_slot(self, registers: dict[str, int], thread: int, count: int) -> None:
        parent = self.directory_parent(thread)
        if (
            parent is None
            or registers["r14"] & ~1 != self.raw_points["raw_directory_slot_return"]["address"]
        ):
            self.record(
                "unowned_original_call",
                name="raw_directory_slot",
                registers=registers,
                thread=thread,
            )
            return
        require(self.arena is not None and not self.released, "No raw slot stack owner")
        assert self.arena is not None
        require(
            self.arena + PREFIX_BYTES < registers["r13"] <= self.arena + ARENA_BYTES
            and self.arena + PREFIX_BYTES < registers["r2"]
            and registers["r2"] + 32 <= self.arena + ARENA_BYTES,
            "Raw slot buffer or stack outside owned arena",
        )
        # This private original ABI subtracts 76 bytes in find-first, then
        # 64 in find-next. Its nested stack is word-aligned, not always 8.
        frame = 140 if parent.name == "find_first" else 64
        require(
            registers["r13"] == parent.registers["r13"] - frame
            and registers["r13"] % 4 == 0
            and registers["r2"] == registers["r13"] + 12
            and len(self.pending) < 16,
            "Raw slot source-bound stack or call bound",
        )
        require(
            not any(call.name == "raw_directory_slot" for call in self.pending),
            "Nested raw directory slot call",
        )
        if parent.name == "find_next":
            require(registers["r0"] == parent.registers["r0"], "Raw slot directory differs")
        self.calls["raw_directory_slot"] += 1
        self.pending.append(
            Pending("raw_directory_slot", registers, thread, self.r.seq, count, parent.sequence)
        )
        self.record(
            "call_entry",
            name="raw_directory_slot",
            entry_wire_seq=self.pending[-1].sequence,
            registers=registers,
            thread=thread,
            allocation_count=count,
            parent_entry_wire_seq=parent.sequence,
        )

    def at_point(self, name: str, registers: dict[str, int], thread: int, count: int) -> None:
        if name == "forbidden_original_resume":
            raise ValueError("Original manager continuation was reached")
        if name in PAGER_POINTS:
            assert self.expanded_page is not None and self.entry is not None
            if name in ("data_abort_entry", "prefetch_abort_entry"):
                detail = self.expanded_page.abort(
                    name, registers, thread, self.r, self.entry["thread"], ENTRY, self.text_end
                )
                if detail["selected"]:
                    actual = self.r.read(detail["fault_pc"], 8)
                    require(
                        actual == self.bindings.code(detail["fault_pc"]),
                        "Faulting glyph instruction differs",
                    )
                    detail["fault_instruction_hex"] = actual.hex()
            elif name == "pager_sector_read":
                detail = self.expanded_page.sector(registers, thread, self.r)
            elif name == "pager_sector_return":
                detail = self.expanded_page.returned(registers, thread, self.r)
            elif name == "pager_page_complete":
                detail = self.expanded_page.complete(registers, thread, self.r)
            else:
                detail = self.expanded_page.mutex_point(name, registers, thread, self.r)
            self.record(
                "expanded_page_" + name, registers=registers, thread=thread, evidence=detail
            )
            return
        if name == "ax_fence_entry":
            require(self.entry is None, "Repeated F entry")
            self.entry = {"registers": registers, "thread": thread, "allocation_count": count}
            self.static = {point["address"]: label for label, point in self.bindings.points.items()}
            self.static.pop(ENTRY)
            self.static.update(
                {
                    point["address"]: label
                    for label, point in self.raw_points.items()
                    if label != "raw_directory_slot_return"
                }
            )
            self.static.update(
                {
                    point["address"]: label
                    for label, point in self.file_points.items()
                    if label != "file_constructor_return"
                }
            )
            self.static.update({point["address"]: label for label, point in self.io_points.items()})
            self.record("entry", **self.entry)
            if self.usb_admission_only:
                self.usb_admission = collect_usb_admission(
                    self.r, lambda kind, fields: self.record(kind, **fields)
                )
                # Stop Panel.boot before its unconditional QMP cont. Neither
                # the first F instruction nor an original USB function runs.
                raise AdmissionCaptured
            if self.lock_fault is not None:
                self.task_snapshot("entry")
        elif name == "file_constructor":
            parent = next(
                (
                    call
                    for call in reversed(self.pending)
                    if call.name == "open_readonly" and call.thread == thread
                ),
                None,
            )
            if parent is not None:
                assert self.file_identity is not None
                require(
                    registers["r14"] == (0x3B0B67 if self.bindings.open_mode == "r" else 0x3B0A89)
                    and registers["r13"] == parent.registers["r13"] - 84,
                    "Constructor did not arrive through the pinned existing-file open path",
                )
                captured, constructor_raw = self.exact_handle(registers["r0"])
                detail = self.file_identity.construct(
                    registers["r0"], registers["r1"], constructor_raw, self.r.seq, parent.sequence
                )
                self.pending.append(
                    Pending(name, registers, thread, self.r.seq, count, parent.sequence)
                )
                self.calls[name] += 1
                self.record(
                    "call_entry",
                    name=name,
                    entry_wire_seq=self.pending[-1].sequence,
                    registers=registers,
                    thread=thread,
                    allocation_count=count,
                    parent_entry_wire_seq=parent.sequence,
                    raw_handles=captured,
                    constructor=detail,
                )
        elif name in self.io_points:
            assert self.update_io is not None
            parent = next(
                (
                    call
                    for call in reversed(self.pending)
                    if call.thread == thread
                    and call.name in EXTERNAL_CALLS
                    and self.arena is not None
                    and self.arena + PREFIX_BYTES < registers["r13"] <= call.registers["r13"]
                ),
                None,
            )
            context = (
                {"name": parent.name, "sequence": parent.sequence, "registers": parent.registers}
                if parent
                else None
            )
            selected = (
                (self.file_identity.attempt or self.file_identity.live)
                if self.file_identity is not None
                else None
            )
            detail = self.update_io.point(name, self.r, registers, thread, context, selected)
            self.record("original_io_point", **detail)
        elif name == "file_constructor_copy":
            call = next(
                (
                    call
                    for call in reversed(self.pending)
                    if call.name == "file_constructor" and call.thread == thread
                ),
                None,
            )
            if call is not None:
                assert self.file_identity is not None
                captured, constructor_raw = self.exact_handle(call.registers["r0"])
                require(
                    registers["r2"] == captured["record_address"]
                    and registers["r13"] == call.registers["r13"] - 12,
                    "Constructor copy lost its source handle or frame",
                )
                self.file_identity.copy_boundary(constructor_raw, registers["r1"])
                self.record(
                    "file_constructor_copy",
                    registers=registers,
                    thread=thread,
                    constructor_entry_wire_seq=call.sequence,
                    raw_handles=captured,
                )
        elif name == "raw_directory_slot":
            self.begin_raw_slot(registers, thread, count)
        elif name == "raw_directory_zero_branch":
            parent = self.directory_parent(thread)
            if parent is not None:
                assert self.raw_directory is not None
                self.raw_directory.zero_branch(parent.sequence, registers["r7"], registers["r1"])
                if registers["r1"] == 0:
                    require(
                        bool(registers["cpsr"] & (1 << 30)), "Raw zero branch lacks actual Z flag"
                    )
                    self.record(
                        "raw_zero_branch",
                        parent_entry_wire_seq=parent.sequence,
                        directory=registers["r7"],
                        registers=registers,
                    )
        elif name == "ax_fence_run":
            owner = registers["r3"]
            require(
                self.allocation is not None and self.guard is not None,
                "Missing allocator/guard returns",
            )
            assert self.allocation is not None and self.guard is not None
            require(
                self.allocation["return_signed"] == self.guard["return_signed"] == 0,
                "Arena allocation/guard failed",
            )
            require(
                self.allocation["owner"] == owner
                and self.guard["arguments"] == [owner, ARENA_BYTES],
                "Arena owner mismatch",
            )
            require(owner % 8 == 0 and 0 < owner <= 0xFFFFFFFF - ARENA_BYTES, "Arena bounds")
            require(
                owner + PREFIX_BYTES < registers["r13"] <= owner + ARENA_BYTES,
                "No independent stack handoff",
            )
            require(
                self.allocation["allocation_count_before"]
                == self.allocation["allocation_count_after"],
                "Private allocation changed public count",
            )
            self.arena = owner
            self.record("owned_stack_entered", owner=owner, registers=registers)
        elif name == "ax_fence_probe_record":
            require(
                self.arena is not None and registers["r0"] == self.arena + 108,
                "Inventory outside arena prefix",
            )
            assert self.arena is not None
            words = struct.unpack("<8I", self.r.read(registers["r0"], 32))
            state = dict(zip(INVENTORY_FIELDS, words, strict=True))
            raw: bytes | None = None
            if registers["r1"]:
                require(registers["r1"] == self.arena + 140, "Raw entry outside arena prefix")
                raw = self.r.read(registers["r1"], 40)
                next_index = struct.unpack_from("<I", raw, 12)[0]
                require(
                    state["seen"] == self.seen + 1 <= 65536 and next_index > self.last_next,
                    "Directory observation order",
                )
                if self.raw_directory is not None:
                    self.raw_directory.selected(raw, signed(state["handle"]))
                    if self.file_identity is not None:
                        assert self.raw_directory.last is not None
                        self.file_identity.select(self.raw_directory.last, raw, state["seen"])
                        assert self.names is not None
                        self.current_name = self.names.selected(self.raw_directory.last)
                self.seen += 1
                self.last_next = next_index
                self.directory_hash.update(raw)
            else:
                require(state["seen"] == self.seen, "Terminal inventory count")
                self.terminal = state
                if self.file_identity is not None and state["status"] == state["owns_handle"] == 0:
                    assert self.file_identity is not None and self.raw_directory is not None
                    file_summary = self.file_identity.summary(self.seen)
                    if file_summary["opened_file_handle_to_slot_proven"] and (
                        self.content is None or self.content.failed is None
                    ):
                        raw_summary = self.raw_directory.summary(self.seen)
                        if self.content is not None:
                            self.content.finish_pass(raw_summary)
                        self.pass_summaries.append(
                            {
                                "pass": self.pass_number,
                                "inventory": state,
                                "files": file_summary,
                                "raw_directory": raw_summary,
                                "entry_stream_sha256": self.directory_hash.hexdigest(),
                            }
                        )
            self.record(
                "raw_directory_record" if raw is not None else "inventory_terminal",
                inventory=state,
                raw_entry_hex=raw.hex() if raw is not None else None,
                raw_handles=self.handles(signed(state["handle"])),
                raw_slot_reference=(
                    {
                        "index": self.raw_directory.last.index,
                        "parent_entry_wire_seq": self.raw_directory.last.parent_wire_seq,
                        "slot_buffer_read_wire_seq": self.raw_directory.last.buffer_read_wire_seq,
                    }
                    if raw is not None
                    and self.raw_directory is not None
                    and self.raw_directory.last is not None
                    else None
                ),
                raw_name=self.current_name if raw is not None else None,
            )
        elif name == "ax_fence_pass_record":
            require(
                self.arena is not None and registers["r0"] == self.pass_number + 1 <= 2,
                "Unexpected inventory pass marker",
            )
            if self.content is not None:
                self.content.begin_pass(registers["r0"])
            if self.pass_number:
                require(
                    not self.pending
                    and self.file_identity is not None
                    and self.file_identity.live is None
                    and self.terminal is not None
                    and self.terminal["owns_handle"] == 0,
                    "Second inventory pass began with a retained owner",
                )
                self.raw_directory = RawDirectoryEvidence()
                self.file_identity = FileIdentityEvidence(self.bindings.open_mode)
                self.names = NameEvidence()
                self.current_name = None
                self.file_state = None
                self.seen = self.last_next = 0
                self.terminal = None
                self.directory_hash = hashlib.sha256()
            self.pass_number = registers["r0"]
            self.record("inventory_pass_started", pass_number=self.pass_number, registers=registers)
        elif name == "ax_fence_content_record":
            require(
                self.content is not None
                and self.arena is not None
                and registers["r0"] == self.arena + 212
                and registers["r1"] == self.arena + BUFFER_OFFSET,
                "Content marker outside owned prefix",
            )
            assert self.content is not None
            state = dict(
                zip(
                    CONTENT_FIELDS,
                    struct.unpack("<8I", self.r.read(registers["r0"], 32)),
                    strict=True,
                )
            )
            result = state["result"]
            length = result if 0 < result <= min(state["requested"], BUFFER_BYTES) else 0
            data = self.r.read(registers["r1"], length) if length else b""
            detail = self.content.record(state, data)
            self.record("file_content_record", registers=registers, evidence=detail)
        elif name == "ax_fence_file_record":
            if self.file_identity is not None:
                require(
                    self.arena is not None
                    and registers["r0"] == self.arena + 180
                    and registers["r1"] == self.arena + 140,
                    "File marker outside owned prefix",
                )
                self.file_state = self.read_file_state()
                require(
                    self.file_state["owns_handle"] == int(self.file_identity.live is not None),
                    "File marker ownership differs from actual original open/close",
                )
                self.record(
                    "file_owner_record",
                    state=self.file_state,
                    raw_entry_hex=self.r.read(registers["r1"], 40).hex(),
                )
        elif name == "ax_fence_released":
            require(self.released, "No observed raw-release return")
            self.record("released_on_entry_stack", registers=registers)
        elif name == "ax_fence_park":
            self.done = True
            # Retire only this observed, immutable self-branch so the original
            # timer can deliver an already-scheduled ordinary key release.
            # All restore and original function breakpoints remain active.
            self.static.pop(registers["r15"])
            self.record(
                "park",
                registers=registers,
                released=self.released,
                retained_arena=self.arena if not self.released else None,
            )
        elif name in EXTERNAL_CALLS:
            self.begin_call(name, registers, thread, count)
        else:
            self.record("point", name=name, registers=registers)

    def step(self, pc: int, registers: dict[str, int], thread: int) -> None:
        self.r.bp(pc, False)
        self.active.remove(pc)
        for attempt in range(1, 9):
            response = self.r.command("s")
            require(response.startswith(("T", "S")), "Single-step did not stop")
            after_pc = self.r.reg(15)
            self.record(
                "single_step", address=pc, response=response, after_pc=after_pc, attempt=attempt
            )
            if after_pc != pc:
                break
            # A stop at the same instruction must not replay its call/return
            # ownership event. Keep the point removed while making a bounded
            # ordinary step; never supply a PC, register or instruction.
            after = self.r.regs()
            after_thread, count = self.r.word(0x1BB90), self.r.word(0x1939C)
            self.record(
                "single_step_no_progress",
                address=pc,
                attempt=attempt,
                registers=after,
                thread=after_thread,
                allocation_count=count,
            )
            require(
                after == registers and after_thread == thread,
                "Same-PC step changed registers or thread; ownership is uncertain",
            )
        else:
            raise ValueError("Single-step made no PC progress within eight attempts")
        if (
            self.raw_directory is not None
            and pc == self.raw_points["raw_directory_zero_branch"]["address"]
            and self.raw_directory.zero_parent is not None
            and not self.raw_directory.zero_step_observed
        ):
            self.raw_directory.zero_step(after_pc)
        if self.update_io is not None:
            self.update_io.stepped(pc, after_pc)
        if pc in self.lock_names and self.lock_names[pc].endswith("_return"):
            after = self.r.regs()
            self.record(
                "lock_fault_return_step",
                name=self.lock_names[pc],
                before_registers=registers,
                post_step_registers=after,
                post_step_wire_seq=self.r.seq,
                classification=return_class(registers, after),
            )
        self.sync_points()

    def process(self, pc: int) -> None:
        registers = self.r.regs()
        thread, count = self.r.word(0x1BB90), self.r.word(0x1939C)
        self.record("stop", registers=registers, thread=thread, allocation_count=count)
        require(registers["r15"] == pc and pc in self.active, "Unexpected stop")
        if not self.matches_code(pc):
            self.step(pc, registers, thread)
            return
        if self.update_io is not None:
            returned = self.update_io.returned(self.r, registers, thread)
            if returned is not None:
                self.record("original_io_return", **returned)
        for call in reversed(self.pending):
            if (
                pc == call.registers["r14"] & ~1
                and thread == call.thread
                and registers["r13"] == call.registers["r13"]
            ):
                self.pending.remove(call)
                self.complete_call(call, registers, count)
                break
        if pc in self.static:
            self.at_point(self.static[pc], registers, thread, count)
        if pc in self.page_names and self.page_names[pc] != self.static.get(pc):
            self.at_point(self.page_names[pc], registers, thread, count)
        if pc in self.lock_names:
            assert self.lock_fault is not None and self.entry is not None
            self.record(
                "lock_fault_point",
                **self.lock_fault.point(
                    self.lock_names[pc], registers, thread, self.r, self.entry["thread"]
                ),
            )
        if pc in self.lock_page_names:
            assert self.lock_fault is not None
            name = self.lock_page_names[pc]
            self.record(
                "lock_fault_pager",
                name=name,
                registers=registers,
                thread=thread,
                evidence=self.lock_fault.pager(name, registers, thread, self.r),
            )
        if self.done and pc == self.bindings.points["ax_fence_park"]["address"]:
            self.sync_points()
        else:
            self.step(pc, registers, thread)

    def assessment(self) -> dict[str, Any]:
        inventory = self.terminal or {}
        state = self.pre_release["state"] if self.pre_release else {}
        checks = {
            "actual_fence_entry": self.entry is not None,
            "independent_stack": self.arena is not None,
            "filesystem_ready": state.get("fs_status") == state.get("cwd_status") == 0,
            "display_requested_and_pixels_called": state.get("flags", 0) & 15 == 15
            and self.returns["display_setup"] == self.returns["pixel"] == 1,
            "keyboard_ready_and_real_f6_returned": state.get("keyboard_flags") == 7
            and self.f6_returned
            and state.get("last_key") == 5,
            "inventory_complete": inventory.get("status") == 0
            and inventory.get("next_status") == DIRECTORY_END
            and inventory.get("directory_end_observed") == 1,
            "directory_closed": inventory.get("close_status") == inventory.get("owns_handle") == 0
            and self.directory_close_returns == 2,
            "arena_released_on_entry_stack": self.released and self.pre_release is not None,
            "park_without_restore": self.done,
            "no_pending_callbacks": not self.pending,
            "observer_did_not_fail": self.failed is None and not self.journal.failed,
        }
        raw_directory = self.raw_directory.summary(self.seen) if self.raw_directory else None
        if raw_directory is not None:
            checks["every_entry_matches_raw_slot"] = raw_directory["raw_entry_to_slot_proven"]
            checks["actual_raw_zero_terminator"] = raw_directory["raw_directory_eof_proven"]
        file_identity = self.file_identity.summary(self.seen) if self.file_identity else None
        if file_identity is not None:
            checks["opened_handles_match_raw_slots"] = file_identity[
                "opened_file_handle_to_slot_proven"
            ]
            checks["file_owners_closed"] = (
                self.file_state is not None
                and self.file_state["status"] == 0
                and self.file_state["owns_handle"] == 0
            )
        expanded_page = self.expanded_page.summary() if self.expanded_page else None
        lock_fault = self.lock_fault.summary() if self.lock_fault else None
        if lock_fault is not None:
            checks["selected_fs_held_fault_fill_resume"] = lock_fault["complete_observed_chain"]
            checks["original_created_task_ring_snapshots"] = set(self.task_lists) == {
                "entry",
                "before_release",
            }
        if expanded_page is not None:
            checks["extra_page_natural_fill_and_nand_lock"] = expanded_page[
                "observed_extra_page_pass"
            ]
        content = self.content.summary() if self.content else None
        if content is not None:
            checks["two_complete_content_passes"] = content["content_two_pass_proven"]
        if self.file_identity is not None:
            checks["both_passes_keep_exact_directory_identity"] = (
                len(self.pass_summaries) == 2
                and self.pass_summaries[0]["entry_stream_sha256"]
                == self.pass_summaries[1]["entry_stream_sha256"]
            )
        update_io = (
            self.update_io.summary(
                sum(row["files"]["successfully_closed"] for row in self.pass_summaries)
            )
            if self.update_io
            else None
        )
        if update_io is not None:
            checks["original_update_open_close_observed"] = update_io[
                "observed_update_open_close_pass"
            ]
            checks["both_raw_directory_streams_stable"] = (
                len(self.pass_summaries) == 2
                and self.pass_summaries[0]["raw_directory"]["indexed_slot_stream_sha256"]
                == self.pass_summaries[1]["raw_directory"]["indexed_slot_stream_sha256"]
            )
        return {
            "checks": checks,
            "diagnostic_pass": all(checks.values()),
            "raw_entries": self.seen,
            "raw_entry_stream_sha256": self.directory_hash.hexdigest(),
            "calls": dict(self.calls),
            "returns": dict(self.returns),
            "pending": [call.name for call in self.pending],
            "deferred_code_reads": dict(self.deferred),
            "failure": self.failed,
            "inventory_terminal": self.terminal,
            "full_uninstall_acceptance": False,
            "source_mutation_authorized": False,
            "raw_slot_open_binding_proven": bool(
                file_identity and file_identity["opened_file_handle_to_slot_proven"]
            ),
            "raw_directory_eof_proven": bool(
                raw_directory and raw_directory["raw_directory_eof_proven"]
            ),
            "raw_directory": raw_directory,
            "file_identity": file_identity,
            "file_state": self.file_state,
            "directory_close_returns": self.directory_close_returns,
            "inventory_passes": self.pass_summaries,
            "content_capture": content,
            "original_update_io": update_io,
            "expanded_page": expanded_page,
            "lock_fault_chain": lock_fault,
            "original_created_task_lists": self.task_lists,
            "early_usb_admission": self.usb_admission,
            "normal_off_performed": False,
            "physical_device_test": False,
            "journal": self.journal.summary(),
            "event_encoding": "stop-reference-v1" if self.event_encoder else "full-events-v1",
        }

    def close(self) -> None:
        if not self.closed:
            try:
                try:
                    if self.content is not None:
                        self.content.finalize()
                finally:
                    try:
                        if self.event_encoder is not None and not self.journal.failed:
                            for row in self.event_encoder.finish():
                                self.journal.append(row)
                    finally:
                        self.journal.close()
            finally:
                self.closed = True
                atomic_json(self.out / "fence-observation.json", self.assessment())
