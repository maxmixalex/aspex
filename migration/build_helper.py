"""Build archive diagnostics or controlled original-filesystem migration AXFs."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from runtime.tools.axf import pack_elf

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [ROOT / "migration/src/stock19148.c", ROOT / "migration/src/values.c"]
V2_SOURCES = [
    ROOT / "migration/src/archive_stock19148.c",
    ROOT / "migration/src/archive_v2.c",
    ROOT / "bootstrap/src/sha256.c",
    ROOT / "sdk/src/ax_ui.c",
    ROOT / "integration/support.c",
]
UI_SOURCES = [
    ROOT / "migration/src/archive_usb_ui.c",
    ROOT / "services/src/text19148.c",
    ROOT / "services/src/text19148_call.c",
    ROOT / "sdk/src/unicode.c",
]
BINDING_SOURCES = [
    ROOT / "migration/src/archive_binding.c",
    ROOT / "migration/src/archive_binding_native.c",
    ROOT / "migration/src/archive_fs_owner.c",
    ROOT / "migration/src/archive_fs_owner_native.c",
]
TREE_SOURCES = [
    ROOT / "migration/src/archive_tree.c",
    ROOT / "migration/src/archive_directory.c",
    ROOT / "migration/src/archive_directory_native.c",
    ROOT / "migration/src/archive_cache_read.c",
    ROOT / "migration/src/archive_cache_read_native.c",
    ROOT / "migration/src/archive_empty.c",
]
MODES = (
    "legacy",
    "uninstall",
    "archive",
    "archive-v2",
    "archive-v2-ui",
    "archive-v3",
    "archive-v4",
)
DEPENDENCIES = [
    ROOT / relative
    for relative in (
        "apps/app.ld",
        "bootstrap/include/aspex_boot.h",
        "migration/include/ax_migration.h",
        "migration/include/ax_msc_archive.h",
        "migration/include/ax_uninstall.h",
        "runtime/include/ax_diagnostic.h",
        "services/include/aspex.h",
        "services/include/stock_profile.h",
        "services/include/stock19148_profile.h",
        "services/include/stock17818_profile.h",
        "services/include/stock_assembly_profile.h",
        "sdk/include/aspex_text.h",
    )
]


def mode_sources(mode: str) -> list[Path]:
    if mode not in MODES:
        raise ValueError("Unknown migration mode")
    if mode in ("archive-v2-ui", "archive-v3", "archive-v4"):
        return (
            V2_SOURCES
            + UI_SOURCES
            + (BINDING_SOURCES if mode in ("archive-v3", "archive-v4") else [])
            + (TREE_SOURCES if mode == "archive-v4" else [])
        )
    return V2_SOURCES if mode == "archive-v2" else SOURCES[:1] if mode == "archive" else SOURCES


def mode_dependencies(mode: str) -> list[Path]:
    return (
        DEPENDENCIES
        + (
            [
                ROOT / relative
                for relative in (
                    "migration/include/ax_archive_v2.h",
                    "bootstrap/include/ax_sha256.h",
                    "sdk/include/ax_ui.h",
                    "sdk/include/aspex_display.h",
                    "sdk/include/aspex_lcd.h",
                    "sdk/include/aspex_services.h",
                    "sdk/include/aspex_text_service.h",
                    "sdk/include/aspex_system_information_service.h",
                )
            ]
            if mode in ("archive-v2", "archive-v2-ui", "archive-v3", "archive-v4")
            else []
        )
        + (
            [
                ROOT / relative
                for relative in (
                    "migration/include/ax_archive_usb_ui.h",
                    "runtime/include/ax_storage_view.h",
                    "services/include/text19148.h",
                    "services/include/text_services.h",
                    "services/include/stock19148_profile.h",
                    "services/include/lcd19148.h",
                    "services/include/ax_decimal.h",
                    "sdk/include/aspex_unicode.h",
                )
            ]
            if mode in ("archive-v2-ui", "archive-v3", "archive-v4")
            else []
        )
        + (
            [
                ROOT / "migration/include/ax_archive_binding.h",
                ROOT / "migration/include/ax_archive_tree.h",
                ROOT / "migration/include/ax_archive_directory.h",
                ROOT / "migration/include/ax_archive_empty_proof.h",
                ROOT / "migration/include/ax_archive_fs_owner.h",
                ROOT / "migration/include/ax_archive_fs_owner_native.h",
            ]
            if mode in ("archive-v3", "archive-v4")
            else []
        )
        + (
            [
                ROOT / relative
                for relative in (
                    "migration/src/archive_tree_producer.h",
                    "migration/src/archive_tree_empty_producer.h",
                    "migration/include/ax_archive_directory_native.h",
                    "migration/include/ax_archive_cache_read.h",
                    "migration/include/ax_archive_cache_read_native.h",
                    "migration/include/ax_archive_cache17818.h",
                    "migration/include/ax_archive_empty.h",
                )
            ]
            if mode == "archive-v4"
            else []
        )
    )


def compile_command(
    output: Path,
    mode: str,
    compiler: str,
    revision: int = 19148,
    *,
    model_only_native: bool = False,
) -> list[str]:
    """Return the exact standalone helper command, also used by static checks."""
    if model_only_native and (revision != 17818 or mode not in ("archive", "archive-v4")):
        raise ValueError(
            "Ordinary model helper admission is confined to Rev17818 read-only archive helpers"
        )
    if mode not in MODES:
        raise ValueError("Unknown migration mode")
    if revision not in (19148, 17818):
        raise ValueError("Unsupported original firmware revision")
    return [
        compiler,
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
        "-Wall",
        "-Wextra",
        "-Werror",
        f"-DASPEX_STOCK_REVISION={revision}",
        *(
            ["-DASPEX_STOCK_MODEL_NATIVE=1", "-DASPEX_STOCK_MODEL_ROLE=3"]
            if model_only_native
            else []
        ),
        "-Imigration/include",
        "-Ibootstrap/include",
        "-Iruntime/include",
        "-Iservices/include",
        "-Isdk/include",
        "-DAX_UNINSTALL_LEGACY_ONLY=" + str(int(mode == "legacy")),
        "-DAX_UNINSTALL_ARCHIVE_ONLY=" + str(int(mode in ("archive", "archive-v4"))),
        "-DAX_ARCHIVE_CACHED_USB="
        + str(int(mode in ("archive-v2-ui", "archive-v3", "archive-v4"))),
        "-DAX_ARCHIVE_HANDLE_BINDING=" + str(int(mode in ("archive-v3", "archive-v4"))),
        "-DAX_ARCHIVE_TREE=" + str(int(mode == "archive-v4")),
        *map(str, mode_sources(mode)),
        *(["-lgcc"] if mode == "archive-v4" else []),
        "-nostdlib",
        *(
            ["-Wl,--gc-sections"]
            if mode in ("archive-v2", "archive-v2-ui", "archive-v3", "archive-v4")
            else []
        ),
        "-Wl,--emit-relocs,--build-id=none,--no-undefined,--fatal-warnings,-z,max-page-size=4",
        "-Wl,-T," + str(ROOT / "apps/app.ld"),
        "-o",
        str(output),
    ]


def build_helper(
    output: Path,
    mode: str,
    compiler: str | None = None,
    *,
    revision: int = 19148,
    model_only_native: bool = False,
) -> dict[str, object]:
    if model_only_native and (revision != 17818 or mode not in ("archive", "archive-v4")):
        raise ValueError(
            "Ordinary model helper admission is confined to Rev17818 read-only archive helpers"
        )
    if mode not in MODES:
        raise ValueError("Unknown migration mode")
    if revision not in (19148, 17818):
        raise ValueError("Unsupported original firmware revision")
    cc = compiler or shutil.which("arm-none-eabi-gcc")
    if not cc:
        raise FileNotFoundError("Install or explicitly select the ARM GCC toolchain")
    output.mkdir(parents=True, exist_ok=False)
    name = {
        "legacy": "aspex-upgrade-preparation",
        "uninstall": "aspex-uninstall",
        "archive": "aspex-original-archive",
        "archive-v2": "aspex-original-archive-v2",
        "archive-v2-ui": "aspex-original-archive-v2-ui",
        "archive-v3": "aspex-original-archive-v3",
        "archive-v4": "aspex-original-archive-v4",
    }[mode]
    elf, axf = output / (name + ".elf"), output / (name + ".axf")
    command = compile_command(elf, mode, cc, revision, model_only_native=model_only_native)
    result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, check=False)
    (output / "compile.log").write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError(result.stderr)
    package = pack_elf(
        elf,
        axf,
        {
            "abi": 0x10004,
            "min_core": 0x10007
            if mode in ("archive-v2", "archive-v2-ui", "archive-v3", "archive-v4")
            else 0x10004,
            "app_id": 0x41584447 if mode.startswith("archive") else 0x4158554E,
            "app_version": 0x30004
            if mode == "archive-v4"
            else 0x30003
            if mode == "archive-v3"
            else 0x30002
            if mode == "archive-v2-ui"
            else 0x30001
            if mode == "archive-v2"
            else 0x30000,
            "name": {
                "legacy": "AXPREP",
                "uninstall": "AXREMOVE",
                "archive": "AXARCHIVE",
                "archive-v2": "AXARCHIVE2",
                "archive-v2-ui": "AXARCHIVE2",
                "archive-v3": "AXARCHIVE3",
                "archive-v4": "AXARCHIVE4",
            }[mode],
            "display_name": {
                "legacy": "Prepare Aspex 3 upgrade",
                "uninstall": "Aspex removal preparation",
                "archive": "Archive original data",
                "archive-v2": "Back up original data",
                "archive-v2-ui": "Back up original data",
                "archive-v3": "Back up original data",
                "archive-v4": "Back up original files and directories",
            }[mode],
            "description": "Read-only original-filesystem export; no conversion or deletion."
            if mode.startswith("archive")
            else "Verified external backup required; stop without SAVE after migration.",
            "capabilities": 1058,
            "stack_bytes": 16384,
            "heap_bytes": 0,
            "entry_kind": "gui",
        },
        base_dir=ROOT,
    )
    with elf.open("rb") as stream:
        table = ELFFile(stream).get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("No helper symbol table")
        symbols = {symbol.name: int(symbol["st_value"]) for symbol in table.iter_symbols()}
    offsets = {
        name: symbols[name] for name in ("ax_uninstall_chunk", "ax_uninstall_directory_return")
    }
    report = {
        "schema": "aspex.native-migration-helper.v1",
        "mode": mode,
        "firmware_revision": revision,
        "features": [
            "archive-only-v4"
            if mode == "archive-v4"
            else "archive-only-v3"
            if mode == "archive-v3"
            else "archive-only-v2",
            "startup-diagnostic-v1",
            "fat-archive-sink-v4"
            if mode == "archive-v4"
            else "fat-archive-sink-v3"
            if mode == "archive-v3"
            else "fat-archive-sink-v2",
            "raw-directory-observations-v2",
        ]
        + (
            ["copied-font-usb-ui-v1"]
            if mode in ("archive-v2-ui", "archive-v3", "archive-v4")
            else []
        )
        + (
            ["checked-fs-owner-v1", "original-open-handle-binding-v1"]
            if mode in ("archive-v3", "archive-v4")
            else []
        )
        if mode in ("archive-v2", "archive-v2-ui", "archive-v3", "archive-v4")
        else ["archive-only-v1", "startup-diagnostic-v1", "fat-archive-sink-v1"]
        if mode == "archive"
        else ["aspex3-forces-archive-v1"]
        + (["canonical-platform-removal-v1"] if mode == "uninstall" else []),
        "physical_device_acceptance": False,
        "original_os_execution_in_this_build": False,
        "artifact": axf.name,
        "artifact_sha256": hashlib.sha256(axf.read_bytes()).hexdigest(),
        "elf_sha256": hashlib.sha256(elf.read_bytes()).hexdigest(),
        "offsets": offsets,
        "source_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in [*mode_sources(mode), *mode_dependencies(mode)]
        },
        "package": package,
    }
    if mode == "archive-v4":
        query = subprocess.run(
            [cc, "-mcpu=arm926ej-s", "-marm", "-mfloat-abi=soft", "-print-libgcc-file-name"],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=True,
        )
        support = Path(query.stdout.strip()).resolve(strict=True)
        report["runtime_support"] = {
            "path": str(support),
            "sha256": hashlib.sha256(support.read_bytes()).hexdigest(),
        }
    if model_only_native:
        report["native_admission"] = "ordinary-model-only"
        report["physical_device_admission"] = False
        report["commands"] = [command]
        report["builder_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    (output / "build.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
