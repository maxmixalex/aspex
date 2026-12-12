"""Independently verify a stopped F5 capture against its original RSP bytes.

No observer accumulator is imported and no model or device is started. Both
passes are reconstructed from actual register/memory replies, exact original
open/constructor/read/close calls, adjacent raw slots and the zero EOF branch.
The output is a host verification receipt, never permission to mutate a source.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import struct
import xml.etree.ElementTree as ET
from collections import deque
from itertools import pairwise
from pathlib import Path
from typing import Any, BinaryIO, Protocol

from finalizer.event_codec import Decoder
from finalizer.name_evidence import classify_name
from finalizer.profile import ENTRY, EXTERNAL_CALLS, ORIGINAL_SHA, STAGE_OPEN_MODES
from firmware.compatibility import profile_bytes
from firmware.sb_gate import GateReport, inspect
from tools.model_checkpoint import digest
from tools.run_resources import atomic_json


def check(value: bool, message: str) -> None:
    if not value:
        raise ValueError(message)


def u32(raw: bytes, at: int) -> int:
    return int.from_bytes(raw[at : at + 4], "little")


class LineReader(Protocol):
    def readline(self) -> bytes: ...


class Wire:
    """Stream the entire wire, keeping only a bounded recent reply window."""

    def __init__(self, stream: LineReader) -> None:
        self.stream = stream
        self.tail: deque[dict[str, Any]] = deque(maxlen=128)
        self.seq = self.bytes = 0
        self.hash = hashlib.sha256()
        self.fence_started = False
        self.physical = False
        self.system_xml = ""
        self.system_fields: dict[str, int] = {}

    def next(self) -> bool:
        line = self.stream.readline()
        if not line:
            return False
        self.hash.update(line)
        self.bytes += len(line)
        row = json.loads(line)
        self.seq += 1
        check(row["seq"] == self.seq, "RSP sequence is not continuous")
        check(row["direction"] in ("tx", "rx"), "Unexpected RSP direction")
        body = row["body"]
        if row["direction"] == "tx" and self.fence_started:
            check(
                not body.startswith(("M", "X", "P", "G", "Z0"))
                and re.match(r"^[cs][0-9a-f]", body) is None,
                "Post-fence guest write or forced resume",
            )
        if row["direction"] == "rx" and self.tail:
            previous = self.tail[-1]
            if (
                previous["direction"] == "tx"
                and previous["body"].startswith("qXfer:features:read:system-registers.xml:")
                and body
                and body[0] in "ml"
            ):
                self.system_xml += body[1:]
                if body[0] == "l":
                    self.system_fields = {
                        str(element.get("name")): int(str(element.get("regnum")))
                        for element in ET.fromstring(self.system_xml).iter("reg")
                    }
            if previous["direction"] == "tx" and previous["body"].startswith("Qqemu.PhyMemMode:"):
                check(body == "OK", "Physical memory mode switch failed")
                self.physical = previous["body"].endswith(":1")
        row["physical"] = self.physical
        self.tail.append(row)
        return True

    def advance(self, sequence: int) -> None:
        check(sequence >= self.seq, "Event wire sequence went backwards")
        while self.seq < sequence:
            check(self.next(), "Event extends beyond complete wire stream")

    def exact_pair(self, sequence: int, command: str, reply: str) -> None:
        rows = {row["seq"]: row for row in self.tail}
        check(sequence in rows and sequence - 1 in rows, "Reply fell outside bounded audit window")
        tx, rx = rows[sequence - 1], rows[sequence]
        check(
            tx["direction"] == "tx"
            and tx["body"] == command
            and rx["direction"] == "rx"
            and rx["body"] == reply,
            "Raw RSP command/reply differs",
        )

    def memory(self, address: int, size: int, after: int, *, physical: bool = False) -> bytes:
        result = bytearray()
        rows = list(self.tail)
        last = after
        for offset in range(0, size, 1024):
            length = min(1024, size - offset)
            command = f"m{address + offset:x},{length:x}"
            matches = [
                rx
                for tx, rx in pairwise(rows)
                if tx["seq"] > last
                and tx["direction"] == "tx"
                and tx["body"] == command
                and rx["direction"] == "rx"
                and rx["physical"] == physical
            ]
            check(len(matches) == 1, "Memory evidence is missing or ambiguous")
            reply = matches[0]
            check(
                len(reply["body"]) == length * 2 and not reply["body"].startswith("E"),
                "Memory read failed",
            )
            result.extend(bytes.fromhex(reply["body"]))
            last = reply["seq"]
        return bytes(result)

    def stop(self, event: dict[str, Any]) -> None:
        values = [(f"p{i:x}", event["registers"][f"r{i}"]) for i in range(16)]
        values += [
            ("p19", event["registers"]["cpsr"]),
            ("m1bb90,4", event["thread"]),
            ("m1939c,4", event["allocation_count"]),
        ]
        for index, (command, value) in enumerate(values):
            self.exact_pair(
                event["wire_seq"] - 36 + index * 2, command, struct.pack("<I", value).hex()
            )

    def finish(self) -> dict[str, Any]:
        while self.next():
            pass
        check(not self.physical, "Wire ended in physical memory mode")
        return {"records": self.seq, "bytes": self.bytes, "sha256": self.hash.hexdigest()}


class Audit:
    def __init__(self, run: Path, image: Path, *, open_mode: str = "r") -> None:
        self.run = run
        check(open_mode in ("r", "r+"), "Unsupported independent audit mode")
        self.open_mode = open_mode
        self.mode_bytes = open_mode.encode("ascii") + b"\0"
        self.report = json.loads((run / "report.json").read_text())
        self.receipt = json.loads((image / "candidate.json").read_text())
        self.bindings = json.loads((image / "observation-bindings.json").read_text())
        check(
            self.report["completed"]
            and not self.report.get("error")
            and not self.report["finalization_errors"],
            "Natural capture run did not complete",
        )
        check(
            self.report["seed_unchanged"] and self.report["sources_unchanged"],
            "Capture input changed",
        )
        check(
            self.receipt["stage"] == self.bindings["stage"]
            and STAGE_OPEN_MODES.get(self.receipt["stage"]) == self.open_mode
            and self.receipt.get("file_open_mode", "r")
            == self.bindings.get("file_open_mode", "r")
            == self.open_mode
            and self.receipt["original_sha256"] == ORIGINAL_SHA,
            "Candidate stage or original firmware differs",
        )
        check(
            self.report["candidate_sha256"]
            == self.receipt["candidate_sha256"]
            == self.bindings["candidate_sha256"]
            == digest(image / "aspex-finalizer-diagnostic-rev19148.sb"),
            "Candidate bytes differ",
        )
        check(
            self.report["binding_sha256"]
            == self.receipt["observation_bindings_sha256"]
            == digest(image / "observation-bindings.json"),
            "Candidate observation bindings differ",
        )
        self.gate: GateReport = {}
        self.sections = inspect(
            (image / "aspex-finalizer-diagnostic-rev19148.sb").read_bytes(), self.gate
        )
        self.capture: dict[str, Any] = {}
        self.files: list[dict[str, Any]] = []
        if self.open_mode == "r":
            self.capture = json.loads((run / "content-capture/capture.json").read_text())
            check(
                self.capture["schema"] == "aspex.finalizer.readonly-content.v1"
                and self.capture["content_two_pass_proven"]
                and not self.capture["failure"],
                "Incomplete capture manifest",
            )
            self.files = self.capture["files"]
            check(0 < len(self.files) <= 65536, "File count outside audit bound")
        self.wire: Wire
        self.stop_event: dict[str, Any] | None = None
        self.pending: dict[int, dict[str, Any]] = {}
        self.pass_number = 0
        self.passes: list[dict[str, Any]] = []
        self.slots: list[dict[str, Any]] = []
        self.selected: dict[str, Any] | None = None
        self.live: dict[str, Any] | None = None
        self.constructor: dict[str, Any] | None = None
        self.last_read: dict[str, Any] | None = None
        self.host: BinaryIO | None = None
        self.content_hash = hashlib.sha256()
        self.raw_hash = hashlib.sha256()
        self.entry_hash = hashlib.sha256()
        self.zero_parent: int | None = None
        self.zero_stepped = self.raw_eof = False
        self.directory_closes = self.file_closes = self.reads = self.markers = 0
        self.total_bytes = self.selected_count = 0
        self.arena: int | None = None
        self.thread: int | None = None
        self.entry_sp: int | None = None
        self.released = self.parked = False
        self.pre_release_proven = False
        self.extra_page_proven = False
        self.events = self.stops = 0

    def handle(self, event: dict[str, Any]) -> bytes:
        detail = event["raw_handles"]
        check("record_hex" in detail and "unavailable" not in detail, "Original handle unavailable")
        check(
            detail["record_address"] == detail["table"] + 44 * detail["handle"]
            and 0 <= detail["handle"] < detail["count"],
            "Handle table index differs",
        )
        assert self.stop_event is not None
        raw = self.wire.memory(detail["record_address"], 44, self.stop_event["wire_seq"])
        check(raw.hex() == detail["record_hex"], "Handle bytes differ from actual wire")
        return raw

    def constructed(self, raw: bytes) -> None:
        assert self.selected is not None
        check(
            raw[0] == 1
            and raw[1] < 128
            and u32(raw, 32) < 4096
            and (u32(raw, 28), (raw[1] << 12) | u32(raw, 32)) == tuple(self.selected["token"])
            and u32(raw, 4) == u32(raw, 12) == self.selected["first_cluster"]
            and u32(raw, 8) == u32(raw, 20) == 0,
            "Constructed handle identity differs",
        )

    def call_entry(self, event: dict[str, Any]) -> None:
        name, r = event["name"], event["registers"]
        seq = event["entry_wire_seq"]
        check(
            seq not in self.pending and len(self.pending) < 16 and event["thread"] == self.thread,
            "Call owner or sequence differs",
        )
        if name in EXTERNAL_CALLS:
            check(
                r["r15"] == EXTERNAL_CALLS[name] & ~1
                and ENTRY <= r["r14"] & ~1 < ENTRY + self.receipt["addon_bytes"],
                "Original call does not originate in the exact F candidate",
            )
        self.pending[seq] = event
        if self.arena is not None and name != "release_raw":
            check(
                self.arena + 4096 < r["r13"] <= self.arena + 20480,
                "Original callback left its independently owned stack",
            )
            if name in EXTERNAL_CALLS:
                check(r["r13"] % 8 == 0, "External callback stack is not ABI aligned")
        if name == "open_readonly":
            check(
                self.live is None and self.selected is not None,
                "Open without exclusive selected identity",
            )
            assert self.selected is not None and self.stop_event is not None
            alias = bytes.fromhex(self.selected["entry_hex"])[16:32].split(b"\0", 1)[0]
            expected = b"".join(struct.pack("<H", unit) for unit in alias) + b"\0\0"
            check(
                self.wire.memory(r["r0"], 26, self.stop_event["wire_seq"]).startswith(expected)
                and self.wire.memory(r["r1"], len(self.mode_bytes), self.stop_event["wire_seq"])
                == self.mode_bytes,
                "Actual SFN or pinned open mode differs",
            )
            self.constructor = None
        elif name == "file_constructor":
            parent = self.pending[event["parent_entry_wire_seq"]]
            raw = self.handle(event)
            assert self.selected is not None
            check(
                parent["name"] == "open_readonly"
                and r["r15"] == 0x3B119C
                and r["r14"] == (0x3B0B67 if self.open_mode == "r" else 0x3B0A89)
                and r["r13"] == parent["registers"]["r13"] - 84
                and raw[0] == 1
                and raw[1] < 128
                and u32(raw, 20) < 4096
                and (u32(raw, 16), (raw[1] << 12) | u32(raw, 20)) == tuple(self.selected["token"])
                and r["r1"] == self.selected["first_cluster"],
                "Original constructor raw slot or cluster differs",
            )
            self.constructor = {"entry": event, "raw": raw, "copied": False, "returned": False}
        elif name == "read_original":
            check(self.open_mode == "r", "Open/close-only candidate executed a file read")
            check(
                self.live is not None and self.last_read is None and self.arena is not None,
                "Read without one verified file owner",
            )
            assert self.live is not None and self.arena is not None
            left = self.live["size"] - self.live["offset"]
            check(
                not self.live["eof"]
                and r["r0"] == self.live["handle"]
                and r["r1"] == self.arena + 244
                and r["r2"] == (min(left, 3072) if left else 1),
                "Actual read handle, buffer or bounded request differs",
            )
            self.reads += 1

    def call_return(self, event: dict[str, Any]) -> None:
        seq = event["entry_wire_seq"]
        check(seq in self.pending, "Return without actual call")
        call = self.pending.pop(seq)
        name, r, before = event["name"], event["registers"], call["registers"]
        check(
            name == call["name"]
            and r["r15"] == before["r14"] & ~1
            and r["r13"] == before["r13"]
            and self.stop_event is not None
            and self.stop_event["thread"] == call["thread"],
            "Original return frame differs",
        )
        if name == "raw_directory_slot":
            parent = self.pending[call["parent_entry_wire_seq"]]
            assert self.stop_event is not None
            raw = self.wire.memory(before["r2"], 32, self.stop_event["wire_seq"])
            check(
                raw.hex() == event["raw_slot_hex"]
                and parent["name"] in ("find_first", "find_next")
                and before["r14"] == 0x3B0BE9
                and before["r13"]
                == parent["registers"]["r13"] - (140 if parent["name"] == "find_first" else 64)
                and before["r2"] == before["r13"] + 12
                and before["r1"] == event["index"] == len(self.slots),
                "Raw slot not from the exact owned enumerator",
            )
            check(
                event["token"] == [r["r0"], r["r1"]]
                and not r["r1"] & 0x80000000
                and event["token"] != [0, 0],
                "Raw slot token failed",
            )
            self.slots.append(event)
            self.raw_hash.update(struct.pack("<III", event["index"], *event["token"]) + raw)
        elif name == "file_constructor":
            check(
                self.constructor is not None and self.constructor["copied"] and r["r0"] == 0,
                "Constructor skipped observed copy or failed",
            )
            assert self.constructor is not None
            self.constructed(self.handle(event))
            self.constructor["returned"] = True
        elif name == "open_readonly":
            check(
                self.constructor is not None
                and self.constructor["returned"]
                and self.selected is not None,
                "Open has no completed constructor",
            )
            assert self.constructor is not None and self.selected is not None
            raw = self.handle(event)
            self.constructed(raw)
            check(
                raw[2] == (1 if self.open_mode == "r" else 3)
                and r["r0"] == self.constructor["entry"]["registers"]["r0"],
                "Opened handle differs from the pinned mode",
            )
            ordinal = self.selected["ordinal"]
            if self.open_mode == "r+" and self.pass_number == 1:
                check(ordinal == len(self.files) + 1 <= 65536, "Update audit file order differs")
                self.files.append({"identity": dict(self.selected)})
            check(
                1 <= ordinal <= len(self.files)
                and self.selected == self.files[ordinal - 1]["identity"],
                "Manifest identity differs from actual raw entry and constructor",
            )
            if self.open_mode == "r":
                row = self.files[ordinal - 1]
                check(row["path"] == f"{ordinal:06d}.dat", "Capture path is not a bounded ordinal")
                self.host = (self.run / "content-capture" / row["path"]).open("rb")
                self.content_hash = hashlib.sha256()
            self.live = {
                "ordinal": ordinal,
                "open_entry_wire_seq": seq,
                "handle": r["r0"],
                "size": u32(bytes.fromhex(self.selected["entry_hex"]), 4),
                "offset": 0,
                "eof": False,
            }
        elif name == "read_original":
            check(self.last_read is None, "Read returned before previous marker")
            self.last_read = {"call": call, "return": event}
        elif name == "close":
            check(
                r["r0"] == 0 and self.handle(event)[0] == 0,
                "Original close failed or handle remains active",
            )
            if self.live is not None and before["r0"] == self.live["handle"]:
                if self.open_mode == "r":
                    check(
                        self.live["eof"] and self.last_read is None and self.host is not None,
                        "File closed without separate actual EOF or outstanding read marker",
                    )
                    assert self.host is not None
                    row = self.files[self.live["ordinal"] - 1]
                    check(
                        self.host.read(1) == b""
                        and self.live["offset"] == self.live["size"] == row["bytes"]
                        and self.content_hash.hexdigest() == row["sha256"],
                        "Captured file size or digest differs",
                    )
                    self.host.close()
                    self.host = None
                    self.total_bytes += self.live["size"]
                self.file_closes += 1
                self.live = None
            else:
                check(
                    bool(self.slots) and before["r0"] == self.slots[0]["directory"],
                    "Unexpected original close owner",
                )
                self.directory_closes += 1
        elif name in ("find_first", "find_next") and r["r0"] == 0xF030501F:
            check(
                self.zero_parent == seq and self.zero_stepped,
                "Directory sentinel lacks actual zero branch",
            )
            self.raw_eof = True
        elif name == "release_raw":
            check(
                self.arena is not None
                and before["r0"] == self.arena
                and not self.pending
                and before["r13"] == self.entry_sp
                and self.live is None
                and len(self.passes) == 2,
                "Arena released with a live owner or before complete capture",
            )
            check(
                self.pre_release_proven, "Release lacks independently read owner and canary state"
            )
            self.released = True

    def event(self, event: dict[str, Any]) -> None:
        self.events += 1
        self.wire.advance(event["wire_seq"])
        kind = event["kind"]
        if kind == "stop":
            self.wire.stop(event)
            self.stop_event = event
            self.stops += 1
            return
        if "registers" in event:
            check(
                self.stop_event is not None and event["registers"] == self.stop_event["registers"],
                "Event registers differ from actual stop",
            )
            if kind in (
                "entry",
                "owned_stack_entered",
                "call_entry",
                "call_return",
                "file_constructor_copy",
                "inventory_pass_started",
                "file_content_record",
                "park",
            ):
                assert self.stop_event is not None
                pc = event["registers"]["r15"]
                expected = profile_bytes(
                    self.sections, self.gate, 0xE8000, "host" if pc < 0x100000 else "hvmi", pc, 8
                )
                check(
                    self.wire.memory(pc, 8, self.stop_event["wire_seq"]) == expected,
                    "Live instruction differs from exact candidate source",
                )
        if kind == "entry":
            self.thread = event["thread"]
            self.entry_sp = event["registers"]["r13"] & ~7
            self.wire.fence_started = True
        elif kind == "owned_stack_entered":
            self.arena = event["owner"]
        elif kind == "inventory_pass_started":
            check(
                event["pass_number"] == self.pass_number + 1 <= 2
                and self.live is None
                and not self.pending
                and len(self.passes) == self.pass_number,
                "Pass started with incomplete prior owners",
            )
            self.pass_number = event["pass_number"]
            self.slots = []
            self.selected = None
            self.zero_parent = None
            self.raw_eof = self.zero_stepped = False
            self.file_closes = self.directory_closes = self.total_bytes = self.selected_count = 0
            self.raw_hash = hashlib.sha256()
            self.entry_hash = hashlib.sha256()
        elif kind == "call_entry":
            self.call_entry(event)
        elif kind == "call_return":
            self.call_return(event)
        elif kind == "file_constructor_copy":
            check(self.constructor is not None, "Copy without constructor")
            assert self.constructor is not None
            r, call = event["registers"], self.constructor["entry"]
            check(
                event["constructor_entry_wire_seq"] == call["entry_wire_seq"]
                and r["r15"] == 0x3B11B8
                and r["r13"] == call["registers"]["r13"] - 12
                and r["r2"] == call["raw_handles"]["record_address"]
                and r["r1"] == call["registers"]["r1"]
                and self.handle(event) == self.constructor["raw"],
                "Constructor copy source or frame differs",
            )
            self.constructor["copied"] = True
        elif kind == "raw_directory_record":
            assert self.arena is not None and self.stop_event is not None
            raw = self.wire.memory(self.arena + 140, 40, self.stop_event["wire_seq"])
            slot = self.slots[-1]
            short = bytes.fromhex(slot["raw_slot_hex"])
            check(
                raw.hex() == event["raw_entry_hex"]
                and u32(raw, 12) == slot["index"] + 1
                and list(struct.unpack_from("<II", raw, 32)) == slot["token"]
                and raw[0] == short[11]
                and raw[4:8] == short[28:32],
                "Selected entry not bound to raw SFN",
            )
            base, ext = short[:8].split(b" ", 1)[0], short[8:11].split(b" ", 1)[0]
            alias = base + (b"." + ext if ext else b"")
            check(raw[16:32] == alias.ljust(16, b"\0"), "SFN projection differs")
            chain = []
            for preceding in reversed(self.slots[:-1]):
                value = bytes.fromhex(preceding["raw_slot_hex"])
                if value[11] != 15 or value[0] in (0, 0xE5):
                    break
                chain.append(preceding)
            chain.reverse()
            name = classify_name(short, tuple(bytes.fromhex(row["raw_slot_hex"]) for row in chain))
            name["lfn_slots"] = [
                {"index": row["index"], "token": row["token"], "raw_hex": row["raw_slot_hex"]}
                for row in chain
            ]
            self.selected_count += 1
            self.selected = {
                "ordinal": self.selected_count,
                "slot_index": slot["index"],
                "token": slot["token"],
                "first_cluster": int.from_bytes(short[20:22], "little") << 16
                | int.from_bytes(short[26:28], "little"),
                "entry_hex": raw.hex(),
                "raw_slot_hex": short.hex(),
                "name": name,
            }
            check(event["raw_name"] == name, "Raw name evidence differs from actual adjacent slots")
            self.entry_hash.update(raw)
        elif kind == "raw_zero_branch":
            r = event["registers"]
            slot = self.slots[-1]
            check(
                bytes.fromhex(slot["raw_slot_hex"])[0] == 0
                and event["parent_entry_wire_seq"] == slot["parent_entry_wire_seq"]
                and r["r15"] == 0x3B0C14
                and r["r1"] == 0
                and r["cpsr"] & (1 << 30),
                "Raw EOF zero branch differs",
            )
            self.zero_parent = event["parent_entry_wire_seq"]
        elif kind == "single_step":
            self.wire.exact_pair(event["wire_seq"] - 2, "s", event["response"])
            self.wire.exact_pair(
                event["wire_seq"], "pf", struct.pack("<I", event["after_pc"]).hex()
            )
            if (
                event["address"] == 0x3B0C14
                and self.zero_parent is not None
                and event["after_pc"] != event["address"]
            ):
                check(
                    event["after_pc"] == 0x3B0CFE,
                    "Raw zero branch did not take exact EOF successor",
                )
                self.zero_stepped = True
        elif kind == "single_step_no_progress":
            self.wire.stop(event)
            check(self.stop_event is not None, "Same-PC retry lacks an original stop")
            assert self.stop_event is not None
            check(
                event["registers"] == self.stop_event["registers"]
                and event["thread"] == self.stop_event["thread"]
                and 1 <= event["attempt"] <= 8,
                "Same-PC retry differs from its original actual stop",
            )
        elif kind == "file_content_record":
            self.content(event)
        elif kind == "inventory_terminal":
            state = event["inventory"]
            check(
                self.live is None
                and not self.pending
                and self.raw_eof
                and self.directory_closes == 1
                and self.file_closes == self.selected_count == len(self.files)
                and state["status"] == state["owns_handle"] == state["close_status"] == 0
                and state["next_status"] == 0xF030501F,
                "Pass ended before all identities, EOFs and closes",
            )
            row = {
                "pass": self.pass_number,
                "files": self.file_closes,
                "bytes": self.total_bytes,
                "raw_slots": len(self.slots),
                "raw_sha256": self.raw_hash.hexdigest(),
                "entry_sha256": self.entry_hash.hexdigest(),
            }
            if self.passes:
                check(
                    {k: v for k, v in row.items() if k != "pass"}
                    == {k: v for k, v in self.passes[0].items() if k != "pass"},
                    "Independent passes differ",
                )
            self.passes.append(row)
        elif kind == "park":
            check(
                self.released
                and event["released"]
                and event["retained_arena"] is None
                and event["registers"]["r13"] == self.entry_sp,
                "Capture did not finish on retained entry stack",
            )
            self.parked = True

        elif kind == "pre_release":
            assert self.arena is not None and self.stop_event is not None
            prefix = self.wire.memory(self.arena + 48, 92, self.stop_event["wire_seq"])
            file_state = struct.unpack(
                "<8I", self.wire.memory(self.arena + 180, 32, self.stop_event["wire_seq"])
            )
            canary = self.wire.memory(self.arena + 4096, 4, self.stop_event["wire_seq"])
            check(
                prefix.hex() == event["raw_hex"]
                and canary == bytes.fromhex("41434e46")
                and u32(prefix, 60 + 8) == u32(prefix, 60 + 24) == 0
                and file_state[2] == file_state[7] == 0
                and file_state[4] == file_state[5] == file_state[6] == len(self.files),
                "Pre-release inventory, file owner or stack canary differs",
            )
            check(
                u32(prefix, 12) == u32(prefix, 16) == 0
                and u32(prefix, 32) == 7
                and u32(prefix, 44) == 5,
                "Original filesystem/key state differs at release",
            )
            self.pre_release_proven = True
        elif kind == "expanded_page_pager_page_complete":
            assert self.stop_event is not None
            evidence = event["evidence"]
            raw = self.wire.memory(
                evidence["physical"], 4096, self.stop_event["wire_seq"], physical=True
            )
            expected = self.sections["hvmi"][0x6B9000 - 0xE8000 : 0x6BA000 - 0xE8000]
            check(
                raw == expected
                and raw.hex() == evidence["physical_page_hex"]
                and evidence["va"] == 0x6B9000
                and evidence["reads"] == evidence["returns"] == 2
                and evidence["pool_before"]["page_locked"]
                and not evidence["pool_after"]["page_locked"],
                "Natural extra page bytes or lifecycle differs",
            )
            self.extra_page_proven = True

    def content(self, event: dict[str, Any]) -> None:
        check(
            self.live is not None
            and self.last_read is not None
            and self.host is not None
            and self.arena is not None,
            "Content marker lacks actual read pair",
        )
        assert self.live is not None and self.last_read is not None and self.host is not None
        assert self.arena is not None and self.stop_event is not None
        r = event["registers"]
        check(
            r["r15"] == self.bindings["points"]["ax_fence_content_record"]["address"]
            and r["r0"] == self.arena + 212
            and r["r1"] == self.arena + 244,
            "Content marker binding differs",
        )
        values = struct.unpack("<8I", self.wire.memory(r["r0"], 32, self.stop_event["wire_seq"]))
        call, returned = self.last_read["call"], self.last_read["return"]
        result = returned["registers"]["r0"]
        left = self.live["size"] - self.live["offset"]
        check(
            result <= call["registers"]["r2"]
            and ((left > 0 and result > 0) or (left == 0 and result == 0)),
            "Original file read failed or lacks exact independent EOF",
        )
        expected = (
            self.pass_number,
            self.live["ordinal"],
            self.live["size"],
            self.live["offset"],
            call["registers"]["r2"],
            result,
            0,
            int(left == 0),
        )
        fields = ("pass", "ordinal", "size", "offset", "requested", "result", "status", "eof")
        check(
            values == expected
            and tuple(event["evidence"]["state"][name] for name in fields) == values,
            "Content state differs from actual return",
        )
        if "read" in event["evidence"]:
            check(
                event["evidence"]["read"]
                == {
                    "handle": self.live["handle"],
                    "address": r["r1"],
                    "requested": call["registers"]["r2"],
                    "entry_wire_seq": call["entry_wire_seq"],
                    "return_wire_seq": returned["wire_seq"],
                    "result": result,
                },
                "Content marker references a different actual read pair",
            )
        data = self.wire.memory(r["r1"], result, self.stop_event["wire_seq"]) if result else b""
        check(
            self.host.read(result) == data
            and hashlib.sha256(data).hexdigest() == event["evidence"]["sha256"],
            "Captured host bytes differ from actual readback",
        )
        self.content_hash.update(data)
        self.live["offset"] += result
        self.live["eof"] = not left
        self.last_read = None
        self.markers += 1

    def verify(self) -> dict[str, Any]:
        journal = self.report["assessment"]["journal"]
        event_hash = hashlib.sha256()
        event_bytes = 0
        physical_events = 0
        decoder = Decoder(allow_compact=self.open_mode == "r+")
        try:
            with (
                gzip.open(self.run / "rsp-wire.jsonl.gz", "rb") as wire_stream,
                gzip.open(self.run / "fence-events.jsonl.gz", "rb") as stream,
            ):
                self.wire = Wire(wire_stream)
                for line in stream:
                    event_hash.update(line)
                    event_bytes += len(line)
                    physical_events += 1
                    for event in decoder.push(json.loads(line)):
                        self.event(event)
                wire = self.wire.finish()
        finally:
            if self.host is not None:
                self.host.close()
        check(
            journal["closed"]
            and not journal["failed"]
            and journal["records"] == physical_events
            and journal["uncompressed_bytes"] == event_bytes
            and journal["uncompressed_sha256"] == event_hash.hexdigest()
            and journal["gzip_sha256"] == digest(self.run / "fence-events.jsonl.gz"),
            "Event gzip or receipt differs",
        )
        check(
            self.parked
            and self.released
            and len(self.passes) == 2
            and self.reads
            == self.markers
            == self.capture.get("actual_read_calls", 0)
            == self.capture.get("content_markers", 0)
            and not self.pending,
            "Independent capture lifecycle incomplete",
        )
        check(
            self.receipt["image_layout"] != "f4-single-page-expansion" or self.extra_page_proven,
            "Expanded candidate lacks independent physical page readback",
        )
        return {
            "schema": "aspex.finalizer.independent-content-verification.v1"
            if self.open_mode == "r"
            else "aspex.finalizer.independent-update-open-close.v1",
            "verified": True,
            "candidate_sha256": self.report["candidate_sha256"],
            "binding_sha256": self.report["binding_sha256"],
            "capture_manifest_sha256": digest(self.run / "content-capture/capture.json")
            if self.open_mode == "r"
            else None,
            "events": physical_events,
            "semantic_events_reconstructed": self.events,
            "stops_verified": self.stops,
            "wire": wire,
            "passes": self.passes,
            "actual_read_calls": self.reads,
            "actual_read_markers": self.markers,
            "all_original_handles_closed": True,
            "arena_released_on_entry_stack": True,
            "extra_page_bytes_independently_verified": self.extra_page_proven,
            "global_writer_exclusion_proven": False,
            "conversion_authorized": False,
            "pure_stock_cold_boot_verified": False,
            "physical_device_test": False,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--candidate-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    check(not args.out.exists(), "A new verification receipt is required")
    result = Audit(args.run, args.candidate_dir).verify()
    result["verifier_sha256"] = digest(Path(__file__))
    atomic_json(args.out, result)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
