"""Rev 19148 typed-file migration, based on its original reader/writer pairs.

The caller supplies the Function template from the pinned owner-provided
firmware. No original firmware bytes are included in this module. Unknown
layouts fail closed; a textual occurrence of a command is never treated as a
compiled command binding.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from aspex_manager.app_transfer import NativeWorkspace
from migration.values import EXTENDED_COMMANDS, CommandReference, unbind_native_calls

APP_HEADER = struct.Struct("<6I")
SETTINGS_BYTES = 0x470
PLATFORM_APP_NAME = "Aspex.hpapp"
PLATFORM_APP_ID = 0x41535058
# Original Home saves an inactive view descriptor as a 32-bit -1 tag and
# four zero words. It contains no serialized expression or class reference.
EMPTY_SAVED_VIEW = b"\xff" * 4 + bytes(16)
# class -> (schema, raw body bytes, UTF-16 formula records, numeric array records)
# 0x13E031..0x13E24B and the class-specific typed-file callbacks.
STOCK_APP_LAYOUTS = {
    0: (26, 400, 10, 1),
    1: (30, 356, 10, 0),
    2: (41, 528, 10, 10),
    3: (43, 612, 15, 10),
    4: (13, 372, 0, 0),
    5: (21, 448, 20, 1),
    6: (20, 368, 10, 1),
    7: (26, 576, 30, 1),
    8: (10, 324, 0, 0),
    9: (6, 112, 0, 0),
    10: (9, 100, 0, 0),
    11: (12, 32, 0, 0),
    12: (10, 40, 0, 0),
    13: (15, 52, 0, 0),
    14: (16, 116, 1, 0),
}


@dataclass(frozen=True)
class BoundReference:
    record: int
    reference: CommandReference


@dataclass(frozen=True)
class Transformation:
    data: bytes
    classification: str
    references: tuple[BoundReference, ...] = ()
    native_app_id: int | None = None
    workspace_names: tuple[str, ...] = ()


def read_records(data: bytes, start: int = 0) -> list[bytes]:
    """Read the stock typed-file sequence of little-endian sized records."""
    if start < 0 or start > len(data):
        raise ValueError("Typed-file fixed header is truncated")
    records = []
    at = start
    while at < len(data):
        if len(data) - at < 4:
            raise ValueError("Truncated typed-file record length")
        size = struct.unpack_from("<I", data, at)[0]
        at += 4
        if size > len(data) - at:
            raise ValueError("Typed-file record exceeds its file")
        records.append(data[at : at + size])
        at += size
    return records


def write_records(records: list[bytes]) -> bytes:
    return b"".join(struct.pack("<I", len(record)) + record for record in records)


def utf16(data: bytes, *, empty: bool = False) -> str:
    if not data and empty:
        return ""
    if len(data) < 2 or len(data) % 2 or data[-2:] != b"\0\0":
        raise ValueError("A stock text record is not terminated UTF-16")
    text = data[:-2].decode("utf-16le")
    if "\0" in text:
        raise ValueError("A stock text record contains an embedded terminator")
    return text


def _unbind_record(
    records: list[bytes],
    index: int,
    references: list[BoundReference],
    commands: frozenset[str] = EXTENDED_COMMANDS,
) -> None:
    records[index], found = unbind_native_calls(records[index], commands)
    references.extend(BoundReference(index, item) for item in found)


def migrate_program(data: bytes, commands: frozenset[str] = EXTENDED_COMMANDS) -> Transformation:
    """Retain Program source and symbols, unbinding only native call nodes."""
    records = read_records(data)
    if not records or len(records[0]) < 12:
        raise ValueError("Program symbol header is missing")
    functions = struct.unpack_from("<I", records[0])[0]
    # 0x10E206 writes N function trees, one main tree, then the original source.
    if functions + 3 != len(records):
        raise ValueError("Program function count differs from its typed-file records")
    utf16(records[-1])
    references: list[BoundReference] = []
    for index in range(1, functions + 2):
        _unbind_record(records, index, references, commands)
    return Transformation(write_records(records), "stock-program", tuple(references))


def _native_workspace(name: str, data: bytes) -> NativeWorkspace:
    # Reuse the existing exact AXCA/WSF1/AXF envelope validator, without changing
    # any raw Note or associated Program files in this operation.
    encoded = name.encode("utf-16le")
    sections = struct.pack(">I", len(data)) + data + bytes(8)
    payload = bytes((2, len(encoded), 0, 0)) + encoded + sections
    return NativeWorkspace.parse(b"\xf7\x01" + struct.pack(">I", len(payload)) + payload)


def is_platform_entry(name: str, data: bytes) -> bool:
    """Recognize only the exact v3 platform file, retaining user numeric settings."""
    if name != PLATFORM_APP_NAME or len(data) != 60:
        return False
    words = struct.unpack("<15I", data)
    return words[:2] == (15, 1) and words[6:] == (
        32,
        0x41435841,
        1,
        32,
        PLATFORM_APP_ID,
        0x00030000,
        1,
        1,
        0,
    )


def migrate_app(
    name: str, data: bytes, function_template: bytes, preserve_native: bool = False
) -> Transformation:
    if len(data) < APP_HEADER.size:
        raise ValueError("App fixed header is truncated")
    kind, schema, angle, number_format, digits, complex_mode = APP_HEADER.unpack_from(data)
    records = read_records(data, APP_HEADER.size)
    if kind == 15:
        workspace = _native_workspace(name, data)
        if preserve_native:
            return Transformation(data, "native-app-preserved", native_app_id=workspace.app_id)
        if len(function_template) != 400:
            raise ValueError("The verified original Function template must contain 400 bytes")
        placeholder = APP_HEADER.pack(0, 26, angle, number_format, digits, complex_mode)
        placeholder += write_records([function_template] + [b""] * 11)
        return Transformation(
            placeholder,
            "native-app-to-function",
            native_app_id=workspace.app_id,
        )
    layout = STOCK_APP_LAYOUTS.get(kind)
    if layout is None:
        raise ValueError(f"Unrecognized persistent App class {kind}")
    expected_schema, body_bytes, strings, arrays = layout
    if (
        schema != expected_schema
        or len(records) != 1 + strings + arrays
        or len(records[0]) != body_bytes
    ):
        raise ValueError(f"Unsupported class-{kind} App schema or record layout")
    for record in records[1 : 1 + strings]:
        utf16(record, empty=True)
    if any(len(record) % 8 for record in records[1 + strings :]):
        raise ValueError("A stock App numeric array has a partial element")
    return Transformation(data, f"stock-app-{kind}")


def migrate_settings(
    data: bytes,
    configuration_tag: bytes,
    commands: frozenset[str] = EXTENDED_COMMANDS,
    *,
    remove_platform: bool = False,
) -> Transformation:
    """Migrate history and Ans; preserve real/complex values and UI preferences.

    Removing the exact Aspex Catalog name is permitted only after the caller
    verifies and archives its canonical platform file. Remaining names retain
    their saved order; the original cold loader selects the first retained App.

    The caller must leave the calculator in a supported original view before
    taking the snapshot. Current-view and Program-editor state are deliberately
    rejected until their layouts have been established for the captured state.
    """
    if len(data) < SETTINGS_BYTES or data[:4] != configuration_tag:
        raise ValueError("Unsupported calc.settings configuration header")
    records = read_records(data, SETTINGS_BYTES)
    apps = struct.unpack_from("<I", data, 0x1BC)[0]
    history = struct.unpack_from("<I", data, 0x1C8)[0]
    base = apps + history
    if len(records) not in (base + 9, base + 10):
        raise ValueError("calc.settings counts differ from its typed-file records")
    names = tuple(utf16(record) for record in records[:apps])
    if any(not name for name in names) or len(set(names)) != len(names):
        raise ValueError("calc.settings has empty or duplicate App names")
    references: list[BoundReference] = []
    for index in range(apps, base):
        _unbind_record(records, index, references, commands)
    if records[base] not in (b"", EMPTY_SAVED_VIEW) or records[base + 6]:
        raise ValueError("Unclassified saved view/editor state; use Home and close editors first")
    for record in records[base + 1 : base + 6]:
        utf16(record, empty=True)
    _unbind_record(records, base + 7, references, commands)
    for record in records[base + 8 :]:
        if record:
            if len(record) % 2 or record[-2:] != b"\0\0":
                raise ValueError("Unterminated calc.settings object-name directory")
            record.decode("utf-16le")
    header = data[:SETTINGS_BYTES]
    if remove_platform and any(name != "Aspex" and name.casefold() == "aspex" for name in names):
        raise ValueError("Platform Catalog name does not match its exact canonical spelling")
    if remove_platform and "Aspex" in names:
        if apps == 1:
            raise ValueError("Platform removal must retain another saved Catalog App")
        position = names.index("Aspex")
        del records[position]
        names = names[:position] + names[position + 1 :]
        changed_header = bytearray(header)
        struct.pack_into("<I", changed_header, 0x1BC, apps - 1)
        header = bytes(changed_header)
    return Transformation(
        header + write_records(records),
        "stock-settings",
        tuple(references),
        workspace_names=names,
    )


def migrate_file(
    name: str,
    data: bytes,
    function_template: bytes,
    configuration_tag: bytes,
    commands: frozenset[str] = EXTENDED_COMMANDS,
    preserve_native: bool = False,
    *,
    remove_platform: bool = False,
) -> Transformation:
    lowered = name.casefold()
    if lowered == "calc.settings":
        return migrate_settings(data, configuration_tag, commands, remove_platform=remove_platform)
    if remove_platform and name == PLATFORM_APP_NAME:
        if not is_platform_entry(name, data):
            raise ValueError("Platform removal requires the exact canonical Aspex file")
        return Transformation(data, "platform-entry-removal", native_app_id=PLATFORM_APP_ID)
    if lowered.endswith((".hpprgm", ".hpappprgm")):
        return migrate_program(data, commands)
    if lowered.endswith(".hpapp"):
        return migrate_app(name[:-6], data, function_template, preserve_native)
    if lowered.endswith((".hplist", ".hpmat")):
        result, references = unbind_native_calls(data, commands)
        return Transformation(
            result,
            "stock-value",
            tuple(BoundReference(0, item) for item in references),
        )
    if lowered.endswith((".hpnote", ".hpappnote")):
        # Original Notes are source text. They contain no serialized callable
        # descriptor or class dispatch table and remain byte-identical.
        return Transformation(data, "stock-note")
    if lowered.endswith(".hpgraph"):
        raise ValueError("The persistent Graph layout has not been classified")
    return Transformation(data, "resource-file")
