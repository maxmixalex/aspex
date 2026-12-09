#!/usr/bin/env python3
"""Build optional application-side ARM archives without a Runtime dependency."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.json_data import list_value, str_value

ROOT = Path(__file__).resolve().parents[1]
LIBRARIES = {
    "unicode": ("sdk/src/unicode.c",),
    "softgfx": ("sdk/src/ax_softgfx.c", "sdk/src/ax_font.c"),
    "mathui": (
        "sdk/src/ax_mathui.c",
        "sdk/src/ax_mathdoc.c",
        "sdk/src/ax_mathedit.c",
        "sdk/src/ax_mathlayout.c",
    ),
    "uikit": ("sdk/src/ax_ui.c",),
    "sync": ("sdk/src/ax_sync.c",),
    "paged": ("sdk/src/paged.c", "sdk/src/paged_api.c"),
    "overlay": ("sdk/src/ax_overlay.c",),
    "objects": ("sdk/src/ax_object_reader.c",),
}
HEADERS = {
    "unicode": ("sdk/include/aspex_unicode.h", "services/include/aspex.h"),
    "softgfx": ("sdk/include/ax_softgfx.h",),
    "mathui": ("sdk/include/ax_mathui.h", "sdk/include/ax_mathdoc.h", "sdk/include/ax_mathedit.h"),
    "uikit": (
        "sdk/include/ax_ui.h",
        "sdk/include/aspex_lcd.h",
        "sdk/include/aspex_text.h",
        "sdk/include/aspex_text_service.h",
        "sdk/include/aspex_services.h",
        "sdk/include/aspex_system_information_service.h",
        "services/include/aspex.h",
    ),
    "sync": (
        "sdk/include/ax_sync.h",
        "sdk/include/aspex_threads.h",
        "sdk/include/aspex_services.h",
        "services/include/aspex.h",
    ),
    "paged": (
        "sdk/include/aspex_paged.h",
        "sdk/include/aspex_services.h",
        "sdk/include/aspex_transient_service.h",
        "services/include/aspex.h",
    ),
    "overlay": (
        "sdk/include/ax_overlay.h",
        "sdk/include/aspex_executable_memory_service.h",
        "sdk/include/aspex_services.h",
        "services/include/aspex.h",
    ),
    "objects": (
        "sdk/include/ax_object_reader.h",
        "sdk/include/aspex_object_encoding.h",
        "sdk/include/aspex_objects.h",
        "sdk/include/aspex_services.h",
        "services/include/aspex.h",
    ),
}
FLAGS = (
    "-mcpu=arm926ej-s",
    "-marm",
    "-mfloat-abi=soft",
    "-Os",
    "-g0",
    "-std=c11",
    "-ffreestanding",
    "-fno-builtin",
    "-fno-common",
    "-fno-unwind-tables",
    "-fno-asynchronous-unwind-tables",
    "-fno-stack-protector",
    "-ffunction-sections",
    "-fdata-sections",
    "-fno-pic",
    "-fno-pie",
    "-fno-ident",
    "-fstack-usage",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-Iservices/include",
    "-Isdk/include",
)


def requested(value: object) -> list[str]:
    names = [str_value(item, "SDK library") for item in list_value(value, "sdk_libraries")]
    if len(set(names)) != len(names) or any(name not in LIBRARIES for name in names):
        raise ValueError("sdk_libraries must name distinct supported optional libraries")
    return names


def source_files(names: Sequence[str]) -> set[str]:
    return {"sdk/build_libraries.py"} | {
        path for name in requested(list(names)) for path in (*LIBRARIES[name], *HEADERS[name])
    }


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(
    output: Path,
    names: Sequence[str],
    *,
    prefix: str = "arm-none-eabi-",
    newlib_include: Path | None = None,
    context_flags: Sequence[str] = (),
) -> dict[str, object]:
    names = requested(list(names))
    if not names:
        raise ValueError("Select at least one optional SDK library")
    compiler = shutil.which(prefix + "gcc")
    archiver = shutil.which(prefix + "ar")
    if not compiler or not archiver:
        raise ValueError("The pinned ARM GCC and archiver are required")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    sources = {name: digest(ROOT / name) for name in sorted(source_files(names))}
    commands: list[list[str]] = []
    archives: dict[str, object] = {}
    report: dict[str, object] = {
        "schema": "aspex.sdk.optional-libraries.v1",
        "status": "building",
        "target": "arm926ej-s-arm-soft",
        "source_sha256": sources,
        "commands": commands,
        "libraries": archives,
        "runtime_linked": False,
        "original_os_execution": False,
        "physical_device_acceptance": False,
        "context_flags": list(context_flags),
    }
    environment = dict(os.environ, LC_ALL="C", SOURCE_DATE_EPOCH="1796428800")
    include = newlib_include or Path(compiler).resolve().parents[1] / "include/newlib"

    def save() -> None:
        (output / "build.json").write_text(json.dumps(report, indent=2) + "\n")

    save()
    try:
        with (output / "build.log").open("w") as log:

            def run(command: Sequence[str | Path]) -> str:
                argv = [str(part) for part in command]
                commands.append(argv)
                log.write("$ " + repr(argv) + "\n")
                log.flush()
                result = subprocess.run(
                    argv,
                    cwd=ROOT,
                    env=environment,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
                log.write(result.stdout)
                log.flush()
                if result.returncode:
                    raise RuntimeError(f"Optional library command exited {result.returncode}")
                return result.stdout

            report["compiler"] = run([compiler, "--version"]).splitlines()[0]
            for name in names:
                objects = []
                for index, source in enumerate(LIBRARIES[name]):
                    obj = output / f"{name}-{index}.o"
                    run(
                        [
                            compiler,
                            *FLAGS,
                            *context_flags,
                            *(["-isystem", str(include)] if include.is_dir() else []),
                            "-c",
                            source,
                            "-o",
                            obj,
                        ]
                    )
                    objects.append(obj)
                archive = output / f"libaspex_{name}.a"
                # Rebuild from only the current members. Updating an old ar
                # archive in place can retain removed source files.
                with tempfile.TemporaryDirectory(prefix="archive-", dir=output) as temporary:
                    staged = Path(temporary) / archive.name
                    run([archiver, "rcsD", staged, *objects])
                    staged.replace(archive)
                archives[name] = {
                    "archive": archive.name,
                    "bytes": archive.stat().st_size,
                    "sha256": digest(archive),
                    "source_files": list(LIBRARIES[name]),
                    "objects": {obj.name: digest(obj) for obj in objects},
                }
        if sources != {name: digest(ROOT / name) for name in sources}:
            raise ValueError("Optional library sources changed during the build")
        report["status"] = "built"
        save()
        return report
    except Exception as error:
        report.update(status="failed", error=repr(error))
        save()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--library", action="append", choices=sorted(LIBRARIES))
    parser.add_argument("--toolchain-prefix", default=os.getenv("CROSS_COMPILE", "arm-none-eabi-"))
    parser.add_argument("--newlib-include", type=Path)
    args = parser.parse_args()
    report = build(
        args.out,
        args.library or sorted(LIBRARIES),
        prefix=args.toolchain_prefix,
        newlib_include=args.newlib_include,
    )
    print(json.dumps({name: report[name] for name in ("status", "target", "libraries")}))


if __name__ == "__main__":
    main()
