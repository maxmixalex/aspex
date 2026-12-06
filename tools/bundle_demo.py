#!/usr/bin/env python3
"""Build a private, relocatable emulator demo for an authorized firmware owner.

The maintained script is public; its output contains HP firmware and a complete
owner-supplied NAND checkpoint. Output is forbidden inside the source checkout.
Never publish the generated archive in Git or GitHub Releases. No QEMU guest is
started while packaging. A separate extracted-demo boot remains required.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from elftools.elf.elffile import ELFFile
from elftools.elf.gnuversions import GNUVerNeedSection

from firmware.compatibility import check as check_firmware
from firmware.compatibility import load_profile
from firmware.sb_gate import inspect as inspect_firmware
from tools.bundle_platform import collect as platform_entries
from tools.bundle_platform import file_bytes, json_bytes, member_name, sha256
from tools.json_data import (
    decode_object,
    int_value,
    list_value,
    load_object,
    object_value,
    str_value,
)
from tools.model_checkpoint import BinaryReader, digest, identity, source_stream, stream_copy
from tools.model_identity import check_model

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_ROOT = "Aspex-Demo"
PRIVATE_MARKER = "OWNER-ONLY: CONTAINS HP FIRMWARE AND PRIVATE CALCULATOR DATA"
MODEL_TOOLS = (
    "model_identity.py",
    "model_install.py",
    "model_checkpoint.py",
    "model_protocol.py",
    "usb_updater.py",
    "json_data.py",
    "axrt.py",
)


def stream_digest(source: BinaryReader) -> str:
    checksum = hashlib.sha256()
    while block := source.read(1024 * 1024):
        checksum.update(block)
    return checksum.hexdigest()


def put(root: Path, name: str, content: bytes, mode: int = 0o644) -> Path:
    destination = root / member_name(name)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as stream:
        stream.write(content)
    destination.chmod(mode)
    return destination


def copy_file(root: Path, name: str, source: Path, mode: int = 0o644) -> Path:
    if source.is_symlink() or not source.is_file():
        raise ValueError(f"Expected a regular input file: {source}")
    destination = root / member_name(name)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as reader, destination.open("xb") as writer:
        shutil.copyfileobj(reader, writer, length=1024 * 1024)
    destination.chmod(mode)
    return destination


def model_config() -> dict[str, str]:
    return {
        "schema": "aspex.desktop-model.v1",
        "binary": "../EmuGII/qemu-system-arm",
        "binary_receipt": "../EmuGII/build-receipt.json",
        "firmware": "private/firmware.sb",
        "seed": "private/nand-seed.bin.gz",
        "bootstrap_build": "../bootstrap",
        "runtime": "../runtime/aspex-runtime.axrt",
        "runtime_build": "../runtime",
        "sessions": "sessions",
    }


def launcher() -> bytes:
    return b"""#!/bin/sh
set -eu
ASPEX_DEMO_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$ASPEX_DEMO_DIR"
if [ "$(uname -sm)" != 'Linux x86_64' ]; then
  echo 'Use Ubuntu 24.04 x86-64, including Ubuntu 24.04 under WSL2.' >&2
  exit 1
fi
ASPEX_LIBC=$(getconf GNU_LIBC_VERSION 2>/dev/null || true)
ASPEX_VERSION=${ASPEX_LIBC#glibc }
ASPEX_MAJOR=${ASPEX_VERSION%%.*}
ASPEX_MINOR=${ASPEX_VERSION#*.}
ASPEX_MINOR=${ASPEX_MINOR%%.*}
case "$ASPEX_MAJOR:$ASPEX_MINOR" in
  *[!0-9:]*|:|:*) echo 'A GNU libc installation is required.' >&2; exit 1 ;;
esac
if [ "$ASPEX_MAJOR" -lt 2 ] || { [ "$ASPEX_MAJOR" -eq 2 ] && [ "$ASPEX_MINOR" -lt 38 ]; }; then
  echo 'This EmuGII binary requires glibc 2.38 or newer. Use Ubuntu 24.04.' >&2
  exit 1
fi
chmod u+x "$ASPEX_DEMO_DIR/Manager/bin/AspexManager" "$ASPEX_DEMO_DIR/EmuGII/qemu-system-arm"
if ! ASPEX_LIBRARIES=$(ldd "$ASPEX_DEMO_DIR/EmuGII/qemu-system-arm" 2>&1); then
  printf '%s\\n' "$ASPEX_LIBRARIES" >&2
  echo 'See README.md for the Ubuntu runtime-library prerequisites.' >&2
  exit 1
fi
case "$ASPEX_LIBRARIES" in
  *'not found'*) printf '%s\\n' "$ASPEX_LIBRARIES" >&2; exit 1 ;;
esac
exec "$ASPEX_DEMO_DIR/Manager/bin/AspexManager" --model "$ASPEX_DEMO_DIR/demo/session.json" "$@"
"""


def manager_sources() -> set[str]:
    expected = {"tools/" + name for name in MODEL_TOOLS}
    expected.add("runtime/tools/axf.py")
    for directory in ("aspex_manager", "emulator", "firmware", "catalog/tools"):
        for path in (ROOT / directory).rglob("*"):
            if (
                path.is_file()
                and path.suffix in {".py", ".json", ".html"}
                and not {
                    "tests",
                    "patches",
                    "rtc-model",
                    "usb-model",
                    "__pycache__",
                    "licenses",
                }.intersection(path.parts)
            ):
                expected.add(path.relative_to(ROOT).as_posix())
    return expected


def copy_manager(archive: Path, root: Path, version: str) -> dict[str, object]:
    before = identity(archive)
    verification = load_object(archive.parent / "verification.json")
    archive_hash = digest(archive)
    if (
        verification.get("schema") != "aspex.desktop-archive-check.v1"
        or verification.get("archive_sha256") != archive_hash
    ):
        raise ValueError("Use the completed Linux bundle_manager.py ZIP and verification.json")
    with zipfile.ZipFile(archive) as package:
        names = package.namelist()
        if not names or len(names) != len(set(names)):
            raise ValueError("Empty or duplicate Manager package members")
        record = decode_object(package.read("AspexManager/build.json"), "Manager build receipt")
        smoke = object_value(record.get("smoke"), "Manager smoke test")
        if (
            record.get("schema") != "aspex.desktop-distribution.v1"
            or record.get("version") != version
            or record.get("platform") != "linux"
            or record.get("machine") not in {"x86_64", "amd64"}
            or record.get("includes_firmware") is not False
            or record.get("includes_arm_toolchain") is not False
            or record.get("poetry_lock_sha256") != digest(ROOT / "poetry.lock")
            or smoke.get("http_ui") is not True
            or smoke.get("clean_shutdown") is not True
        ):
            raise ValueError("The Manager package is not the matching completed Linux build")
        for relative in sorted(manager_sources()):
            if package.read("AspexManager/_internal/" + relative) != file_bytes(ROOT / relative):
                raise ValueError(f"Manager source changed since freezing: {relative}")
        for item in package.infolist():
            name = member_name(item.filename)
            path = PurePosixPath(name)
            mode = item.external_attr >> 16
            if (
                len(path.parts) < 2
                or path.parts[0] != "AspexManager"
                or path.parts[1]
                not in {"AspexManager", "_internal", "licenses", "README.txt", "build.json"}
                or (stat.S_IFMT(mode) not in {0, stat.S_IFREG})
                or {"tests", "patches", "sysroot", "inputs", "__pycache__"}.intersection(path.parts)
                or name.endswith((".sb", ".bin", ".bin.gz", ".deb", ".log"))
            ):
                raise ValueError(f"Unexpected Manager archive member: {name}")
            relative = PurePosixPath(*path.parts[1:]).as_posix()
            destination = "Manager/" + (
                "bin/" + relative if path.parts[1] in {"AspexManager", "_internal"} else relative
            )
            target = root / member_name(destination)
            target.parent.mkdir(parents=True, exist_ok=True)
            with package.open(item) as reader, target.open("xb") as writer:
                shutil.copyfileobj(reader, writer, length=1024 * 1024)
            target.chmod(0o755 if mode & 0o111 else 0o644)
    if identity(archive) != before or digest(archive) != archive_hash:
        raise ValueError("The Manager package changed while preparing the demo")
    return {
        "archive_sha256": archive_hash,
        "archive_bytes": archive.stat().st_size,
        "build": record,
    }


def source_companion(archive: Path, binary_hash: str, binary_receipt: Path) -> dict[str, object]:
    """Bind the supplied complete GPL companion to this exact retained model."""
    if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.tar\.gz", archive.name) is None:
        raise ValueError("The matching GPL companion must have a simple .tar.gz filename")
    vendor = load_object(ROOT / "emulator/sources.lock.json")
    critical = {
        "aspex-emugii/source/qemu/" + str_value(row["path"]): str_value(row["sha256"])
        for value in list_value(vendor["critical_model_files"])
        if (row := object_value(value))
    }
    critical["aspex-emugii/bin/qemu-system-arm"] = binary_hash
    metadata_names = {
        "aspex-emugii/PACKAGE.json",
        "aspex-emugii/build-receipt.json",
        "aspex-emugii/source/sources.lock.json",
        "aspex-emugii/LINKS.json",
    }
    metadata: dict[str, bytes] = {}
    seen = set()
    source_links: dict[str, str] = {}
    source_count = 0
    before = identity(archive)
    with tarfile.open(archive, "r|gz") as package:
        for member in package:
            if member.name.startswith("aspex-emugii/source/qemu/"):
                if member.isfile() or member.issym():
                    source_count += 1
                if member.issym():
                    target = posixpath.normpath(
                        posixpath.join(posixpath.dirname(member.name), member.linkname)
                    )
                    if not target.startswith("aspex-emugii/source/qemu/"):
                        raise ValueError("GPL companion source link escapes its source tree")
                    source_links[member.name.removeprefix("aspex-emugii/")] = member.linkname
            if member.name not in critical and member.name not in metadata_names:
                continue
            if not member.isfile() or member.name in seen:
                raise ValueError("Duplicate or non-file member in the GPL companion")
            seen.add(member.name)
            content = package.extractfile(member)
            if content is None:
                raise ValueError("Missing GPL companion member data")
            with content:
                if member.name in critical:
                    actual = stream_digest(content)
                    if actual != critical[member.name]:
                        raise ValueError("GPL companion model/source mismatch: " + member.name)
                else:
                    metadata[member.name] = content.read()
    if seen != set(critical) | metadata_names:
        raise ValueError("The GPL companion lacks required model sources or receipts")
    record = decode_object(metadata["aspex-emugii/PACKAGE.json"], "GPL companion manifest")
    lock_hash = digest(ROOT / "emulator/sources.lock.json")
    if (
        record.get("schema") != "aspex.emulator.rtc-gpl-companion.v1"
        or record.get("binary_sha256") != binary_hash
        or record.get("source_lock_sha256") != lock_hash
        or record.get("build_receipt_sha256") != digest(binary_receipt)
        or record.get("complete_qemu_source_files") != source_count
        or metadata["aspex-emugii/build-receipt.json"] != file_bytes(binary_receipt)
        or sha256(metadata["aspex-emugii/source/sources.lock.json"]) != lock_hash
        or decode_object(metadata["aspex-emugii/LINKS.json"]) != source_links
        or identity(archive) != before
    ):
        raise ValueError("GPL companion metadata does not bind this complete model build")
    return {
        "filename": archive.name,
        "sha256": digest(archive),
        "bytes": archive.stat().st_size,
        "source_files": source_count,
        "critical_model_files_verified": len(critical) - 1,
        "source_lock_sha256": lock_hash,
        "same_location_link": "../../" + archive.name,
        "link_base": "EmuGII/corresponding-source.json",
        "distribution_requirement": "Offer this exact complete source companion beside the demo download.",
    }


def host_libraries(binary: Path) -> dict[str, object]:
    requirements = []
    with binary.open("rb") as source:
        section = ELFFile(source).get_section_by_name(".gnu.version_r")
        if isinstance(section, GNUVerNeedSection):
            for _version, auxiliaries in section.iter_versions():
                for auxiliary in auxiliaries:
                    match = re.fullmatch(r"GLIBC_([0-9]+)\.([0-9]+)(?:\.[0-9]+)?", auxiliary.name)
                    if match:
                        requirements.append((int(match[1]), int(match[2])))
    if not requirements or max(requirements) > (2, 38):
        raise ValueError("This model is outside the documented glibc 2.38 compatibility floor")
    result = subprocess.run(["ldd", str(binary)], capture_output=True, text=True, check=True)
    if "not found" in result.stdout + result.stderr:
        raise ValueError("Install the emulator's host runtime libraries before packaging")
    libraries = sorted(match[1] for match in re.finditer(r"(?m)^\s*(\S+)\s+=>\s+/", result.stdout))
    return {
        "platform": "Linux x86_64",
        "recommended_environment": "Ubuntu 24.04 x86-64 or Ubuntu 24.04 under WSL2",
        "minimum_glibc": ".".join(map(str, max(requirements))),
        "host_shared_libraries": libraries,
        "host_ldd_resolved": True,
        "libraries_bundled": False,
        "guest_started": False,
    }


def firmware_input(path: Path, entries: dict[str, bytes]) -> tuple[bytes, dict[str, object]]:
    data = file_bytes(path)
    verified = dict(check_firmware(data))
    if not any(
        object_value(patch).get("role") == "mapper_empty_zone_map_uses_reserved_data_start"
        and object_value(patch).get("variant") == "aspex"
        for patch in list_value(verified["verified_integration_variants"])
    ):
        raise ValueError("The demo requires the accepted emulator mapper integration variant")
    sections = inspect_firmware(data, {})
    with io.BytesIO(entries["bootstrap/addon.elf"]) as source:
        elf = ELFFile(source)
        address = min(
            int(section["sh_addr"])
            for section in elf.iter_sections()
            if int(section["sh_flags"]) & 2 and int(section["sh_size"])
        )
    offset = address - load_profile()["hvmi_virtual_base"]
    addon = entries["bootstrap/addon.bin"]
    if offset < 0 or sections["hvmi"][offset : offset + len(addon)] != addon:
        raise ValueError("Owner firmware does not contain the exact supplied Bootstrap")
    receipt = decode_object(entries["bootstrap/build.json"])
    for raw in list_value(receipt["stock_patches"]):
        patch = object_value(raw)
        offset = int_value(patch["virtual_address"]) - load_profile()["hvmi_virtual_base"]
        expected = bytes.fromhex(str_value(patch["after_hex"]))
        if offset < 0 or sections["hvmi"][offset : offset + len(expected)] != expected:
            raise ValueError("Owner firmware differs from its Bootstrap integration patch")
    verified["exact_bootstrap_bytes_verified"] = True
    return data, verified


def copy_seed(source: Path, root: Path) -> dict[str, object]:
    if source.is_symlink() or not source.is_file():
        raise ValueError("The stopped NAND seed must be a regular file")
    before, input_hash = identity(source), digest(source)
    destination = root / "demo/private/nand-seed.bin.gz"
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.suffix == ".gz":
        copy_file(root, "demo/private/nand-seed.bin.gz", source, 0o600)
        with source_stream(destination) as reader:
            size, raw_hash = stream_copy(reader)
    else:
        with source_stream(source) as reader, destination.open("xb") as stream:
            with gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=0) as writer:
                size, raw_hash = stream_copy(reader, writer)
        destination.chmod(0o600)
    if identity(source) != before or digest(source) != input_hash:
        raise ValueError("The NAND seed changed while packaging; close its emulator first")
    return {
        "source_file_sha256": input_hash,
        "nand_bytes": size,
        "nand_sha256": raw_hash,
        "compressed_sha256": digest(destination),
        "compressed_bytes": destination.stat().st_size,
        "original_source_modified": False,
        "installed_content_acceptance": "Requires a separate extracted-demo cold boot.",
    }


def readme(version: str, companion: dict[str, object], *, chinese: bool = False) -> bytes:
    name = str_value(companion["filename"])
    if chinese:
        text = f"""# Aspex {version} 私有模拟器体验包

**此包包含持有者提供的 HP 原厂固件与完整计算器数据，只供持有者使用。不要提交到 Git 或上传 GitHub Releases。**

## 启动

1. 在 Ubuntu 24.04 x86-64（包括 WSL2 中的 Ubuntu 24.04）解压整个目录。
2. 在 `Aspex-Demo` 目录运行 `sh Start-Aspex.sh`。无需安装 Python 或 ARM 编译器。
3. 浏览器打开 Aspex Manager。若未自动打开，复制终端显示的 `http://127.0.0.1:...` 地址。
4. 点击 Start emulator，然后使用计算器面板的 Apps 打开原厂应用目录。
5. 先体验已经安装的应用。打开 Aspex Files 浏览交换卷、查看 Inbox 中的包并确认安装；普通应用仍从 Apps 启动。

GraphPad 用于绘图与保存，Hello World 是最小图形示例，Tally 演示共享数据与工作区数据。
实际预装版本、工作区和保存的数据以此包的独立冷启动验收记录为准。
`apps/` 同时提供独立 AXF 和包含初始工作区的完整 `.axapp`；不要用较旧的包降级已安装应用。
Standard C example 使用 `examples/sdk.txt`，把它通过 USB 复制到交换卷的 `Inbox/sdk.txt` 后运行。
先在应用内保存，再通过 Manager 的 Power off 或 Close Manager 让原厂系统保存。
关闭后可以搬移整个 `Aspex-Demo` 目录；配置与后续会话路径保持相对关系。
不要只搬移 `demo/session.json`，也不要删除希望保留的 `demo/sessions/` 数据。

模拟器需要 glibc 2.38 及以上、GLib/GModule、pixman、zlib、libatomic 与 PCRE2 的系统运行库。
Ubuntu 24.04 缺少库时可安装 `libglib2.0-0t64 libpixman-1-0 zlib1g libatomic1 libpcre2-8-0`。
这是 Linux 模拟器；它不会刷写实体计算器，也不证明 Rev 17818 的安装兼容性。

## USB 文件交换

打开计算器面板本身不会在电脑上挂载磁盘。模拟器的标准 USB 磁盘测试还需要
USB/IP 中继和真实 Linux USB 主机，按交付的 USB 主机环境说明连接后再从 Files 进入 USB 模式。
正常文件复制、弹出和计算器端确认安装均在该连接上完成。不要用直接修改 NAND 或 FAT 映像替代传输。
Windows、macOS 与实体计算器的实际验收范围见项目的[兼容性表](https://github.com/maxmixalex/aspex/blob/main/docs/zh-CN/compatibility.md)。
Manager 的包安装、备份和诊断是可选功能；缺少 Runtime 或 Files 时才使用保留的兼容安装流程。

## 数据与源码

`demo/private/` 保存原始私有种子；Manager 每次从种子建立新的会话。
备份或恢复整个目录会恢复到备份时刻的模拟器数据，不等于 Runtime 卸载。
`SHA256SUMS` 记录交付时文件；保存后 session.json 及新增会话会正常发生变化。

同一下载位置必须同时提供 [完整 GPL 对应源码]({"../" + name})。
文件：`{name}`；SHA-256：`{companion["sha256"]}`。
包内的 `EmuGII/corresponding-source.json` 将此源码与当前模拟器二进制及构建记录绑定。
此打包脚本仅检查文件、版本和依赖；实际模拟器启动验收由单独的运行记录提供。
"""
    else:
        text = f"""# Aspex {version} private emulator demo

**{PRIVATE_MARKER}. Keep this archive private. Never add it to Git or GitHub Releases.**

## Start

1. Extract the complete folder on Ubuntu 24.04 x86-64, including Ubuntu 24.04 under WSL2.
2. From `Aspex-Demo`, run `sh Start-Aspex.sh`. Python and an ARM compiler are not required.
3. Aspex Manager opens in your browser. If it does not, open the `http://127.0.0.1:...` address printed in the terminal.
4. Select Start emulator, then press Apps on the calculator panel to open the original Apps Catalog.
5. Try the installed applications first. Open Aspex Files to browse the exchange volume, inspect Inbox packages and confirm installation. Ordinary applications still launch from Apps.

GraphPad provides drawing and saving, Hello World is a minimal graphical example,
and Tally demonstrates shared and workspace storage. The separate extracted-demo
cold-boot receipt identifies the actual installed versions, workspaces and saved
data. `apps/` supplies independent AXF files and complete `.axapp` containers with
initial workspace data. Do not downgrade an installed application with an older
package. The Standard C example reads `examples/sdk.txt`; copy that file through
USB to `Inbox/sdk.txt` on the exchange volume before running it.

Save in the application first, then use Power off or Close Manager so the original
OS saves its state.
After closing, you can move the complete `Aspex-Demo` directory. The configuration
and later sessions retain relative paths. Do not move `demo/session.json` alone
or delete `demo/sessions/` when you need its saved data.

The emulator needs glibc 2.38 or newer, GLib/GModule, pixman, zlib, libatomic and
PCRE2. On Ubuntu 24.04, missing runtime libraries can be installed with:

```sh
sudo apt install libglib2.0-0t64 libpixman-1-0 zlib1g libatomic1 libpcre2-8-0
```

The UI is browser-based; GTK is not needed by this EmuGII build. This Linux demo
does not flash a calculator or establish hardware compatibility with Rev 17818.

## USB file exchange

Opening the calculator panel alone does not mount a disk on the computer. The
model's standard USB disk needs the USB/IP relay and a real Linux USB host.
Follow the accompanying USB host environment instructions, then enter USB mode
from Files. Copying, safe eject and calculator-side installation use that
connection. Direct edits to NAND or a FAT image do not test USB transport.
Consult the project's [compatibility table](https://github.com/maxmixalex/aspex/blob/main/docs/user/compatibility.md)
for the separate Windows, macOS and physical-calculator results. Manager package
installation, backup and diagnostics are optional; the retained compatibility
installation flow is available when Runtime or Files is missing.

## Data and source

`demo/private/` contains the supplied private seed. Manager creates a new session
from that seed. Backing up or restoring the complete directory restores emulator
data at that timestamp; it is not a Runtime uninstall operation. `SHA256SUMS`
describes delivery-time files; session.json and new sessions change after use.

Offer the [complete GPL corresponding source](../{name}) at the same download
location as this private demo. Filename: `{name}`. SHA-256:
`{companion["sha256"]}`. `EmuGII/corresponding-source.json` binds it to this exact
emulator and build receipt. The source archive retains its own build instructions.

The packager checks files, versions and dependencies. It does not boot QEMU;
separate extracted-demo execution evidence is required. Hardware deployment and
original USB backup have separate acceptance conditions documented in the formal
repository: https://github.com/maxmixalex/aspex
"""
    return text.encode()


def verify_archive(path: Path) -> dict[str, object]:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if not names or len(names) != len(set(names)):
            raise ValueError("Empty or duplicate demo members")
        prefix = ARCHIVE_ROOT + "/"
        for item in archive.infolist():
            name = member_name(item.filename)
            if not name.startswith(prefix) or stat.S_IFMT(item.external_attr >> 16) != stat.S_IFREG:
                raise ValueError("Demo archives contain regular files under Aspex-Demo only")
        manifest = archive.read(prefix + "SHA256SUMS").decode("ascii")
        expected: dict[str, str] = {}
        for line in manifest.splitlines():
            checksum, separator, name = line.partition("  ")
            if not separator or re.fullmatch(r"[0-9a-f]{64}", checksum) is None:
                raise ValueError("Invalid demo checksum record")
            member_name(name)
            if name in expected:
                raise ValueError("Duplicate demo checksum record")
            expected[name] = checksum
        if set(names) != {prefix + name for name in expected} | {prefix + "SHA256SUMS"}:
            raise ValueError("Demo members differ from the checksum manifest")
        for name, checksum in expected.items():
            with archive.open(prefix + name) as stream:
                if stream_digest(stream) != checksum:
                    raise ValueError("Demo member checksum differs: " + name)
        if PRIVATE_MARKER not in archive.read(prefix + "PRIVATE-OWNER-ONLY.txt").decode():
            raise ValueError("The demo must retain its private-firmware designation")
        if decode_object(archive.read(prefix + "demo/session.json")) != model_config():
            raise ValueError("The demo configuration must use only the defined relative paths")
        for name in ("Start-Aspex.sh", "Manager/bin/AspexManager", "EmuGII/qemu-system-arm"):
            if not archive.getinfo(prefix + name).external_attr >> 16 & 0o100:
                raise ValueError("Missing executable permission: " + name)
    return {
        "archive_sha256": digest(path),
        "archive_bytes": path.stat().st_size,
        "members": len(names),
    }


def publish_companion(source: Path, destination: Path, checksum: str) -> None:
    if destination.exists():
        if destination.is_symlink() or digest(destination) != checksum:
            raise FileExistsError("The output directory contains a different source companion")
        return
    descriptor, temporary_name = tempfile.mkstemp(prefix=".aspex-source-", dir=destination.parent)
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        shutil.copyfile(source, temporary)
        if digest(temporary) != checksum:
            raise ValueError("GPL source companion changed during copying")
        with temporary.open("rb") as stream:
            os.fsync(stream.fileno())
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def build(
    *,
    manager: Path,
    binary: Path,
    binary_receipt: Path,
    build_dir: Path,
    firmware: Path,
    seed: Path,
    companion: Path,
    output: Path,
) -> Path:
    output = output.resolve()
    if output.is_relative_to(ROOT):
        raise ValueError("Private firmware demos must be created outside the source checkout")
    model = check_model(binary, binary_receipt, require_usb_inputs=True)
    version, native = platform_entries(build_dir.resolve(), None)
    data, firmware_record = firmware_input(firmware, native)
    source = source_companion(companion, str_value(model["binary_sha256"]), binary_receipt)
    host = host_libraries(binary.resolve())
    output.mkdir(parents=True, exist_ok=True)
    destination = output / f"aspex-owner-demo-{version}-linux-x86_64.zip"
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with tempfile.TemporaryDirectory(prefix=".aspex-demo-", dir=output) as temporary:
        staging = Path(temporary)
        root = staging / ARCHIVE_ROOT
        root.mkdir()
        manager_record = copy_manager(manager, root, version)
        for name, content in native.items():
            if name.startswith(
                ("bootstrap/", "runtime/", "apps/", "examples/", "licenses/")
            ) or name in {
                "LICENSE",
                "THIRD-PARTY.md",
            }:
                put(root, name, content)
        model_copy = copy_file(root, "EmuGII/qemu-system-arm", binary, 0o755)
        receipt_copy = copy_file(root, "EmuGII/build-receipt.json", binary_receipt)
        if (
            digest(model_copy) != model["binary_sha256"]
            or digest(receipt_copy) != object_value(model["receipt"])["sha256"]
        ):
            raise ValueError("The emulator binary or receipt changed while packaging")
        copy_file(root, "EmuGII/sources.lock.json", ROOT / "emulator/sources.lock.json")
        for name in ("QEMU-COPYING", "QEMU-LICENSE"):
            copy_file(root, "licenses/" + name, ROOT / "emulator/licenses" / name)
        put(root, "demo/private/firmware.sb", data, 0o600)
        seed_record = copy_seed(seed, root)
        put(root, "demo/session.json", json_bytes(model_config()))
        put(root, "Start-Aspex.sh", launcher(), 0o755)
        put(
            root,
            "PRIVATE-OWNER-ONLY.txt",
            (PRIVATE_MARKER + "\nNever publish this archive in Git or GitHub Releases.\n").encode(),
        )
        put(root, "EmuGII/corresponding-source.json", json_bytes(source))
        put(root, "README.md", readme(version, source))
        put(root, "README.zh-CN.md", readme(version, source, chinese=True))
        put(
            root,
            "build.json",
            json_bytes(
                {
                    "schema": "aspex.owner-demo.v1",
                    "version": version,
                    "distribution": "private authorized firmware owner only",
                    "contains_hp_firmware": True,
                    "contains_owner_data": True,
                    "public_redistribution_authorized": False,
                    "guest_started_by_packager": False,
                    "manager": manager_record,
                    "emulator": model,
                    "host": host,
                    "firmware": firmware_record,
                    "seed": seed_record,
                    "runtime_sha256": sha256(native["runtime/aspex-runtime.axrt"]),
                    "source_companion": source,
                }
            ),
        )
        files = sorted(path for path in root.rglob("*") if path.is_file())
        put(
            root,
            "SHA256SUMS",
            "".join(
                f"{digest(path)}  {path.relative_to(root).as_posix()}\n" for path in files
            ).encode("ascii"),
        )
        archive = staging / "demo.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as package:
            for path in sorted(root.rglob("*")):
                if path.is_file():
                    package.write(path, path.relative_to(staging))
        verified = verify_archive(archive)
        publish_companion(companion, output / companion.name, str_value(source["sha256"]))
        with archive.open("rb") as stream:
            os.fsync(stream.fileno())
        archive.chmod(0o600)
        os.link(archive, destination)
    receipt_path = destination.with_suffix(".zip.json")
    with receipt_path.open("x", encoding="utf-8") as stream:
        json.dump(
            {"archive": destination.name, **verified, "private": True, "guest_started": False},
            stream,
            indent=2,
        )
        stream.write("\n")
    receipt_path.chmod(0o600)
    print(json.dumps({"archive": str(destination), **verified, "private": True}, indent=2))
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "manager",
        "binary",
        "binary-receipt",
        "build-dir",
        "firmware",
        "seed",
        "source-companion",
    ):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument(
        "--out", type=Path, required=True, help="private directory outside the checkout"
    )
    args = parser.parse_args()
    build(
        manager=args.manager,
        binary=args.binary,
        binary_receipt=args.binary_receipt,
        build_dir=args.build_dir,
        firmware=args.firmware,
        seed=args.seed,
        companion=args.source_companion,
        output=args.out,
    )


if __name__ == "__main__":
    main()
