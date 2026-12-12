"""Bounded decoder for device-created MSC archives; this never opens a device."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from migration.snapshot import file_name

BEGIN_BYTES = 256
COMPLETE_BYTES = 96
FRAME_BYTES = 560
MAX_PAYLOAD = 4096
MAX_BYTES = 0x7FFFFFFF
MAX_FILES = 65536
FRAME = struct.Struct("<8IiI")
ACTIVE_NAMES = ("ASPEXUSB.DAT", "ASPEXALT.DAT")
SUPPORTED_REVISIONS = (19148, 17818)


def canonical_json(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def hash_file(path: Path, *, chunk_bytes: int = 65536) -> tuple[int, str]:
    digest = hashlib.sha256()
    count = 0
    with open_regular(path) as stream:
        while chunk := stream.read(chunk_bytes):
            count += len(chunk)
            digest.update(chunk)
    return count, digest.hexdigest()


def open_regular(path: Path, *, writable: bool = False) -> BinaryIO:
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError(f"Expected a regular file without symlinks: {path}")
    descriptor = os.open(
        path,
        (os.O_RDWR if writable else os.O_RDONLY)
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0),
    )
    try:
        actual = os.fstat(descriptor)
        if not stat.S_ISREG(actual.st_mode) or (before.st_dev, before.st_ino) != (
            actual.st_dev,
            actual.st_ino,
        ):
            raise ValueError("File identity changed before it could be opened")
        return os.fdopen(descriptor, "r+b" if writable else "rb")
    except BaseException:
        os.close(descriptor)
        raise


def sync_directory(path: Path) -> None:
    if os.name == "posix":
        directory_flag = getattr(os, "O_DIRECTORY", None)
        if directory_flag is None:
            raise OSError("POSIX directory-open support is required for durable publication")
        descriptor = os.open(path, os.O_RDONLY | int(directory_flag))
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def context_record(data: bytes) -> dict[str, object]:
    if len(data) != 96:
        raise ValueError("Invalid startup context size")
    words = struct.unpack_from("<10I", data)
    phase, reserved = struct.unpack_from("<2I", data, 88)
    if (
        words[:5] != (0x314D4341, 96, 1, 1, 1)
        or not words[6]
        or words[7] > 1
        or not 128 <= words[8] <= MAX_BYTES
        or not 0x30000 <= words[9] <= MAX_BYTES
        or not any(data[40:56])
        or not any(data[56:88])
        or phase != 3
        or reserved
    ):
        raise ValueError("Invalid archive-only startup provenance")
    return {
        "sequence": words[6],
        "nonce_hex": data[40:56].hex(),
        "restore_reason": words[5],
        "helper_bank": words[7],
        "helper_bytes": words[8],
        "helper_version": words[9],
        "helper_sha256": data[56:88].hex(),
        "raw_context_hex": data.hex(),
        "origin": "original-primary-restore",
        "mode": "archive-only",
        "intent_phase": phase,
        "device_identity_authenticated": False,
        "hardware_cold_reset_proven": False,
        "live_state_preservation_verified": False,
    }


@dataclass(frozen=True)
class Begin:
    raw: bytes
    context: dict[str, object]
    name_utf16: bytes
    backing_bytes: int
    sectors: int
    volume_generation: int
    selector_generation: int
    backing_bank: int

    @property
    def format(self) -> int:
        return int(struct.unpack_from("<I", self.raw, 8)[0])

    @property
    def revision(self) -> int:
        return int(struct.unpack_from("<I", self.raw, 28)[0])

    @property
    def directory(self) -> str:
        return f"{int(str(self.context['sequence'])):08x}-{self.context['nonce_hex']}"


def decode_begin(data: bytes) -> Begin:
    if len(data) != BEGIN_BYTES:
        raise ValueError("Truncated MSC archive begin")
    fields = struct.unpack_from("<14I", data, 8)
    name_bytes = fields[12]
    version = fields[0]
    if (
        version not in (1, 2, 3, 4)
        or data[:8] != b"AXMSCAP" + bytes((48 + version,))
        or fields[:5] != (version, 256, 560, 4096, 1)
        or fields[5] not in SUPPORTED_REVISIONS
        or fields[10] > 1
        or fields[11] != 1
        or not 0 < name_bytes <= 64
        or name_bytes % 2
        or fields[13]
        or any(data[160 + name_bytes : 252])
        or zlib.crc32(data[:252]) != struct.unpack_from("<I", data, 252)[0]
    ):
        raise ValueError("MSC begin identity, padding or CRC mismatch")
    backing_bytes, sectors = fields[6:8]
    minimum_bytes = 4096 + sectors * 512
    if (
        not sectors
        or minimum_bytes > MAX_BYTES
        or not minimum_bytes <= backing_bytes <= MAX_BYTES
        or (backing_bytes - minimum_bytes) % 512
    ):
        raise ValueError("Active container capacity/allocated extent mismatch")
    name = data[160 : 160 + name_bytes]
    units = struct.unpack("<" + "H" * (name_bytes // 2), name)
    if 0 in units or 0xFFFF in units or name != ACTIVE_NAMES[fields[10]].encode("utf-16le"):
        raise ValueError("Active container name does not match its selected bank")
    context = context_record(data[64:160])
    if (
        context["helper_version"]
        not in {
            1: (0x30000,),
            2: (0x30001, 0x30002),
            3: (0x30003,),
            4: (0x30004,),
        }[version]
    ):
        raise ValueError("Archive disk and helper versions must be an exact supported pair")
    return Begin(
        data,
        context,
        name,
        backing_bytes,
        sectors,
        fields[8],
        fields[9],
        fields[10],
    )


@dataclass(frozen=True)
class Complete:
    raw: bytes
    stream_bytes: int
    frame_count: int
    original_file_count: int
    stream_sha256: str
    sequence: int
    nonce_hex: str

    @property
    def format(self) -> int:
        return int(struct.unpack_from("<I", self.raw, 8)[0])


def decode_complete(data: bytes) -> Complete:
    if len(data) != COMPLETE_BYTES:
        raise ValueError("Missing or truncated MSC completion record")
    fields = struct.unpack_from("<6I", data, 8)
    version = fields[0]
    minimum_frames = {1: 4, 2: 7, 3: 7, 4: 11}.get(version, 7)
    if (
        version not in (1, 2, 3, 4)
        or data[:8] != b"AXMSEND" + bytes((48 + version,))
        or fields[:2] != (version, 96)
        or not BEGIN_BYTES + minimum_frames * FRAME_BYTES <= fields[2] <= MAX_BYTES
        or not minimum_frames <= fields[3] <= (fields[2] - BEGIN_BYTES) // FRAME_BYTES
        or not 1 <= fields[4] <= MAX_FILES
        or fields[5] != 1
        or not any(data[32:64])
        or not struct.unpack_from("<I", data, 64)[0]
        or not any(data[68:84])
        or any(data[84:92])
        or zlib.crc32(data[:92]) != struct.unpack_from("<I", data, 92)[0]
    ):
        raise ValueError("MSC completion identity, bounds, padding or CRC mismatch")
    return Complete(
        data,
        fields[2],
        fields[3],
        fields[4],
        data[32:64].hex(),
        struct.unpack_from("<I", data, 64)[0],
        data[68:84].hex(),
    )


class Reader:
    def __init__(self, stream: BinaryIO, limit: int) -> None:
        self.stream, self.limit = stream, limit
        self.position = 0
        self.digest = hashlib.sha256()

    def take(self, count: int) -> bytes:
        if count < 0 or count > self.limit - self.position:
            raise ValueError("Archive frame exceeds the completed stream")
        result = bytearray()
        while len(result) < count:
            chunk = self.stream.read(count - len(result))
            if not chunk or len(chunk) > count - len(result):
                raise ValueError("Truncated archive frame")
            result.extend(chunk)
        data = bytes(result)
        self.position += count
        self.digest.update(data)
        return data


def original_name(raw: bytes) -> str:
    if not raw or len(raw) > 510 or len(raw) % 2:
        raise ValueError("Invalid original UTF16 filename extent")
    return file_name(raw.decode("utf-16le", "surrogatepass"))


def scan_native(
    stream: BinaryIO,
    complete: Complete,
    *,
    destination: Path | None = None,
    verify_payloads: Path | None = None,
) -> dict[str, object]:
    """Decode bounded frames and optionally create indexed payload files.

    A completion record is only producer evidence. The complete stream and all
    created payloads are independently hashed; no mutable authorization results.
    """
    if complete.format in (2, 3, 4):
        from migration.msc_v2 import scan_native_v2

        return scan_native_v2(
            stream, complete, destination=destination, verify_payloads=verify_payloads
        )
    reader = Reader(stream, complete.stream_bytes)
    begin = decode_begin(reader.take(BEGIN_BYTES))
    if begin.format != 1 or complete.format != 1:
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
    seen: set[str] = set()
    expected_payloads = {"manifest.jsonl", "template.dat"}
    current: dict[str, object] | None = None
    output: BinaryIO | None = None
    content_hash = hashlib.sha256()
    offset = ordinal = alias_count = excluded_count = 0
    alias: tuple[bytes, bytes, int, int] | None = None
    excluded: dict[str, object] | None = None
    template_sha = ""
    finished = False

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
                magic != 0x31434D41
                or status
                or serial != sequence
                or count > MAX_PAYLOAD
                or name_bytes > 520
            ):
                raise ValueError("Invalid native frame identity, status, sequence or size")
            data = reader.take(count)
            name = header[40 : 40 + name_bytes]
            if sequence == 0:
                if (kind, index, total, at, count, attr, name_bytes) != (6, 0, 400, 0, 400, 2, 0):
                    raise ValueError("Archive must begin with its read-only Function template")
                template_sha = hashlib.sha256(data).hexdigest()
                if destination:
                    with (destination / "template.dat").open("xb") as target:
                        if target.write(data) != len(data):
                            raise OSError("Short template write")
                        target.flush()
                        os.fsync(target.fileno())
                if verify_payloads and hash_file(verify_payloads / "template.dat") != (
                    400,
                    template_sha,
                ):
                    raise ValueError("Archived Function template changed")
                continue
            if sequence == 1:
                if (kind, index, total, at, count, attr, name_bytes) != (
                    7,
                    0,
                    96,
                    0,
                    96,
                    1,
                    0,
                ) or data != begin.raw[64:160]:
                    raise ValueError("Archive startup context differs from its begin")
                continue
            if kind == 2:
                if (
                    sequence != complete.frame_count - 1
                    or current
                    or alias
                    or name_bytes
                    or count
                    or index != ordinal
                ):
                    raise ValueError("Premature or inconsistent native directory completion")
                finished = True
                break
            if (
                kind not in (1, 4, 8)
                or index != ordinal
                or ordinal >= MAX_FILES
                or attr > 255
                or attr & 0x18
                or total > MAX_BYTES
            ):
                raise ValueError("Invalid native file ordinal, type or attributes")
            decoded = original_name(name)
            if kind == 4:
                if current or alias or at or not count or count > 30 or count % 2:
                    raise ValueError("Invalid native short-alias observation")
                original_name(data)
                alias = (name, data, total, attr)
                alias_count += 1
                continue
            if current is None:
                if at or decoded.casefold() in seen:
                    raise ValueError("Duplicate native filename or missing initial extent")
                seen.add(decoded.casefold())
                current = {
                    "index": ordinal,
                    "name": decoded,
                    "name_utf16_hex": name.hex(),
                    "attributes": attr,
                    "bytes": total,
                }
                offset = 0
                content_hash = hashlib.sha256()
                if alias is not None:
                    if alias[0] != name or alias[2:] != (total, attr):
                        raise ValueError("Short alias does not identify this file extent")
                    current["observed_alias_utf16_hex"] = alias[1].hex()
                    current["name_proof"] = "alias-unresolved"
                    alias = None
                else:
                    current["name_proof"] = "original-api-no-alias"
                if kind == 1 and name != begin.name_utf16:
                    leaf = f"{ordinal:08x}.dat"
                    current["payload"] = leaf
                    expected_payloads.add(leaf)
                    if destination:
                        output = (destination / leaf).open("xb")
            if (
                current["name_utf16_hex"] != name.hex()
                or current["bytes"] != total
                or current["attributes"] != attr
                or at != offset
            ):
                raise ValueError("Native file extents changed during streaming")
            if kind == 8:
                if (
                    excluded_count
                    or name != begin.name_utf16
                    or total != begin.backing_bytes
                    or count
                    or at
                    or current["name_proof"] != "original-api-no-alias"
                ):
                    raise ValueError("Invalid or repeated active-container exclusion")
                current.update(
                    kind="active-container-excluded",
                    exclusion_reason="active-self-recursion",
                    guarantee_level="logical-tree",
                )
                excluded = current
                emit(current)
                current = None
                ordinal += 1
                excluded_count += 1
                continue
            if name == begin.name_utf16 or count > total - offset or (not count and total):
                raise ValueError("Native file payload extent or active exclusion differs")
            if output is not None and output.write(data) != len(data):
                raise OSError("Short native payload write")
            content_hash.update(data)
            offset += count
            if offset == total:
                content_sha = content_hash.hexdigest()
                if output is not None:
                    output.flush()
                    os.fsync(output.fileno())
                    output.close()
                    output = None
                leaf = str(current["payload"])
                for directory in (destination, verify_payloads):
                    if directory and hash_file(directory / leaf) != (total, content_sha):
                        raise ValueError("Native payload failed independent disk readback")
                current.update(kind="file", sha256=content_sha)
                emit(current)
                current = None
                ordinal += 1
        if (
            not finished
            or excluded_count != 1
            or ordinal != complete.original_file_count
            or reader.position != complete.stream_bytes
            or stream.read(1)
        ):
            raise ValueError(
                "Native archive lacks exact EOF, directory completion or active exclusion"
            )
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
            "schema": "aspex.msc-native-summary.v1",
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
            "excluded_active_container": excluded,
            "active_sectors": begin.sectors,
            "active_volume_generation": begin.volume_generation,
            "active_selector_generation": begin.selector_generation,
            "template_sha256": template_sha,
            "manifest_sha256": manifest_hash.hexdigest(),
            "native_name_proof": "alias-unresolved" if alias_count else "original-api-no-alias",
            "alias_observations": alias_count,
            "conversion_authorized": False,
            "guarantee_level": "logical-tree",
        }
    finally:
        if output is not None:
            output.close()
        if manifest is not None:
            manifest.close()
