"""Passive natural-start observer for the selected original Catalog operation.

Hardware breakpoints and ordinary single-step/continue are the only control
operations. No register, guest memory, function argument or return is supplied.
The owner keeps every failure and requires a separate normal-save/cold audit.
"""

from __future__ import annotations

import hashlib
import struct
import time
from pathlib import Path
from typing import Any

from emulator import ui
from emulator.contracts import ObserverRSP
from emulator.save_profile import _mapped_span
from finalizer.catalog_removal import PLATFORM, CatalogRemovalEvidence, Selection
from finalizer.file_identity import position
from finalizer.observation import Journal
from finalizer.profile import ORIGINAL_SHA
from finalizer.raw_directory import require
from finalizer.update_io import handle
from firmware.sb_gate import inspect
from tools.model_protocol import RunStop
from tools.run_resources import atomic_json

POINTS = {
    0x3B0944: "file_open",
    0x29000: "file_read",
    0x28F58: "file_close",
    0x3B119C: "file_constructor",
    0x3B11B8: "constructor_copy",
    0x10B6AC: "catalog_begin",
    0x10B758: "catalog_end",
    0x16576A: "typed_begin",
    0x16578C: "typed_end",
    0x3B0828: "unlink_begin",
    0x3B089E: "unlink_slot",
    0x3B0938: "unlink_end",
}


def catalog_name(raw: bytes) -> str:
    """Decode only the bounded, terminated name; object padding is not text."""
    require(len(raw) == 64, "Original App name field extent differs")
    for offset in range(0, len(raw), 2):
        if raw[offset : offset + 2] == b"\0\0":
            require(offset > 0, "Original App name is empty")
            return raw[:offset].decode("utf-16le")
    raise ValueError("Original App name has no bounded UTF16 terminator")


class CatalogBindings:
    def __init__(self, original: Path, candidate: Path, ensure: int) -> None:
        require(
            hashlib.sha256(original.read_bytes()).hexdigest() == ORIGINAL_SHA, "Original SB pin"
        )
        original_sections = inspect(original.read_bytes(), {})
        self.sections = inspect(candidate.read_bytes(), {})
        self.candidate_sha256 = hashlib.sha256(candidate.read_bytes()).hexdigest()
        self.points = {**POINTS, ensure & ~1: "platform_ensure"}
        require(len(self.points) == len(POINTS) + 1, "Ensure callback overlaps an original point")
        for address in POINTS:
            require(
                self.code(address) == _mapped_span(original_sections, address, 8),
                "Original Catalog/I/O instruction changed",
            )
        self.spans = {
            name: {"address": pc, "bytes_hex": self.code(pc).hex()}
            for pc, name in self.points.items()
        }

    def code(self, pc: int) -> bytes:
        return _mapped_span(self.sections, pc, 8)


class CatalogMutationObserver:
    def __init__(
        self, reader: ObserverRSP, out: Path, binding: CatalogBindings, selection: Selection
    ) -> None:
        self.r, self.out, self.binding = reader, out, binding
        self.evidence = CatalogRemovalEvidence(selection)
        self.pending: list[dict[str, Any]] = []
        self.catalog_frame: dict[str, Any] | None = None
        self.typed_frame: dict[str, Any] | None = None
        self.unlink_frame: dict[str, Any] | None = None
        self.constructor: dict[str, Any] | None = None
        self.uncertain_file_owner: dict[str, Any] | None = None
        self.active: set[int] = set()
        self.failure: str | None = None
        self.journal = Journal(out / "catalog-mutation-events.jsonl.gz")
        try:
            self.sync()
        except Exception as error:
            self.finalize(repr(error))
            raise

    def record(self, kind: str, **data: Any) -> None:
        self.journal.append({"kind": kind, "wire_seq": self.r.seq, **data})

    def sync(self) -> None:
        if self.evidence.catalog_completed:
            # Original SAVE may unlink other optional typed records. Only the
            # selected Catalog operation is guarded here; regeneration of the
            # platform remains forbidden through the following SAVE/OFF.
            names = {"file_open", "platform_ensure"}
        elif self.evidence.catalog_started:
            names = set(self.binding.points.values())
        else:
            names = {
                "file_open",
                "file_read",
                "file_close",
                "file_constructor",
                "constructor_copy",
                "catalog_begin",
                "platform_ensure",
            }
        wanted = {pc for pc, name in self.binding.points.items() if name in names} | {
            c["registers"]["r14"] & ~1 for c in self.pending
        }
        for pc in self.active - wanted:
            self.r.bp(pc, False)
        for pc in wanted - self.active:
            self.r.bp(pc)
        self.active = wanted

    def utf16(self, pointer: int) -> bytes:
        result = bytearray()
        require(0x1000 <= pointer <= 0xFFFFFFFF - 512, "Original path pointer bound")
        for offset in range(0, 512, 2):
            data = self.r.read(pointer + offset, 2)
            if data == b"\0\0":
                return bytes(result)
            result.extend(data)
        raise ValueError("Unterminated original path")

    def catalog(self, manager: int) -> dict[str, Any]:
        require(0x1000 <= manager < 0x80000 - 0x380 and not manager & 3, "Manager address bound")
        count, array = self.r.word(manager + 0x370), self.r.word(manager + 0x1C)
        require(
            1 <= count <= 64 and 0x1000 <= array <= 0x80000 - count * 4,
            "Original Catalog array bound",
        )
        array_raw = self.r.read(array, count * 4)
        addresses = struct.unpack("<" + "I" * count, array_raw)
        names, objects = [], []
        for address in addresses:
            require(
                0x1000 <= address <= 0x80000 - 108 and not address & 3, "Original App address bound"
            )
            raw = self.r.read(address, 108)
            names.append(catalog_name(raw[:64]))
            objects.append(raw.hex())
        return {
            "manager": manager,
            "array": array,
            "array_raw_hex": array_raw.hex(),
            "addresses": addresses,
            "names": names,
            "objects_hex": objects,
            "current": self.r.word(manager + 0x18),
        }

    @staticmethod
    def same_frame(
        frame: dict[str, Any] | None, registers: dict[str, int], thread: int, delta: int
    ) -> dict[str, Any]:
        require(frame is not None, "Original fixed return lacks owner")
        assert frame is not None
        require(
            frame["thread"] == thread and registers["r13"] == frame["registers"]["r13"] - delta,
            "Original fixed return changed thread or stack",
        )
        return frame

    def call(self, name: str, registers: dict[str, int], thread: int, **extra: Any) -> None:
        require(len(self.pending) < 8, "Fresh-file call bound")
        self.pending.append(
            {
                "name": name,
                "registers": registers,
                "thread": thread,
                "entry_wire_seq": self.r.seq,
                **extra,
            }
        )

    def returned(self, registers: dict[str, int], thread: int) -> None:
        for call in reversed(self.pending):
            before = call["registers"]
            if (
                registers["r15"] != before["r14"] & ~1
                or registers["r13"] != before["r13"]
                or thread != call["thread"]
            ):
                continue
            require(
                not any(
                    c["thread"] == thread for c in self.pending[self.pending.index(call) + 1 :]
                ),
                "Fresh file return crossed a pending owner",
            )
            name, result = call["name"], registers["r0"]
            data: dict[str, Any] = {}
            if name == "file_constructor":
                require(
                    self.constructor is not None and self.constructor["copied"] and result == 0,
                    "Fresh constructor did not copy and return",
                )
                assert self.constructor is not None
                data["handle"] = handle(self.r, before["r0"])
                raw = bytes.fromhex(data["handle"]["raw_hex"])
                require(
                    position(raw, 28) == self.evidence.selection.token,
                    "Constructed saved slot differs",
                )
                self.constructor["returned"] = True
            elif name == "file_open":
                if result < 0x80000000:
                    # A real positive descriptor exists even if a later
                    # constructor/identity check rejects its association.
                    self.uncertain_file_owner = {
                        "descriptor": result,
                        "entry_wire_seq": call["entry_wire_seq"],
                        "return_registers": registers,
                        "thread": thread,
                        "wire_seq": self.r.seq,
                    }
                require(
                    result < 0x80000000
                    and self.constructor is not None
                    and self.constructor["returned"]
                    and result == self.constructor["descriptor"],
                    "Fresh open did not produce its original constructor-bound handle",
                )
                data["handle"] = handle(self.r, result)
                self.evidence.opened(result, bytes.fromhex(data["handle"]["raw_hex"]))
                self.uncertain_file_owner = None
                self.constructor = None
            elif name == "file_read":
                require(
                    result <= before["r2"] <= 4096, "Fresh original read failed or exceeded request"
                )
                data["read_hex"] = self.r.read(before["r1"], result).hex()
                self.evidence.read(before["r0"], call["offset"], bytes.fromhex(data["read_hex"]))
            elif name == "file_close":
                data["handle"] = handle(self.r, before["r0"])
                self.evidence.closed(before["r0"], result, bytes.fromhex(data["handle"]["raw_hex"]))
            self.record(
                "fresh_file_return",
                call=call,
                registers=registers,
                thread=thread,
                observation=data,
                state=self.evidence.summary(),
            )
            self.pending.remove(call)
            break

    def point(self, name: str, registers: dict[str, int], thread: int) -> None:
        r, policy = self.r, self.evidence
        data: dict[str, Any] = {}
        frame = {"registers": registers, "thread": thread, "entry_wire_seq": r.seq}
        if name == "file_open":
            path = self.utf16(registers["r0"])
            if path == PLATFORM:
                mode = r.read(registers["r1"], 2)
                require(
                    mode == b"r\0" and not policy.catalog_started and not self.pending,
                    "Canonical platform opened for mutation or with an outstanding owner",
                )
                data.update(path_hex=path.hex(), mode_hex=mode.hex())
                self.call(name, registers, thread)
        elif name == "file_constructor":
            if any(c["name"] == "file_open" and c["thread"] == thread for c in self.pending):
                require(
                    self.constructor is None and registers["r14"] == 0x3B0B67,
                    "Fresh constructor has unexpected caller/owner",
                )
                data["handle"] = handle(r, registers["r0"])
                raw = bytes.fromhex(data["handle"]["raw_hex"])
                require(
                    position(raw, 16) == policy.selection.token
                    and registers["r1"] == policy.selection.cluster,
                    "Fresh constructor raw identity differs",
                )
                self.constructor = {
                    "descriptor": registers["r0"],
                    "before_hex": raw.hex(),
                    "cluster": registers["r1"],
                    "copied": False,
                    "returned": False,
                }
                self.call(name, registers, thread)
        elif name == "constructor_copy":
            if self.constructor is not None and not self.constructor["returned"]:
                calls = [
                    c
                    for c in self.pending
                    if c["name"] == "file_constructor" and c["thread"] == thread
                ]
                require(len(calls) == 1, "Constructor copy changed owner")
                data["handle"] = handle(r, self.constructor["descriptor"])
                require(
                    data["handle"]["raw_hex"] == self.constructor["before_hex"]
                    and registers["r1"] == self.constructor["cluster"],
                    "Constructor copy source changed",
                )
                self.constructor["copied"] = True
        elif name in ("file_read", "file_close"):
            if policy.file_owner is not None and registers["r0"] == policy.file_owner:
                data["handle"] = handle(r, registers["r0"])
                raw = bytes.fromhex(data["handle"]["raw_hex"])
                self.call(name, registers, thread, offset=int.from_bytes(raw[8:12], "little"))
        elif name == "catalog_begin":
            require(registers["r0"] == r.word(0x91A4), "Catalog removal manager differs")
            data["catalog"] = catalog = self.catalog(registers["r0"])
            require(registers["r1"] in catalog["addresses"], "Removed object is not in Catalog")
            app = bytes.fromhex(catalog["objects_hex"][catalog["addresses"].index(registers["r1"])])
            body_pointer = int.from_bytes(app[96:100], "little")
            require(0x1000 <= body_pointer <= 0x80000 - 32, "Canonical body pointer bound")
            body = r.read(body_pointer, 32)
            data.update(body_address=body_pointer, body_hex=body.hex())
            policy.catalog_begin(
                registers["r14"],
                catalog["addresses"],
                tuple(catalog["names"]),
                registers["r1"],
                app,
                body,
            )
            self.catalog_frame = frame
        elif name == "typed_begin":
            self.same_frame(self.catalog_frame, registers, thread, 16)
            data["name_hex"] = self.utf16(registers["r1"]).hex()
            policy.typed_begin(registers["r0"], bytes.fromhex(data["name_hex"]))
            self.typed_frame = frame
        elif name == "unlink_begin":
            self.same_frame(self.typed_frame, registers, thread, 136)
            data["name_hex"] = self.utf16(registers["r0"]).hex()
            policy.unlink_begin(bytes.fromhex(data["name_hex"]))
            self.unlink_frame = frame
        elif name == "unlink_slot":
            self.same_frame(self.unlink_frame, registers, thread, 60)
            if not registers["r1"] & 0x80000000:
                data["raw_hex"] = r.read(registers["r13"] + 8, 32).hex()
                policy.unlink_slot(
                    registers["r6"],
                    (registers["r0"], registers["r1"]),
                    bytes.fromhex(data["raw_hex"]),
                )
        elif name == "unlink_end":
            self.same_frame(self.unlink_frame, registers, thread, 60)
            policy.unlink_end(registers["r0"])
            self.unlink_frame = None
        elif name == "typed_end":
            self.same_frame(self.typed_frame, registers, thread, 136)
            policy.typed_end(registers["r0"])
            self.typed_frame = None
        elif name == "catalog_end":
            before = self.same_frame(self.catalog_frame, registers, thread, 16)
            data["catalog"] = catalog = self.catalog(before["registers"]["r0"])
            policy.catalog_end(catalog["addresses"], tuple(catalog["names"]), catalog["current"])
            self.catalog_frame = None
        elif name == "platform_ensure":
            policy.platform_ensure()
        self.record(
            "original_catalog_point",
            name=name,
            registers=registers,
            thread=thread,
            observation=data,
            state=policy.summary(),
        )

    def process(self, pc: int) -> None:
        registers, thread = self.r.regs(), self.r.word(0x1BB90)
        self.record("stop", registers=registers, thread=thread)
        require(pc == registers["r15"] and pc in self.active, "Unexpected Catalog observation stop")
        try:
            actual = self.r.read(pc, 8)
        except RuntimeError as error:
            if error.args != (("memory read", hex(pc), 8, "E14"),):
                raise
            self.record("instruction_unavailable", address=pc, error="E14")
        else:
            require(
                actual == self.binding.code(pc), "Actual Catalog instruction differs from exact SB"
            )
            self.returned(registers, thread)
            if pc in self.binding.points:
                self.point(self.binding.points[pc], registers, thread)
        self.r.bp(pc, False)
        self.active.remove(pc)
        for attempt in range(1, 9):
            reply = self.r.command("s")
            require(reply.startswith(("T", "S")), "Catalog single step did not stop")
            after = self.r.reg(15)
            self.record("single_step", address=pc, response=reply, after_pc=after, attempt=attempt)
            if after != pc:
                break
            same = self.r.regs()
            same_thread = self.r.word(0x1BB90)
            self.record("single_step_no_progress", registers=same, thread=same_thread)
            require(
                same == registers and same_thread == thread, "Same-PC step changed Catalog owner"
            )
        else:
            raise ValueError("Catalog single step made no progress")
        self.sync()

    def finalize(self, failure: str | None = None) -> None:
        self.failure = failure or self.failure
        self.journal.close()
        atomic_json(
            self.out / "catalog-mutation-observation.json",
            {
                "schema": "aspex.finalizer.original-catalog-observation.v1",
                "candidate_sha256": self.binding.candidate_sha256,
                "source_bindings": self.binding.spans,
                "capture_sha256": self.evidence.selection.capture_sha256,
                "state": self.evidence.summary(),
                "pending": self.pending,
                "catalog_frame": self.catalog_frame,
                "typed_frame": self.typed_frame,
                "unlink_frame": self.unlink_frame,
                "uncertain_file_owner": self.uncertain_file_owner,
                "failure": self.failure,
                "journal": self.journal.summary(),
                "model_only": True,
            },
        )

    def require_save_ready(self) -> None:
        """The original SAVE may start only after the selected mutation closes.

        This gate does not prove persistence. The following ordinary SAVE and
        an independent cold comparison remain separate acceptance steps.
        """
        require(
            self.failure is None
            and self.evidence.catalog_completed
            and self.evidence.file_owner is None
            and self.uncertain_file_owner is None
            and not self.pending
            and self.catalog_frame is None
            and self.typed_frame is None
            and self.unlink_frame is None
            and self.constructor is None,
            "Catalog mutation or fresh-file ownership is not closed for SAVE",
        )


def install_catalog_observer(
    binding: CatalogBindings, selection: Selection, holders: list[Any]
) -> type[ui.BootRSP]:
    """Attach before original boot so a cached App cannot fake a fresh read.

    The caller restores the class and finalizes every holder in its finally
    block, including errors before its foreground observer is constructed.
    Other observers must not own these same breakpoints.
    """
    original = ui.BootRSP

    class CatalogRSP(ui.BootRSP):
        def __init__(self, tcp_port: int, out: Path) -> None:
            super().__init__(tcp_port, out)
            self.catalog_guard: CatalogMutationObserver | None = None
            holders.append(self)
            self.catalog_guard = CatalogMutationObserver(self, out, binding, selection)

        def run(self, seconds: float) -> RunStop:
            guard = self.catalog_guard
            assert guard is not None
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                pc = self.reg(15)
                if pc in guard.active:
                    try:
                        guard.process(pc)
                    except Exception as error:
                        guard.failure = repr(error)
                        guard.record(
                            "guard_rejected", failure=repr(error), state=guard.evidence.summary()
                        )
                        raise
                    continue
                result = super().run(max(0.001, min(0.05, deadline - time.monotonic())))
                if not result["timeout"] and self.reg(15) not in guard.active:
                    return result
            return {"timeout": True, "reason": "bounded original Catalog observation"}

    ui.__dict__["BootRSP"] = CatalogRSP
    return original
