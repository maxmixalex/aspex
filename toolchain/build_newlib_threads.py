#!/usr/bin/env python3
"""Build one pinned ARM newlib with dynamic reentrancy and mandatory SDK locks."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.json_data import int_value, list_value, load_object, str_value

HERE = Path(__file__).resolve().parent


def sha(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def verify_archive(path: Path, manifest: dict[str, object]) -> None:
    if path.stat().st_size != int_value(manifest["bytes"]) or sha(path) != manifest["sha256"]:
        raise ValueError("Newlib source does not match the pinned upstream release")


def audit_symbols(text: str, *, math: bool = False) -> dict[str, object]:
    dynamic, lock_calls = 0, 0
    impure = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 3:
            continue
        kind, name = fields[-2:]
        if name == "__getreent":
            if kind != "U":
                raise ValueError("A default __getreent implementation survived")
            dynamic += 1
        if name.startswith("__retarget_lock_"):
            if kind != "U":
                raise ValueError("A no-op lock implementation survived")
            lock_calls += 1
        if name == "_impure_ptr" and kind == "U":
            member = line.split(":")[-2]
            if math or member != "libc_a-reent.o":
                raise ValueError(
                    "A non-dynamic libc object still selects the shared reent: " + member
                )
            impure.append(member)
    if (math and (dynamic < 1 or impure)) or (
        not math and (dynamic < 100 or lock_calls < 20 or impure != ["libc_a-reent.o"])
    ):
        raise ValueError("The rebuilt archive is not the reviewed dynamic/locking profile")
    return {
        "getreent_references": dynamic,
        "retarget_lock_references": lock_calls,
        "intentional_impure_ptr_references": impure,
        "default_context_and_lock_fallbacks_removed": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--download", action="store_true")
    parser.add_argument(
        "--toolchain-prefix", default=os.environ.get("CROSS_COMPILE", "arm-none-eabi-")
    )
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    if not 1 <= args.jobs <= 8:
        raise ValueError("Use between one and eight build jobs")
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("Use an empty output directory; existing builds are never overwritten")
    compiler = shutil.which(args.toolchain_prefix + "gcc")
    archiver = shutil.which(args.toolchain_prefix + "ar")
    nm = shutil.which(args.toolchain_prefix + "nm")
    if not compiler or not archiver or not nm:
        raise ValueError("Install the pinned ARM GCC and binutils first")
    manifest_path = HERE / "newlib-threads.json"
    manifest = load_object(manifest_path)
    commands: list[list[str]] = []
    receipt: dict[str, object] = {
        "schema": "aspex.newlib-threads.v1",
        "status": "building",
        "target": "arm926ej-s-arm-soft",
        "source": manifest,
        "builder_sha256": sha(Path(__file__)),
        "manifest_sha256": sha(manifest_path),
        "commands": commands,
        "application_flags": ["-D__DYNAMIC_REENT__", "-DASPEX_NEWLIB_THREADS=1"],
        "compiler": compiler,
        "compiler_sha256": sha(Path(compiler)),
        "original_os_execution": False,
        "physical_device_acceptance": False,
    }
    environment = dict(os.environ, LC_ALL="C", SOURCE_DATE_EPOCH="1735603200")
    environment["PATH"] = str(Path(compiler).parent) + os.pathsep + environment["PATH"]

    def save() -> None:
        (output / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")

    save()
    try:
        with (output / "build.log").open("w") as log:

            def run(command: list[str], cwd: Path) -> str:
                commands.append(command)
                log.write("$ " + repr(command) + "\n")
                log.flush()
                process = subprocess.run(
                    command,
                    cwd=cwd,
                    env=environment,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    check=False,
                )
                log.write(process.stdout)
                log.flush()
                if process.returncode:
                    raise RuntimeError("Newlib build failed; see build.log")
                return process.stdout

            version = run([compiler, "-dumpfullversion"], output).strip()
            if version != manifest["compiler_version"]:
                raise ValueError("The optional profile requires the pinned GCC version")
            receipt["compiler_version"] = version
            with tempfile.TemporaryDirectory(prefix="newlib-work-", dir=output) as temporary:
                work = Path(temporary)
                archive = args.archive.resolve() if args.archive else work / "source.tar.gz"
                if not archive.is_file():
                    if not args.download:
                        raise ValueError("Supply the verified source archive or --download")
                    url = str_value(manifest["url"])
                    with urllib.request.urlopen(url, timeout=60) as response:
                        data = response.read(int_value(manifest["bytes"]) + 1)
                    archive.write_bytes(data)
                verify_archive(archive, manifest)
                with tarfile.open(archive) as package:
                    package.extractall(work, filter="data")
                source = work / ("newlib-" + str_value(manifest["version"]))
                build = work / "build"
                build.mkdir()
                prefix = work / "installed"
                flags = (
                    "-Os -g0 -mcpu=arm926ej-s -marm -mfloat-abi=soft "
                    "-ffunction-sections -fdata-sections -fno-unwind-tables "
                    "-fno-asynchronous-unwind-tables -fno-stack-protector -D__DYNAMIC_REENT__ "
                    f"-ffile-prefix-map={source}=newlib -ffile-prefix-map={build}=build"
                )
                environment["CFLAGS_FOR_TARGET"] = flags
                receipt["target_cflags"] = flags
                configure = [
                    str(source / "configure"),
                    "--target=arm-none-eabi",
                    "--disable-multilib",
                    "--disable-newlib-supplied-syscalls",
                    "--disable-libgloss",
                    "--enable-newlib-retargetable-locking",
                    "--disable-newlib-reent-small",
                    "--disable-newlib-reent-thread-local",
                    "--enable-newlib-global-stdio-streams",
                    "--enable-newlib-io-long-long",
                    "--disable-newlib-mb",
                    "--disable-nls",
                    "--prefix=" + str(prefix),
                ]
                run(configure, build)
                run(["make", "-j" + str(args.jobs), "all-target-newlib"], build)
                run(["make", "install-target-newlib"], build)
                installed = prefix / "arm-none-eabi"
                shutil.copytree(installed / "include", output / "include")
                (output / "lib").mkdir()
                for name in ("libc.a", "libm.a"):
                    shutil.copyfile(installed / "lib" / name, output / "lib" / name)
                library = output / "lib/libc.a"
                removed = [
                    str_value(item) for item in list_value(manifest["removed_fallback_objects"])
                ]
                members = run([archiver, "t", str(library)], output).splitlines()
                if not set(removed).issubset(members):
                    raise ValueError("The expected default fallback objects are absent")
                run([archiver, "d", str(library), *removed], output)
                run([archiver, "sD", str(library)], output)
                receipt["symbol_audit"] = {
                    **audit_symbols(run([nm, "-A", str(library)], output)),
                    "libm": audit_symbols(
                        run([nm, "-A", str(output / "lib/libm.a")], output), math=True
                    ),
                }
                headers = (output / "include/newlib.h").read_text()
                if "#define _RETARGETABLE_LOCKING 1" not in headers:
                    raise ValueError("Generated headers disabled retargetable locks")
                shutil.copyfile(source / "COPYING.NEWLIB", output / "COPYING.NEWLIB")
            receipt["archives"] = {
                name: {
                    "sha256": sha(output / "lib" / name),
                    "bytes": (output / "lib" / name).stat().st_size,
                }
                for name in ("libc.a", "libm.a")
            }
            receipt["headers_sha256"] = {
                str(path.relative_to(output / "include")): sha(path)
                for path in sorted((output / "include").rglob("*"))
                if path.is_file()
            }
            receipt["status"] = "built"
            save()
    except Exception as error:
        receipt.update(status="failed", error=repr(error))
        save()
        raise
    print(json.dumps({"status": "built", "receipt": str(output / "receipt.json")}))


if __name__ == "__main__":
    main()
