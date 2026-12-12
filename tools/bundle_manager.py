#!/usr/bin/env python3
"""Build and smoke-test the native desktop distribution on its target OS.

This uses only Poetry's locked bundle group. Neither firmware nor the ARM
toolchain is needed, copied or downloaded. Windows builds run on Windows;
Linux builds are useful alongside the separate Linux EmuGII distribution.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import queue
import re
import shutil
import struct
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path, PureWindowsPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aspex_manager import VERSION
from aspex_manager.inspection import SOURCE_FILES as INSPECTION_SOURCE_FILES
from aspex_manager.inspection import source_identity as inspection_source_identity
from aspex_manager.maintenance_history import SOURCE_FILES as HISTORY_SOURCE_FILES
from aspex_manager.original_data_backup import SOURCE_FILES as DATA_BACKUP_SOURCE_FILES
from aspex_manager.original_data_backup import source_identity as data_backup_source_identity
from aspex_manager.updater_diagnostic import SOURCE_FILES as DIAGNOSTIC_SOURCE_FILES
from runtime.tools.axf import ARCH, FIELDS, HEADER, MAGIC, PLATFORM, checksum, encode_metadata
from tools.bundle_platform import ARCHIVE_HOST_FILES
from tools.json_data import decode_object, object_value
from tools.native_licenses import collect as collect_native_licenses
from tools.native_licenses import verify_archive_licenses
from tools.platform_image import BOOTSTRAP_SOURCES
from tools.release import source_identity
from tools.windows_bundle import build_environment, spec_source
from tools.windows_deploy_admission import SOURCE_FILES as UPDATER_SOURCE_FILES
from tools.windows_deploy_admission import source_identity as updater_source_identity

ROOT = Path(__file__).resolve().parents[1]
RECOVERY_HOST_FILES = (
    "aspex_manager/inspection.py",
    "aspex_manager/ownership.py",
    "tools/windows_updater_inspection.py",
    "aspex_manager/recovery.py",
    "aspex_manager/lifecycle.py",
    "aspex_manager/restoration.py",
    "tools/windows_archive.py",
    "finalizer/admission.py",
    "finalizer/continue_finalizer.py",
    "finalizer/output_host.py",
    "finalizer/profile.py",
    "finalizer/immutable_image.py",
    "finalizer/verify_capture.py",
    "finalizer/event_codec.py",
    "finalizer/name_evidence.py",
    "migration/terminal_receipt.py",
    "firmware/sb_gate.py",
    "firmware/qualify_runtime.py",
    "tools/stock_restore.py",
)
EXCLUDED_MODULES = (
    "pytest",
    "unicorn",
    "readline",
    "_curses",
    "_curses_panel",
    "curses",
    "PIL.AvifImagePlugin",
    "PIL._avif",
    "PIL.WebPImagePlugin",
    "PIL._webp",
    "PIL.ImageCms",
    "PIL._imagingcms",
    "PIL.ImageTk",
    "PIL._imagingtk",
)

ENTRY_SOURCE = """import io
import multiprocessing
import json
import sys

multiprocessing.freeze_support()

if sys.argv[1:] == ["--aspex-bundle-image-check"]:
    from PIL import Image
    with Image.open(io.BytesIO(b"P6\\n2 1\\n255\\n\\xff\\x00\\x00\\x00\\x00\\xff")) as source:
        resized = source.resize((512, 256), Image.Resampling.NEAREST)
        output = io.BytesIO()
        resized.save(output, format="PNG")
    with Image.open(io.BytesIO(output.getvalue())) as restored:
        assert restored.size == (512, 256)
        assert restored.getpixel((0, 0)) == (255, 0, 0)
        assert restored.getpixel((511, 255)) == (0, 0, 255)
    print(json.dumps({"ppm_to_png": True, "nearest_pixels_preserved": True}))
elif sys.argv[1:] == ["--aspex-bundle-recovery-check"]:
    from pathlib import Path
    from aspex_manager.recovery import exact_image
    from finalizer.admission import parse
    from firmware.sb_gate import aes
    from firmware.compatibility import profile_path
    from aspex_manager.inspection import source_identity as inspection_source_identity
    from aspex_manager.original_data_backup import source_identity as data_backup_source_identity, select_cleanup
    from tools.windows_deploy_admission import source_identity as updater_source_identity
    import hashlib
    try:
        exact_image(Path("must-not-be-opened"), "invalid")
    except ValueError:
        pass
    else:
        raise RuntimeError("Invalid image identity was accepted")
    try:
        parse(b"")
    except ValueError:
        pass
    else:
        raise RuntimeError("Empty immutable admission was accepted")
    assert select_cleanup(None, None, None, False, 17818) is None
    try:
        select_cleanup(None, None, None, True, 17818)
    except ValueError:
        pass
    else:
        raise RuntimeError("Incomplete cleanup selection was accepted")
    assert aes(bytes(16), bytes(16), bytes(16), True).hex() == "66e94bd4ef8a2c3b884cfa59ca342b2e"
    print(json.dumps({"recovery_imports": True, "invalid_inputs_refused": True,
                      "sb_crypto": True, "usb_executed": False,
                      "inspection_source_sha256": inspection_source_identity(),
                      "data_backup_source_sha256": data_backup_source_identity(),
                      "updater_source_sha256": updater_source_identity(),
                      "physical_profiles": {str(revision): hashlib.sha256(profile_path(revision).read_bytes()).hexdigest() for revision in (17818, 19148)}}))
else:
    from aspex_manager.__main__ import main
    raise SystemExit(main())
"""


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def smoke(executable: Path) -> dict[str, object]:
    version = subprocess.check_output(
        [str(executable), "--version"], cwd=executable.parent, text=True, timeout=30
    ).strip()
    if version != f"Aspex Manager {VERSION}":
        raise RuntimeError("Packaged Manager version mismatch")
    image_check = decode_object(
        subprocess.check_output(
            [str(executable), "--aspex-bundle-image-check"], cwd=executable.parent, timeout=30
        ),
        "frozen LCD image check",
    )
    if image_check != {"ppm_to_png": True, "nearest_pixels_preserved": True}:
        raise RuntimeError("The frozen LCD PPM/PNG path failed")
    recovery_check = decode_object(
        subprocess.check_output(
            [str(executable), "--aspex-bundle-recovery-check"],
            cwd=executable.parent,
            timeout=30,
        ),
        "frozen recovery imports check",
    )
    if recovery_check != {
        "recovery_imports": True,
        "invalid_inputs_refused": True,
        "sb_crypto": True,
        "usb_executed": False,
        "inspection_source_sha256": inspection_source_identity(),
        "data_backup_source_sha256": data_backup_source_identity(),
        "updater_source_sha256": updater_source_identity(),
        "physical_profiles": {
            str(revision): digest(ROOT / "firmware" / "profiles" / f"rev{revision}.json")
            for revision in (17818, 19148)
        },
    }:
        raise RuntimeError("The frozen recovery evidence path failed")
    help_text = subprocess.check_output(
        [str(executable), "original-data-backup", "--help"],
        cwd=executable.parent,
        text=True,
        timeout=30,
    )
    if any(
        option not in help_text
        for option in (
            "--permit-sha256",
            "--archive",
            "--loader-receipt",
            "--installed-image",
            "--finalizer-program",
            "--finalizer-review-sha256",
            "--all-aspex-resources",
        )
    ):
        raise RuntimeError("The frozen data-backup and cleanup CLI is incomplete")
    launcher_help = subprocess.check_output(
        [str(executable), "--help"], cwd=executable.parent, text=True, timeout=30
    )
    if any(
        option not in launcher_help
        for option in (
            "--data-backup-kit",
            "--data-backup-kit-sha256",
            "--data-backup-original",
            "--data-backup-archive",
            "--data-backup-installed-image",
            "--data-backup-all-aspex-resources",
        )
    ):
        raise RuntimeError("The frozen preselected data-backup launcher is incomplete")
    process = subprocess.Popen(
        [str(executable), "--no-browser"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        cwd=executable.parent,
    )
    lines: queue.Queue[str] = queue.Queue()

    def reader() -> None:
        if process.stdout is not None:
            for line in process.stdout:
                lines.put(line)

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    seen = []
    try:
        deadline = time.monotonic() + 40
        address = ""
        while time.monotonic() < deadline:
            try:
                line = lines.get(timeout=0.2)
            except queue.Empty:
                if process.poll() is not None:
                    break
                continue
            seen.append(line)
            if line.startswith("Aspex Manager: http://127.0.0.1:"):
                address = line.removeprefix("Aspex Manager: ").strip()
                break
        if not address:
            raise RuntimeError("Packaged UI did not start: " + "".join(seen))
        with urllib.request.urlopen(address, timeout=10) as response:
            html = response.read().decode()
        match = re.search(r"const token='([a-f0-9]{48})'", html)
        if (
            match is None
            or "Original calculator interface" not in html
            or "Close Manager" not in html
            or 'id="data-backup-panel"' not in html
        ):
            raise RuntimeError("Packaged Manager HTML asset is missing")
        with urllib.request.urlopen(address + "api/state", timeout=10) as response:
            state: object = json.loads(response.read())
        if not isinstance(state, dict) or state.get("version") != VERSION:
            raise RuntimeError("Packaged Manager state endpoint is invalid")
        request = urllib.request.Request(
            address + "api/quit",
            data=b"{}",
            headers={"Content-Type": "application/json", "X-Aspex-Token": match[1]},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            response.read()
        if process.wait(timeout=20):
            raise RuntimeError("Packaged Manager did not shut down cleanly")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        if process.stdout is not None:
            process.stdout.close()
    inspect_package(executable)
    return {
        "version": version,
        "http_ui": True,
        "clean_shutdown": True,
        "synthetic_axf_inspection": True,
        "lcd_ppm_png": True,
        "recovery_evidence_imports": True,
        "original_data_backup_cli": True,
        "preselected_data_backup_launcher": True,
        "incomplete_cleanup_selection_refused": True,
        "usb_executed": False,
        "native_application_executed": False,
    }


def inspect_package(executable: Path) -> None:
    """Check frozen parser imports with a synthetic container, without ARM execution."""
    metadata = encode_metadata({"name": "PACKAGING_CHECK"})
    fields = dict.fromkeys(FIELDS, 0)
    fields.update(
        architecture=ARCH,
        abi=0x10004,
        platform=PLATFORM,
        min_core=0x10004,
        app_id=0x7FFFFFFF,
        app_version=1,
        image_bytes=4,
        text_bytes=4,
        stack_bytes=8,
        memory_bytes=16,
        lifecycle=1,
    )
    blob = bytearray(
        HEADER.pack(
            MAGIC,
            2,
            HEADER.size,
            *(fields[name] for name in FIELDS),
            b"PACKAGING_CHECK".ljust(32, b"\0"),
            struct.pack("<II", len(metadata), 1),
        )
        + metadata
        + bytes.fromhex("1eff2fe1")
    )
    struct.pack_into("<I", blob, 84, checksum(blob))
    with tempfile.TemporaryDirectory(prefix="aspex-package-smoke-") as temporary:
        sample = Path(temporary) / "format-check.axf"
        sample.write_bytes(blob)
        response = subprocess.check_output(
            [str(executable), "inspect", str(sample)], cwd=temporary, text=True, timeout=30
        )
    record = decode_object(response, "packaged AXF inspection")
    if (
        record.get("kind") != "AXF"
        or record.get("app_id") != 0x7FFFFFFF
        or record.get("sha256") != hashlib.sha256(blob).hexdigest()
    ):
        raise RuntimeError("Packaged AXF parser returned a different identity")


def copy_licenses(destination: Path) -> dict[str, str]:
    destination.mkdir(parents=True)
    versions = {}
    for name in (
        "PyInstaller",
        "pyinstaller-hooks-contrib",
        "cryptography",
        "cffi",
        "pycparser",
        "Pillow",
        "pyelftools",
    ):
        try:
            distribution = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            continue
        versions[name] = distribution.version
        for item in distribution.files or ():
            if not any(
                word in item.name.lower() for word in ("license", "copying", "notice", "authors")
            ):
                continue
            source = Path(str(distribution.locate_file(item)))
            if source.is_file():
                target = destination / name / str(item)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
    python_licenses = (
        Path(sys.base_prefix) / "LICENSE.txt",
        Path(sys.base_prefix) / "LICENSE",
        Path(sysconfig.get_path("stdlib")) / "LICENSE.txt",
        Path("/usr/share/doc/python3.12/copyright"),
    )
    for source in python_licenses:
        if source.is_file():
            shutil.copy2(source, destination / "Python-LICENSE.txt")
            break
    else:
        raise FileNotFoundError("The target Python installation's license must accompany its DLL")
    shutil.copy2(ROOT / "LICENSE", destination / "Aspex-MIT.txt")
    shutil.copy2(ROOT / "THIRD-PARTY.md", destination / "Aspex-THIRD-PARTY.md")
    shutil.copy2(ROOT / "tools/licenses/ISx-MIT.txt", destination / "ISx-MIT.txt")
    return versions


def maintained_source_files() -> tuple[str, ...]:
    """Raw files read by frozen receipt/permit verification must accompany its code."""
    return tuple(
        sorted(
            {
                *INSPECTION_SOURCE_FILES,
                *DATA_BACKUP_SOURCE_FILES,
                *DIAGNOSTIC_SOURCE_FILES,
                *HISTORY_SOURCE_FILES,
                *BOOTSTRAP_SOURCES,
                *UPDATER_SOURCE_FILES,
                *ARCHIVE_HOST_FILES,
                *RECOVERY_HOST_FILES,
                "aspex_manager/app_transfer.py",
                "aspex_manager/archive.py",
                "aspex_manager/protocol.py",
                "runtime/tools/axf.py",
                "emulator/app_restore.py",
                "firmware/profiles/rev17818.json",
                "firmware/profiles/rev19148.json",
            }
        )
    )


def verify_maintained_sources(bundle: zipfile.ZipFile) -> None:
    names = set(bundle.namelist())
    for relative in maintained_source_files():
        member = "AspexManager/_internal/" + relative
        if member not in names or bundle.read(member) != (ROOT / relative).read_bytes():
            raise ValueError(f"Missing or changed maintained host source: {relative}")


def include_maintained_sources(data: list[tuple[str, str]]) -> None:
    """Include every raw source checked by frozen permits, independent of package roots."""
    for relative in maintained_source_files():
        pair = (str(ROOT / relative), str(Path(relative).parent))
        if pair not in data:
            data.append(pair)


def verify_archive(archive: Path, target_os: str) -> dict[str, object]:
    """Start the distributed files after extraction into a separate directory."""
    with (
        zipfile.ZipFile(archive) as bundle,
        tempfile.TemporaryDirectory(prefix="aspex-unpacked-") as temporary,
    ):
        names = bundle.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate desktop archive member")
        native_licenses = verify_archive_licenses(bundle)
        # App restore records these exact sources before starting the model.
        # Frozen Python modules alone do not satisfy that on-disk contract.
        verify_maintained_sources(bundle)
        for item in bundle.infolist():
            path = Path(item.filename)
            if path.is_absolute() or ".." in path.parts or path.parts[0] != "AspexManager":
                raise ValueError("Unexpected desktop archive path")
            if {"tests", "rtc-model", "usb-model", "patches"}.intersection(path.parts):
                raise ValueError(
                    "Emulator test or patch files do not belong in the desktop archive"
                )
            extracted = Path(bundle.extract(item, temporary))
            if target_os == "linux":
                extracted.chmod((item.external_attr >> 16) & 0o777)
        for name in ("Aspex-MIT.txt", "ISx-MIT.txt", "Python-LICENSE.txt"):
            if not bundle.read("AspexManager/licenses/" + name):
                raise ValueError("Missing desktop license notice")
        executable = (
            Path(temporary)
            / "AspexManager"
            / ("AspexManager.exe" if target_os == "windows" else "AspexManager")
        )
        result = smoke(executable)
    return {
        "schema": "aspex.desktop-archive-check.v1",
        "archive_sha256": digest(archive),
        "archive_bytes": archive.stat().st_size,
        "independent_unpacked_smoke": result,
        "license_files": len([name for name in names if "/licenses/" in name]),
        "omits_emulator_tests": True,
        "app_restore_sources_verified": True,
        "archive_sources_verified": True,
        "recovery_sources_verified": True,
        "native_license_closure": native_licenses,
    }


def build(output: Path) -> Path:
    target_os = platform.system().lower()
    if target_os not in ("windows", "linux") or platform.machine().lower() not in (
        "amd64",
        "x86_64",
    ):
        raise ValueError("Build this desktop distribution on 64-bit Windows or Linux")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    work = ROOT / "build" / f"manager-{target_os}"
    work.mkdir(parents=True, exist_ok=True)
    entry = work / "entry.py"
    entry.write_text(ENTRY_SOURCE, encoding="utf-8")
    hooks = work / "hooks"
    hooks.mkdir(exist_ok=True)
    (hooks / "hook-PIL.Image.py").write_text(
        'hiddenimports = ["PIL.PpmImagePlugin", "PIL.PngImagePlugin"]\n', encoding="utf-8"
    )
    arguments = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--noupx",
        "--onedir",
        "--name",
        "AspexManager",
        "--paths",
        str(ROOT),
        "--distpath",
        str(work / "dist"),
        "--workpath",
        str(work / "pyinstaller"),
        "--specpath",
        str(work),
        "--additional-hooks-dir",
        str(hooks),
    ]
    for module in EXCLUDED_MODULES:
        arguments.extend(["--exclude-module", module])
    data: list[tuple[str, str]] = []
    # Model receipts hash maintained source files at runtime. Include those
    # small MIT sources as data, in addition to PyInstaller's executable code.
    for directory in (
        "aspex_manager",
        "bootstrap",
        "emulator",
        "firmware",
        "tools",
        "catalog/tools",
        "migration",
        "finalizer",
    ):
        for source in sorted((ROOT / directory).rglob("*")):
            if (
                source.is_file()
                and source.suffix in (".py", ".json", ".html")
                and not {
                    "tests",
                    "patches",
                    "rtc-model",
                    "usb-model",
                    "__pycache__",
                    "licenses",
                }.intersection(source.parts)
            ):
                data.append((str(source), str(source.parent.relative_to(ROOT))))
    # Both firmware TargetProof and independent read permits reopen raw source
    # bytes, including runtime/tools modules outside the Python roots above.
    include_maintained_sources(data)
    # Compiler-free uninstall reconstruction reopens the reviewed native
    # program's source closure too. These are public project sources, not an
    # original SB, a device archive, or executable build dependencies.
    for directory in ("finalizer", "migration", "hardware/reader", "runtime", "services"):
        for source in sorted((ROOT / directory).rglob("*")):
            if (
                source.is_file()
                and source.suffix in (".c", ".h", ".S", ".ld")
                and "tests" not in source.parts
            ):
                pair = (str(source), str(source.parent.relative_to(ROOT)))
                if pair not in data:
                    data.append(pair)
    for relative in ("integration/module.ld", "bootstrap/src/sha256.c"):
        pair = (str(ROOT / relative), str(Path(relative).parent))
        if pair not in data:
            data.append(pair)
    if target_os == "windows":
        # PyInstaller's compatibility include list can otherwise select API-set
        # DLLs from an unrelated application's PATH. Windows 10/11 provides them.
        spec = work / "AspexManager.spec"
        spec.write_text(spec_source(ROOT, entry, hooks, data, EXCLUDED_MODULES), encoding="utf-8")
        environment = build_environment(
            os.environ, PureWindowsPath(sys.executable), PureWindowsPath(sys.base_prefix)
        )
        arguments = [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--clean",
            "--distpath",
            str(work / "dist"),
            "--workpath",
            str(work / "pyinstaller"),
            str(spec),
        ]
        subprocess.run(arguments, cwd=ROOT, env=environment, check=True)
    else:
        for source_name, destination in data:
            arguments.extend(["--add-data", f"{source_name}:{destination}"])
        arguments.append(str(entry))
        subprocess.run(arguments, cwd=ROOT, check=True)
    folder = work / "dist" / "AspexManager"
    executable = folder / ("AspexManager.exe" if target_os == "windows" else "AspexManager")
    result = smoke(executable)
    versions = copy_licenses(folder / "licenses")
    native_licenses = collect_native_licenses(
        folder, work / "pyinstaller/AspexManager/COLLECT-00.toc"
    )
    readme = (
        f"Aspex Manager {VERSION}\n\n"
        "Extract the entire folder, then open AspexManager.exe (Windows) or AspexManager (Linux).\n"
        "Keep the _internal folder beside the executable. A local browser window opens.\n"
        "Use Close Manager in that window to end the application.\n\n"
        "Python and host dependencies are included. No ARM compiler is required.\n"
        "Physical native deployment remains unaccepted; the original USB read/backup flow is separate.\n"
        "Verify saved removal proof reopens the exact image, complete backup and saved USB evidence.\n"
        "finalizer-verify checks those files; finalizer-continue prepares a new immutable package.\n"
        "These actions do not open USB or install firmware. Physical device admission remains required.\n"
        "核对已保存的卸载证明：重新读取精确镜像、完整备份及 USB 证明。\n"
        "finalizer-verify 核对文件；finalizer-continue 生成新的不可变续接包，不连接 USB 或刷固件。\n"
        "实体设备准入仍是安装和恢复的前提。\n"
        "No HP firmware, NAND image, emulator binary or ARM toolchain is included.\n\n"
        "User guide: https://github.com/maxmixalex/aspex/tree/main/docs/user\n"
        "Chinese guide: https://github.com/maxmixalex/aspex/tree/main/docs/zh-CN\n"
    )
    (folder / "README.txt").write_text(readme, encoding="utf-8")
    receipt = {
        "schema": "aspex.desktop-distribution.v1",
        "version": VERSION,
        "source": source_identity(),
        "platform": target_os,
        "machine": platform.machine(),
        "python": platform.python_version(),
        "dependencies": versions,
        "poetry_lock_sha256": digest(ROOT / "poetry.lock"),
        "smoke": result,
        "native_license_inventory_sha256": digest(folder / "licenses/native-components.json"),
        "native_license_components": len(object_value(native_licenses["components"])),
        "includes_firmware": False,
        "includes_arm_toolchain": False,
    }
    if target_os == "windows":
        receipt["windows_target"] = {
            "minimum_version": "10",
            "architecture": "x86_64",
            "universal_crt": "provided by Windows",
            "dependency_search": "current Python, virtual environment and Windows directories",
        }
    (folder / "build.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    archive = output / f"aspex-manager-{VERSION}-{target_os}-x86_64.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for source in sorted(folder.rglob("*")):
            if source.is_file():
                bundle.write(source, source.relative_to(folder.parent))
    verification = verify_archive(archive, target_os)
    (output / "verification.json").write_text(
        json.dumps(verification, indent=2) + "\n", encoding="utf-8"
    )
    (output / "SHA256SUMS").write_text(f"{digest(archive)}  {archive.name}\n", encoding="ascii")
    print(archive)
    return archive


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(args.out)


if __name__ == "__main__":
    main()
