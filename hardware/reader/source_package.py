"""Package the complete public Windows Reader build sources without device I/O."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

from tools.json_data import int_value, load_object, object_value, str_value

ROOT = Path(__file__).resolve().parents[2]
INPUTS = frozenset(
    "hardware/reader/" + name
    for name in (
        "startup.S",
        "main.c",
        "mmio.c",
        "gpmi.c",
        "usb.c",
        "protocol.c",
        "device.h",
        "usb.h",
        "protocol.h",
        "reader.ld",
    )
)
SUFFIXES = frozenset(
    (
        ".c",
        ".h",
        ".S",
        ".ld",
        ".py",
        ".md",
        ".txt",
        ".cs",
        ".csproj",
        ".ps1",
        ".cmd",
        ".manifest",
        ".config",
    )
)
JSON_NAMES = frozenset(("references.json", "legacy-source-pin.json"))
DIRECTORIES = (
    "hardware/reader",
    "hardware/reader/csharp",
    "hardware/reader/csharp-metadata-v2",
    "hardware/reader/csharp-reader-v2",
    "hardware/reader/v2",
)
EXTRA = (
    "firmware/sb_gate.py",
    "tools/json_data.py",
    "toolchain/install.py",
    "toolchain/packages.json",
    "toolchain/README.md",
    "LICENSE",
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sources(root: Path) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    for directory in DIRECTORIES:
        for path in sorted((root / directory).iterdir()):
            if path.name.startswith(".") or not path.is_file():
                continue
            if path.suffix not in SUFFIXES and path.name not in JSON_NAMES:
                continue
            if path.is_symlink():
                raise ValueError("Reader source cannot be a symlink: " + str(path))
            result[path.relative_to(root).as_posix()] = path.read_bytes()
    for name in EXTRA:
        path = root / name
        if path.is_symlink():
            raise ValueError("Reader dependency cannot be a symlink: " + name)
        result[name] = path.read_bytes()
    return result


def checked_sources(value: object, entries: dict[str, bytes]) -> dict[str, str]:
    result: dict[str, str] = {}
    for name, raw in object_value(value).items():
        expected = str_value(raw)
        if name not in entries or re.fullmatch("[0-9a-f]{64}", expected) is None:
            raise ValueError("Unexpected Reader source identity: " + name)
        if digest(entries[name]) != expected:
            raise ValueError("Reader source differs from the checked payload: " + name)
        result[name] = expected
    return result


def package(contracts: Path, output: Path, version: str, source_commit: str) -> dict[str, object]:
    if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", version) is None:
        raise ValueError("Use an explicit release version")
    if re.fullmatch("[0-9a-f]{40}", source_commit) is None:
        raise ValueError("Use the exact public source commit")
    name = "aspex-reader-" + version + "-source"
    if output.name != name + ".zip" or output.exists():
        raise ValueError("Use a new " + name + ".zip")
    record_path = contracts / "payload/build.json"
    checks_path = contracts / "checks.json"
    record, checks = load_object(record_path), load_object(checks_path)
    if (
        record.get("schema") != "aspex.sram-reader-build.v1"
        or record.get("protocol_version") != 2
        or record.get("transport_profile") != "windows-feature-v2"
        or record.get("feature_command_bytes") != 2145
        or record.get("feature_response_bytes") != 2145
        or record.get("info_bytes", 64) != 64
        or record.get("boot_config_info_only", False)
        or checks.get("status") != "PASS"
        or checks.get("protocol_version") != 2
        or checks.get("profile") != "windows-feature-v2"
        or checks.get("nand_program_erase_commands") != 0
        or checks.get("physical_device_acceptance") is not False
    ):
        raise ValueError("Expected the checked read-only Windows feature-v2 backup profile")
    entries = sources(ROOT)
    payload_sources = checked_sources(record["source_sha256"], entries)
    if set(payload_sources) != INPUTS:
        raise ValueError("Reader ARM source closure differs")
    checked_sources(checks["source_sha256"], entries)
    vectors_path, rom_path = contracts / "arm-vectors.json", contracts / "rom-vectors.json"
    vectors = load_object(vectors_path)
    for field in ("build_id", "binary_sha256", "elf_sha256"):
        size = 32 if field == "build_id" else 64
        value = str_value(record[field])
        if (
            re.fullmatch("[0-9a-f]{" + str(size) + "}", value) is None
            or vectors.get(field) != value
        ):
            raise ValueError("Reader ARM vectors differ: " + field)
    if digest(vectors_path.read_bytes()) != checks.get("vectors_sha256") or digest(
        rom_path.read_bytes()
    ) != checks.get("rom_vectors_sha256"):
        raise ValueError("Reader response-vector hash differs")
    for suffix, field in (("bin", "binary_sha256"), ("sb", "image_sha256"), ("elf", "elf_sha256")):
        data = (contracts / ("payload/aspex-nand-reader." + suffix)).read_bytes()
        if digest(data) != record.get(field):
            raise ValueError("Reader payload artifact differs: " + suffix)
    if int_value(record["binary_bytes"]) != len(
        (contracts / "payload/aspex-nand-reader.bin").read_bytes()
    ):
        raise ValueError("Reader binary length differs")
    content = {"src/" + key: data for key, data in entries.items()}
    evidence = {
        "reader-build.json": record_path,
        "reader-arm-contract.json": checks_path,
        "arm-vectors.json": vectors_path,
        "rom-vectors.json": rom_path,
    }
    content.update({"evidence/" + key: path.read_bytes() for key, path in evidence.items()})
    readme = (
        "# Aspex Windows Reader source\n\n"
        "This archive reproduces the protocol 2 windows-feature-v2 Reader. "
        "The v1 suffix in a receipt schema is its schema version, not USB protocol 1.\n\n"
        "The executable, SRAM image and source archive are independently hash-bound. "
        "A new build has no physical acceptance claim; historical INFO/STOP evidence "
        "applies only to the exact payload identity recorded with that test. "
        "No HP firmware or device NAND backup is included.\n\n"
        "From src, install the pinned dependencies with "
        "python -m pip install -r hardware/reader/requirements-checks.txt. "
        "Use the pinned GCC from toolchain/packages.json; toolchain/README.md describes "
        "its installation. Run:\n\n"
        "    python -m hardware.reader.v2.check --out ../rebuild-arm --compiler /path/to/arm-none-eabi-gcc\n\n"
        "This runs host and linked ARM contracts without USB or physical NAND. "
        "Compare the payload and vector identities with evidence/. Source hashes must "
        "match before packaging. On Windows, prepare the exact Framework 4.5.2 reference "
        "assemblies, then use the production builder:\n\n"
        "    ./hardware/reader/csharp-reader-v2/prepare-framework-references.ps1\n"
        "    ./hardware/reader/csharp-reader-v2/build-live-ci.ps1 -ArmContracts ../rebuild-arm -Backup\n\n"
        "The Windows builder checks x86, x64 and AnyCPU, embedded identities, and an "
        "isolated source rebuild. These offline checks do not open a device. "
        "The compiled kit also contains build.cmd and its full C# sources. "
        "To create a versioned package after rebuilding, run hardware.reader.source_package "
        "against the new ARM check directory with the same version/public commit, then pass "
        "that new archive to -SourceArchive. Check receipts can include build paths, so "
        "their hashes and the source ZIP hash may change while payload bytes remain equal. "
        "Modified sources require their own checked public commit.\n\n"
        "中文：这是 Windows protocol 2 Reader 的完整公开源码与离线构建证据。"
        "收据 schema 的 v1 不代表 USB 协议 v1。新构建不得继承旧载荷的实体通过声明。"
        "先按上述命令执行离线 ARM/Windows 合同；此过程不访问设备。"
        "源码与程序均按 src/LICENSE 发布；第三方许可和来源位于 hardware/reader/。\n"
    )
    content["README.md"] = readme.encode()
    receipt: dict[str, object] = {
        "schema": "aspex.reader-v2.source-package.v1",
        "version": version,
        "source_commit": source_commit,
        "protocol_version": 2,
        "transport_profile": "windows-feature-v2",
        "reader": record,
        "arm_contract_sha256": digest(checks_path.read_bytes()),
        "vectors_sha256": digest(vectors_path.read_bytes()),
        "rom_vectors_sha256": digest(rom_path.read_bytes()),
        "source_sha256": {key: digest(data) for key, data in sorted(entries.items())},
        "sha256": {key: digest(data) for key, data in sorted(content.items())},
        "license": "MIT",
        "license_path": "src/LICENSE",
        "physical_device_acceptance": False,
        "contains_device_backup": False,
        "contains_original_firmware": False,
    }
    content["source-manifest.json"] = (json.dumps(receipt, indent=2) + "\n").encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for key, data in sorted(content.items()):
            member = zipfile.ZipInfo(name + "/" + key, date_time=(2026, 1, 1, 0, 0, 0))
            member.compress_type = zipfile.ZIP_DEFLATED
            member.external_attr = 0o100644 << 16
            archive.writestr(member, data)
    return {
        **receipt,
        "archive": str(output),
        "archive_sha256": digest(output.read_bytes()),
        "source_manifest_sha256": digest(content["source-manifest.json"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contracts", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--source-commit", required=True)
    args = parser.parse_args()
    print(json.dumps(package(args.contracts, args.out, args.version, args.source_commit), indent=2))


if __name__ == "__main__":
    main()
