"""Verify the separately licensed CAS and corresponding source at release assembly."""

from __future__ import annotations

import hashlib
import io
import re
import stat
import tarfile
import zipfile
from pathlib import Path, PurePosixPath

from runtime.tools.axf import parse as parse_application
from tools.axrt import parse as parse_module
from tools.json_data import decode_object, int_value, list_value, object_value, str_value


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_name(value: object) -> str:
    name = str_value(value)
    path = PurePosixPath(name)
    if (
        not name
        or path.is_absolute()
        or path.as_posix() != name
        or ".." in path.parts
        or "\\" in name
        or ":" in name
        or any(ord(character) < 32 for character in name)
    ):
        raise ValueError("Unsafe companion archive member")
    return name


def source_members(data: bytes) -> dict[str, bytes]:
    members: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive:
        for entry in archive:
            name = safe_name(entry.name)
            if not entry.isfile() or not name.startswith("eigen-cas-source/"):
                raise ValueError("The companion source must contain regular source members")
            name = name.removeprefix("eigen-cas-source/")
            safe_name(name)
            suffixes = {
                ".c",
                ".cpp",
                ".h",
                ".hpp",
                ".inc",
                ".py",
                ".ld",
                ".md",
                ".json",
                ".txt",
                ".toml",
                ".lock",
            }
            if (
                PurePosixPath(name).suffix not in suffixes
                and PurePosixPath(name).name not in {"LICENSE", "Makefile", ".gitignore"}
                and name != "generated/integral-rules.bin"
            ):
                raise ValueError("Unexpected or private companion source member")
            stream = archive.extractfile(entry)
            if stream is None or name in members:
                raise ValueError("Missing or duplicate companion source member")
            with stream:
                members[name] = stream.read()
    identities = decode_object(members["SOURCE-MANIFEST.json"], "CAS source manifest")
    if set(identities) != set(members) - {"SOURCE-MANIFEST.json"}:
        raise ValueError("Companion source manifest is incomplete")
    for name, expected in identities.items():
        if sha(members[name]) != expected:
            raise ValueError("Companion source checksum differs")
    return members


def bind_sources(source: dict[str, bytes], receipt: dict[str, object], root: Path) -> None:
    for key, prefix, checkout in (
        ("companion_sources", "", root / "companions/eigen-cas"),
        ("sdk_sources", "aspex-sdk-snapshot/", root),
    ):
        identities = object_value(receipt[key], "CAS build source identity")
        if not identities:
            raise ValueError("Companion build source identity is empty")
        for raw_name, expected in identities.items():
            name = safe_name(raw_name)
            path = (checkout / name).resolve(strict=True)
            if not path.is_relative_to(checkout.resolve()):
                raise ValueError("Companion source escapes the release checkout")
            if sha(source[prefix + name]) != expected or sha(path.read_bytes()) != expected:
                raise ValueError("Companion source differs from the release checkout")
    for name in ("pyproject.toml", "poetry.lock"):
        if source["aspex-sdk-snapshot/" + name] != (root / name).read_bytes():
            raise ValueError("Companion SDK snapshot differs from release metadata")


def inspect_companion(
    binary: Path, corresponding_source: Path, revision: int, root: Path
) -> dict[str, object]:
    with zipfile.ZipFile(binary) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or archive.testzip() is not None:
            raise ValueError("Duplicate or damaged companion binary archive")
        for entry in archive.infolist():
            safe_name(entry.filename)
            if entry.is_dir() or stat.S_ISLNK(entry.external_attr >> 16):
                raise ValueError("Companion archive members must be regular files")
        manifest = decode_object(archive.read("manifest.json"), "CAS distribution")
        if (
            manifest.get("schema") != "aspex.eigen-cas.compact-distribution.v1"
            or manifest.get("firmware_revision") != revision
            or manifest.get("license") != "GPL-2.0-or-later"
            or manifest.get("source_regeneration_verified") is not True
            or manifest.get("isolated_binary_rebuild_verified") is not True
        ):
            raise ValueError("CAS revision or corresponding-source verification differs")
        files = object_value(manifest["files"], "CAS payload identities")
        if set(names) != {*files, "manifest.json"}:
            raise ValueError("CAS archive differs from its complete payload manifest")
        for name, value in files.items():
            record = object_value(value, "CAS file identity")
            data = archive.read(name)
            if len(data) != record.get("bytes") or sha(data) != record.get("sha256"):
                raise ValueError("CAS payload checksum differs")
        version = str_value(manifest["version"])
        if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) is None:
            raise ValueError("Invalid CAS application version")
        source_name = f"eigen-cas-compact-{version}-rev{revision}-source.tar.gz"
        source_data = corresponding_source.read_bytes()
        if (
            sha(source_data) != manifest.get("source_archive_sha256")
            or archive.read("source/" + source_name) != source_data
        ):
            raise ValueError("CAS binary and external corresponding source do not match")
        sources = source_members(source_data)
        if manifest.get("source_file_count") != len(sources):
            raise ValueError("CAS source member count differs")
        receipt = decode_object(sources["receipts/build.json"], "CAS build receipt")
        bind_sources(sources, receipt, root)
        for key in ("firmware_revision", "application", "resources", "modules", "profile"):
            if receipt.get(key) != manifest.get(key):
                raise ValueError("CAS binary/source build identities differ")
        app = object_value(manifest["application"])
        parsed = parse_application(archive.read("Apps/eigen-cas.axf"))
        if (
            parsed.sha256 != app.get("sha256")
            or app.get("app_id") != 0x43415331
            or any(app.get(key) != value for key, value in parsed.metadata.items())
        ):
            raise ValueError("CAS application differs from the matched build")
        value = int_value(app["app_version"])
        if version != f"{value >> 16}.{value >> 8 & 255}.{value & 255}":
            raise ValueError("CAS application version differs from its distribution")
        modules = object_value(manifest["modules"])
        resources = object_value(manifest["resources"])
        header = (root / "companions/eigen-cas/compact/math_ops.h").read_text()
        operations = re.search(r"enum cas_math_operation\s*\{([^}]+)\};", header)
        if operations is None:
            raise ValueError("Missing CAS operation ABI in the release source")
        items = [item.strip() for item in operations[1].split(",")]
        leaves = []
        for item in items[:-1]:
            operation = re.fullmatch(r"CAS_MATH_([A-Z0-9]+)", item)
            if operation is None:
                raise ValueError("Invalid CAS operation ABI")
            leaves.append("math-" + operation[1].lower())
        required_modules = {
            "engine",
            "ui",
            "eigensym",
            "nroots",
            "persistence",
            "math-j0",
            "math-j1",
            "math-y0",
            "math-y1",
            *leaves,
        }
        if not leaves or items[-1] != "CAS_MATH_COUNT" or set(modules) != required_modules:
            raise ValueError("The complete CAS module set is required")
        if set(resources) != {name + ".axrt" for name in modules} | {"integral-rules.bin"}:
            raise ValueError("The complete CAS resource set is required")
        for name, checksum in resources.items():
            if sha(archive.read("Resources/CAS/" + safe_name(name))) != checksum:
                raise ValueError("CAS resource identity differs")
        for name, value in modules.items():
            metadata = parse_module(archive.read("Resources/CAS/" + name + ".axrt"))
            record = object_value(value)
            if metadata["firmware_revision"] != revision or any(
                record.get(key) != value for key, value in metadata.items()
            ):
                raise ValueError("CAS module revision or metadata differs")
        notices = {
            "runtime-notices/" + path.relative_to(root / "sdk/licenses").as_posix()
            for path in (root / "sdk/licenses").rglob("*")
            if path.is_file()
        }
        expected = {
            "Apps/eigen-cas.axf",
            "README.md",
            "LICENSE-GPL-2.txt",
            "LICENSE-Aspex-MIT.txt",
            "source/" + source_name,
            *("Resources/CAS/" + name for name in resources),
            *notices,
        }
        if set(files) != expected or not notices:
            raise ValueError("Unexpected, private or missing CAS release member")
        for name in ("LICENSE-GPL-2.txt", "LICENSE-Aspex-MIT.txt", *notices):
            if not archive.read(name):
                raise ValueError("A required CAS license is empty")
        isolated = object_value(manifest["isolated_checks"])
        if (
            isolated.get("axf_sha256") != app["sha256"]
            or isolated.get("contract_elf_sha256") != receipt["contract_elf_sha256"]
        ):
            raise ValueError("CAS isolated rebuild does not match its binaries")
        phases = list_value(manifest["arm_phase_contracts"])
        if len(phases) != 2:
            raise ValueError("Both matched CAS ARM allocation bases are required")
        for offset, raw_phase in zip((0, 4096), phases, strict=True):
            phase = object_value(raw_phase)
            stored = decode_object(sources[f"receipts/phase-contract-{offset}.json"])
            if (
                phase != stored
                or phase.get("status") != "PASS"
                or phase.get("arena_offset") != offset
                or phase.get("elf_sha256") != receipt["contract_elf_sha256"]
            ):
                raise ValueError("CAS ARM phase evidence differs from the source bundle")
    return {
        "firmware_revision": revision,
        "application_version": version,
        "binary": binary.name,
        "corresponding_source": corresponding_source.name,
        "application_sha256": parsed.sha256,
        "source_archive_sha256": sha(source_data),
        "license": "GPL-2.0-or-later",
    }
