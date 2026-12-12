"""Prepare the pinned Debian Linux USB/IP test host without host-library copying."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import lzma
import os
import re
import shutil
import stat
import subprocess
import urllib.request
from pathlib import Path
from urllib.parse import quote

from tools.json_data import list_value, load_object, object_value, str_value

LOCK = Path(__file__).with_name("linux-host.lock.json")


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def resolve_inside(root: Path, path: Path) -> Path:
    """Resolve package symlinks relative to its sysroot, including absolute links."""
    for _ in range(32):
        if not path.is_relative_to(root):
            raise ValueError("Package symlink escapes the sysroot")
        if not path.is_symlink():
            return path
        target = path.readlink()
        path = root / str(target).lstrip("/") if target.is_absolute() else path.parent / target
        path = Path(os.path.normpath(path))
    raise ValueError("Cyclic package symlink")


def libraries(root: Path, program: Path) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    pending = [program]
    inspected: set[Path] = set()
    while pending:
        path = resolve_inside(root, pending.pop())
        if path in inspected:
            continue
        inspected.add(path)
        dynamic = subprocess.check_output(["readelf", "-d", str(path)], text=True)
        for name in re.findall(r"Shared library: \[([^]]+)\]", dynamic):
            target = "lib/x86_64-linux-gnu/" + name
            if target in result:
                continue
            candidates = [root / "usr/lib/x86_64-linux-gnu" / name, root / target]
            source = next((item for item in candidates if item.exists() or item.is_symlink()), None)
            if source is None:
                raise RuntimeError("A pinned guest dependency is missing: " + name)
            source = resolve_inside(root, source)
            result[target] = source.read_bytes()
            pending.append(source)
        headers = subprocess.check_output(["readelf", "-l", str(path)], text=True)
        for interpreter in re.findall(r"Requesting program interpreter: ([^]]+)\]", headers):
            target = interpreter.lstrip("/")
            if target not in result:
                candidate = root / target
                if not candidate.exists() and not candidate.is_symlink():
                    candidate = root / "usr" / target
                source = resolve_inside(root, candidate)
                result[target] = source.read_bytes()
                pending.append(source)
    return result


def initramfs(root: Path, out: Path, kernel: str, requested: list[str]) -> dict[str, object]:
    module_paths = {
        path.name.removesuffix(".ko.xz").replace("-", "_"): path
        for path in (root / "usr/lib/modules" / kernel).rglob("*.ko.xz")
    }
    files: dict[str, tuple[int, bytes]] = {}
    order: list[str] = []

    def module(name: str) -> None:
        name = name.replace("-", "_")
        if name in order:
            return
        data = lzma.decompress(module_paths[name].read_bytes())
        match = re.search(rb"\0depends=([^\0]*)", data)
        if match and match[1]:
            for dependency in match[1].decode().split(","):
                module(dependency)
        order.append(name)
        files["modules/" + name + ".ko"] = (stat.S_IFREG | 0o644, data)

    for name in requested:
        module(name)
    files["bin/busybox"] = (stat.S_IFREG | 0o755, (root / "usr/bin/busybox").read_bytes())
    files["bin/sh"] = (stat.S_IFLNK | 0o777, b"busybox")
    for program in ("usr/sbin/usbip", "usr/bin/eject", "usr/sbin/fsck.fat"):
        path = resolve_inside(root, root / program)
        files[program] = (stat.S_IFREG | 0o755, path.read_bytes())
        for target, data in libraries(root, path).items():
            files[target] = (stat.S_IFREG | 0o755, data)
    script = """#!/bin/sh
/bin/busybox --install -s /bin
mount -t devtmpfs devtmpfs /dev
mount -t proc proc /proc
mount -t sysfs sysfs /sys
mount -t tmpfs tmpfs /run
mkdir -p /mnt/exchange
"""
    script += "".join(f"insmod /modules/{name}.ko || echo MODULE_FAILED_{name}\n" for name in order)
    script += """ifconfig lo up
ifconfig eth0 10.0.2.15 netmask 255.255.255.0 up
route add default gw 10.0.2.2
echo ASPEX_LINUX_HOST_READY
exec setsid sh -c 'exec sh </dev/ttyS0 >/dev/ttyS0 2>&1'
"""
    files["init"] = (stat.S_IFREG | 0o755, script.encode())
    files["etc/passwd"] = (stat.S_IFREG | 0o644, b"root:x:0:0:root:/root:/bin/sh\n")
    for name in list(files):
        for parent in Path(name).parents:
            if str(parent) != ".":
                files.setdefault(str(parent), (stat.S_IFDIR | 0o755, b""))
    for name in ("dev", "proc", "sys", "run", "tmp", "root", "mnt"):
        files[name] = (stat.S_IFDIR | 0o755, b"")
    files["dev/console"] = (stat.S_IFCHR | 0o600, b"")
    archive = bytearray()
    for inode, (name, (mode, data)) in enumerate(sorted(files.items()), 1):
        encoded = name.encode() + b"\0"
        numbers = [
            inode,
            mode,
            0,
            0,
            2 if stat.S_ISDIR(mode) else 1,
            0,
            len(data),
            0,
            0,
            5 if name == "dev/console" else 0,
            1 if name == "dev/console" else 0,
            len(encoded),
            0,
        ]
        archive.extend(
            b"070701" + "".join(f"{number:08x}" for number in numbers).encode() + encoded
        )
        archive.extend(b"\0" * (-len(archive) % 4))
        archive.extend(data)
        archive.extend(b"\0" * (-len(archive) % 4))
    name_bytes = b"TRAILER!!!\0"
    numbers = [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(name_bytes), 0]
    archive.extend(b"070701" + "".join(f"{number:08x}" for number in numbers).encode() + name_bytes)
    archive.extend(b"\0" * (-len(archive) % 4))
    image_path = out / "host-initramfs.cpio.gz"
    image_path.write_bytes(gzip.compress(archive, mtime=0))
    return {
        "kernel": kernel,
        "modules": order,
        "files": {name: hashlib.sha256(data).hexdigest() for name, (_, data) in files.items()},
        "sha256": digest(image_path),
        "host_libraries_copied": False,
    }


def prepare(out: Path, caches: list[Path]) -> None:
    lock = load_object(LOCK)
    if lock.get("schema") != "aspex.linux-usb-host-inputs.v1":
        raise ValueError("Unsupported Linux host input lock")
    out.mkdir(parents=True, exist_ok=False)
    archives, root = out / "packages", out / "sysroot"
    archives.mkdir()
    root.mkdir()
    origin = str_value(lock["origin"])
    package_records = object_value(lock["packages"])
    license_records: list[dict[str, object]] = []
    for package, value in package_records.items():
        record = object_value(value)
        filename = str_value(record["Filename"])
        wanted = str_value(record["SHA256"])
        size = int(str_value(record["Size"]))
        name = Path(filename).name
        source = next(
            (cache / name for cache in caches if (cache / name).is_file()), archives / name
        )
        if not source.is_file() or source.stat().st_size != size or digest(source) != wanted:
            source = archives / name
            with urllib.request.urlopen(origin + filename, timeout=60) as response:
                with source.open("xb") as target:
                    shutil.copyfileobj(response, target)
        if source.stat().st_size != size or digest(source) != wanted:
            raise RuntimeError("Pinned package identity mismatch: " + name)
        subprocess.run(["dpkg-deb", "--extract", str(source), str(root)], check=True)
        source_field = str_value(record.get("Source", package))
        source_name = source_field.split(" ", 1)[0]
        version_match = re.search(r"\(([^)]+)\)", source_field)
        version = version_match[1] if version_match else str_value(record["Version"])
        license_records.append(
            {
                "package": package,
                "version": record["Version"],
                "archive_sha256": wanted,
                "binary_url": origin + filename,
                "source_package": source_field,
                "built_using": record.get("Built-Using", ""),
                "source_url": f"https://sources.debian.org/src/{source_name}/{quote(version, safe='')}/",
                "copyright_path": f"sysroot/usr/share/doc/{package}/copyright",
            }
        )
        print(json.dumps({"verified_package": package, "version": record["Version"]}), flush=True)
    finish(out, lock, license_records)


def finish(out: Path, lock: dict[str, object], license_records: list[dict[str, object]]) -> None:
    root = out / "sysroot"
    kernel = str_value(lock["kernel"])
    requested = [str_value(value) for value in list_value(lock["modules"])]
    report = initramfs(root, out, kernel, requested)
    (out / "initramfs.json").write_text(json.dumps(report, indent=2) + "\n")
    # Selected modules are now hashed inside the initramfs. Release this
    # invocation's reproducible extraction cache before checking the host.
    shutil.rmtree(root / "usr/lib/modules")
    for unused in (
        "qemu-system-i386",
        "qemu-system-x86_64-microvm",
        "qemu-pr-helper",
        "qemu-vmsr-helper",
    ):
        (root / "usr/bin" / unused).unlink(missing_ok=True)
    libdir = root / "usr/lib/x86_64-linux-gnu"
    loader = libdir / "ld-linux-x86-64.so.2"
    qemu = root / "usr/bin/qemu-system-x86_64"
    resolved = subprocess.check_output(
        [str(loader), "--library-path", str(libdir), "--list", str(qemu)], text=True
    )
    for line in resolved.splitlines():
        match = re.search(r"=> (/[^ ]+)", line)
        if match and not Path(match[1]).is_relative_to(root):
            raise RuntimeError("QEMU resolved an unpinned host library: " + line)
    (out / "qemu-loader-dependencies.txt").write_text(resolved)
    (out / "licenses.json").write_text(json.dumps(license_records, indent=2) + "\n")
    shutil.copy2(LOCK, out / LOCK.name)
    report["lock_sha256"] = digest(LOCK)
    runtime_files = {
        str(path.relative_to(out)): {"bytes": path.stat().st_size, "sha256": digest(path)}
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }
    runtime_files["host-initramfs.cpio.gz"] = {
        "bytes": (out / "host-initramfs.cpio.gz").stat().st_size,
        "sha256": digest(out / "host-initramfs.cpio.gz"),
    }
    report["runtime_files"] = runtime_files
    (out / "input-receipt.json").write_text(json.dumps(report, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cache", type=Path, action="append", default=[])
    args = parser.parse_args()
    prepare(args.out.resolve(), [cache.resolve() for cache in args.cache])


if __name__ == "__main__":
    main()
