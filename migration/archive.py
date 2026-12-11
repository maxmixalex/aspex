"""Portable before/after recovery archive with exact byte and manifest checks.

All original files are included, including AXF banks, AXRT journals, private
data and unknown resources. Native App exports without an embedded executable
are therefore not mistaken for complete application backups.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

from migration.plan import MigrationPlan, StockProfile, make_plan
from migration.snapshot import FileRecord
from tools.json_data import int_value, list_value, object_value, str_value

SCHEMA = "aspex.bootstrap-migration.v1"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_archive(path: Path, plan: MigrationPlan, capture_receipt: dict[str, object]) -> None:
    """Publish one complete archive without overwriting an existing recovery file."""
    if path.exists():
        raise FileExistsError("Choose a new migration archive filename")
    path.parent.mkdir(parents=True, exist_ok=True)
    blobs: dict[str, bytes] = {}
    rows: list[dict[str, object]] = []
    for item in plan.files:
        before, after = item.original.sha256, _digest(item.replacement)
        blobs[before] = item.original.data
        blobs[after] = item.replacement
        rows.append(
            {
                "name": item.original.name,
                "name_utf16_hex": item.original.name_utf16.hex(),
                "attributes": item.original.attributes,
                "before_sha256": before,
                "before_bytes": len(item.original.data),
                "after_sha256": after,
                "after_bytes": len(item.replacement),
                "classification": item.classification,
                "references": list(item.references),
                "native_app_id": item.native_app_id,
                "failure": item.failure,
            }
        )
    # Firmware-derived defaults stay in the private recovery archive, never in
    # the repository or an application package. Loading revalidates the plan.
    template = plan.profile.function_template
    manifest: dict[str, object] = {
        "schema": SCHEMA,
        "profile": {
            "image_sha256": plan.profile.image_sha256,
            "function_template_sha256": _digest(template),
            "configuration_tag_hex": plan.profile.configuration_tag.hex(),
        },
        "scope": "complete observed A:\\data file inventory",
        "capture_receipt": capture_receipt,
        "summary": plan.summary(),
        "files": rows,
    }
    if plan.mode != "uninstall":
        manifest["migration_mode"] = plan.mode
    if plan.remove_platform:
        manifest["remove_platform"] = True
    blobs[_digest(template)] = template
    descriptor, temporary = tempfile.mkstemp(prefix=".aspex-migration-", dir=path.parent)
    os.close(descriptor)
    staging = Path(temporary)
    try:
        with zipfile.ZipFile(staging, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
            for digest, data in sorted(blobs.items()):
                archive.writestr("sha256/" + digest, data)
        read_archive(staging)
        with staging.open("r+b") as stream:
            os.fsync(stream.fileno())
        os.link(staging, path)
        if sys.platform != "win32" and os.name == "posix":
            directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        staging.unlink(missing_ok=True)


def read_archive(path: Path) -> tuple[MigrationPlan, dict[str, object]]:
    with zipfile.ZipFile(path) as archive:
        manifest = object_value(json.loads(archive.read("manifest.json")), "migration manifest")
        if manifest.get("schema") != SCHEMA:
            raise ValueError("Unsupported migration archive schema")
        profile = object_value(manifest["profile"], "migration profile")
        expected = {"manifest.json"}
        cached: dict[str, bytes] = {}

        def blob(digest_value: object, length: int | None = None) -> bytes:
            digest = str_value(digest_value, "blob sha256")
            if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                raise ValueError("Invalid migration blob identity")
            member = "sha256/" + digest
            expected.add(member)
            info = archive.getinfo(member)
            if info.file_size > 0x7FFFFFFF or (length is not None and info.file_size != length):
                raise ValueError("Migration blob extent mismatch")
            if digest in cached:
                return cached[digest]
            data = archive.read(member)
            if _digest(data) != digest:
                raise ValueError("Migration blob checksum mismatch")
            cached[digest] = data
            return data

        original_profile = StockProfile(
            str_value(profile["image_sha256"], "firmware sha256"),
            blob(profile["function_template_sha256"], 400),
            bytes.fromhex(str_value(profile["configuration_tag_hex"], "settings tag")),
        )
        if len(original_profile.configuration_tag) != 4:
            raise ValueError("Invalid original configuration tag")
        files: list[FileRecord] = []
        replacements: list[bytes] = []
        rows = list_value(manifest["files"], "migration files")
        for value in rows:
            row = object_value(value, "migration file")
            files.append(
                FileRecord(
                    str_value(row["name"], "filename"),
                    blob(row["before_sha256"], int_value(row["before_bytes"], "original bytes")),
                    int_value(row["attributes"], "file attributes"),
                )
            )
            if files[-1].name_utf16.hex() != row["name_utf16_hex"]:
                raise ValueError("Migration filename does not match its original UTF-16 units")
            replacements.append(
                blob(row["after_sha256"], int_value(row["after_bytes"], "replacement bytes"))
            )
        remove_platform = manifest.get("remove_platform", False)
        if not isinstance(remove_platform, bool):
            raise TypeError("Invalid platform-removal flag in migration archive")
        plan = make_plan(
            tuple(files),
            original_profile,
            str_value(manifest.get("migration_mode", "uninstall"), "migration mode"),
            remove_platform=remove_platform,
        )
        if len(archive.namelist()) != len(expected) or set(archive.namelist()) != expected:
            raise ValueError("Unexpected or duplicate migration archive members")
        if plan.summary() != manifest["summary"]:
            raise ValueError("Migration manifest classification differs from its files")
        for planned, replacement, value in zip(plan.files, replacements, rows, strict=True):
            row = object_value(value, "migration file")
            if (
                replacement != planned.replacement
                or row["classification"] != planned.classification
                or row["references"] != list(planned.references)
                or row["native_app_id"] != planned.native_app_id
                or row["failure"] != planned.failure
            ):
                raise ValueError("Migration transformation differs from its audited input")
        receipt = object_value(manifest["capture_receipt"], "capture receipt")
        return plan, receipt
