"""Package an AXF in the original class-15 App body and F7 transport envelope.

The .hpapp output is the calculator's typed App file. The .axapp output retains
the original name, Note and Program sections for lossless SEND/receive tests.
Connectivity Kit desktop file import is a separate compatibility requirement;
this tool does not claim that an arbitrary Kit build imports either encoding.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from aspex_manager.app_transfer import (
    CATALOG_HEADER,
    CATALOG_MAGIC,
    DISTRIBUTION_TAG,
    STOCK_HEADER,
    WORKSPACE_HEADER,
    WORKSPACE_MAGIC,
    NativeWorkspace,
    WorkspaceBlob,
    app_name,
)
from runtime.tools.axf import HEADER_BYTES, MAX_FILE, TLV, WORKSPACE_TAG, parse


def tlv(kind: int, value: bytes) -> bytes:
    if len(value) > MAX_FILE - TLV.size - 3:
        raise ValueError("App metadata exceeds the original signed byte count")
    return TLV.pack(kind, 0, len(value)) + value + bytes(-len(value) % 4)


def workspace_record(blob: WorkspaceBlob) -> bytes:
    value = WORKSPACE_HEADER.pack(WORKSPACE_MAGIC, len(blob.name), len(blob.data))
    value += blob.name + blob.data
    WorkspaceBlob.parse(value)
    return tlv(WORKSPACE_TAG, value)


def default_name(text: str) -> str:
    """Match the original Catalog adapter's bounded display-name projection."""
    characters: list[str] = []
    units = 0
    for character in text:
        if (
            ord(character) < 32
            or character in '/\\:*?"<>|'
            or (not characters and character == "&")
        ):
            character = "_"
        width = 2 if ord(character) > 0xFFFF else 1
        if units + width > 31:
            break
        characters.append(character)
        units += width
    result = "".join(characters).rstrip(" .") or "Aspex"
    if ord(result[0]) < 128 and not result[0].isalpha():
        result = "A" + result[1:]
    return app_name(result)


def wire_message(name: str, body: bytes, note: bytes = b"", program: bytes = b"") -> bytes:
    encoded_name = app_name(name).encode("utf-16le")
    # Original App Note and associated Program use UTF-16LE, including the
    # empty encoding. Round-trip validation rejects truncated surrogate data.
    note.decode("utf-16le")
    if "\0" in program.decode("utf-16le"):
        raise ValueError("Associated Program source cannot contain NUL characters")
    pieces = (body, note, program)
    count = 4 + len(encoded_name) + 12 + sum(map(len, pieces))
    if count > MAX_FILE - 6:
        raise ValueError("App transfer exceeds the original signed byte count")
    payload = bytes((2, len(encoded_name), 0, 0)) + encoded_name
    payload += b"".join(struct.pack(">I", len(piece)) + piece for piece in pieces)
    return b"\xf7\x01" + struct.pack(">I", len(payload)) + payload


def package(
    axf: bytes,
    *,
    name: str | None = None,
    workspace: NativeWorkspace | None = None,
    note: str | None = None,
    program: str | None = None,
) -> NativeWorkspace:
    """Add one unmodified executable; reuse an optional original workspace.

    The package ID owns code and shared files. The original App owns its name,
    numerical settings, Note, Program and WSF1 files. The receiver validates
    and publishes code on first START, then removes the redundant AXF TLV.
    """
    application = parse(axf)
    header = application.metadata
    if header["format_version"] != 2 or header["entry_kind"] != 1:
        raise ValueError("Original App distributions require an AXF v2 GUI application")
    if workspace is not None and workspace.app_id != header["app_id"]:
        raise ValueError("The initial workspace belongs to a different application ID")
    target_name = app_name(
        name
        if name is not None
        else workspace.item.name
        if workspace is not None
        else default_name(header["display_name"])
    )
    metadata = axf[HEADER_BYTES : HEADER_BYTES + header["metadata_bytes"]]
    metadata += tlv(DISTRIBUTION_TAG, axf)
    if workspace is not None:
        metadata += b"".join(workspace_record(blob) for blob in workspace.workspace_blobs)
    body_bytes = CATALOG_HEADER.size + len(metadata)
    if body_bytes > MAX_FILE - STOCK_HEADER.size:
        raise ValueError("App body exceeds the original signed byte count")
    settings = (
        STOCK_HEADER.unpack_from(workspace.sections.body)[2:6]
        if workspace is not None
        else (0, 0, 4, 0)
    )
    state = workspace.state if workspace is not None else 1
    body = STOCK_HEADER.pack(15, 1, *settings, body_bytes)
    body += CATALOG_HEADER.pack(
        CATALOG_MAGIC,
        1,
        body_bytes,
        header["app_id"],
        header["app_version"],
        state,
        1,
        len(metadata),
    )
    body += metadata
    if note is None:
        note_bytes = (
            workspace.sections.note
            if workspace is not None
            else (header["display_name"] + "\n\n" + header["description"]).encode("utf-16le")
        )
    else:
        note_bytes = note.encode("utf-16le")
    program_bytes = (
        program.encode("utf-16le")
        if program is not None
        else workspace.sections.program
        if workspace is not None
        else b""
    )
    return NativeWorkspace.parse(wire_message(target_name, body, note_bytes, program_bytes))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("axf", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="complete .axapp distribution or original typed .hpapp body",
    )
    parser.add_argument("--wire-output", type=Path, help="complete original F7 .bin message")
    parser.add_argument("--name", help="original Apps Catalog workspace name")
    parser.add_argument("--workspace", type=Path, help="initial workspace's complete F7 export")
    parser.add_argument("--note", type=Path, help="UTF-8 initial App Note")
    parser.add_argument("--program", type=Path, help="UTF-8 associated original PPL Program")
    args = parser.parse_args()
    if args.output.suffix.lower() not in (".axapp", ".hpapp"):
        parser.error("--output must use .axapp (complete App) or .hpapp (typed body)")
    distribution = package(
        args.axf.read_bytes(),
        name=args.name,
        workspace=NativeWorkspace.parse(args.workspace.read_bytes()) if args.workspace else None,
        note=args.note.read_text(encoding="utf-8") if args.note else None,
        program=args.program.read_text(encoding="utf-8") if args.program else None,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(
        distribution.item.message
        if args.output.suffix.lower() == ".axapp"
        else distribution.sections.body
    )
    if args.wire_output:
        args.wire_output.parent.mkdir(parents=True, exist_ok=True)
        args.wire_output.write_bytes(distribution.item.message)
    print(json.dumps(distribution.summary(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
