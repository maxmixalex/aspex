"""Validate bounded Program carriers and observe their real command returns.

This module contains no boot procedure or guest write path. The USB runner
owns boot and normal front-panel input; the existing Catalog observer supplies
read-only ARM return observations and independently checks loaded AXRT images.
"""

import hashlib
import json
from pathlib import Path
import re
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "catalog/tools"))
from observe_catalog import CatalogObserver
from observe_catalog import load_runtime as load_runtime


def sha(data):
    return hashlib.sha256(data).hexdigest()


def uint(value, label):
    if type(value) is not int or not 0 <= value <= 0xFFFFFFFF:
        raise ValueError(label + " must be a u32")
    return value


def source_calls(source, name):
    matched = re.fullmatch(
        r"\s*EXPORT\s+" + re.escape(name) + r"\(\)\s+BEGIN\s+(.*?)\s+END;\s*", source, re.S
    )
    if not matched:
        raise ValueError("stream carrier must be a single straight-line exported Program")
    statements = matched.group(1).split(";")
    if statements[-1].strip():
        raise ValueError("stream statement must end with a semicolon")
    statements.pop()
    calls = []
    for index, statement in enumerate(statements):
        statement = statement.strip()
        last = index == len(statements) - 1
        if last:
            returned = re.fullmatch(r"RETURN\((.*)\)", statement, re.S)
            if not returned:
                raise ValueError("last carrier statement must return its last command")
            statement = returned.group(1)
        command = re.fullmatch(r"(ASPEXRT|ASPEXCTL|ASPEXPUT)\((.*)\)", statement)
        if not command:
            raise ValueError("carrier contains an unsupported statement")
        arguments = []
        for token in command.group(2).split(","):
            if re.fullmatch(r"[0-9]+", token):
                arguments.append(uint(int(token), "command argument"))
            elif re.fullmatch(r'"(?:[0-9A-F]{2})+"', token):
                arguments.append(bytes.fromhex(token[1:-1]))
            else:
                raise ValueError("carrier argument is not an integer or uppercase hex literal")
        calls.append((command.group(1), arguments))
    if not calls:
        raise ValueError("empty stream carrier")
    return calls


def validate_stream(path):
    """Return validated parts; reconstruct package bytes without running code."""
    path = Path(path).resolve(strict=True)
    manifest = json.loads(path.read_text())
    if not isinstance(manifest, dict) or manifest.get("schema") != "aspex.program-stream.v1":
        raise ValueError("--execute-stream requires aspex.program-stream.v1")
    name = manifest.get("program_name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Z][A-Z0-9]{0,7}", name):
        raise ValueError("invalid stream Program name")
    packages, parts = manifest.get("packages"), manifest.get("parts")
    if not isinstance(packages, list) or not packages or not isinstance(parts, list) or not parts:
        raise ValueError("stream requires packages and parts")
    known = set()
    for package in packages:
        digest = package.get("sha256")
        if (
            not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or digest in known
        ):
            raise ValueError("invalid or duplicate package SHA-256")
        known.add(digest)
        if package.get("kind") not in ("AXRT", "AXF"):
            raise ValueError("unknown stream package kind")
        if not uint(package.get("file_bytes"), "package bytes") or not uint(
            package.get("version"), "package version"
        ):
            raise ValueError("empty package or zero package version")
        if package["kind"] == "AXRT":
            if package.get("app_id") is not None:
                raise ValueError("Runtime packages have no application ID")
        elif not uint(package.get("app_id"), "application ID") or package["app_id"] > 0x7FFFFFFF:
            raise ValueError("invalid application ID")
    cursor, validated, package_evidence = 0, [], []
    for package in packages:
        first = cursor
        while cursor < len(parts) and parts[cursor].get("package_sha256") == package["sha256"]:
            cursor += 1
        selected = parts[first:cursor]
        if not selected:
            raise ValueError("packages must have nonempty contiguous parts in manifest order")
        payload, begun, sealed = bytearray(), False, False
        for index, row in enumerate(selected):
            if (
                row.get("name") != name
                or row.get("index") != index
                or row.get("count") != len(selected)
            ):
                raise ValueError("carrier name, part index or part count mismatch")
            source_path = (path.parent / row["source"]).resolve(strict=True)
            source_bytes = source_path.read_bytes()
            if sha(source_bytes) != row.get("source_sha256"):
                raise ValueError("carrier source differs from its SHA-256")
            source = source_bytes.decode("utf-8")
            if len(source.encode("utf-16le")) != row.get("source_utf16_bytes"):
                raise ValueError("carrier UTF-16 size mismatch")
            actual = []
            for command, args in source_calls(source, name):
                if sealed:
                    raise ValueError("commands follow package SEAL")
                if command == "ASPEXRT" and package["kind"] == "AXRT" and len(args) == 3:
                    operation, offset, value = args
                    if type(operation) is not int or type(offset) is not int:
                        raise ValueError("Runtime operation and offset must be integers")
                    expected = {"command": command, "operation": operation, "offset": offset}
                    control_begin, control_seal = operation == 1, operation == 3
                    put = operation == 2
                    if not (control_begin or control_seal or put):
                        raise ValueError("Runtime stream permits only BEGIN, PUT and SEAL")
                    if not put and (offset or value != 0):
                        raise ValueError("Runtime control arguments must be zero")
                elif command == "ASPEXCTL" and package["kind"] == "AXF" and len(args) == 2:
                    operation, value = args
                    if operation not in (1, 2) or value != 0:
                        raise ValueError("application stream permits only BEGIN and SEAL")
                    expected = {"command": command, "operation": operation, "offset": 0}
                    control_begin, control_seal, put = operation == 1, operation == 2, False
                elif command == "ASPEXPUT" and package["kind"] == "AXF" and len(args) == 2:
                    offset, value = args
                    expected = {"command": command, "offset": offset}
                    control_begin, control_seal, put = False, False, True
                else:
                    raise ValueError("command does not match this package kind")
                if control_begin:
                    if begun or index or actual:
                        raise ValueError("BEGIN must occur once as the first command")
                    begun = True
                    expected["result"] = 1 if package["kind"] == "AXRT" else 0
                else:
                    if not begun:
                        raise ValueError("package command precedes BEGIN")
                    if put:
                        if (
                            type(offset) is not int
                            or offset != len(payload)
                            or not isinstance(value, bytes)
                            or not 0 < len(value) <= 256
                        ):
                            raise ValueError(
                                "PUT must append a nonempty supported hex block at the exact offset"
                            )
                        payload.extend(value)
                        if len(payload) > package["file_bytes"]:
                            raise ValueError("PUT bytes exceed declared package size")
                        expected["result"] = len(payload)
                    else:
                        if index != len(selected) - 1:
                            raise ValueError("SEAL must occur in the final part")
                        sealed = True
                        expected["result"] = (
                            package["version"] if package["kind"] == "AXRT" else package["app_id"]
                        )
                actual.append(expected)
            if actual != row.get("expected_calls") or actual[-1]["result"] != row.get(
                "expected_result"
            ):
                raise ValueError("source commands differ from declared expected results")
            validated.append(
                {
                    **row,
                    "source_path": source_path,
                    "source_text": source,
                    "package_kind": package["kind"],
                }
            )
        if not sealed or len(payload) != package["file_bytes"] or sha(payload) != package["sha256"]:
            raise ValueError("reconstructed package does not match its identity")
        if package["kind"] == "AXRT":
            if len(payload) < 64 or payload[:4] != b"AXRT":
                raise ValueError("invalid reconstructed AXRT header")
            if struct.unpack_from("<I", payload, 16)[0] != package["version"] or struct.unpack_from(
                "<I", payload, 36
            )[0] != len(payload):
                raise ValueError("AXRT header differs from package metadata")
            crc_offset = 40
        else:
            if (
                len(payload) < 128
                or payload[:8] != b"AXF5APP\0"
                or struct.unpack_from("<II", payload, 28) != (package["app_id"], package["version"])
            ):
                raise ValueError("AXF header differs from package metadata")
            crc_offset = 84
        crc = struct.unpack_from("<I", payload, crc_offset)[0]
        struct.pack_into("<I", payload, crc_offset, 0)
        if zlib.crc32(payload) != crc:
            raise ValueError("reconstructed package CRC is invalid")
        package_evidence.append(
            {
                **package,
                "parts": len(selected),
                "reconstructed_sha256_matches": True,
                "header_identity_matches": True,
                "crc_valid": True,
            }
        )
    if cursor != len(parts):
        raise ValueError("unclaimed or interleaved package parts")
    return {
        "path": str(path),
        "manifest_sha256": sha(path.read_bytes()),
        "name": name,
        "packages": package_evidence,
        "parts": validated,
    }


class StreamObserver(CatalogObserver):
    """Use existing module identity/return observation with a small stop set."""

    def __init__(self, rsp, out, symbols, runtimes):
        super().__init__(rsp, out, symbols, runtimes)
        for address, name in list(self.names.items()):
            if name not in ("aspex_command", "ax_boot_manage", "ax_boot_call"):
                self.names.pop(address)
                self.bp(address, False)
        self.names[0x198C02] = "original_program_run"
        self.names[0x198AAE] = "original_program_evaluate"
        self.suspend()

    def module_entry(self, registers, call):
        super().module_entry(registers, call)
        for address in list(self.dynamic):
            if self.names[address] not in ("ax_runtime_dispatch", "aspex_finish"):
                self.dynamic.remove(address)
                self.names.pop(address)
                self.bp(address, False)

    def resume(self):
        for address in self.names:
            self.bp(address)

    def suspend(self):
        if self.pending:
            raise RuntimeError("cannot suspend command observation with pending returns")
        for address in list(self.active):
            self.bp(address, False)
        self.save(force=True)

    def program_selection(self, wanted, source):
        """Read the original Program Catalog; never call its private helpers.

        Rev19148 0x1986D0 installs the key callback at +0x48; 0x19827A
        installs the name callback at +0xC0. 0x1981DC maps UI rows to the
        original Program array, with row zero reserved for the current app.
        RUN may reorder that array, so this snapshot is never cached.
        """
        r = self.r
        manager, surface = r.word(0x91A4), r.word(0x91A8)
        widget = r.word(surface + 0x5C) if surface else 0
        state = {
            "manager": manager,
            "surface": surface,
            "widget": widget,
            "wire_seq": r.seq,
            "is_program_catalog": False,
        }
        if not manager or not widget:
            return state
        state["key_callback"] = r.word(widget + 0x48)
        state["name_callback"] = r.word(widget + 0xC0)
        if state["key_callback"] != 0x1986A9 or state["name_callback"] != 0x19825F:
            return state
        state["is_program_catalog"] = True
        count, array = r.word(manager + 0x8D8), r.word(manager + 0x8DC)
        selected = r.word(widget + 0x64)
        state.update(
            count=count,
            array=array,
            selected_row=selected,
            sort_enabled=bool(r.read(manager + 0x620, 1)[0]),
        )
        if selected > count or (count and not array):
            raise RuntimeError("invalid original Program Catalog selection")
        order = r.word(widget + 0x54) if state["sort_enabled"] else 0
        if state["sort_enabled"] and count and not order:
            raise RuntimeError("missing original Program Catalog sort map")
        desired = None
        for row in range(1, count + 1):
            index = r.word(order + 4 * (row - 1)) if order else row - 1
            if index >= count:
                raise RuntimeError("invalid original Program Catalog row mapping")
            program = r.word(array + 4 * index)
            if not program:
                raise RuntimeError("null original Program object")
            name_address = r.word(program + 88) or program + 24
            raw_name = r.read(name_address, 64)
            # The original object uses a NUL-terminated name; bytes after
            # that terminator can be unrelated heap contents, not UTF-16.
            end = next(
                (offset for offset in range(0, 64, 2) if raw_name[offset : offset + 2] == b"\0\0"),
                None,
            )
            if end is None:
                raise RuntimeError("unterminated original Program name")
            name = raw_name[:end].decode("utf-16le", "strict")
            if name == wanted:
                if desired is not None:
                    raise RuntimeError("duplicate carrier name in original Program Catalog")
                desired = {
                    "target_row": row,
                    "program_index": index,
                    "program": program,
                    "name": name,
                    "source_address": r.word(program + 20),
                    "compiled_address": r.word(program + 16),
                }
        if desired is None:
            raise RuntimeError("uploaded carrier is absent from the original Program Catalog")
        state.update(desired)
        if selected == desired["target_row"]:
            encoded = source.encode("utf-16le")
            if not desired["source_address"] or not desired["compiled_address"]:
                raise RuntimeError("carrier lacks its original parsed source/export object")
            actual = r.read(desired["source_address"], len(encoded) + 2)
            state["source_utf16_sha256"] = sha(actual[:-2])
            state["source_in_memory_matches"] = actual == encoded + b"\0\0"
            if not state["source_in_memory_matches"]:
                raise RuntimeError("selected Program source differs from the just-imported carrier")
        return state

    def program_returned(self, first_id):
        """Require the ordinary RUN handler and evaluator to have returned."""
        result = []
        for name in ("original_program_run", "original_program_evaluate"):
            calls = [call for call in self.calls if call["id"] > first_id and call["name"] == name]
            if not calls:
                return None
            if len(calls) != 1 or not all(calls[0]["preserved"].values()):
                raise RuntimeError("unexpected original Program RUN return")
            call = calls[0]
            result.append(
                {
                    "id": call["id"],
                    "name": name,
                    "entry_wire_seq": call["entry"]["wire_seq"],
                    "return_wire_seq": call["return"]["wire_seq"],
                    "return_signed": call["return_signed"],
                    "preserved_registers": True,
                }
            )
        return result

    def completed(self, first_id, expected):
        gateways = sorted(
            (
                call
                for call in self.calls
                if call["id"] > first_id and call["name"] == "aspex_command"
            ),
            key=lambda call: call["id"],
        )
        if len(gateways) > len(expected):
            raise RuntimeError("carrier executed more native commands than its manifest")
        results = []
        for call, wanted in zip(gateways, expected):
            if call.get("command_name") != wanted["command"] or not all(call["preserved"].values()):
                raise RuntimeError("native command name or preserved registers mismatch")
            start, end = call["entry"]["wire_seq"], call["return"]["wire_seq"]
            inner_name = "ax_boot_manage" if wanted["command"] == "ASPEXRT" else "aspex_finish"
            inner = [
                item
                for item in self.calls
                if item["name"] == inner_name
                and start < item["entry"]["wire_seq"] < item["return"]["wire_seq"] < end
            ]
            if len(inner) != 1:
                raise RuntimeError("missing unique actual management return inside command")
            event = inner[0]
            if inner_name == "ax_boot_manage":
                registers = event["entry"]["registers"]
                if registers["r0"] != wanted["operation"] or registers["r1"] != wanted["offset"]:
                    raise RuntimeError("Runtime management operation or offset mismatch")
                status, result = (
                    event["return_signed"],
                    int.from_bytes(bytes.fromhex(event["management_result_hex"]), "little"),
                )
            else:
                kind, result = struct.unpack("<II", bytes.fromhex(event["result_hex"]))
                status = event["status"]
                if kind:
                    raise RuntimeError("installer returned a non-integer native result")
            raw = bytes.fromhex(call["result_object_hex"])
            # Stock 0x1360BA packs its unsigned value from byte 3 onward.
            object_value = (
                int.from_bytes(raw[3:8], "little") if len(raw) >= 8 and raw[0] == 1 else None
            )
            if status or result != wanted["result"] or object_value != result:
                raise RuntimeError(
                    "native command failed or returned an unexpected committed offset/result"
                )
            results.append(
                {
                    "gateway_id": call["id"],
                    "management_id": event["id"],
                    "command": wanted["command"],
                    "status": status,
                    "result": result,
                    "original_integer_result": object_value,
                    "preserved_registers": True,
                }
            )
        return results
