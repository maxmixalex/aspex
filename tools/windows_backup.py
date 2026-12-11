"""Retained raw backup content and no-reparse/no-write-sharing NTFS ownership."""

from __future__ import annotations

import hashlib
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import ClassVar, Protocol, Self

from tools.json_data import decode_object, object_value
from tools.windows_transaction_directory import (
    BAD_ATTRIBUTES,
    DIRECTORY,
    Boundary,
    Identity,
    Native,
    components,
)

PAGES = 65536
PAGE_BYTES = 2112
BLOCK_BYTES = PAGE_BYTES * 64
RAW_BYTES = PAGES * PAGE_BYTES


class BackupApi(Boundary, Protocol):
    def read_chunk(self, handle: int, length: int) -> bytes: ...


def digest_string(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Exact lowercase SHA256 required")
    return value


def verify_content(
    receipt: bytes,
    expected_sha256: str,
    nand_id: str,
    reader_build_id: str,
    read: Callable[[str, int], bytes],
) -> dict[str, object]:
    if hashlib.sha256(receipt).hexdigest() != digest_string(expected_sha256):
        raise ValueError("Receipt identity differs")
    document = decode_object(receipt)
    version = document.get("schema")
    if version not in ("aspex.reader-v2.saved-two-pass.v1", "aspex.reader-v2.saved-two-pass.v2"):
        raise ValueError("Complete Reader two-pass receipt required")
    if (
        document.get("status") != "saved-two-pass-content-match"
        or document.get("complete_raw_nand") is not True
        or document.get("stopped") is not True
        or document.get("files_read_back_verified") is not True
        or document.get("flush_to_disk_requested") is not True
        or document.get("ecc_corrected") is not False
        or document.get("bad_blocks_skipped") is not False
        or document.get("files") != ["pass1.raw", "pass2.raw"]
        or not re.fullmatch(r"[0-9a-f]{16}", nand_id)
        or not re.fullmatch(r"[0-9a-f]{32}", reader_build_id)
        or document.get("nand_id") != nand_id
        or document.get("reader_build_id") != reader_build_id
    ):
        raise ValueError("Reader completion or identities differ")
    assert isinstance(version, str)
    if version.endswith("v2") and document.get("logical_page_decoded") is not False:
        raise ValueError("Raw decoding claim")
    first, second = object_value(document.get("pass1")), object_value(document.get("pass2"))
    if first != second:
        raise ValueError("Pass digests differ")
    prefix_name, suffix_name = (
        ("main_sha256", "spare_sha256")
        if version.endswith("v1")
        else ("raw_prefix_2048_sha256", "raw_suffix_64_sha256")
    )
    if (
        any(type(first.get(k)) is not int for k in ("start_page", "page_count", "raw_bytes"))
        or first.get("start_page") != 0
        or first.get("page_count") != PAGES
        or first.get("raw_bytes") != RAW_BYTES
    ):
        raise ValueError("Partial range")
    expected_raw = digest_string(first.get("raw_sha256"))
    expected_prefix = digest_string(first.get(prefix_name))
    expected_suffix = digest_string(first.get(suffix_name))
    chunks = first.get("chunks_64_pages_sha256")
    if not isinstance(chunks, list) or len(chunks) != PAGES // 64:
        raise ValueError("Missing raw block identities")
    expected_chunks = [digest_string(x) for x in chunks]
    for name in ("pass1.raw", "pass2.raw"):
        raw, prefix, suffix = hashlib.sha256(), hashlib.sha256(), hashlib.sha256()
        for block in range(PAGES // 64):
            data = read(name, BLOCK_BYTES)
            if (
                len(data) != BLOCK_BYTES
                or hashlib.sha256(data).hexdigest() != expected_chunks[block]
            ):
                raise ValueError(f"Saved {name} block {block} differs")
            raw.update(data)
            view = memoryview(data)
            for page in range(64):
                start = page * PAGE_BYTES
                prefix.update(view[start : start + 2048])
                suffix.update(view[start + 2048 : start + PAGE_BYTES])
        if (raw.hexdigest(), prefix.hexdigest(), suffix.hexdigest()) != (
            expected_raw,
            expected_prefix,
            expected_suffix,
        ):
            raise ValueError("Full pass digests differ")
    return {
        "schema": "aspex.windows.reader-backup-content.v1",
        "receipt_sha256": expected_sha256,
        "raw_sha256": expected_raw,
        "raw_bytes_per_pass": RAW_BYTES,
        "passes": 2,
        "nand_id": nand_id,
        "reader_build_id": reader_build_id,
        "format": "2112 physical serial bytes per page; no ECC decoding",
        "physical_acquisition_independently_proven": False,
    }


class BackupOwner:
    MEMBERS: ClassVar[tuple[tuple[str, int, int], ...]] = (
        ("receipt.json", 1, 1024 * 1024),
        ("pass1.raw", RAW_BYTES, RAW_BYTES),
        ("pass2.raw", RAW_BYTES, RAW_BYTES),
    )
    EXACT_MEMBERS: ClassVar[bool] = False

    def __init__(self, directory: Path, *, api: BackupApi | None = None) -> None:
        self.api = api if api is not None else Native()
        self.owner = threading.get_ident()
        self.handles: list[tuple[int, Identity]] = []
        self.files: dict[str, int] = {}
        self.failed = self.close_failed = self.verified = False
        try:
            parts = components(directory)
            handle = self.api.open_root(parts[0])
            self._hold(handle, directory=True)
            for part in parts[1:]:
                handle = self.api.open_directory(handle, part)
                self._hold(handle, directory=True)
            if self.EXACT_MEMBERS and set(self.api.names(handle)) != {
                item[0] for item in self.MEMBERS
            }:
                raise ValueError("Backup directory members differ")
            for name, minimum, maximum in self.MEMBERS:
                member = self.api.open_file(handle, name, "read")
                info = self._hold(member, directory=False)
                self.files[name] = member
                if not minimum <= info.size <= maximum:
                    raise ValueError("Invalid backup extent")
            self.check()
        except BaseException:
            self.failed = True
            self.close()
            raise

    def _hold(self, handle: int, *, directory: bool) -> Identity:
        self.handles.append((handle, Identity(0, 0, 0, 0, 0)))
        info = self.api.identity(handle)
        self.handles[-1] = (handle, info)
        if (
            info.attributes & BAD_ATTRIBUTES
            or bool(info.attributes & DIRECTORY) != directory
            or not info.index
            or (not directory and info.links != 1)
            or info.volume != self.handles[0][1].volume
        ):
            raise OSError("Redirected or linked backup")
        return info

    def check(self) -> None:
        if self.failed or not self.handles or threading.get_ident() != self.owner:
            raise OSError("Backup owner closed/faulted/wrong thread")
        try:
            for handle, before in self.handles:
                after = self.api.identity(handle)
                changed = after.key() != before.key() or after.attributes != before.attributes
                if not before.attributes & DIRECTORY:
                    changed = changed or after != before
                if changed:
                    raise OSError("Backup identity changed")
        except BaseException:
            self.failed = True
            raise

    def verify(self, expected_sha256: str, nand_id: str, reader_build_id: str) -> dict[str, object]:
        if self.verified:
            raise OSError("Already streamed; no implicit retry")
        try:
            self.check()
            handle = self.files["receipt.json"]
            receipt = self.api.read(handle, self.api.identity(handle).size)
            result = verify_content(
                receipt,
                expected_sha256,
                nand_id,
                reader_build_id,
                lambda name, size: self.api.read_chunk(self.files[name], size),
            )
            self.check()
            self.verified = True
            return result
        except BaseException:
            self.failed = True
            raise

    def verify_admitted(
        self, admission: dict[str, object], bindings: dict[str, str]
    ) -> dict[str, object]:
        from tools.json_data import str_value

        return self.verify(
            bindings["backup_receipt_sha256"],
            str_value(admission["nand_id"]),
            str_value(admission["reader_build_id"]),
        )

    def close(self) -> None:
        if self.close_failed or threading.get_ident() != self.owner:
            raise OSError("Unknown close retains owner")
        self.failed = True
        while self.handles:
            handle, _ = self.handles[-1]
            try:
                self.api.close(handle)
            except BaseException:
                self.close_failed = True
                raise
            self.handles.pop()
        self.files.clear()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
