#!/usr/bin/env python3
"""Run maintained C quality tasks using the actual ARM GCC build commands.

Clang only parses and analyzes these sources. The existing Makefile and build
scripts still produce every target binary and execute the C contract tests.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from finalizer.build_finalizer import loader_flags, package_header
from hardware.reader.check_protocol import compile_command as reader_compile_command
from hardware.reader.check_target import compile_command as reader_target_compile_command
from migration.build_helper import compile_command as helper_compile_command
from migration.check import compile_command as migration_compile_command
from migration.check import environment_compile_command, native_compile_command
from migration.check_archive_v2 import compile_command as archive_v2_compile_command
from migration.check_removal import compile_command as removal_compile_command
from migration.check_removal_owner import compile_command as removal_owner_compile_command
from migration.check_removal_purge import compile_command as removal_purge_compile_command
from runtime.tools.axf import parse as parse_application
from sdk.tests.check_overlay import compile_command as overlay_compile_command
from sdk.tests.check_paged import compile_command as paged_compile_command
from services.tests.check_hardware import compile_command as hardware_compile_command
from storage.check import compile_command as storage_compile_command
from tests.test_archive_binding import compile_command as archive_binding_compile_command
from tests.test_archive_binding import (
    shared_compile_command as archive_binding_shared_compile_command,
)
from tests.test_archive_binding_arm import compile_command as archive_binding_arm_compile_command
from tests.test_archive_cache_native_arm import (
    compile_command as archive_cache_native_compile_command,
)
from tests.test_archive_cache_read import compile_command as archive_cache_read_compile_command
from tests.test_archive_directory import compile_command as archive_directory_compile_command
from tests.test_archive_fs_owner import compile_command as archive_fs_owner_compile_command
from tests.test_archive_fs_owner_arm import compile_command as archive_fs_owner_arm_compile_command
from tests.test_archive_sink import archive_compile_command
from tests.test_archive_tree import compile_command as archive_tree_compile_command
from tests.test_archive_tree_producer import (
    compile_trial_command as archive_tree_producer_compile_command,
)
from tests.test_archive_ui_arm import compile_command as archive_ui_arm_compile_command
from tests.test_archive_usb_ui import archive_ui_compile_command
from tests.test_capsule_channel import compile_command as capsule_channel_compile_command
from tests.test_catalog_control import compile_command
from tests.test_diagnostic_apps import compile_command as diagnostic_compile_command
from tests.test_display_services_arm import build_command as display_arm_compile_command
from tests.test_finalizer_admission import compile_command as finalizer_admission_compile_command
from tests.test_finalizer_content import compile_command as fence_content_compile_command
from tests.test_finalizer_fence import compile_command as fence_compile_command
from tests.test_finalizer_file_probe import compile_command as fence_file_compile_command
from tests.test_finalizer_output import compile_command as finalizer_output_compile_command
from tests.test_finalizer_plan_native import compile_plan_command as finalizer_plan_compile_command
from tests.test_finalizer_probe import compile_command as fence_probe_compile_command
from tests.test_finalizer_recovery import compile_command as finalizer_recovery_compile_command
from tests.test_graphics_services import compile_command as graphics_compile_command
from tests.test_graphpad_objects import compile_command as graphpad_objects_compile_command
from tests.test_home_input import compile_command as home_input_compile_command
from tests.test_lcd_services_arm import build_command as lcd_arm_compile_command
from tests.test_maintenance_lease import compile_command as maintenance_lease_compile_command
from tests.test_module_resource import compile_command as module_resource_compile_command
from tests.test_msc_tree_native import compile_command as msc_tree_compile_command
from tests.test_msc_v3 import compile_command as archive_v3_compile_command
from tests.test_msc_v4 import compile_command as archive_v4_compile_command
from tests.test_objects import compile_command as objects_compile_command
from tests.test_objects_backing import compile_command as objects_backing_compile_command
from tests.test_platform import platform_compile_command
from tests.test_sdk_extensions import compile_command as extension_compile_command
from tests.test_sdk_object_reader import compile_command as object_reader_compile_command
from tests.test_sdk_object_reader_arm import build_command as object_reader_arm_compile_command
from tests.test_sdk_paged_runtime import compile_command as paged_runtime_compile_command
from tests.test_sdk_sync import compile_command as sync_compile_command
from tests.test_sdk_sync_arm import build_command as sync_arm_compile_command
from tests.test_sdk_unicode import compile_command as unicode_compile_command
from tests.test_shell import shell_compile_command
from tests.test_shell_localization import compile_command as localization_compile_command
from tests.test_shell_module import compile_command as shell_module_compile_command
from tests.test_shell_paging_arm import build_command as shell_paging_arm_compile_command
from tests.test_shell_settings import compile_command as settings_compile_command
from tests.test_stock_boot_quiet import compile_command as stock_boot_quiet_compile_command
from tests.test_stock_chain import compile_command as stock_chain_compile_command
from tests.test_stock_chain import compile_trial_command as stock_chain_trial_compile_command
from tests.test_stock_empty import compile_command as stock_empty_compile_command
from tests.test_stock_file_proof import compile_command as stock_file_proof_compile_command
from tests.test_stock_fs_borrow import compile_command as stock_fs_borrow_compile_command
from tests.test_stock_inventory import compile_command as stock_inventory_compile_command
from tests.test_stock_inventory_tree import compile_command as stock_inventory_tree_compile_command
from tests.test_stock_journal import compile_command as stock_journal_compile_command
from tests.test_stock_journal_native_arm import (
    compile_command as stock_journal_native_arm_compile_command,
)
from tests.test_stock_producer_fence import compile_command as stock_producer_compile_command
from tests.test_stock_producer_native_arm import (
    compile_command as stock_producer_arm_compile_command,
)
from tests.test_stock_purge import compile_command as stock_purge_compile_command
from tests.test_stock_tree import compile_command as stock_tree_compile_command
from tests.test_stock_tree_trial import compile_command as stock_tree_trial_compile_command
from tests.test_stock_tree_trial import (
    compile_object_commands as stock_tree_trial_object_commands,
)
from tests.test_stock_worker_continuity import (
    compile_command as stock_worker_continuity_compile_command,
)
from tests.test_stock_worker_lease import compile_command as stock_worker_lease_compile_command
from tests.test_system_services import compile_command as system_services_compile_command
from tests.test_text_services import compile_command as text_services_compile_command
from tests.test_text_services_arm import build_command as text_arm_compile_command
from tests.test_threads import compile_command as threads_compile_command
from tests.test_usb_transfer_ui import compile_command as usb_transfer_compile_command
from tools.axrt import parse as parse_module
from tools.json_data import list_value, load_object, object_value, str_value
from tools.render_shell_fixture import compile_command as shell_renderer_compile_command
from tools.versions import project_versions

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = (
    "apps",
    "bootstrap",
    "catalog",
    "finalizer",
    "hardware",
    "integration",
    "migration",
    "runtime",
    "sdk",
    "services",
    "storage",
)
# Kept for historical format/recovery analysis; none belongs to the 3.0 product
# link. They remain formatting targets. stock_catalog has a separate retained
# legacy ARM regression, not a normal application distribution path.
HISTORICAL_C_SOURCES = frozenset(
    ROOT / relative
    for relative in (
        "apps/src/files.c",
        "catalog/src/runtime_catalog.c",
        "catalog/src/stock_catalog.c",
        "catalog/src/shim_transfer.c",
    )
)
# These sources require official Windows SDK headers and the Windows ABI.
# The dedicated workflow builds/runs the SDK probe with x86 and x64 MSVC,
# then compares its layout and populated native fixtures with the C# decoder.
# Keep them in cpp-format; Linux/ARM compile commands cannot cover that ABI.
WINDOWS_C_SOURCES = frozenset(
    {
        ROOT / "hardware/reader/csharp-metadata-v2/abi-probe.c",
        ROOT / "hardware/reader/csharp-reader-v2/abi-features.c",
    }
)
# These sources are compiled with the separately rebuilt dynamic-newlib ABI.
# worker-tidy requires the successful ARM/host and independent-example receipts,
# checks their source identities, and covers this entire set in its own CI lane.
WORKER_C_SOURCES = frozenset(
    ROOT / relative
    for relative in (
        "sdk/src/newlib_threads.c",
        "sdk/src/newlib_workers_config.c",
        "sdk/src/c_worker_arena.c",
        "sdk/tests/c_worker_arena_test.c",
        "sdk/tests/newlib_workers_target.c",
        "sdk/examples/c-workers/main.c",
    )
)
RECEIPTS = (
    "bootstrap/build.json",
    "bootstrap-home/build.json",
    "runtime-build/build.json",
    "app-build/build-report.json",
    "loader-checks/build.json",
    "sdk-checks/verification.json",
    "reader-build/build.json",
    "reader-v2-checks/checks.json",
    "finalizer-build/build.json",
    "finalizer-transaction-core/build.json",
    "finalizer-stock-journal/build.json",
    "finalizer-stock-chain/build.json",
    "finalizer-stock-quiet-chain/build.json",
    "finalizer-stock-worker-chain/build.json",
    "finalizer-stock-continuity-chain/build.json",
    "finalizer-native/build.json",
    "finalizer-native-output/build.json",
    "finalizer-native-loader/build.json",
    "finalizer-journal-loader/candidate.json",
    "optional-sdk/build.json",
    "optional-example/build-report.json",
    "natural-math-example/build-report.json",
    "mathedit-arm/contract.json",
    "memory-benchmark/build-report.json",
    "graphics-arm/build.json",
    "runtime-experimental/build.json",
    "runtime-paired/build.json",
    "threads-example/build-report.json",
    "thread-progress-example/build-report.json",
    "sync-progress-example/build-report.json",
    "original-objects-example/build-report.json",
    "hardware-example/build-report.json",
    "home-input-example/build-report.json",
    "hardware-arm/contract.json",
    "packed-graphics-example/build-report.json",
    "softgfx-arm/contract.json",
    "overlay-pipeline/build.json",
    "overlay-pipeline/phases/analyze/analyze-build.json",
    "overlay-pipeline/phases/report/report-build.json",
    "paged-analysis/build.json",
    "paged-analysis/phases/import/import-build.json",
    "paged-analysis/phases/analyze/analyze-build.json",
)


class CompileEntry(TypedDict):
    directory: str
    file: str
    arguments: list[str]


def source_identity(root: Path = ROOT, *, output: Path | None = None) -> dict[str, str]:
    """Hash maintained native sources, headers, build scripts and locked inputs."""
    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    )
    suffixes = {
        ".c",
        ".h",
        ".cc",
        ".cpp",
        ".cxx",
        ".hpp",
        ".hxx",
        ".s",
        ".inc",
        ".ld",
        ".py",
        ".json",
        ".toml",
        ".cfg",
        ".yaml",
        ".yml",
        ".cs",
        ".csproj",
        ".ps1",
        ".cmd",
        ".manifest",
        ".config",
    }
    names = {"Makefile", "poetry.lock", ".clang-format", ".clang-tidy"}
    paths = {Path(os.fsdecode(name)) for name in listed.stdout.split(b"\0") if name}
    return {
        str(path): hashlib.sha256((root / path).read_bytes()).hexdigest()
        for path in sorted(paths)
        if (path.suffix.lower() in suffixes or path.name in names)
        and path.parts[0] != "docs"
        and (root / path).is_file()
        and (output is None or not (root / path).resolve().is_relative_to(output.resolve()))
    }


@contextmanager
def source_guard(output: Path, root: Path = ROOT) -> Iterator[None]:
    before = source_identity(root, output=output)
    try:
        yield
    finally:
        after = source_identity(root, output=output)
        changed = sorted(
            path for path in before.keys() | after.keys() if before.get(path) != after.get(path)
        )
        output.mkdir(parents=True, exist_ok=True)
        (output / "source-identity.json").write_text(
            json.dumps(
                {
                    "schema": "aspex.native-check-source.v1",
                    "before": before,
                    "after": after,
                    "changed": changed,
                    "result": "invalidated" if changed else "unchanged",
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        if changed:
            raise RuntimeError(
                "Native check run invalidated: source/build inputs changed: " + ", ".join(changed)
            )


def run(command: Sequence[str], environment: dict[str, str]) -> None:
    subprocess.run(command, cwd=ROOT, env=environment, check=True)


def environment() -> dict[str, str]:
    result = dict(os.environ)
    # Also support invoking .venv/bin/python directly: the locked Clang tools
    # live alongside that interpreter even if the shell has not activated it.
    result["PATH"] = str(Path(sys.executable).parent) + os.pathsep + result.get("PATH", "")
    prefix = result.get("CROSS_COMPILE", "arm-none-eabi-")
    if shutil.which(prefix + "gcc", path=result.get("PATH")) is None:
        directory = ROOT / "toolchain/sysroot/usr/bin"
        result["PATH"] = str(directory) + os.pathsep + result.get("PATH", "")
    return result


def sources(suffixes: tuple[str, ...]) -> list[Path]:
    return sorted(
        path
        for directory in COMPONENTS
        for path in (ROOT / directory).rglob("*")
        if path.is_file() and path.suffix in suffixes
    )


def format_sources(check: bool, env: dict[str, str]) -> None:
    options = ["--dry-run", "--Werror"] if check else ["-i"]
    run(["clang-format", *options, *map(str, sources((".c", ".h", ".cpp", ".hpp")))], env)


def new_output() -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    return ROOT / "build/quality" / f"run-{stamp}-{uuid.uuid4().hex[:8]}"


def optional_example_command(
    build_dir: Path,
    dist: Path,
    output: Path,
    *,
    source: Path = ROOT,
    example: Literal["optional-libraries", "packed-graphics"] = "optional-libraries",
) -> list[str]:
    """Bind the optional ARM fixture to the current build's AXF and matching ELF."""
    report = load_object(build_dir / "build-report.json")
    records = list_value(report["applications"])
    example_root = source / "sdk/examples" / example
    manifest = load_object(example_root / "manifest.json")
    applications = list_value(manifest["apps"])
    if len(records) != 1 or len(applications) != 1:
        raise ValueError("Expected one optional SDK example build")
    record, application = object_value(records[0]), object_value(applications[0])
    name = str_value(record["artifact"])
    if not name or name in {".", ".."} or Path(name).name != name or "\\" in name:
        raise ValueError("Optional SDK artifact must be a basename")
    if report.get("core_link_inputs") != [] or record.get("core_link_inputs") != []:
        raise ValueError("Optional SDK example must remain independently linked")
    if any(
        record.get(key) != application.get(key) for key in ("artifact", "app_id", "app_version")
    ):
        raise ValueError("Optional SDK identity differs from its source manifest")
    sources = object_value(report["source_sha256"])
    if not sources:
        raise ValueError("Optional SDK build is missing its source receipt")
    for relative, digest in sources.items():
        path = (source / relative).resolve()
        if (
            not path.is_relative_to(source.resolve())
            or hashlib.sha256(path.read_bytes()).hexdigest() != digest
        ):
            raise ValueError(f"Optional SDK source differs from its receipt: {relative}")
    axf, elf = dist / f"{name}.axf", build_dir / f"{name}.elf"
    for path, checksum, size in ((axf, "sha256", "file_bytes"), (elf, "elf_sha256", "elf_bytes")):
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != record[checksum] or len(data) != record[size]:
            raise ValueError(f"Optional SDK artifact differs from its receipt: {path.name}")
    metadata = parse_application(axf.read_bytes()).metadata
    if any(record.get(key) != value for key, value in metadata.items()):
        raise ValueError("Optional SDK AXF metadata differs from its build receipt")
    return [
        sys.executable,
        "-I",
        str(
            example_root
            / (
                "tests/check_optional_arm.py"
                if example == "optional-libraries"
                else "check_packed_graphics_arm.py"
            )
        ),
        "--axf",
        str(axf),
        "--elf",
        str(elf),
        "--out",
        str(output),
    ]


def compile_finalizer_loader(output: Path, env: dict[str, str]) -> None:
    """Compile the real immutable loader without private evidence or firmware.

    The header uses the actual native component's extents, with that AXRT as a
    compile-only package. There is deliberately no link, executable, admission
    or SB: this object exists solely to cover the loader in the existing C gate.
    """
    component = output / "finalizer-native"
    receipt = load_object(component / "build.json")
    blob = (component / "purge-core.axrt").read_bytes()
    meta = parse_module(blob)
    if receipt.get("status") != "built-native-finalizer-component" or meta != receipt["axrt"]:
        raise ValueError("Finalizer analysis requires the successfully built native component")
    directory = output / "finalizer-native-loader"
    directory.mkdir()
    header = package_header(meta, len(blob), 0)
    (directory / "finalizer_package.h").write_text(header, encoding="utf-8")
    command = [
        env.get("CROSS_COMPILE", "arm-none-eabi-") + "gcc",
        *loader_flags(directory),
        "-c",
        "finalizer/transaction/finalizer_boot.c",
        "-o",
        str(directory / "finalizer_boot.o"),
    ]
    run(command, env)
    (directory / "build.json").write_text(
        json.dumps(
            {
                "commands": [command],
                "analysis_only": True,
                "deployable_sb": False,
                "component_sha256": meta["sha256"],
                "header_sha256": hashlib.sha256(header.encode()).hexdigest(),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def build(output: Path, env: dict[str, str]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    # The checked and packaged platform must use the same complete split
    # configuration as the native candidate, including its immutable recovery.
    version = project_versions(ROOT).runtime_module
    run(
        [
            sys.executable,
            "reproduce.py",
            "--out",
            str(output),
            "--profile",
            "native-qualification",
            "--runtime-version",
            hex(version),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "bootstrap/build.py",
            "--out",
            str(output / "bootstrap-home"),
            "--experimental-home-input",
        ],
        env,
    )
    run(
        [
            sys.executable,
            "bootstrap/tests/check_home_input_arm.py",
            str(output / "bootstrap-home"),
            "--output",
            str(output / "bootstrap-home/home-contract.json"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "apps/build.py",
            "--manifest",
            "sdk/examples/home-input/manifest.json",
            "--out",
            str(output / "home-input-example"),
            "--dist",
            str(output / "home-input-example/dist"),
        ],
        env,
    )
    run(
        [sys.executable, "-m", "hardware.reader", "build", "--out", str(output / "reader-build")],
        env,
    )
    # Compile and execute the opt-in target profile once, retaining its actual
    # host and ARM GCC argv for Clang. The default reader-build remains v1.
    run(
        [
            sys.executable,
            "hardware/reader/v2/check.py",
            "--out",
            str(output / "reader-v2-checks"),
            "--compiler",
            env.get("CROSS_COMPILE", "arm-none-eabi-") + "gcc",
        ],
        env,
    )
    run(
        [sys.executable, "-m", "finalizer.build", "--output", str(output / "finalizer-build")],
        env,
    )
    # This is the portable resident engine only. Its instruction contracts do
    # not imply that original filesystem callbacks or a deployable SB exist.
    run(
        [
            sys.executable,
            "-m",
            "finalizer.build_transaction_core",
            "--output",
            str(output / "finalizer-transaction-core"),
            "--cc",
            env.get("CROSS_COMPILE", "arm-none-eabi-") + "gcc",
        ],
        env,
    )
    run(
        [
            sys.executable,
            "-m",
            "finalizer.check_transaction_core",
            "--build",
            str(output / "finalizer-transaction-core"),
            "--output",
            str(output / "finalizer-transaction-core/entry-contract.json"),
        ],
        env,
    )
    # Build the original I/O variants, then the same immutable loader used by
    # the private model image. Public CI needs no original firmware or NAND.
    for variant, options in (
        ("stock-journal", ["--stock-journal"]),
        ("stock-chain", ["--stock-chain"]),
        ("stock-quiet-chain", ["--stock-chain", "--stock-boot-quiet"]),
        (
            "stock-worker-chain",
            ["--stock-chain", "--stock-boot-quiet", "--stock-worker-lease"],
        ),
        (
            "stock-continuity-chain",
            ["--stock-chain", "--stock-boot-quiet", "--stock-worker-continuity"],
        ),
        ("native", ["--native-finalizer"]),
        ("native-output", ["--native-finalizer", "--native-output"]),
    ):
        run(
            [
                sys.executable,
                "-m",
                "finalizer.build_transaction_core",
                *options,
                "--output",
                str(output / ("finalizer-" + variant)),
                "--cc",
                env.get("CROSS_COMPILE", "arm-none-eabi-") + "gcc",
            ],
            env,
        )
    compile_finalizer_loader(output, env)
    run(
        [
            sys.executable,
            "-m",
            "finalizer.build_journal_trial",
            "--component-only",
            "--stock-chain",
            "--component",
            str(output / "finalizer-stock-chain"),
            "--output",
            str(output / "finalizer-journal-loader"),
            "--cc",
            env.get("CROSS_COMPILE", "arm-none-eabi-") + "gcc",
        ],
        env,
    )
    run([sys.executable, "-m", "sdk.build_libraries", "--out", str(output / "optional-sdk")], env)
    run(
        [
            sys.executable,
            "services/tests/check_graphics_arm.py",
            "--out",
            str(output / "graphics-arm"),
            "--compiler",
            env.get("CROSS_COMPILE", "arm-none-eabi-") + "gcc",
        ],
        env,
    )
    run(
        [
            sys.executable,
            "integration/build_runtime.py",
            "--experimental-services",
            "--experimental-threads",
            "--experimental-objects",
            "--experimental-hardware",
            "--experimental-home-input",
            "--out",
            str(output / "runtime-experimental"),
            "--dist",
            str(output / "runtime-experimental/dist"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "apps/build.py",
            "--manifest",
            "sdk/examples/optional-libraries/manifest.json",
            "--out",
            str(output / "optional-example"),
            "--dist",
            str(output / "optional-example/dist"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "apps/build.py",
            "--manifest",
            "sdk/examples/natural-math/manifest.json",
            "--out",
            str(output / "natural-math-example"),
            "--dist",
            str(output / "natural-math-example/dist"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "sdk/tests/check_mathedit_arm.py",
            "--out",
            str(output / "mathedit-arm"),
            "--toolchain-prefix",
            env.get("CROSS_COMPILE", "arm-none-eabi-"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "integration/build_runtime.py",
            "--experimental-services",
            "--instruction-set",
            "arm-thumb-v5tej",
            "--optimize-size",
            "z",
            "--lto",
            "--split-shell",
            "--split-maintenance",
            "--out",
            str(output / "runtime-paired"),
            "--dist",
            str(output / "runtime-paired/dist"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "apps/build.py",
            "--manifest",
            "sdk/examples/memory-benchmark/manifest.json",
            "--out",
            str(output / "memory-benchmark"),
            "--dist",
            str(output / "memory-benchmark/dist"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "apps/build.py",
            "--manifest",
            "sdk/examples/threads/manifest.json",
            "--out",
            str(output / "threads-example"),
            "--dist",
            str(output / "threads-example/dist"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "apps/build.py",
            "--manifest",
            "sdk/examples/original-objects/manifest.json",
            "--out",
            str(output / "original-objects-example"),
            "--dist",
            str(output / "original-objects-example/dist"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "apps/build.py",
            "--manifest",
            "sdk/examples/thread-progress/manifest.json",
            "--out",
            str(output / "thread-progress-example"),
            "--dist",
            str(output / "thread-progress-example/dist"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "apps/build.py",
            "--manifest",
            "sdk/examples/sync-progress/manifest.json",
            "--out",
            str(output / "sync-progress-example"),
            "--dist",
            str(output / "sync-progress-example/dist"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "apps/build.py",
            "--manifest",
            "sdk/examples/hardware/manifest.json",
            "--out",
            str(output / "hardware-example"),
            "--dist",
            str(output / "hardware-example/dist"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "integration/tests/check_hardware.py",
            "--out",
            str(output / "hardware-arm"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "apps/build.py",
            "--manifest",
            "sdk/examples/packed-graphics/manifest.json",
            "--out",
            str(output / "packed-graphics-example"),
            "--dist",
            str(output / "packed-graphics-example/dist"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "sdk/tests/check_softgfx_arm.py",
            "--out",
            str(output / "softgfx-arm"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "sdk/examples/overlay-pipeline/build_pipeline.py",
            "--out",
            str(output / "overlay-pipeline"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "sdk/examples/overlay-pipeline/check_pipeline_arm.py",
            "--build",
            str(output / "overlay-pipeline"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "sdk/examples/paged-analysis/build_analysis.py",
            "--out",
            str(output / "paged-analysis"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "sdk/examples/paged-analysis/check_analysis_arm.py",
            "--build",
            str(output / "paged-analysis"),
        ],
        env,
    )


def recorded_commands(output: Path) -> list[list[str]]:
    result: list[list[str]] = []
    for relative in RECEIPTS:
        receipt = load_object(output / relative)
        for entry in list_value(receipt["commands"], relative + " commands"):
            if isinstance(entry, dict):
                record = object_value(entry)
                if record.get("exit_code") != 0:
                    raise ValueError(f"Cannot analyze a failed build command in {relative}")
                entry = record["argv"]
            result.append([str_value(value) for value in list_value(entry)])
    # These small harnesses are compiled by unittest, outside reproduce.py.
    # Reuse the test's own command builder so its defines cannot drift here.
    result.extend(
        [
            compile_command(
                [
                    "integration/module.c",
                    "integration/runtime_session.c",
                    "integration/tests/catalog_control.c",
                ],
                [],
                output / "analysis-catalog-control",
            ),
            compile_command(
                ["integration/command.c", "integration/tests/command_storage.c"],
                ["ASPEX_CATALOG"],
                output / "analysis-command-storage",
            ),
        ]
    )
    distribution = compile_command(
        [
            "runtime/src/loader.c",
            "runtime/src/manager.c",
            "catalog/src/distribution.c",
            "catalog/tests/distribution.c",
        ],
        [],
        output / "analysis-distribution",
    )
    distribution[1:1] = ["-I", str(ROOT / "runtime/src")]
    result.append(distribution)
    for test in ("exchange", "capacity", "scope_storage", "inspection"):
        command = storage_compile_command(output / ("analysis-" + test), test)
        if test == "scope_storage":
            command[1:1] = ["services/src/resources.c", "services/src/exchange.c"]
        result.append(command)
    result.append(migration_compile_command(output / "analysis-migration"))
    result.append(environment_compile_command(output / "analysis-environment"))
    result.append(native_compile_command(output / "analysis-native-migration"))
    result.append(native_compile_command(output / "analysis-native-migration-module", module=True))
    result.append(removal_compile_command(output / "analysis-removal-protocol"))
    result.append(removal_owner_compile_command(output / "analysis-removal-owner"))
    result.append(removal_purge_compile_command(output / "analysis-removal-purge"))
    result.append(capsule_channel_compile_command(output / "analysis-capsule-channel"))
    result.append(finalizer_admission_compile_command(output / "analysis-finalizer-admission"))
    result.append(finalizer_recovery_compile_command(output / "analysis-finalizer-recovery"))
    result.append(finalizer_output_compile_command(output / "analysis-finalizer-output"))
    result.append(stock_chain_compile_command(output / "analysis-stock-chain"))
    result.append(stock_chain_trial_compile_command(output / "analysis-stock-chain-trial"))
    result.append(stock_journal_compile_command(output / "analysis-stock-journal"))
    result.append(stock_inventory_compile_command(output / "analysis-stock-inventory"))
    result.append(finalizer_plan_compile_command(output / "analysis-finalizer-plan"))
    result.append(stock_inventory_tree_compile_command(output / "analysis-stock-inventory-tree"))
    result.append(stock_empty_compile_command(output / "analysis-stock-empty"))
    result.append(archive_cache_read_compile_command(output / "analysis-archive-cache-read"))
    result.append(stock_purge_compile_command(output / "analysis-stock-purge"))
    result.append(stock_fs_borrow_compile_command(output / "analysis-stock-fs-borrow"))
    result.append(stock_file_proof_compile_command(output / "analysis-stock-file-proof"))
    result.append(stock_boot_quiet_compile_command(output / "analysis-stock-boot-quiet"))
    result.append(stock_worker_lease_compile_command(output / "analysis-stock-worker-lease"))
    result.append(stock_worker_continuity_compile_command(output / "analysis-stock-continuity"))
    result.append(stock_producer_compile_command(output / "analysis-stock-producer"))
    result.append(stock_tree_compile_command(output / "analysis-stock-tree"))
    result.append(stock_tree_trial_compile_command(output / "analysis-stock-tree-trial"))
    result.extend(stock_tree_trial_object_commands(output / "analysis-stock-tree-trial"))
    result.append(platform_compile_command(output / "analysis-platform"))
    result.append(archive_compile_command(output / "analysis-archive"))
    result.append(archive_ui_compile_command(output / "analysis-archive-usb-ui"))
    result.append(archive_binding_compile_command(output / "analysis-archive-binding"))
    result.append(archive_directory_compile_command(output / "analysis-archive-directory"))
    result.append(archive_tree_compile_command(output / "analysis-archive-tree"))
    result.append(archive_tree_producer_compile_command(output / "analysis-archive-tree-producer"))
    result.append(archive_fs_owner_compile_command(output / "analysis-archive-fs-owner"))
    result.append(archive_binding_shared_compile_command(output / "analysis-archive-binding.so"))
    result.append(archive_v2_compile_command(output / "analysis-archive-v2-codec"))
    result.append(archive_v3_compile_command(output / "analysis-archive-v3-codec"))
    result.append(archive_v4_compile_command(output / "analysis-archive-v4-service"))
    result.append(archive_v3_compile_command(output / "analysis-archive-v3-codec.so", shared=True))
    result.append(msc_tree_compile_command(output / "analysis-msc-tree"))
    result.append(shell_compile_command(output / "analysis-shell"))
    result.append(usb_transfer_compile_command(output / "analysis-usb-transfer"))
    result.append(
        [
            argument.replace("runtime/tests/test_shell.c", "runtime/tests/render_shell.c")
            for argument in shell_compile_command(output / "analysis-shell-render")
        ]
    )
    result.append(localization_compile_command(output / "analysis-shell-localization"))
    result.append(settings_compile_command(output / "analysis-shell-settings"))
    result.append(shell_module_compile_command(output / "analysis-shell-module"))
    result.append(module_resource_compile_command(output / "analysis-module-resource"))
    result.append(maintenance_lease_compile_command(output / "analysis-maintenance-lease"))
    result.append(shell_renderer_compile_command(output / "analysis-shell-renderer"))
    result.append(threads_compile_command(output / "analysis-threads"))
    result.append(sync_compile_command(output / "analysis-sync"))
    result.append(home_input_compile_command(output / "analysis-home-input"))
    result.append(home_input_compile_command(output / "analysis-home-input-app", example=True))
    for enabled in (False, True):
        result.append(
            home_input_compile_command(
                output / f"analysis-home-result-{enabled}", loader=True, enabled=enabled
            )
        )
    result.append(
        compile_command(
            [
                "integration/module.c",
                "integration/runtime_session.c",
                "integration/tests/catalog_control.c",
                "runtime/src/home_input.c",
            ],
            ["ASPEX_SPLIT_SHELL", "ASPEX_EXPERIMENTAL_HOME_INPUT"],
            output / "analysis-home-input-session",
        )
    )
    result.append(sync_compile_command(output / "analysis-sync-example", example=True))
    result.append(sync_arm_compile_command(output / "analysis-sync-ownership.elf"))
    result.append(sync_arm_compile_command(output / "analysis-sync-baseline.elf", baseline=True))
    result.append(objects_compile_command(output / "analysis-objects"))
    result.append(objects_backing_compile_command(output / "analysis-objects-backing"))
    result.append(object_reader_compile_command(output / "analysis-object-reader"))
    result.append(object_reader_arm_compile_command(output / "analysis-object-reader.elf"))
    result.append(graphpad_objects_compile_command(output / "analysis-graphpad-objects"))
    result.append(reader_compile_command(output / "analysis-reader.so"))
    result.append(reader_target_compile_command(output / "analysis-reader-driver"))
    result.append(fence_compile_command(output / "analysis-finalizer-fence"))
    result.append(fence_probe_compile_command(output / "analysis-finalizer-probe"))
    result.append(fence_file_compile_command(output / "analysis-finalizer-file-probe"))
    result.append(fence_content_compile_command(output / "analysis-finalizer-content"))
    result.append(unicode_compile_command(output / "analysis-unicode"))
    result.append(paged_compile_command(output / "analysis-paged"))
    result.append(paged_runtime_compile_command(output / "analysis-paged-runtime"))
    result.append(overlay_compile_command(output / "analysis-overlay"))
    result.append(hardware_compile_command(output / "analysis-hardware"))
    result.append(diagnostic_compile_command(output / "analysis-diagnostics"))
    for name in ("softgfx", "mathui", "mathdoc", "mathedit", "uikit"):
        result.append(extension_compile_command(output / ("analysis-" + name), name))
    result.append(text_services_compile_command(output / "analysis-text"))
    result.append(text_arm_compile_command(output / "analysis-text-arm.elf"))
    result.append(display_arm_compile_command(output / "analysis-display-arm.elf"))
    result.append(lcd_arm_compile_command(output / "analysis-lcd-arm.elf"))
    result.append(shell_paging_arm_compile_command(output / "analysis-shell-paging-arm.elf"))
    result.append(graphics_compile_command(output / "analysis-graphics"))
    for enabled in (False, True):
        result.append(
            system_services_compile_command(output / f"analysis-services-{enabled}", enabled)
        )
    result.append(
        system_services_compile_command(output / "analysis-services-foreground", True, threads=True)
    )
    compiler = next(command[0] for command in result if "-mcpu=arm926ej-s" in command)
    result.append(
        archive_binding_arm_compile_command(output / "analysis-archive-binding.elf", compiler)
    )
    for revision in (17818, 19148):
        result.append(
            archive_cache_native_compile_command(
                output / f"analysis-archive-cache-native-{revision}.elf", compiler, revision
            )
        )
    result.append(
        archive_ui_arm_compile_command(output / "analysis-archive-ui-provider.elf", compiler)
    )
    result.append(
        archive_fs_owner_arm_compile_command(output / "analysis-archive-fs-owner.elf", compiler)
    )
    result.append(
        stock_journal_native_arm_compile_command(
            output / "analysis-stock-journal-native.elf", compiler
        )
    )
    result.append(
        stock_producer_arm_compile_command(output / "analysis-stock-producer.elf", compiler)
    )
    for mode in ("legacy", "uninstall", "archive", "archive-v2", "archive-v2-ui", "archive-v3"):
        result.append(helper_compile_command(output / ("analysis-helper-" + mode), mode, compiler))
    return result


def arm_includes(compiler: str, env: dict[str, str], *, default_newlib: bool = True) -> list[str]:
    executable = shutil.which(compiler, path=env.get("PATH"))
    if executable is None:
        raise FileNotFoundError(f"ARM GCC is unavailable: {compiler}")
    # This is the same newlib installation layout used by apps/build.py.
    newlib = Path(executable).resolve().parents[1] / "include/newlib"
    found = subprocess.run(
        [executable, "-print-file-name=include"],
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    internal = Path(found.stdout.strip()).resolve()
    if (default_newlib and not (newlib / "stdio.h").is_file()) or not (
        internal / "unwind.h"
    ).is_file():
        raise FileNotFoundError("Install the pinned ARM GCC and newlib with toolchain/install.py")
    # Keep Clang's builtins first; use GCC's real ARM EHABI header as a fallback.
    result = ["--target=arm-none-eabi"]
    if default_newlib:
        result.extend(["-isystem", str(newlib)])
    return [*result, "-idirafter", str(internal)]


def compile_entries(
    command: list[str], include_cache: dict[tuple[str, bool], list[str]], env: dict[str, str]
) -> list[CompileEntry]:
    # Dependency discovery precedes the actual compile in some frozen build
    # receipts. Analyze the compile entry, never the preprocessor-only pass.
    if "-M" in command or "-MM" in command:
        return []
    inputs = [item for item in command[1:] if not item.startswith("-") and item.endswith(".c")]
    if not inputs:
        return []
    flags: list[str] = []
    arguments = iter(command[1:])
    for argument in arguments:
        if argument in ("-o", "-L"):
            next(arguments)
        elif (
            argument in inputs
            or argument.endswith((".o", ".a", ".S", ".s"))
            or argument in ("-c", "-no-pie", "-nostdlib", "-shared")
            or argument.startswith(("-Wl,", "-l", "-L"))
        ):
            continue
        elif argument in (
            "-mthumb-interwork",
            "-Wa,--noexecstack",
            "-fno-merge-constants",
            "-fno-tree-loop-distribute-patterns",
            "-fstack-usage",
        ):
            # GCC code-generation switches; Clang uses ARM/Thumb interworking by
            # default; the stack note and constant merging affect generation,
            # not C analysis. The resident core also forbids GCC loop-pattern
            # libc calls and emits stack-usage receipts. Preserve these switches
            # in the real GCC build.
            # Keep -mthumb/-marm and the ARM926 EABI settings intact.
            continue
        else:
            flags.append(argument)
    if "-mcpu=arm926ej-s" in command:
        default_newlib = "-DASPEX_NEWLIB_THREADS=1" not in command
        key = (command[0], default_newlib)
        if key not in include_cache:
            include_cache[key] = arm_includes(command[0], env, default_newlib=default_newlib)
        flags = include_cache[key] + flags
    return [
        {
            "directory": str(ROOT),
            "file": str((ROOT / source).resolve()),
            "arguments": ["clang", *flags, "-c", str((ROOT / source).resolve())],
        }
        for source in inputs
        # Classify the declared build input before resolving a shared dependency
        # symlink; otherwise external/fatfs in another worktree looks first-party.
        if not (ROOT / source).is_relative_to(ROOT / "external")
    ]


def tidy(output: Path, env: dict[str, str]) -> None:
    commands = recorded_commands(output)
    include_cache: dict[tuple[str, bool], list[str]] = {}
    entries: list[CompileEntry] = []
    seen: set[tuple[str, ...]] = set()
    for command in commands:
        for entry in compile_entries(command, include_cache, env):
            key = tuple(entry["arguments"])
            if key not in seen:
                entries.append(entry)
                seen.add(key)
    expected = set(sources((".c",))) - HISTORICAL_C_SOURCES - WINDOWS_C_SOURCES - WORKER_C_SOURCES
    covered = {Path(entry["file"]) for entry in entries}
    if expected != covered:
        missing = sorted(str(path.relative_to(ROOT)) for path in expected - covered)
        extra = sorted(str(path) for path in covered - expected)
        raise ValueError(f"Compile database coverage differs: missing={missing}; extra={extra}")
    database = output / "clang"
    database.mkdir()
    (database / "compile_commands.json").write_text(
        json.dumps(entries, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Clang: {len(entries)} compile configurations, {len(covered)} C sources", flush=True)
    run(["clang-tidy", "-p", str(database), *map(str, sorted(covered))], env)


def worker_tidy(checks: Path, example: Path, output: Path, env: dict[str, str]) -> None:
    """Analyze both real worker builds without substituting default libc headers."""
    entries: list[CompileEntry] = []
    cache: dict[tuple[str, bool], list[str]] = {}
    receipts = (checks / "report.json", example / "build-report.json")
    for path in receipts:
        receipt = load_object(path)
        if path.name == "report.json" and receipt.get("result") != "PASS":
            raise ValueError("Worker contracts must pass before static analysis")
        for source, digest in object_value(receipt["source_sha256"]).items():
            actual = hashlib.sha256((ROOT / source).read_bytes()).hexdigest()
            if actual != digest:
                raise ValueError("Worker analysis source differs from build: " + source)
        for raw in list_value(receipt["commands"]):
            if isinstance(raw, dict):
                row = object_value(raw)
                if row.get("exit_code") != 0:
                    raise ValueError("Worker analysis cannot use a failed build command")
                raw = row["argv"]
            command = [str_value(value) for value in list_value(raw)]
            entries.extend(compile_entries(command, cache, env))
    covered = {Path(entry["file"]) for entry in entries}
    if not WORKER_C_SOURCES.issubset(covered):
        missing = sorted(str(p.relative_to(ROOT)) for p in WORKER_C_SOURCES - covered)
        raise ValueError("Worker compile database coverage differs: " + repr(missing))
    output.mkdir(parents=True, exist_ok=False)
    (output / "compile_commands.json").write_text(json.dumps(entries, indent=2) + "\n")
    run(["clang-tidy", "-p", str(output), *map(str, sorted(covered))], env)
    (output / "analysis.json").write_text(
        json.dumps(
            {
                "schema": "aspex.c-worker-analysis.v1",
                "status": "PASS",
                "receipts": {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in receipts},
                "configurations": len(entries),
                "sources": [str(p.relative_to(ROOT)) for p in sorted(covered)],
                "uses_exact_dynamic_newlib_headers": True,
            },
            indent=2,
        )
        + "\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="task", required=True)
    formatting = subparsers.add_parser("cpp-format", help="Format every maintained C source/header")
    formatting.add_argument("--check", action="store_true")
    workers = subparsers.add_parser("worker-tidy", help="Analyze the dynamic-newlib C profile")
    workers.add_argument("--checks", type=Path, required=True)
    workers.add_argument("--example", type=Path, required=True)
    workers.add_argument("--out", type=Path, required=True)
    for task in ("build", "cpp-test", "cpp-tidy", "cpp-check"):
        subparser = subparsers.add_parser(task)
        subparser.add_argument("--out", type=Path, help="New output directory (never overwrites)")
    args = parser.parse_args()
    env = environment()
    if args.task == "cpp-format":
        format_sources(args.check, env)
        return
    output = args.out.resolve() if args.out else new_output()
    with source_guard(output):
        if args.task == "worker-tidy":
            worker_tidy(args.checks.resolve(), args.example.resolve(), output, env)
        else:
            check_task(args.task, output, env)


def check_task(task: str, output: Path, env: dict[str, str]) -> None:
    if task == "cpp-check":
        format_sources(True, env)
    build(output, env)
    if task in ("cpp-tidy", "cpp-check"):
        tidy(output, env)
    if task in ("cpp-test", "cpp-check"):
        test_contracts(output, env)


def test_contracts(output: Path, env: dict[str, str]) -> None:
    """Run the maintained contracts against an already completed build."""
    run(
        [
            sys.executable,
            "-m",
            "unittest",
            "tests.test_shell_module",
            "tests.test_module_resource",
            "tests.test_maintenance_lease",
            "-v",
        ],
        env,
    )
    run(
        [
            sys.executable,
            "-m",
            "unittest",
            "tests.test_home_input",
            "tests.test_catalog_control",
            "-v",
        ],
        env,
    )
    run([sys.executable, "-m", "unittest", "tests.test_threads", "-v"], env)
    run([sys.executable, "-m", "unittest", "tests.test_sdk_sync", "-v"], env)
    run([sys.executable, "-m", "unittest", "tests.test_objects", "-v"], env)
    run([sys.executable, "-m", "unittest", "tests.test_graphpad_objects", "-v"], env)
    run([sys.executable, "-m", "unittest", "tests.test_sdk_overlay", "-v"], env)
    run([sys.executable, "services/tests/check_hardware.py"], env)
    run(
        optional_example_command(
            output / "packed-graphics-example",
            output / "packed-graphics-example/dist",
            output / "packed-graphics-arm",
            example="packed-graphics",
        ),
        env,
    )
    run(
        [sys.executable, "tools/check_overlay_sdk.py", "--out", str(output / "overlay-sdk")],
        env,
    )
    run(
        [
            sys.executable,
            "tools/render_shell_fixture.py",
            "--out",
            str(output / "shell-layout-fixtures"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "integration/tests/check_shell_module.py",
            "--build-dir",
            str(output / "runtime-paired"),
            "--out",
            str(output / "runtime-paired/arm-contract.json"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "integration/tests/check_maintenance_module.py",
            "--build-dir",
            str(output / "runtime-paired"),
            "--out",
            str(output / "runtime-paired/maintenance-contract.json"),
        ],
        env,
    )
    for first_count in (1, 4294967292):
        run(
            [
                sys.executable,
                "apps/tests/check_standard_c.py",
                "--axf",
                str(output / "apps/standard-c-3.0.0.axf"),
                "--first-count",
                str(first_count),
                "--out",
                str(output / f"standard-c-arm-{first_count}.json"),
            ],
            env,
        )
    # This lane already requires ARM GCC. Execute the target contracts
    # here even when the portable Python matrix omits the toolchain.
    run(
        [
            sys.executable,
            "-m",
            "unittest",
            "tests.test_text_services_arm",
            "tests.test_system_services_arm",
            "tests.test_display_services_arm",
            "tests.test_lcd_services_arm",
            "tests.test_shell_paging_arm",
            "tests.test_sdk_sync_arm",
            "-v",
        ],
        env,
    )
    run(
        [
            sys.executable,
            "sdk/tests/check_memory_benchmark.py",
            "--axf",
            str(output / "memory-benchmark/dist/memory-benchmark-0.1.0.axf"),
            "--out",
            str(output / "memory-benchmark/arm-contract.json"),
        ],
        env,
    )
    run(
        optional_example_command(
            output / "optional-example",
            output / "optional-example/dist",
            output / "optional-example/arm-contract",
        ),
        env,
    )
    run(
        [
            sys.executable,
            "-m",
            "finalizer.tests.check_arm",
            "--build-dir",
            str(output / "finalizer-build"),
            "--out",
            str(output / "finalizer-build/arm-contract.json"),
        ],
        env,
    )
    for minor in (7, 8):
        run(
            [
                sys.executable,
                "apps/diagnostics/tests/check_arm.py",
                "--dist",
                str(output / "apps"),
                "--out",
                str(output / ("diagnostics-abi" + str(minor))),
                "--api-minor",
                str(minor),
            ],
            env,
        )
    run([sys.executable, "-m", "unittest", "tests.test_archive_producer_arm", "-v"], env)
    run([sys.executable, "-m", "unittest", "tests.test_archive_binding_arm", "-v"], env)
    run([sys.executable, "-m", "unittest", "tests.test_archive_fs_owner_arm", "-v"], env)
    run([sys.executable, "-m", "unittest", "tests.test_archive_ui_arm", "-v"], env)
    run([sys.executable, "-m", "unittest", "tests.test_archive_bound_producer_arm", "-v"], env)
    run([sys.executable, "-m", "unittest", "tests.test_stock_producer_native_arm", "-v"], env)
    run(
        [
            sys.executable,
            "-m",
            "unittest",
            "tests.test_arm_mixed",
            "tests.test_runtime_mixed",
            "tests.test_runtime_boundaries",
            "-v",
        ],
        env,
    )
    # Build the opt-in profile without replacing the default release input.
    # The execution contracts above cover relocated ARM/Thumb transitions;
    # original-OS acceptance remains tied to its separately recorded image.
    run(
        [
            sys.executable,
            "integration/build_runtime.py",
            "--out",
            str(output / "runtime-mixed"),
            "--dist",
            str(output / "runtime-mixed/dist"),
            "--experimental-services",
            "--instruction-set",
            "arm-thumb-v5tej",
        ],
        env,
    )
    run(
        [
            sys.executable,
            "integration/build_runtime.py",
            "--out",
            str(output / "runtime-memory-reserve"),
            "--dist",
            str(output / "runtime-memory-reserve/dist"),
            "--experimental-services",
            "--experimental-memory-reserve",
        ],
        env,
    )
    run(
        [
            sys.executable,
            "integration/tests/check_memory_reserve.py",
            "--build-dir",
            str(output / "runtime-memory-reserve"),
            "--out",
            str(output / "runtime-memory-reserve/memory-contract.json"),
        ],
        env,
    )
    run([sys.executable, "hardware/reader/check_protocol.py"], env)
    run(
        [
            sys.executable,
            "hardware/reader/check_target.py",
            "--out",
            str(output / "reader-checks"),
            "--payload",
            str(output / "reader-build"),
        ],
        env,
    )
    run([sys.executable, "storage/check.py", "--out", str(output / "storage-checks")], env)
    run(["make", "test-catalog", f"PYTHON={sys.executable}"], env)
    for bootstrap in ("bootstrap", "bootstrap-home"):
        run(
            [
                sys.executable,
                "bootstrap/tests/check_runtime_gate.py",
                "--build-dir",
                str(output / bootstrap),
                "--out",
                str(output / bootstrap / "runtime-gate.json"),
            ],
            env,
        )
    run(
        [
            sys.executable,
            "bootstrap/tests/check_recovery_update.py",
            "--out",
            str(output / "bootstrap-recovery-update/recovery-update.json"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "bootstrap/tests/check_startup_gate.py",
            "--build-dir",
            str(output / "bootstrap"),
            "--out",
            str(output / "bootstrap/startup-gate.json"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "catalog/tests/check_environment_hooks.py",
            "--build-dir",
            str(output / "bootstrap"),
            "--out",
            str(output / "bootstrap/environment-hooks.json"),
        ],
        env,
    )
    run(
        [
            sys.executable,
            "integration/tests/check_memory.py",
            "--build-dir",
            str(output / "bootstrap"),
            "--out",
            str(output / "bootstrap/memory-contract.json"),
        ],
        env,
    )


if __name__ == "__main__":
    main()
