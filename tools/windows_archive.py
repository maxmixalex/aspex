"""Retain a complete externally verified archive throughout stock restoration."""

from __future__ import annotations

import hashlib
import re
import threading
from pathlib import Path
from typing import ClassVar, Self

from migration.msc_archive import verify_backup, verify_components
from migration.msc_format import MAX_BYTES
from tools.json_data import decode_object
from tools.windows_backup import BackupApi, BackupOwner, digest_string
from tools.windows_transaction_directory import DIRECTORY

ROOT_MEMBERS = {"fat", "native", "fat-manifest.jsonl", "receipt.json"}


class _ArchiveRoot(BackupOwner):
    MEMBERS: ClassVar[tuple[tuple[str, int, int], ...]] = (
        ("receipt.json", 1, 1024 * 1024),
        ("fat-manifest.jsonl", 1, MAX_BYTES),
    )


class ArchiveOwner:
    """Flush first, then hold every exact native member without write sharing.

    The existing native BackupOwner supplies no-reparse ancestor ownership,
    single-link file checks and original-thread cleanup. All second-pass content
    verification is read-only, so it cannot conflict with the retained handles.
    """

    def __init__(self, directory: Path, *, api: BackupApi | None = None) -> None:
        self.directory, self.api = directory, api
        self.owner = threading.get_ident()
        self.retained: BackupOwner | None = None
        self.members: dict[int, frozenset[str]] = {}
        self.started = self.verified = self.failed = False

    def _check(self) -> None:
        if self.failed or self.retained is None or threading.get_ident() != self.owner:
            raise OSError(
                "Archive owner is unverified, closed, faulted or belongs to another thread"
            )
        try:
            self.retained.check()
            for handle, names in self.members.items():
                if frozenset(self.retained.api.names(handle)) != names:
                    raise OSError("Retained complete archive directory members changed")
        except BaseException:
            self.failed = True
            raise

    def check(self) -> None:
        if not self.verified:
            raise OSError("The complete archive has not been independently verified")
        self._check()

    def check_retained(self) -> None:
        """Check held state in constant time during a read-only device stream.

        Verified file handles deny write/delete sharing, and retained ancestor
        handles deny replacement. This does not enumerate new directory members:
        callers must still use check() at stream and publication boundaries.
        Existing write/restoration callers continue to use the full check().
        """
        held = self.retained
        thread = threading.get_ident()
        if (
            not self.verified
            or not self.started
            or self.failed
            or thread != self.owner
            or held is None
            or held.failed
            or held.close_failed
            or thread != held.owner
            or not held.handles
            or not held.files
            or len(self.members) != 3
        ):
            raise OSError("The verified archive's original retained ownership is unavailable")

    def verify(self, expected_sha256: str) -> dict[str, object]:
        if self.started or self.failed or threading.get_ident() != self.owner:
            raise OSError("Archive verification is already attempted, closed or not owned")
        self.started = True
        try:
            expected = digest_string(expected_sha256)
            # Writable flushes must finish before no-write-sharing ownership.
            first = verify_backup(self.directory, expected)
            held = _ArchiveRoot(self.directory, api=self.api)
            self.retained = held
            root = next(
                handle for handle, info in reversed(held.handles) if info.attributes & DIRECTORY
            )
            self.members[root] = frozenset(ROOT_MEMBERS)
            if set(held.api.names(root)) != ROOT_MEMBERS:
                raise ValueError("The complete archive root members differ")
            for subdirectory in ("fat", "native"):
                handle = held.api.open_directory(root, subdirectory)
                held._hold(handle, directory=True)
                names = held.api.names(handle)
                if len(names) != len(set(names)):
                    raise ValueError("Duplicate complete archive member")
                self.members[handle] = frozenset(names)
                for name in names:
                    indexed = re.fullmatch(r"[0-9a-f]{8}\.dat", name) is not None
                    if not indexed and not (
                        subdirectory == "native" and name in ("manifest.jsonl", "template.dat")
                    ):
                        raise ValueError("Unexpected or nested complete archive payload")
                    member = held.api.open_file(handle, name, "read")
                    info = held._hold(member, directory=False)
                    held.files[subdirectory + "/" + name] = member
                    if not 0 <= info.size <= MAX_BYTES:
                        raise ValueError("Complete archive payload exceeds its bounded extent")
            self._check()
            handle = held.files["receipt.json"]
            raw = held.api.read(handle, held.api.identity(handle).size)
            receipt = decode_object(raw)
            if hashlib.sha256(raw).hexdigest() != expected or first.get("receipt") != receipt:
                raise ValueError("Archive receipt changed between flush and retained ownership")
            # This replays the complete native stream and hashes every payload
            # without opening writable handles or trusting the receipt's flags.
            verify_components(self.directory, receipt)
            self._check()
            self.verified = True
            return {"receipt_sha256": expected, "receipt": receipt}
        except BaseException:
            self.failed = True
            raise

    def close(self) -> None:
        if threading.get_ident() != self.owner:
            raise OSError("Only the archive owner may close its native handles")
        self.failed = True
        if self.retained is not None:
            self.retained.close()
            self.retained = None
        self.members.clear()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
