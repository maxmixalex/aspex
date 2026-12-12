"""Native archive v4: parent-bound scopes, raw rereads and handle-bound files."""

from __future__ import annotations

import hashlib
import os
import zlib
from pathlib import Path
from typing import BinaryIO

from migration.msc_format import (
    BEGIN_BYTES,
    FRAME,
    FRAME_BYTES,
    MAX_FILES,
    MAX_PAYLOAD,
    Complete,
    Reader,
    canonical_json,
    decode_begin,
    hash_file,
    sync_directory,
)
from migration.msc_handle_binding import (
    BINDING_BYTES,
    HandleBinding,
    decode_handle_binding,
    decode_tree_handle_binding,
)
from migration.msc_tree_records import TreeScope
from migration.msc_tree_stream import TreeStream
from migration.msc_v2_records import (
    SFN_ONLY,
    UNRESOLVED_LFN,
    Identity,
    OpenObservation,
    Scope,
    decode_identity,
    decode_open,
    decode_seal,
)


def ascii_fold_utf16(data: bytes) -> bytes:
    result = bytearray(data)
    for at in range(0, len(data), 2):
        if result[at + 1] == 0 and 97 <= result[at] <= 122:
            result[at] -= 32
    return bytes(result)


def active_candidate(identity: Identity, name: bytes) -> bool:
    folded = ascii_fold_utf16(name)
    return any(
        ascii_fold_utf16(candidate) == folded
        for candidate in (identity.alias_name, identity.long_name)
        if candidate
    )


def scan_native_v4(
    stream: BinaryIO,
    complete: Complete,
    *,
    destination: Path | None = None,
    verify_payloads: Path | None = None,
) -> dict[str, object]:
    reader = Reader(stream, complete.stream_bytes)
    begin = decode_begin(reader.take(BEGIN_BYTES))
    if complete.format != 4 or begin.format != complete.format:
        raise ValueError("Mixed native archive disk formats")
    if (
        complete.sequence != begin.context["sequence"]
        or complete.nonce_hex != begin.context["nonce_hex"]
    ):
        raise ValueError("Completion belongs to another startup capture")
    if destination is not None:
        destination.mkdir(exist_ok=False)
    if verify_payloads is not None and (
        verify_payloads.is_symlink() or not verify_payloads.is_dir()
    ):
        raise ValueError("Expected an indexed native backup directory")
    manifest = (destination / "manifest.jsonl").open("xb") if destination else None
    manifest_hash = hashlib.sha256()
    expected_payloads = {"manifest.jsonl", "template.dat"}
    locations: set[tuple[int, int]] = set()
    scope: Scope | None = None
    current: Identity | None = None
    opened: OpenObservation | None = None
    binding: HandleBinding | None = None
    output: BinaryIO | None = None
    content_hash = hashlib.sha256()
    offset = content_crc = ordinal = excluded_count = unresolved_count = alias_count = 0
    bound_count = directory_count = 0
    tree = TreeStream(begin.revision)
    last_slot = -1
    is_excluded = data_seen = finished = False
    excluded_row: dict[str, object] | None = None
    template_sha = ""

    def emit(row: dict[str, object]) -> None:
        data = canonical_json(row) + b"\n"
        manifest_hash.update(data)
        if manifest is not None and manifest.write(data) != len(data):
            raise OSError("Short native manifest write")

    try:
        for sequence in range(complete.frame_count):
            header = reader.take(FRAME_BYTES)
            magic, kind, index, total, at, count, attr, name_bytes, status, serial = (
                FRAME.unpack_from(header)
            )
            if (
                magic != 0x34434D41
                or status
                or serial != sequence
                or count > MAX_PAYLOAD
                or name_bytes
                or any(header[40:])
            ):
                raise ValueError(
                    "Invalid native frame identity, status, sequence or legacy name area"
                )
            data = reader.take(count)
            if begin.format == 4 and opened is not None and binding is None and kind != 13:
                raise ValueError("Native handle binding must immediately follow its OPEN")
            if sequence == 0:
                if (kind, index, total, at, count, attr) != (6, 0, 400, 0, 400, 2):
                    raise ValueError("Archive must begin with its read-only Function template")
                template_sha = hashlib.sha256(data).hexdigest()
                if destination:
                    with (destination / "template.dat").open("xb") as target:
                        if target.write(data) != len(data):
                            raise OSError("Short template write")
                        target.flush()
                        os.fsync(target.fileno())
                for directory in (destination, verify_payloads):
                    if directory and hash_file(directory / "template.dat") != (400, template_sha):
                        raise ValueError("Archived Function template changed")
                continue
            if sequence == 1:
                if (kind, index, total, at, count, attr) != (7, 0, 96, 0, 96, 1) or (
                    data != begin.raw[64:160]
                ):
                    raise ValueError("Archive startup context differs from its begin")
                continue
            if sequence == 2:
                if (kind, index, total, at, count, attr) != (15, 0, 320, 0, 320, 1):
                    raise ValueError("Tree archive lacks its actual root scope")
                record = tree.begin(data)
                assert isinstance(record, TreeScope)
                scope = Scope(record.raw, record.descriptor)
                continue
            if kind in (2, 14, 15, 16, 17, 18, 19, 20, 21):
                if current is not None or opened is not None or binding is not None:
                    raise ValueError("Tree boundary interrupts an unsealed native file")
                if tree.pending is not None and kind not in (15, 19):
                    raise ValueError("Child identity must immediately bind its own scope")
                if kind == 14:
                    if (
                        index != ordinal
                        or ordinal >= MAX_FILES
                        or total
                        or at
                        or attr & 0xC8
                        or not attr & 0x10
                    ):
                        raise ValueError("Invalid directory identity frame")
                    directory_identity = decode_identity(data, directory=True)
                    if (
                        directory_identity.ordinal != ordinal
                        or directory_identity.attributes != attr
                        or directory_identity.slots[0].token in locations
                    ):
                        raise ValueError("Directory identity frame or physical token differs")
                    tree.member(directory_identity, directory=True)
                    locations.add(directory_identity.slots[0].token)
                    ordinal += 1
                    directory_count += 1
                elif kind in (15, 19):
                    size = 384 if kind == 19 else 320
                    if (index, total, at, count, attr) != (ordinal, size, 0, size, 1):
                        raise ValueError("Child scope frame does not follow its exact identity")
                    record = tree.begin(data, empty=kind == 19)
                    scope = (
                        Scope(record.raw, record.descriptor)
                        if isinstance(record, TreeScope)
                        else None
                    )
                    last_slot = -1
                elif kind == 21:
                    if (index, total, count, attr) != (tree.current.record.scope_id, 8, 8, 0):
                        raise ValueError("Empty FAT record does not bind its scope")
                    tree.chain(data, at)
                elif kind in (17, 18):
                    if (index, total, count, attr) != (
                        tree.current.record.scope_id,
                        44,
                        44,
                        0,
                    ) or at != int.from_bytes(data[:4], "little"):
                        raise ValueError("Raw directory frame does not bind the current scope")
                    tree.raw(data, after=kind == 18)
                else:
                    closing = tree.current.record
                    if (index, total, at, count, attr) != (closing.scope_id, 144, 0, 144, 0):
                        raise ValueError("Tree directory completion frame differs")
                    if (kind == 2) != (closing.depth == 0):
                        raise ValueError("Only the root may end the whole archive")
                    directory_row = tree.end(data, empty=kind == 20)
                    if directory_row is not None:
                        emit(directory_row)
                    if kind == 2:
                        if (
                            sequence != complete.frame_count - 1
                            or tree.stack
                            or tree.root_end is None
                            or excluded_count != 1
                        ):
                            raise ValueError("Premature tree archive completion")
                        finished = True
                        break
                    record = tree.current.record
                    assert isinstance(record, TreeScope)
                    scope = Scope(record.raw, record.descriptor)
                    last_slot = tree.current.last_slot
                continue
            tree.ready()
            if (
                kind not in ((1, 8, 9, 10, 11, 13) if begin.format == 4 else (1, 8, 9, 10, 11))
                or index != ordinal
                or ordinal >= MAX_FILES
                or attr > 255
                or attr & 0x18
                or total > 0x7FFFFFFF
            ):
                raise ValueError("Invalid native file ordinal, type or attributes")
            if kind == 9:
                if current is not None or at:
                    raise ValueError("Repeated identity or missing previous file seal")
                current = decode_identity(data)
                if (
                    current.ordinal != ordinal
                    or current.size != total
                    or current.attributes != attr
                    or current.sfn_slot <= last_slot
                    or current.slots[0].token in locations
                ):
                    raise ValueError("Repeated raw SFN identity or inconsistent file header")
                tree.member(current, directory=False)
                locations.add(current.slots[0].token)
                offset = content_crc = 0
                data_seen = is_excluded = False
                content_hash = hashlib.sha256()
                continue
            if current is None or total != current.size or attr != current.attributes:
                raise ValueError("Content record lacks its exact current raw identity")
            if kind == 13:
                if (
                    opened is None
                    or binding is not None
                    or is_excluded
                    or at
                    or count != BINDING_BYTES
                ):
                    raise ValueError("Repeated or misplaced native handle binding")
                assert scope is not None
                actual_scope = tree.current.record
                if not isinstance(actual_scope, TreeScope):
                    raise ValueError("Empty cache scope cannot bind an opened file")
                if actual_scope.first_cluster:
                    previous = tree.current.slots.get(current.sfn_slot - 1)
                    if previous is None:
                        raise ValueError("Child file lacks its preceding raw directory slot")
                    binding = decode_tree_handle_binding(
                        data,
                        current,
                        opened,
                        actual_scope,
                        previous,
                        revision=begin.revision,
                    )
                else:
                    binding = decode_handle_binding(
                        data, current, opened, scope.descriptor, revision=begin.revision
                    )
                continue
            if kind == 10:
                if opened is not None or is_excluded or at:
                    raise ValueError("Repeated or misplaced original open observation")
                if tree.current.record.depth == 0 and active_candidate(current, begin.name_utf16):
                    raise ValueError("Active container cannot be opened as its own archive content")
                opened = decode_open(data, current)
                leaf = f"{ordinal:08x}.dat"
                expected_payloads.add(leaf)
                if destination:
                    output = (destination / leaf).open("xb")
                continue
            if kind == 8:
                if (
                    opened is not None
                    or tree.current.record.depth != 0
                    or is_excluded
                    or excluded_count
                    or at
                    or count
                    or current.alias_name != begin.name_utf16
                    or current.size != begin.backing_bytes
                    or not (
                        current.chain_status == SFN_ONLY or current.long_name == begin.name_utf16
                    )
                ):
                    raise ValueError("Invalid or ambiguous active-container exclusion")
                is_excluded = True
                continue
            if kind == 1:
                if (
                    opened is None
                    or is_excluded
                    or at != offset
                    or count > total - offset
                    or (not count and (total or data_seen))
                ):
                    raise ValueError("Native payload extent or open/seal order differs")
                if output is not None and output.write(data) != len(data):
                    raise OSError("Short native payload write")
                content_hash.update(data)
                content_crc = zlib.crc32(data, content_crc)
                offset += count
                data_seen = True
                continue
            if at != offset or not (is_excluded or (opened is not None and data_seen)):
                raise ValueError("File seal precedes content completion or exclusion")
            decode_seal(data, current, offset, content_crc, excluded=is_excluded)
            row: dict[str, object] = {
                "index": ordinal,
                "attributes": current.attributes,
                "bytes": current.size,
                **current.manifest(),
                "scope_id": tree.current.record.scope_id,
                "seal_hex": data.hex(),
                "raw_post_check": "all-recorded-slots-equal",
                "conversion_authorized": False,
            }
            if is_excluded:
                row.update(
                    kind="active-container-excluded",
                    exclusion_reason="active-self-recursion",
                    guarantee_level="logical-tree",
                    content_io_attempted=False,
                )
                excluded_row = row
                excluded_count += 1
            else:
                assert opened is not None
                if output is not None:
                    output.flush()
                    os.fsync(output.fileno())
                    output.close()
                    output = None
                leaf = f"{ordinal:08x}.dat"
                content_sha = content_hash.hexdigest()
                for directory in (destination, verify_payloads):
                    if directory and hash_file(directory / leaf) != (total, content_sha):
                        raise ValueError("Native payload failed independent disk readback")
                row.update(
                    kind="file",
                    payload=leaf,
                    sha256=content_sha,
                    content_crc32=content_crc,
                    content_binding="open-arguments-and-sealed-stream",
                    content_io_attempted=True,
                    **opened.manifest(),
                )
                if begin.format == 4:
                    assert binding is not None
                    row.update(
                        handle_binding_hex=binding.raw.hex(),
                        opened_handle_to_raw_slot_proven=True,
                        content_binding="open-handle-and-raw-slot",
                        handle_binding_version=int.from_bytes(binding.raw[12:16], "little"),
                        handle_scope_sha256=tree.current.record.sha256.hex(),
                        handle_location_binding=(
                            "same-scope-preceding-raw-slot"
                            if tree.current.record.scope_id
                            else "sfn-raw-slot"
                        ),
                        deletion_authorized=False,
                    )
                    bound_count += 1
                unresolved_count += current.chain_status == UNRESOLVED_LFN
                alias_count += opened.selected_kind == 2
            emit(row)
            last_slot = current.sfn_slot
            current = opened = None
            binding = None
            ordinal += 1
        if (
            not finished
            or scope is None
            or excluded_count != 1
            or ordinal != complete.original_file_count
            or (begin.format == 4 and bound_count != ordinal - excluded_count - directory_count)
            or reader.position != complete.stream_bytes
            or stream.read(1)
        ):
            raise ValueError("Native archive lacks exact EOF, sealed files or active exclusion")
        if reader.digest.hexdigest() != complete.stream_sha256:
            raise ValueError("Native stream SHA-256 differs from its completion record")
        if manifest is not None:
            manifest.flush()
            os.fsync(manifest.fileno())
            manifest.close()
            manifest = None
        for directory in (destination, verify_payloads):
            if directory:
                if hash_file(directory / "manifest.jsonl")[1] != manifest_hash.hexdigest():
                    raise ValueError(
                        "Native manifest differs from the independently decoded stream"
                    )
                if {item.name for item in directory.iterdir()} != expected_payloads:
                    raise ValueError("Native backup contains unexpected or missing indexed files")
                if directory == destination:
                    sync_directory(directory)
        return {
            "schema": f"aspex.msc-native-summary.v{begin.format}",
            # Keep historical Rev19148 receipt bytes reproducible. Other
            # supported originals retain their explicit identity in the report.
            **({"firmware_revision": begin.revision} if begin.revision != 19148 else {}),
            "context": begin.context,
            "capture_directory": begin.directory,
            "begin_sha256": hashlib.sha256(begin.raw).hexdigest(),
            "complete_sha256": hashlib.sha256(complete.raw).hexdigest(),
            "stream_sha256": complete.stream_sha256,
            "stream_bytes": complete.stream_bytes,
            "frame_count": complete.frame_count,
            "original_file_count": ordinal,
            "original_entry_count": ordinal,
            "archived_original_files": ordinal - directory_count - 1,
            "original_directory_count": directory_count,
            "archived_original_directories": directory_count,
            "directory_scopes": len(tree.ids),
            "scope_count": len(tree.ids),
            "excluded_active_container": excluded_row,
            "active_sectors": begin.sectors,
            "active_volume_generation": begin.volume_generation,
            "active_selector_generation": begin.selector_generation,
            "template_sha256": template_sha,
            "manifest_sha256": manifest_hash.hexdigest(),
            "scope_payload_hex": scope.raw.hex(),
            "scope_kind": "original-rooted-directory-tree",
            "root_directory_end_hex": tree.root_end.hex() if tree.root_end else "",
            "enumeration_completion": "original-findnext-sentinel",
            "raw_directory_end_proven": True,
            "directory_digest_format": "AXDIRS01",
            "opened_handle_to_raw_slot_proven": begin.format == 4,
            "native_name_proof": "raw-observed-open-handle-bound"
            if begin.format == 4
            else "raw-observed-open-binding-unproven",
            "unresolved_lfn_observations": unresolved_count,
            "alias_observations": alias_count,
            "conversion_authorized": False,
            "guarantee_level": "logical-tree",
            **(
                {"handle_bindings": bound_count, "deletion_authorized": False}
                if begin.format == 4
                else {}
            ),
        }
    finally:
        if output is not None:
            output.close()
        if manifest is not None:
            manifest.close()
