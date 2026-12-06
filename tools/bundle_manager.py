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
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runtime.tools.axf import ARCH, FIELDS, HEADER, MAGIC, PLATFORM, checksum, encode_metadata
from tools.json_data import decode_object
from tools.release import source_identity

ROOT = Path(__file__).resolve().parents[1]
VERSION = "2.1.0"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def smoke(executable: Path) -> dict[str, object]:
    version = subprocess.check_output(
        [str(executable), "--version"], cwd=executable.parent, text=True, timeout=30
    ).strip()
    if version != f"Aspex Manager {VERSION}":
        raise RuntimeError("Packaged Manager version mismatch")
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
    if platform.system() == "Linux":
        copy_linux_notices(destination)
    return versions


def copy_linux_notices(destination: Path) -> None:
    """Retain the installed notices for non-Python libraries collected on Linux."""
    internal = destination.parent / "_internal"
    notices = {
        "libgcc_s.so.1": Path("/usr/share/doc/libgcc-s1/copyright"),
        "libstdc++.so.6": Path("/usr/share/doc/libstdc++6/copyright"),
        "libz.so.1": Path("/usr/share/doc/zlib1g/copyright"),
    }
    for library, notice in notices.items():
        if not (internal / library).is_file():
            continue
        if not notice.is_file():
            raise FileNotFoundError(
                f"Install the host license notice for bundled {library}: {notice}"
            )
        shutil.copy2(notice, destination / f"{library}-copyright.txt")
    if any((internal / library).is_file() for library in ("libgcc_s.so.1", "libstdc++.so.6")):
        for name in ("GPL-3.txt", "gcc-runtime-exception.txt"):
            shutil.copy2(ROOT / "sdk/licenses" / name, destination / name)


def verify_archive(archive: Path, target_os: str) -> dict[str, object]:
    """Start the distributed files after extraction into a separate directory."""
    with (
        zipfile.ZipFile(archive) as bundle,
        tempfile.TemporaryDirectory(prefix="aspex-unpacked-") as temporary,
    ):
        names = bundle.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Duplicate desktop archive member")
        # App restore records these exact sources before starting the model.
        # Frozen Python modules alone do not satisfy that on-disk contract.
        for relative in (
            "aspex_manager/app_transfer.py",
            "aspex_manager/protocol.py",
            "runtime/tools/axf.py",
            "emulator/app_restore.py",
        ):
            member = "AspexManager/_internal/" + relative
            if member not in names or bundle.read(member) != (ROOT / relative).read_bytes():
                raise ValueError(f"Missing or changed App restore source: {relative}")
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
    entry.write_text(
        "from aspex_manager.__main__ import main\nraise SystemExit(main())\n", encoding="utf-8"
    )
    arguments = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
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
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "unicorn",
    ]
    # Model receipts hash maintained source files at runtime. Include those
    # small MIT sources as data, in addition to PyInstaller's executable code.
    for directory in ("aspex_manager", "emulator", "firmware", "tools", "catalog/tools"):
        for source in sorted((ROOT / directory).rglob("*")):
            if (
                source.is_file()
                and source.suffix in (".py", ".json", ".html")
                and not {"tests", "patches", "rtc-model", "usb-model", "__pycache__"}.intersection(
                    source.parts
                )
            ):
                arguments.extend(["--add-data", f"{source}:{source.parent.relative_to(ROOT)}"])
    # The restore observer hashes the AXF metadata validator as raw source.
    arguments.extend(["--add-data", f"{ROOT / 'runtime/tools/axf.py'}:runtime/tools"])
    arguments.append(str(entry))
    subprocess.run(arguments, cwd=ROOT, check=True)
    folder = work / "dist" / "AspexManager"
    executable = folder / ("AspexManager.exe" if target_os == "windows" else "AspexManager")
    result = smoke(executable)
    versions = copy_licenses(folder / "licenses")
    readme = (
        f"Aspex Manager {VERSION}\n\n"
        "Extract the entire folder, then open AspexManager.exe (Windows) or AspexManager (Linux).\n"
        "Keep the _internal folder beside the executable. A local browser window opens.\n"
        "Use Close Manager in that window to end the application.\n\n"
        "Python and host dependencies are included. No ARM compiler is required.\n"
        "Physical native deployment remains unaccepted; the original USB read/backup flow is separate.\n"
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
        "includes_firmware": False,
        "includes_arm_toolchain": False,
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
