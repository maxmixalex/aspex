"""Validate the existing Reader Windows/source archives for a coherent release."""

from __future__ import annotations

import hashlib
import json
import re
import stat
import zipfile
from pathlib import Path, PurePosixPath

from hardware.reader.source_package import INPUTS, sources
from tools.json_data import int_value, object_value, str_value

ENTRY = "Aspex.ReaderBackup.Candidate.exe"
PROFILE = "windows-feature-v2"
SCOPE = "read-only-two-pass-and-stop"
CHECK_SOURCES = INPUTS | {
    "hardware/reader/test_driver.c",
    "hardware/reader/check_arm.py",
    "hardware/reader/v2/check.py",
}
EVIDENCE = {"reader-build.json", "reader-arm-contract.json", "arm-vectors.json", "rom-vectors.json"}
WINDOWS_CHECKS = {
    "candidate-x86.json",
    "candidate-x64.json",
    "candidate-anycpu.json",
    "isolated-rebuild.json",
}


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate Reader JSON key: " + key)
        result[key] = value
    return result


def _json(data: bytes) -> dict[str, object]:
    return object_value(json.loads(data.decode("utf-8-sig"), object_pairs_hook=_pairs))


def _require(record: dict[str, object], expected: dict[str, object], label: str) -> None:
    for key, value in expected.items():
        if type(record.get(key)) is not type(value) or record.get(key) != value:
            raise ValueError(label + " differs: " + key)


def _members(path: Path, prefix: str) -> dict[str, bytes]:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("Reader release requires a bounded regular ZIP")
    result: dict[str, bytes] = {}
    with zipfile.ZipFile(path) as archive:
        rows = archive.infolist()
        if not rows or len(rows) > 512 or sum(row.file_size for row in rows) > 64 * 1024 * 1024:
            raise ValueError("Reader archive member bounds differ")
        names: set[str] = set()
        for row in rows:
            name = row.filename
            relative = PurePosixPath(name)
            if (
                name in names
                or not name.startswith(prefix + "/")
                or relative.is_absolute()
                or ".." in relative.parts
                or "\\" in name
                or ":" in name
                or any(ord(c) < 32 for c in name)
                or relative.as_posix() != name.rstrip("/")
                or stat.S_ISLNK(row.external_attr >> 16)
                or row.flag_bits & 1
                or row.file_size > 8 * 1024 * 1024
            ):
                raise ValueError("Unexpected/private Reader member: " + name)
            names.add(name)
            short = name[len(prefix) + 1 :]
            if row.is_dir():
                if short:
                    raise ValueError("Unexpected Reader subdirectory: " + short)
                continue
            if not short:
                raise ValueError("Empty Reader member")
            result[short] = archive.read(row)
    return result


def _hashes(members: dict[str, bytes], record: dict[str, object], receipt: str) -> None:
    expected = object_value(record.get("sha256"))
    if set(expected) != set(members) - {receipt}:
        raise ValueError("Reader complete member/hash list differs")
    for name, value in expected.items():
        if value != _sha(members[name]):
            raise ValueError("Reader member hash differs: " + name)


def _bound_sources(
    value: object, entries: dict[str, bytes], names: set[str] | frozenset[str]
) -> None:
    hashes = object_value(value)
    if set(hashes) != names:
        raise ValueError("Reader checked source closure differs")
    for name, expected in hashes.items():
        if expected != _sha(entries[name]):
            raise ValueError("Reader checked source hash differs: " + name)


def _static_kit(root: Path) -> dict[str, bytes]:
    directory = root / "hardware/reader/csharp-reader-v2"
    result = {path.name: path.read_bytes() for path in sorted(directory.glob("*.cs"))}
    for name in ("MetadataV2.cs", "ValueCaps.cs"):
        if name in result:
            raise ValueError("Reader source filename collision")
        result[name] = (directory.parent / "csharp-metadata-v2" / name).read_bytes()
    for name in (
        "app.manifest",
        "ROM_PROTOCOL.md",
        "ROM_STATUS_REVIEW.md",
        "USB_PATH_DIAGNOSTICS.md",
        "BACKUP_TRIAL.zh-CN.md",
    ):
        result[name] = (directory / name).read_bytes()
    result["LICENSE"] = (root / "LICENSE").read_bytes()
    for name in ("references.json", "NAND_PROFILES.md"):
        result[name] = (directory.parent / name).read_bytes()
    project = (directory / "ReaderLive.csproj").read_text(encoding="utf-8")
    project = project.replace("Aspex.ReaderInfo.Candidate", "Aspex.ReaderBackup.Candidate")
    project = project.replace("Aspex.ReaderV2.LiveProgram", "Aspex.ReaderV2.BackupProgram")
    project = project.replace(
        "<DefineConstants>READER_IMAGE</DefineConstants>",
        "<DefineConstants>READER_IMAGE;READER_BACKUP</DefineConstants>",
    )
    result["ReaderBackup.csproj"] = project.encode()
    cmd = (directory / "build-live.cmd").read_text(encoding="ascii")
    cmd = cmd.replace("Aspex.ReaderInfo.Candidate.exe", ENTRY)
    cmd = cmd.replace("Aspex.ReaderV2.LiveProgram", "Aspex.ReaderV2.BackupProgram")
    cmd = cmd.replace("/define:READER_IMAGE", "/define:READER_IMAGE,READER_BACKUP")
    result["build.cmd"] = cmd.replace("\r\n", "\n").replace("\n", "\r\n").encode("ascii")
    result[ENTRY + ".config"] = (directory / "Aspex.ReaderV2.Contracts.exe.config").read_bytes()
    return result


def _pin(record: dict[str, object]) -> str:
    return (
        "// Generated only by the checked release packager. No runtime manifest/hash override exists.\n"
        "namespace Aspex.ReaderV2 {\ninternal static class ReaderImagePin {\n"
        '    internal const string Build = "' + str_value(record["build_id"]) + '";\n'
        '    internal const string BinarySha = "' + str_value(record["binary_sha256"]) + '";\n'
        '    internal const string SbSha = "' + str_value(record["image_sha256"]) + '";\n'
        "    internal const uint BssStart = "
        + str(int_value(record["bss_start"]))
        + ", BssEnd = "
        + str(int_value(record["bss_end"]))
        + ";\n}\n}\n"
    )


def _managed(record: dict[str, object], pointer: int) -> None:
    _require(
        record,
        {
            "schema": "aspex.csharp-reader-v2-contracts.v1",
            "status": "passed",
            "native_device_calls": 0,
            "physical_device_acceptance": False,
            "feature_bytes": 2145,
            "protocol_version": 2,
            "pointer_bytes": pointer,
        },
        "Windows offline contracts",
    )
    if int_value(record.get("cases")) < 1 or int_value(record.get("assertions")) < 1:
        raise ValueError("Empty Windows offline contracts")


def _release(record: dict[str, object], reader: dict[str, object], sb_bytes: int) -> None:
    expected: dict[str, object] = {
        "reader_build_id": reader["build_id"],
        "binary_sha256": reader["binary_sha256"],
        "sb_sha256": reader["image_sha256"],
        "sb_bytes": sb_bytes,
        "info_payload_bytes": 64,
        "native_device_calls": 0,
        "attempt_scope": SCOPE,
        "backup_entry_available": True,
        "maximum_nand_page_reads": 131072,
        "total_attempt_deadline_ms": 14400000,
    }
    for name in ("load_address", "entry", "bss_start", "bss_end", "stack_bottom", "stack_bytes"):
        expected[name] = reader[name]
    _require(record, expected, "Windows embedded Reader")


def inspect_reader(
    binary: Path, corresponding_source: Path, version: str, commit: str, root: Path
) -> dict[str, object]:
    if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", version) is None:
        raise ValueError("Invalid Reader release version")
    if re.fullmatch("[0-9a-f]{40}", commit) is None:
        raise ValueError("Invalid Reader source commit")
    base = "aspex-reader-" + version
    if binary.name != base + "-windows.zip" or corresponding_source.name != base + "-source.zip":
        raise ValueError("Reader release archive names differ")
    src = _members(corresponding_source, base + "-source")
    manifest = _json(src["source-manifest.json"])
    _require(
        manifest,
        {
            "schema": "aspex.reader-v2.source-package.v1",
            "version": version,
            "source_commit": commit,
            "protocol_version": 2,
            "transport_profile": PROFILE,
            "license": "MIT",
            "license_path": "src/LICENSE",
            "physical_device_acceptance": False,
            "contains_device_backup": False,
            "contains_original_firmware": False,
        },
        "Reader source manifest",
    )
    _hashes(src, manifest, "source-manifest.json")
    entries = sources(root)
    expected_src = (
        {"src/" + name for name in entries}
        | {"evidence/" + name for name in EVIDENCE}
        | {"README.md", "source-manifest.json"}
    )
    if set(src) != expected_src:
        raise ValueError("Unexpected/private Reader source member")
    _bound_sources(manifest.get("source_sha256"), entries, set(entries))
    for name, data in entries.items():
        if src["src/" + name] != data:
            raise ValueError("Reader source differs from release checkout: " + name)
    reader = _json(src["evidence/reader-build.json"])
    if object_value(manifest.get("reader")) != reader:
        raise ValueError("Reader source payload receipt differs")
    _require(
        reader,
        {
            "schema": "aspex.sram-reader-build.v1",
            "protocol_version": 2,
            "transport_profile": PROFILE,
            "feature_command_bytes": 2145,
            "feature_response_bytes": 2145,
            "info_bytes": 64,
            "boot_config_info_only": False,
            "physical_device_acceptance": False,
            "rom_policy_acceptance": False,
            "load_address": 65536,
            "entry": 65536,
            "sram_end": 131072,
            "stack_bottom": 122880,
            "stack_bytes": 8192,
            "nand_commands": ["RESET(ff)", "READ_ID(90)", "READ(00,30)"],
        },
        "Reader ARM payload",
    )
    _bound_sources(reader.get("source_sha256"), entries, INPUTS)
    for key, count in (
        ("build_id", 32),
        ("binary_sha256", 64),
        ("image_sha256", 64),
        ("elf_sha256", 64),
    ):
        if re.fullmatch("[0-9a-f]{" + str(count) + "}", str_value(reader[key])) is None:
            raise ValueError("Invalid Reader payload identity: " + key)
    n = int_value(reader["binary_bytes"])
    if not 4 <= n <= 57344 or not (
        65536 + n <= int_value(reader["bss_start"]) <= int_value(reader["bss_end"]) <= 122880
    ):
        raise ValueError("Reader SRAM bounds differ")
    checks = _json(src["evidence/reader-arm-contract.json"])
    _require(
        checks,
        {
            "schema": "aspex.reader-v2.contract.v1",
            "status": "PASS",
            "profile": PROFILE,
            "protocol_version": 2,
            "feature_bytes": 2145,
            "nand_program_erase_commands": 0,
            "nand_commands": [0, 48, 144, 255],
            "physical_device_acceptance": False,
            "rom_policy_acceptance": False,
            "windows_wire_acceptance": False,
            "unknown_nand_refused": True,
            "legacy_protocol_refused": True,
            "stop_survives_usb_reset": True,
            "binary_bytes": n,
            "stack_bytes": 8192,
        },
        "Reader ARM contracts",
    )
    _bound_sources(checks.get("source_sha256"), entries, CHECK_SOURCES)
    vectors = _json(src["evidence/arm-vectors.json"])
    _require(
        vectors,
        {
            "schema": "aspex.reader-v2.arm-contract-vectors.v1",
            "physical_device": False,
            **{key: reader[key] for key in ("build_id", "binary_sha256", "elf_sha256")},
        },
        "Reader ARM vectors",
    )
    for name, key in (
        ("reader-arm-contract.json", "arm_contract_sha256"),
        ("arm-vectors.json", "vectors_sha256"),
        ("rom-vectors.json", "rom_vectors_sha256"),
    ):
        digest = _sha(src["evidence/" + name])
        if manifest.get(key) != digest or (
            key != "arm_contract_sha256" and checks.get(key) != digest
        ):
            raise ValueError("Reader ARM evidence hash differs")
    kit = _members(binary, base + "-windows")
    receipt = _json(kit["kit.json"])
    _require(
        receipt,
        {
            "schema": "aspex.reader-v2.windows-candidate.v1",
            "version": version,
            "source_commit": commit,
            "protocol_version": 2,
            "transport_profile": PROFILE,
            "source_archive_name": corresponding_source.name,
            "source_archive_sha256": _sha(corresponding_source.read_bytes()),
            "source_manifest_sha256": _sha(src["source-manifest.json"]),
            "live_entry": ENTRY,
            "attempt_scope": SCOPE,
            "backup_entry_available": True,
            "maximum_nand_page_reads": 131072,
            "embedded_sram_image": True,
            "physical_device_acceptance": False,
            "windows_rom_wire_acceptance": False,
            "no_device_commands_in_ci": True,
            "review_required_before_first_device_attempt": True,
        },
        "Reader Windows kit",
    )
    _hashes(kit, receipt, "kit.json")
    static = _static_kit(root)
    expected_kit = (
        set(static)
        | EVIDENCE
        | WINDOWS_CHECKS
        | {
            corresponding_source.name,
            ENTRY,
            "ReaderImagePin.cs",
            "kit.json",
            "aspex-nand-reader.bin",
            "aspex-nand-reader.sb",
            "aspex-nand-reader.elf",
        }
    )
    if set(kit) != expected_kit:
        raise ValueError("Unexpected/private Reader Windows member")
    for name, data in static.items():
        actual = kit[name]
        if name == "ReaderBackup.csproj":
            actual = actual.replace(b"\r\n", b"\n")
        if actual != data:
            raise ValueError("Reader Windows source/configuration differs: " + name)
    if (
        kit["ReaderImagePin.cs"].decode("utf-8-sig").replace("\r\n", "\n").strip()
        != _pin(reader).strip()
    ):
        raise ValueError("Reader generated image pin differs")
    if kit[corresponding_source.name] != corresponding_source.read_bytes():
        raise ValueError("Reader embedded corresponding-source ZIP differs")
    for name in EVIDENCE:
        if kit[name] != src["evidence/" + name]:
            raise ValueError("Reader Windows ARM evidence differs: " + name)
    for suffix, key in (("bin", "binary_sha256"), ("sb", "image_sha256"), ("elf", "elf_sha256")):
        if _sha(kit["aspex-nand-reader." + suffix]) != reader[key]:
            raise ValueError("Reader Windows payload differs: " + suffix)
    if len(kit["aspex-nand-reader.bin"]) != n or not kit[ENTRY].startswith(b"MZ"):
        raise ValueError("Reader binary/executable format differs")
    exe_hash = _sha(kit[ENTRY])
    for platform, pointer in (("x86", 4), ("x64", 8), ("anycpu", 8)):
        result = _json(kit["candidate-" + platform + ".json"])
        _managed(object_value(result.get("contracts")), pointer)
        _release(object_value(result.get("release")), reader, len(kit["aspex-nand-reader.sb"]))
        digest = str_value(result.get("executable_sha256"))
        if re.fullmatch("[0-9a-f]{64}", digest) is None or (
            platform == "anycpu" and digest != exe_hash
        ):
            raise ValueError("Reader checked Windows executable differs")
    isolated = _json(kit["isolated-rebuild.json"])
    _managed(object_value(isolated.get("contracts")), 8)
    _release(object_value(isolated.get("release")), reader, len(kit["aspex-nand-reader.sb"]))
    return {
        "version": version,
        "source_commit": commit,
        "protocol_version": 2,
        "transport_profile": PROFILE,
        "build_id": reader["build_id"],
        "binary_sha256": reader["binary_sha256"],
        "image_sha256": reader["image_sha256"],
        "elf_sha256": reader["elf_sha256"],
        "executable_sha256": exe_hash,
        "windows_archive_sha256": _sha(binary.read_bytes()),
        "source_archive_sha256": _sha(corresponding_source.read_bytes()),
        "source_manifest_sha256": _sha(src["source-manifest.json"]),
        "arm_checks": "PASS",
        "windows_checks": "passed",
        "physical_device_acceptance": False,
    }
