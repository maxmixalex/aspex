"""Archive v2/v3 validator; only v3 requires exact native handle evidence."""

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
from migration.msc_handle_binding import BINDING_BYTES, HandleBinding, decode_handle_binding
from migration.msc_v2_records import (
    SFN_ONLY,
    UNRESOLVED_LFN,
    Identity,
    OpenObservation,
    Scope,
    decode_end,
    decode_identity,
    decode_open,
    decode_scope,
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


def scan_native_v2(
    stream: BinaryIO,
    complete: Complete,
    *,
    destination: Path | None = None,
    verify_payloads: Path | None = None,
) -> dict[str, object]:
    if complete.format == 4:
        from migration.msc_v4 import scan_native_v4

        return scan_native_v4(
            stream, complete, destination=destination, verify_payloads=verify_payloads
        )
    reader = Reader(stream, complete.stream_bytes)
    begin = decode_begin(reader.take(BEGIN_BYTES))
    if complete.format not in (2, 3) or begin.format != complete.format:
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
    bound_count = 0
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
                magic != (0x32434D41 if begin.format == 2 else 0x33434D41)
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
            if begin.format == 3 and opened is not None and binding is None and kind != 13:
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
                if (kind, index, total, at, count, attr) != (12, 0, 67, 0, 67, 1):
                    raise ValueError("Archive lacks its bounded directory scope")
                scope = decode_scope(data, revision=begin.revision)
                continue
            if kind == 2:
                if (
                    sequence != complete.frame_count - 1
                    or current is not None
                    or scope is None
                    or (index, total, at, count, attr) != (ordinal, 80, 0, 80, 0)
                    or excluded_count != 1
                ):
                    raise ValueError("Premature or inconsistent native directory completion")
                decode_end(data, scope, ordinal, last_slot)
                finished = True
                break
            if (
                kind not in ((1, 8, 9, 10, 11, 13) if begin.format == 3 else (1, 8, 9, 10, 11))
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
                binding = decode_handle_binding(
                    data, current, opened, scope.descriptor, revision=begin.revision
                )
                continue
            if kind == 10:
                if opened is not None or is_excluded or at:
                    raise ValueError("Repeated or misplaced original open observation")
                if active_candidate(current, begin.name_utf16):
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
                if begin.format == 3:
                    assert binding is not None
                    row.update(
                        handle_binding_hex=binding.raw.hex(),
                        opened_handle_to_raw_slot_proven=True,
                        content_binding="open-handle-and-raw-slot",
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
            or (begin.format == 3 and bound_count != ordinal - excluded_count)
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
            "archived_original_files": ordinal - 1,
            "excluded_active_container": excluded_row,
            "active_sectors": begin.sectors,
            "active_volume_generation": begin.volume_generation,
            "active_selector_generation": begin.selector_generation,
            "template_sha256": template_sha,
            "manifest_sha256": manifest_hash.hexdigest(),
            "scope_payload_hex": scope.raw.hex(),
            "scope_kind": "original-current-directory-pattern",
            "enumeration_completion": "original-findnext-sentinel",
            "raw_directory_end_proven": False,
            "opened_handle_to_raw_slot_proven": begin.format == 3,
            "native_name_proof": "raw-observed-open-handle-bound"
            if begin.format == 3
            else "raw-observed-open-binding-unproven",
            "unresolved_lfn_observations": unresolved_count,
            "alias_observations": alias_count,
            "conversion_authorized": False,
            "guarantee_level": "logical-tree",
            **(
                {"handle_bindings": bound_count, "deletion_authorized": False}
                if begin.format == 3
                else {}
            ),
        }
    finally:
        if output is not None:
            output.close()
        if manifest is not None:
            manifest.close()
