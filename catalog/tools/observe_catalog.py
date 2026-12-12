#!/usr/bin/env python3
"""Observe original Apps START -> permanent shim -> AXRT -> independent AXF.

Only the declared SB host LOAD/FILL/CALL/JUMP boot phase writes guest state.
After JUMP, inputs are ordinary front-panel events and CPU observation uses
read-only hardware breakpoints. Runtime/app code addresses are discovered
from the real call instructions; the observer never supplies an entry PC.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import logging
import os
import shutil
import struct
import subprocess
import sys
import time
import traceback
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from emulator.contracts import (
    Call,
    Capture,
    CatalogApp,
    CatalogSnapshot,
    CatalogUI,
    HandleState,
    LoadedImage,
    ObserverRSP,
    RuntimeInput,
    RuntimeModule,
    ScopeState,
)
from emulator.input_keys import BUTTONS
from emulator.observe import Observer, save, sha, signed, text_actions
from emulator.observer_transport import ObservedRSP
from firmware.sb_gate import inspect
from tools.axrt import parse as parse_runtime
from tools.json_data import float_value, int_value, list_value, load_object, object_value, str_value
from tools.model_identity import check_model
from tools.model_install import qemu_host_command
from tools.model_protocol import QMP, port

LOGGER = logging.getLogger(__name__)

FILE_CAPTURE_LIMIT = 4096
SCOPE_MAGIC = 0x34534341
STORAGE_FUNCTIONS = {
    0x108408: "storage_cache_flush",
    0x3B5A80: "storage_media_flush",
    0x107780: "storage_mapper_flush",
}
STORAGE_HELPERS = ("bootstrap_storage_sync", "ax_stock_storage_sync")
CATALOG_NAME_PROVIDERS = {17818: 0x14130B, 19148: 0x14132B}


def load_runtime(binary: str | Path, build_dir: str | Path) -> RuntimeInput:
    binary = Path(binary).resolve(strict=True)
    build_dir = Path(build_dir).resolve(strict=True)
    data = binary.read_bytes()
    parse_runtime(data)
    h = struct.unpack_from("<16I", data)
    receipt = load_object(build_dir / "build.json")
    if receipt["sha256"] != sha(binary):
        raise ValueError("AXRT differs from its build receipt")
    symbols = {}
    for line in (build_dir / "symbols.txt").read_text().splitlines():
        fields = line.split()
        if len(fields) == 3:
            symbols[fields[2]] = int(fields[0], 16)
    return {
        "path": str(binary),
        "build_dir": str(build_dir),
        "sha256": sha(binary),
        "build_receipt_sha256": sha(build_dir / "build.json"),
        "header": h,
        "data": data,
        "symbols": symbols,
    }


class CatalogObserver(Observer):
    def __init__(
        self,
        r: ObserverRSP,
        out: Path,
        symbols: dict[str, int],
        runtimes: list[RuntimeInput],
        *,
        observe_storage: bool = False,
    ) -> None:
        self.r, self.out, self.sy = r, out, symbols
        self.active = set()
        self.pending = []
        self.calls = []
        self.events = []
        self.seq = 0
        self.last_save = 0
        self.runtimes = runtimes
        self.dynamic: set[int] = set()
        self.images: dict[int, LoadedImage] = {}
        self.current_module: RuntimeModule | None = None
        self.observe_storage = observe_storage
        self.storage_watch_addresses: set[int] = set()
        self.line_budget = 140
        self.names = {
            **{
                symbols[symbol]: name
                for symbol, name in (
                    ("aspex_command_entry", "aspex_command"),
                    ("ax_boot_call", "ax_boot_call"),
                    ("ax_boot_manage", "ax_boot_manage"),
                    ("ax_stock_storage_sync", "bootstrap_storage_sync"),
                    ("ax_catalog_class_activate", "ax_catalog_class_activate"),
                    ("ax_catalog_class_read", "ax_catalog_class_read"),
                    ("ax_catalog_class_write", "ax_catalog_class_write"),
                )
                if symbol in symbols
            },
            0x140FDA: "original_catalog_start",
            0x10B75A: "original_app_switch",
            0x10A3DE: "original_app_register",
            0x141224: "original_catalog_row",
        }
        for name in (
            "ax_catalog_draw_row",
            "ax_catalog_delete_confirm",
            "ax_catalog_clear_confirm",
            "ax_catalog_message",
        ):
            if name in symbols:
                self.names[symbols[name] & ~1] = name
        for address in self.names:
            self.bp(address)

    def storage_barrier_entry(self, call: Call) -> None:
        """Watch original flush calls only inside a naturally called helper."""
        call["storage_barrier"] = {
            "origin": "bootstrap" if call["name"] == "bootstrap_storage_sync" else "runtime",
            "functions": STORAGE_FUNCTIONS,
            "module": self.current_module,
            "cold_persistence_verified": False,
        }
        for address, name in STORAGE_FUNCTIONS.items():
            if address not in self.names:
                self.names[address] = name
                self.storage_watch_addresses.add(address)
            self.bp(address)

    def storage_barrier_returned(self) -> None:
        # Tail calls can give the helper and a stock function the same real
        # return PC. Call this only after every matching frame was recorded.
        if any(call["name"] in STORAGE_HELPERS for call in self.pending):
            return
        for address in self.storage_watch_addresses:
            self.names.pop(address)
            if not any(call["return_address"] == address for call in self.pending):
                self.bp(address, False)
        self.storage_watch_addresses.clear()

    def capture_bytes(self, address: int, count: int) -> Capture:
        if not (0 <= address <= 0xFFFFFFFF and 0 <= count <= 0xFFFFFFFF):
            raise ValueError("observation address and length must be u32")
        result: Capture = {
            "address": address,
            "requested_bytes": count,
            "limit_bytes": FILE_CAPTURE_LIMIT,
        }
        take = min(count, FILE_CAPTURE_LIMIT)
        if (take and not address) or address + take > 0x100000000:
            result["unavailable"] = "invalid byte span"
            return result
        value = self.read(address, take) if take else ""
        if not isinstance(value, str):
            result["unavailable"] = value
            return result
        data = bytes.fromhex(value)
        result.update(
            {
                "captured_bytes": len(data),
                "truncated": count > take,
                "hex": value,
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
        return result

    def ascii_text(self, address: int, limit: int = 128) -> Capture:
        if not (0 < address <= 0xFFFFFFFF - limit):
            return {"unavailable": "invalid text pointer"}
        data = bytearray()
        try:
            for i in range(limit):
                value = self.r.read(address + i, 1)
                if value == b"\0":
                    return {
                        "text": data.decode("ascii", "backslashreplace"),
                        "terminated": True,
                        "bytes": len(data),
                    }
                data.extend(value)
        except RuntimeError as error:
            return {"unavailable": str(error), "prefix_hex": data.hex()}
        return {
            "text": data.decode("ascii", "backslashreplace"),
            "terminated": False,
            "bytes": len(data),
        }

    def storage_word(self, address: int) -> Capture:
        result = self.capture_bytes(address, 4)
        if result.get("captured_bytes") == 4:
            result["value"] = int.from_bytes(bytes.fromhex(result["hex"]), "little")
        return result

    def storage_handles(self, handle: int | None = None) -> HandleState:
        """Snapshot the Rev 19148 handle table, without interpreting its filesystem state."""
        pointer = self.storage_word(0x1F87C)
        count = self.storage_word(0x24068)
        result: HandleState = {
            "table_pointer": pointer,
            "table_count": count,
            "typed_directory_flag": self.capture_bytes(0x480C, 1),
            "record_bytes": 0x2C,
        }
        table, entries = pointer.get("value"), count.get("value")
        if table is None or entries is None:
            return result
        if not table or table & 3 or table > 0xFFFFFFFF - 0x2B:
            result["unavailable"] = "invalid original handle table pointer"
            return result
        # Handle zero is the original current-directory record. Do not walk
        # the table or follow any path/volume pointers inside these records.
        result["current_directory"] = self.capture_bytes(table, 0x2C)
        if handle is not None:
            result["handle"] = handle
            if 0 <= handle < entries and table + handle * 0x2C <= 0xFFFFFFFF - 0x2B:
                result["opened_handle"] = self.capture_bytes(table + handle * 0x2C, 0x2C)
            else:
                result["handle_unavailable"] = "returned handle is outside the observed table"
        return result

    def storage_entry(self, call: Call, registers: dict[str, int]) -> None:
        """Capture arguments only at a real observed function entry."""
        name, g = call["name"], registers
        if name == "axl_file_read":
            call["storage"] = {
                "file_id": g["r1"],
                "buffer": g["r2"],
                "capacity": g["r3"],
                "bytes_pointer": self.storage_word(g["r13"]),
            }
        elif name == "axl_file_replace":
            call["storage"] = {
                "file_id": g["r1"],
                "write_data": self.capture_bytes(g["r2"], g["r3"]),
            }
        elif name == "axl_control":
            call["storage"] = {
                "operation": g["r2"],
                "argument": g["r3"],
                "receipt_pointer": self.storage_word(g["r13"]),
            }
        elif name == "catalog_read":
            call["storage"] = {"catalog_address": g["r1"]}
        elif name == "original_file_open":
            call["storage"] = {
                "path": self.utf16_snapshot(g["r0"]),
                "mode": self.ascii_text(g["r1"], limit=8),
                "handles_before": self.storage_handles(),
            }

    def storage_return(self, call: Call, registers: dict[str, int], value: int) -> None:
        """Read bounded output while the real caller still owns its buffers."""
        name, g = call["name"], registers
        state = call.get("storage")
        if state is None:
            return
        if name == "axl_file_read":
            pointer = state["bytes_pointer"].get("value")
            if pointer is not None:
                state["byte_count"] = self.storage_word(pointer)
                count = state["byte_count"].get("value")
                if count is not None:
                    state["count_within_capacity"] = count <= g["r3"]
                    state["read_data"] = self.capture_bytes(g["r2"], min(count, g["r3"]))
        elif name == "axl_control":
            pointer = state["receipt_pointer"].get("value")
            if pointer is not None:
                state["receipt"] = self.capture_bytes(pointer, 32)
        elif name == "catalog_read":
            state["catalog"] = self.capture_bytes(g["r1"], 28)
            if value == 0 and state["catalog"].get("captured_bytes") == 28:
                words = struct.unpack("<7I", bytes.fromhex(state["catalog"]["hex"]))
                state.update(
                    {
                        "records_address": words[0],
                        "slot_count": words[1],
                        "extent": dict(
                            zip(
                                ("valid", "sequence", "value", "extra", "journal"),
                                words[2:],
                                strict=True,
                            )
                        ),
                    }
                )
                if words[1] > 0xFFFFFFFF // 36:
                    state["records_unavailable"] = "record byte count overflows u32"
                else:
                    state["records"] = self.capture_bytes(words[0], words[1] * 36)
        elif name == "original_file_open":
            state["handles_after"] = self.storage_handles(value if signed(value) >= 0 else None)

    def scope_state(self, address: int, after: bool = False) -> ScopeState:
        # This profile keeps invocation scopes in ordinary low guest RAM.
        # Validate the aligned pointer and magic before reading the structure;
        # do not follow file/block linked-list pointers supplied by a guest.
        if not (0x1000 <= address <= 0x07FFFFE0) or address & 3:
            return {"unavailable": "invalid scope pointer", "address": address}
        magic = self.read(address, 4)
        allowed = {SCOPE_MAGIC, 0} if after else {SCOPE_MAGIC}
        if (
            not isinstance(magic, str)
            or int.from_bytes(bytes.fromhex(magic), "little") not in allowed
        ):
            return {"unavailable": "unexpected scope magic", "address": address, "magic": magic}
        raw = self.read(address, 32)
        if not isinstance(raw, str):
            return {"unavailable": raw, "address": address}
        words = struct.unpack("<8I", bytes.fromhex(raw))
        return {
            "address": address,
            "hex": raw,
            "magic": words[0],
            "app_id": words[1],
            "owned_bytes": words[2],
            "next_token": words[3],
            "backend": words[4],
            "files": words[5],
            "blocks": words[6],
            "surface": words[7],
        }

    def utf16_snapshot(self, address: int) -> Capture:
        """Read only a loaded original string, stopping before any heap suffix."""
        if not 0x1000 <= address <= 0x08000000 - FILE_CAPTURE_LIMIT or address & 1:
            return {"unavailable": "invalid original UTF-16 pointer", "address": address}
        raw = bytearray()
        terminated = False
        try:
            for offset in range(0, FILE_CAPTURE_LIMIT, 2):
                unit = self.r.read(address + offset, 2)
                if unit == b"\0\0":
                    terminated = True
                    break
                raw.extend(unit)
        except RuntimeError as error:
            return {"unavailable": str(error), "address": address, "prefix_hex": raw.hex()}
        return {
            "address": address,
            "bytes": len(raw),
            "limit_bytes": FILE_CAPTURE_LIMIT,
            "terminated": terminated,
            "truncated": not terminated,
            "hex": raw.hex(),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "text": raw.decode("utf-16le", "replace"),
        }

    def native_app_details(self) -> dict[str, object]:
        """Snapshot loaded App-owned user content without calling a lazy loader."""
        result = []
        for app in self.catalog()["apps"]:
            if app["type"] != 15:
                continue
            raw = bytes.fromhex(app["object_prefix_hex"])
            meta = struct.unpack_from("<6I", raw, 0x48)
            item: dict[str, object] = {
                "address": app["address"],
                "name": app["name"],
                "flags": app["flags"],
                "body_header": app.get("body_header"),
                "settings": {
                    "angle": meta[2],
                    "number_format": meta[3],
                    "digits": meta[4],
                    "complex_mode": meta[5],
                },
            }
            note = struct.unpack_from("<I", raw, 0x64)[0]
            note_record: dict[str, object] = {"address": note, "loaded": bool(note)}
            item["note"] = note_record
            if note:
                if not 0x1000 <= note <= 0x07FFFFF4 or note & 3:
                    note_record["unavailable"] = "invalid original note pointer"
                else:
                    header = self.r.read(note, 12)
                    count, text = struct.unpack_from("<II", header)
                    note_record.update(
                        {
                            "header_hex": header.hex(),
                            "changed": header[8],
                            "byte_length": count,
                            "text_address": text,
                        }
                    )
                    take = min(count, FILE_CAPTURE_LIMIT)
                    if count & 1 or (
                        count and (text & 1 or not 0x1000 <= text <= 0x08000000 - take)
                    ):
                        note_record["unavailable"] = "invalid original note text span"
                    else:
                        capture = self.capture_bytes(text, count)
                        if "hex" in capture:
                            capture["text"] = bytes.fromhex(capture["hex"]).decode(
                                "utf-16le", "replace"
                            )
                        note_record["text"] = capture
            program_address = app["address"] + 0x6C
            header = self.r.read(program_address, 96)
            compiled, source = struct.unpack_from("<II", header, 16)
            associated_program: dict[str, object] = {
                "address": program_address,
                "header_hex": header.hex(),
                "source_address": source,
                "compiled_address": compiled,
                "loaded": bool(source),
            }
            item["associated_program"] = associated_program
            if source:
                associated_program["source"] = self.utf16_snapshot(source)
            result.append(item)
        return {"wire_seq": self.r.seq, "apps": result}

    def catalog(self, include_ui: bool = False) -> CatalogSnapshot:
        return self.read_catalog(self.r, include_ui)

    @staticmethod
    def read_catalog(
        r: ObserverRSP, include_ui: bool = False, *, revision: int = 19148
    ) -> CatalogSnapshot:
        if revision not in CATALOG_NAME_PROVIDERS:
            raise ValueError("Unsupported original Apps view revision")
        m = r.word(0x91A4)
        count = r.word(m + 0x370)
        array = r.word(m + 0x1C)
        result: CatalogSnapshot = {
            "manager": m,
            "count": count,
            "current_app": r.word(m + 0x18),
            "view": r.word(m + 0x10),
            "apps": [],
        }
        if count > 4096:
            raise RuntimeError("implausible stock App count during observation")
        for i in range(count):
            a = r.word(array + 4 * i)
            raw = r.read(a, 108)
            w = struct.unpack_from("<11I", raw, 64)
            entry: CatalogApp = {
                "index": i,
                "address": a,
                "name": raw[:64].decode("utf-16le", "replace").split("\0", 1)[0],
                "flags": w[0],
                "type": w[2],
                "schema": w[3],
                "body": w[8],
                "class_descriptor": w[10],
                "object_prefix_hex": raw.hex(),
            }
            if w[2] == 15 and w[8]:
                b = r.read(w[8], 32)
                bw = struct.unpack("<8I", b)
                entry.update({"body_header": list(bw), "body_header_hex": b.hex()})
                if 32 <= bw[2] <= 16384:
                    entry["body_hex"] = r.read(w[8], bw[2]).hex()
            result["apps"].append(entry)
        if include_ui:
            surface = r.word(0x91A8)
            widget = r.word(surface + 0x5C) if surface else 0
            state: CatalogUI = {"surface": surface, "widget": widget, "is_apps_catalog": False}
            result["ui"] = state
            if widget:
                provider = r.word(widget + 0xC0)
                state["name_provider"] = provider
                # Independently decoded original initializers install 14130B
                # (Rev17818) and 14132B (Rev19148). Interpret a selection only
                # after recognizing the selected revision's exact view.
                if provider == CATALOG_NAME_PROVIDERS[revision]:
                    mode = r.word(m + 0x374)
                    selected = r.word(widget + 0x64)
                    if mode not in (0, 1, 2) or selected >= count:
                        raise RuntimeError("unknown original Apps selection/sort state")
                    order = r.word(m + 0x178) if mode else array
                    if count and not order:
                        raise RuntimeError("missing original Apps order")
                    rows = [r.word(order + 4 * i) for i in range(count)]
                    known = {entry["address"]: entry for entry in result["apps"]}
                    if len(set(rows)) != count or set(rows) != set(known):
                        raise RuntimeError(
                            "original Apps sort view is not a complete object permutation"
                        )
                    app = known[rows[selected]]
                    state.update(
                        {
                            "is_apps_catalog": True,
                            "sort_mode": mode,
                            "selected_row": selected,
                            "row_addresses": rows,
                            "selected_address": app["address"],
                            "selected_name": app["name"],
                            "selected_type": app["type"],
                        }
                    )
        return result

    def module_entry(self, g: dict[str, int], c: Call) -> None:
        entry = g["r0"]
        api = g["r1"]
        request = g["r2"]
        c["boot_api_hex"] = self.read(api, 32)
        c["request_hex"] = self.read(request, 32)
        selected = None
        base = None
        for rt in self.runtimes:
            candidate = (entry & ~1) - (rt["header"][7] & ~1)
            try:
                header = self.r.read(candidate - 64, 64)
            except RuntimeError:
                continue
            if header == rt["data"][:64]:
                selected = rt
                base = candidate
                break
        if selected is None or base is None:
            raise RuntimeError("real ax_boot_call target does not match a supplied AXRT header")
        h = selected["header"]
        expected = bytearray(selected["data"][64 : 64 + h[5]])
        for offset in struct.unpack_from("<" + "I" * h[8], selected["data"], 64 + h[5]):
            struct.pack_into(
                "<I",
                expected,
                offset,
                (struct.unpack_from("<I", expected, offset)[0] + base) & 0xFFFFFFFF,
            )
        actual = self.r.read(base, h[5])
        bss = self.r.read(base + h[5], h[6])
        c["module"] = {
            "base": base,
            "entry": entry,
            "version": h[4],
            "file_sha256": selected["sha256"],
            "image_bytes": h[5],
            "image_sha256": hashlib.sha256(actual).hexdigest(),
            "expected_relocated_sha256": hashlib.sha256(expected).hexdigest(),
            "relocation_matches": actual == expected,
            "bss_bytes": h[6],
            "fresh_bss_zero": not any(bss),
        }
        if actual != expected:
            raise RuntimeError("observed Runtime image does not match independently relocated AXRT")
        self.current_module = c["module"]
        keys: tuple[str, ...] = (
            "ax_runtime_dispatch",
            "aspex_finish",
            "axl_load",
            "axl_invoke",
            "axl_native_call",
            "axl_unload",
            "ax_services_begin",
            "ax_services_end",
            "ax_catalog_sync",
            "ax_catalog_upsert",
            "ax_catalog_remove",
            "ax_catalog_return_home",
            "key_wait",
            "time_now",
            "graphics_line",
            "graphics_redraw",
            "ax_app_file_open_named",
            "ax_app_file_read",
            "ax_app_file_write",
            "ax_app_file_close",
            "ax_app_mem_alloc",
            "ax_app_mem_realloc",
            "ax_app_mem_free",
            "ax_stock_allocate",
            "ax_stock_release",
            "ax_stock_storage_sync",
        )
        if self.observe_storage:
            keys += ("axl_file_read", "axl_file_replace", "catalog_read", "axl_control")
            # This stock address is watched only inside a verified Runtime
            # invocation, and is removed with the module's other watches.
            self.names[0x3B0944] = "original_file_open"
            self.dynamic.add(0x3B0944)
            self.bp(0x3B0944)
        for key in keys:
            if key in selected["symbols"]:
                address = (base + selected["symbols"][key]) & ~1
                self.names[address] = key
                self.dynamic.add(address)
                self.bp(address)

    def process(self) -> None:
        r = self.r
        pc = r.reg(15)
        sp = r.reg(13)
        thread = r.word(0x1BB90)
        module_finished = False
        storage_barrier_finished = False
        for c in list(self.pending):
            g = c["entry"]["registers"]
            if c["return_address"] == pc and g["r13"] == sp and c["entry"]["thread"] == thread:
                c["return"] = self.snap()
                value = r.reg(0)
                c["return_signed"] = signed(value)
                c["preserved"] = {
                    f"r{i}": g[f"r{i}"] == c["return"]["registers"][f"r{i}"]
                    for i in [*range(4, 12), 13]
                }
                name = c["name"]
                if getattr(self, "observe_storage", False):
                    self.storage_return(c, g, value)
                if name == "aspex_command":
                    c["result_object_hex"] = self.read(value, 16)
                if name == "ax_app_file_read" and 0 < signed(value) <= g["r3"]:
                    c["read_data"] = self.capture_bytes(g["r2"], value)
                if name == "ax_services_end" and "hex" in c.get("scope_before", {}):
                    c["scope_after"] = self.scope_state(g["r0"], after=True)
                    c["scope_after_hex"] = c["scope_after"].get("hex")
                if name == "ax_boot_manage":
                    c["management_result_hex"] = self.read(g["r3"], 4)
                if name == "ax_catalog_class_read":
                    c["meta_after_hex"] = self.read(g["r3"], 36)
                if name == "ax_catalog_class_write":
                    c["payload_bytes_hex"] = self.read(g["r0"], 4)
                    c["payload_pointer_hex"] = self.read(g["r1"], 4)
                if name == "axl_load":
                    raw = r.read(g["r3"], 108)
                    w = struct.unpack("<27I", raw)
                    c["image_struct_hex"] = raw.hex()
                    if value == 0:
                        im: LoadedImage = {
                            "app_id": w[1],
                            "version": w[2],
                            "image_bytes": w[4],
                            "bss_bytes": w[8],
                            "entry_offset": w[9],
                            "allocation": w[19],
                            "base": w[20],
                            "stack_bottom": w[21],
                            "stack_top": w[22],
                            "allocation_bytes": w[23],
                        }
                        c["loaded_image"] = im
                        c["image_hex"] = self.read(im["base"], im["image_bytes"])
                        c["bss_hex"] = self.read(im["base"] + im["image_bytes"], im["bss_bytes"])
                        self.images[(im["base"] + im["entry_offset"]) & ~1] = im
                if name in ("axl_native_call", "axl_invoke"):
                    c["trace_after_hex"] = self.read(c["trace_address"], 80)
                if name == "file_app_entry":
                    c["app_result_hex"] = self.read(g["r2"], 8)
                    c["g0_after_hex"] = self.read(c["g0_address"], 48)
                    c["bss_after_hex"] = self.read(
                        c["loaded_image"]["base"] + c["loaded_image"]["image_bytes"],
                        c["loaded_image"]["bss_bytes"],
                    )
                if name in (
                    "ax_catalog_upsert",
                    "ax_catalog_remove",
                    "ax_catalog_sync",
                    "ax_catalog_class_activate",
                ):
                    c["catalog_after"] = self.catalog()
                if name == "ax_boot_call":
                    module_finished = True
                if name in STORAGE_HELPERS:
                    storage_barrier_finished = True
                self.calls.append(c)
                self.pending.remove(c)
                self.events.append({"kind": "return", "id": c["id"], "wire_seq": r.seq})
        if storage_barrier_finished:
            self.storage_barrier_returned()
        if module_finished:
            for address in list(self.dynamic):
                self.names.pop(address, None)
                self.bp(address, False)
            self.dynamic.clear()
            self.images.clear()
            self.current_module = None
        if pc in self.names:
            current = r.regs()
            repeated = any(
                c["name"] == self.names[pc]
                and c["entry"]["thread"] == thread
                and c["entry"]["registers"] == current
                for c in self.pending
            )
            if self.names[pc] == "graphics_line" and not self.line_budget:
                self.events.append(
                    {
                        "kind": "graphics_observation_budget",
                        "pc": pc,
                        "wire_seq": r.seq,
                        "note": "First 140 line calls retained per native invocation; screenshots retain subsequent drawing.",
                    }
                )
                self.names.pop(pc)
                repeated = True
            if not repeated:
                self.seq += 1
                c = {"id": self.seq, "name": self.names[pc], "entry": self.snap()}
                g = c["entry"]["registers"]
                name = c["name"]
                c["return_address"] = g["r14"] & ~1
                if getattr(self, "observe_storage", False):
                    self.storage_entry(c, g)
                if name == "aspex_command":
                    c["descriptor_hex"] = self.read(g["r0"], 40)
                    c["command_name"] = self.utf16(r.word(g["r0"]))
                    if g["r2"] <= 3:
                        pointers = [r.word(g["r1"] + 4 * i) for i in range(g["r2"])]
                        c["argument_objects"] = [self.read(p, 16) for p in pointers]
                if name == "ax_boot_call":
                    self.module_entry(g, c)
                if name in STORAGE_HELPERS:
                    self.storage_barrier_entry(c)
                if name == "ax_runtime_dispatch":
                    c["request_hex"] = self.read(g["r1"], 32)
                if name == "ax_catalog_class_read":
                    c["payload_bytes"] = g["r2"]
                    c["payload_prefix_hex"] = self.read(g["r1"], min(g["r2"], 4096))
                    c["meta_before_hex"] = self.read(g["r3"], 36)
                if name == "aspex_finish":
                    c["status"] = signed(g["r0"])
                    c["result_hex"] = self.read(g["r1"], 8)
                if name == "axl_native_call":
                    c["app_address"] = g["r0"]
                    c["stack_top"] = r.word(g["r13"])
                    c["trace_address"] = r.word(g["r13"] + 4)
                    address = g["r0"] & ~1
                    self.names[address] = "file_app_entry"
                    self.dynamic.add(address)
                    self.bp(address)
                if name == "axl_invoke":
                    c["trace_address"] = r.word(g["r13"])
                if name == "file_app_entry":
                    self.line_budget = 140
                    c["first64_hex"] = self.read(pc, 64)
                    c["api_hex"] = self.read(g["r0"], 112)
                    c["call_hex"] = self.read(g["r1"], 12)
                    c["loaded_image"] = self.images[pc]
                    c["module"] = self.current_module
                    c["g0_address"] = r.word(0x91A8)
                    c["g0_before_hex"] = self.read(c["g0_address"], 48)
                    c["system_registers_le"] = r.system_registers()
                if name in (
                    "ax_catalog_class_activate",
                    "original_catalog_start",
                    "original_app_switch",
                ):
                    c["catalog_before"] = self.catalog(include_ui=name == "original_catalog_start")
                if name in ("ax_catalog_delete_confirm", "ax_catalog_clear_confirm"):
                    c["catalog_before"] = self.catalog(include_ui=True)
                if name in ("original_catalog_row", "ax_catalog_draw_row"):
                    c["stack_arguments_hex"] = self.read(g["r13"], 24)
                if name == "ax_catalog_message":
                    c["message"] = self.ascii_text(g["r0"])
                if name == "ax_catalog_upsert":
                    c["metadata_info_hex"] = self.read(g["r0"], 32)
                if name == "ax_app_file_open_named":
                    c["file_name"] = self.ascii_text(g["r1"])
                if name == "ax_app_file_write":
                    c["write_data"] = self.capture_bytes(g["r2"], g["r3"])
                if name == "ax_services_end":
                    c["scope_before"] = self.scope_state(g["r0"])
                    c["scope_before_hex"] = c["scope_before"].get("hex")
                if name == "graphics_line":
                    self.line_budget -= 1
                    c["surface_hex"] = self.read(g["r0"], 48)
                    c["stack_arguments_hex"] = self.read(g["r13"], 8)
                self.pending.append(c)
                self.bp(c["return_address"])
                self.events.append({"kind": "entry", "id": c["id"], "wire_seq": r.seq})
        if pc in self.active:
            self.bp(pc, False)
            reply = r.command("s")
            self.events.append(
                {"kind": "real_cpu_step", "pc": pc, "reply": reply, "wire_seq": r.seq}
            )
            if pc in self.names or any(c["return_address"] == pc for c in self.pending):
                self.bp(pc)
        self.save()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("out", "candidate", "build-dir", "seed", "binary", "runtime", "runtime-build"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--library-path", type=Path)
    p.add_argument("--install-receipt", type=Path)
    p.add_argument("--binary-receipt", type=Path)
    p.add_argument("--commands", type=Path)
    p.add_argument("--icount")
    p.add_argument("--boot-seconds", type=float, default=6)
    p.add_argument("--keep-working-nand", action="store_true")
    p.add_argument(
        "--observe-storage",
        action="store_true",
        help="record bounded manager file data and original open/CWD state during verified Runtime calls",
    )
    p.add_argument(
        "--additional-runtime",
        type=Path,
        nargs=2,
        action="append",
        default=[],
        metavar=("AXRT", "BUILD_DIR"),
    )
    a = p.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    build = load_object(a.build_dir / "build.json")
    runtime = load_runtime(a.runtime, a.runtime_build)
    runtimes = [runtime] + [
        load_runtime(binary, build_dir) for binary, build_dir in a.additional_runtime
    ]
    if sha(a.build_dir / "addon.bin") != build["binary_sha256"]:
        raise ValueError("shim binary changed")
    if sha(a.build_dir / "addon.elf") != build["elf_sha256"]:
        raise ValueError("shim ELF changed")
    identity = check_model(a.binary, a.binary_receipt)
    nand = out / "nand-working.bin"
    with (
        gzip.open(a.seed, "rb") if a.seed.suffix == ".gz" else a.seed.open("rb") as src,
        nand.open("xb") as dst,
    ):
        shutil.copyfileobj(src, dst)
    boot_events: list[dict[str, object]] = []
    screens: list[dict[str, object]] = []
    commands: list[dict[str, object]] = []
    normal_ui_actions: list[dict[str, object]] = []
    report: dict[str, object] = {
        "schema": "aspex.catalog.observer.v1",
        "physical_device_test": False,
        "command": sys.argv,
        "candidate_sha256": sha(a.candidate),
        "bootstrap_sha256": build["binary_sha256"],
        "bootstrap_build_sha256": sha(a.build_dir / "build.json"),
        "qemu_identity": identity,
        "qemu_sha256": identity["binary_sha256"],
        "seed_sha256": sha(a.seed),
        "nand_initial_sha256": sha(nand),
        "runtime_sha256": runtime["sha256"],
        "runtime_build_sha256": runtime["build_receipt_sha256"],
        "runtime_inputs": [
            {k: rt[k] for k in ("path", "build_dir", "sha256", "build_receipt_sha256")}
            for rt in runtimes
        ],
        "input_model": "ordinary front-panel down/up with measured DIGCTL time",
        "storage_observation": a.observe_storage,
        "boot_events": boot_events,
        "screens": screens,
        "commands": commands,
        "normal_ui_actions": normal_ui_actions,
        "sources": {
            str(f.relative_to(ROOT)): sha(f)
            for f in (
                Path(__file__),
                ROOT / "emulator/observe.py",
                ROOT / "emulator/observer_transport.py",
                ROOT / "emulator/input_keys.py",
                ROOT / "tools/model_protocol.py",
            )
        },
    }
    if a.install_receipt:
        ir = json.loads(a.install_receipt.read_text())
        tr = ir["usb_session"]["firmware_transfers"]
        if len(tr) != 3 or not all(
            t["matches_input"] and t["original_bytes_sha256"] == sha(a.candidate) for t in tr
        ):
            raise ValueError("original updater receipt does not match candidate")
        report["install_receipt_sha256"] = sha(a.install_receipt)
    save(out / "run.json", report)
    shutil.copy2(__file__, out / "observer-source.py")
    gp, qp = port(), port()
    cmd = [
        *qemu_host_command(a.binary, a.library_path, report),
        "-accel",
        "tcg,tb-size=64",
        "-M",
        "stmp3770,boot-lcd-rs=1,boot-lcd-data=6",
        "-S",
        "-display",
        "none",
        "-monitor",
        "none",
        "-serial",
        "file:" + str(out / "serial.log"),
        "-qmp",
        f"tcp:127.0.0.1:{qp},server=on,wait=off",
        "-gdb",
        f"tcp:127.0.0.1:{gp}",
        "-global",
        "stmp3770-gpmi.nand-profile=k9f1g08u0d-cs0",
        "-drive",
        f"file={nand},if=none,format=raw",
    ]
    if a.icount:
        cmd += ["-icount", a.icount]
    env = os.environ.copy()
    if a.library_path:
        env["LD_LIBRARY_PATH"] = str(a.library_path.resolve())
    report["qemu_command"] = cmd
    proc = r = q = ob = None
    try:
        with (out / "stderr.log").open("wb") as err:
            proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=err)
            report["owned_pid"] = proc.pid
            q = QMP(qp, proc)
            r = ObservedRSP(gp, out)
            gate: dict[str, object] = {}
            sections = inspect(a.candidate.read_bytes(), gate)
            report["gate"] = gate
            host = sections["host"]
            pos = 0
            while pos < len(host):
                op = host[pos + 1]
                addr, n, arg = struct.unpack_from("<III", host, pos + 4)
                pos += 16
                if op == 2:
                    r.write(addr, host[pos : pos + n])
                    pos += (n + 15) // 16 * 16
                elif op == 3:
                    r.write(addr, (struct.pack("<I", arg) * (n // 4 + 1))[:n])
                elif op in (4, 5):
                    r.putreg(25, (r.reg(25) & ~32) | (32 if addr & 1 else 0))
                    r.putreg(0, arg)
                    r.putreg(15, addr & ~1)
                    point = 0xFFFF0000 if op == 5 else 0x13B10E
                    if op == 5:
                        r.putreg(13, 0x7F000)
                        r.putreg(14, point)
                    else:
                        r.sealed = True
                        report["post_jump_write_guard_enabled"] = True
                        report["last_allowed_guest_write_wire_seq"] = r.seq
                    r.bp(point)
                    event = {
                        "op": op,
                        "entry": addr,
                        "execution": r.run(3 if op == 5 else 40),
                        "after": r.regs(),
                    }
                    boot_events.append(event)
                    if r.reg(15) != point:
                        raise RuntimeError(
                            "real stock SB host command did not reach expected boundary"
                        )
                    r.bp(point, False)
                    if op == 4:
                        break
                elif op != 0:
                    raise RuntimeError("unexpected original host opcode")
            ob = CatalogObserver(
                r,
                out,
                {k: int_value(v) for k, v in object_value(build["symbols"]).items()},
                runtimes,
                observe_storage=a.observe_storage,
            )
            ob.until(a.boot_seconds)

            def screen(label: str) -> dict[str, object]:
                assert q is not None and r is not None
                path = out / f"screen-{len(screens):03}.ppm"
                q.command("screendump", filename=str(path))
                raw = path.read_bytes()
                Image.open(path).save(path.with_suffix(".png"))
                with gzip.open(str(path) + ".gz", "wb") as dst:
                    dst.write(raw)
                path.unlink()
                result: dict[str, object] = {
                    "label": label,
                    "png": path.with_suffix(".png").name,
                    "raw_ppm_sha256": hashlib.sha256(raw).hexdigest(),
                }
                address = r.word(0x91A8)
                words = struct.unpack("<12I", r.read(address, 48))
                g0: dict[str, object] = {"address": address, "words": list(words)}
                result["g0"] = g0
                if words[2] == 256 and words[3] == 127 and words[9] == 86 and words[11] == 0x54BD34:
                    frame = r.read(words[4], words[3] * words[9])
                    target = out / f"g0-{len(screens):03}.bin.gz"
                    with gzip.open(target, "wb") as dst:
                        dst.write(frame)
                    g0.update(
                        {
                            "framebuffer_bytes": len(frame),
                            "framebuffer_sha256": hashlib.sha256(frame).hexdigest(),
                            "snapshot": target.name,
                        }
                    )
                screens.append(result)
                save(out / "run.json", report)
                return result

            def running() -> dict[str, object]:
                assert r is not None and ob is not None and q is not None
                for _ in range(1000):
                    if r.reg(15) in ob.active:
                        ob.process()
                    r.send("c")
                    state = object_value(q.command("query-status"))
                    if state.get("running"):
                        return state
                    r.wait_running(0.001)
                raise RuntimeError("could not reach running original UI")

            def input_send(events: list[dict[str, object]]) -> object:
                assert q is not None and r is not None
                deadline = time.monotonic() + 180
                while True:
                    try:
                        return q.command("input-send-event", events=events)
                    except RuntimeError as exc:
                        if "VM not running" not in str(exc) or time.monotonic() > deadline:
                            raise
                        r.wait_running(0.001)
                        running()

            def action(s: str, seconds: float = 0.7, hold_ms: int = 300) -> None:
                assert ob is not None and r is not None
                kind, value = s.split(":", 1)
                record: dict[str, object] = {
                    "action": s,
                    "state_at_input": running(),
                    "wire_seq": r.seq,
                }
                if kind == "key":
                    down: list[dict[str, object]] = [
                        {
                            "type": "key",
                            "data": {"down": True, "key": {"type": "qcode", "data": value}},
                        }
                    ]
                    up: list[dict[str, object]] = [
                        {
                            "type": "key",
                            "data": {"down": False, "key": {"type": "qcode", "data": value}},
                        }
                    ]
                elif kind == "click":
                    x, y = BUTTONS[value]
                    down = [
                        {"type": "abs", "data": {"axis": "x", "value": round(x * 32767 / 575)}},
                        {"type": "abs", "data": {"axis": "y", "value": round(y * 32767 / 1151)}},
                        {"type": "btn", "data": {"button": "left", "down": True}},
                    ]
                    up = [{"type": "btn", "data": {"button": "left", "down": False}}]
                else:
                    raise ValueError("unknown physical action " + s)
                record["down"] = input_send(down)
                record["down_interval"] = ob.until_virtual(hold_ms * 1000, True)
                running()
                record["up"] = input_send(up)
                record["released_interval"] = ob.until_virtual(
                    max(60000, int(seconds * 1e6) - hold_ms * 1000), True
                )
                normal_ui_actions.append(record)

            print(json.dumps({"ready": True, "screen": screen("after boot")}), flush=True)
            incoming = (
                iter(list_value(json.loads(a.commands.read_text())))
                if a.commands
                else (json.loads(line) for line in sys.stdin)
            )
            for raw_command in incoming:
                command = object_value(raw_command, "observer command")
                commands.append(command)
                save(out / "run.json", report)
                if "runtime" in command:
                    ob.runtimes.append(
                        load_runtime(
                            str_value(command["runtime"]), str_value(command["runtime_build"])
                        )
                    )
                actions = [str_value(item) for item in list_value(command.get("actions", []))]
                if "text" in command:
                    actions += text_actions(str_value(command["text"]))
                for item in actions:
                    action(
                        item,
                        float_value(command.get("seconds", 0.7)),
                        int_value(command.get("hold_ms", 300)),
                    )
                if "wait" in command:
                    ob.until(float_value(command["wait"]))
                if "wait_virtual_us" in command:
                    ob.until_virtual(int_value(command["wait_virtual_us"]))
                for option, name in [
                    ("await_gateway_returns", "aspex_command"),
                    ("await_app_returns", "file_app_entry"),
                ]:
                    if option in command:
                        deadline = time.monotonic() + float_value(command.get("max_seconds", 600))
                        while (
                            sum(c["name"] == name for c in ob.calls) < int_value(command[option])
                            and time.monotonic() < deadline
                        ):
                            ob.until(0.5)
                        observed = sum(c["name"] == name for c in ob.calls)
                        if observed < int_value(command[option]):
                            list_value(command.setdefault("await_timeouts", [])).append(
                                {
                                    "option": option,
                                    "expected": command[option],
                                    "observed": observed,
                                }
                            )
                            if not command.get("allow_incomplete"):
                                raise RuntimeError("expected " + name + " return did not occur")
                if "after_wait_virtual_us" in command:
                    ob.until_virtual(int_value(command["after_wait_virtual_us"]))
                if command.get("catalog"):
                    command["catalog_snapshot"] = ob.catalog(include_ui=True)
                if command.get("app_details"):
                    command["native_app_details"] = ob.native_app_details()
                if command.get("snapshot"):
                    command["snapshot"] = ob.snap()
                print(
                    json.dumps(
                        {
                            "done": command,
                            "screen": screen(str_value(command.get("label", "command"))),
                            "calls": len(ob.calls),
                            "pending": len(ob.pending),
                        }
                    ),
                    flush=True,
                )
                if command.get("quit"):
                    break
            report["final_snapshot"] = ob.snap()
            report["final_catalog"] = ob.catalog()
            q.command("quit")
            proc.wait(timeout=10)
    except Exception as exc:
        LOGGER.exception("Catalog observation failed")
        report["error"] = repr(exc)
        report["traceback"] = traceback.format_exc()
        print(report["traceback"], flush=True)
    finally:
        if proc and proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=10)
        if ob:
            ob.save(force=True)
        if r:
            r.log.close()
        report["exit_code"] = proc.returncode if proc else None
        report["nand_final_sha256"] = sha(nand)
        checkpoint = out / "nand-checkpoint.bin.gz"
        with nand.open("rb") as src, gzip.open(checkpoint, "wb", compresslevel=1) as dst:
            shutil.copyfileobj(src, dst)
        report["checkpoint_sha256"] = sha(checkpoint)
        with gzip.open(checkpoint, "rb") as src:
            report["checkpoint_raw_verified"] = (
                hashlib.file_digest(src, "sha256").hexdigest() == report["nand_final_sha256"]
            )
        if report["checkpoint_raw_verified"] and not a.keep_working_nand:
            nand.unlink()
            report["working_nand_removed"] = True
        save(out / "run.json", report)
    return int("error" in report)


if __name__ == "__main__":
    raise SystemExit(main())
