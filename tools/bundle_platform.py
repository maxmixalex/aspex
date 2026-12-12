#!/usr/bin/env python3
"""Package verified Aspex binaries and a standalone SDK without HP firmware.

Inputs come from one completed reproduce.py output. This is an allowlist
packager, not a workspace archive. It never copies firmware, NAND, compiler
archives, build intermediates, disassembly or emulator binaries.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import quote, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from apps.generate_resources import resource_bytes
from reproduce import (
    ARCHIVE_HELPER_BASENAME,
    ARCHIVE_HELPER_MODE,
    ARCHIVE_PROTOCOL_FORMAT,
    native_profile_budget,
)
from runtime.tools.axf import parse as parse_application
from sdk.build_libraries import HEADERS as LIBRARY_HEADERS
from sdk.build_libraries import LIBRARIES
from tools.axrt import RuntimeMetadata
from tools.axrt import parse as parse_runtime
from tools.json_data import (
    bool_value,
    decode_object,
    int_value,
    list_value,
    load_object,
    object_value,
    str_value,
)
from tools.versions import VERSION_PATTERN, project_versions

ROOT = Path(__file__).resolve().parents[1]
SDK_FILES = (
    "pyproject.toml",
    "poetry.lock",
    "LICENSE",
    "THIRD-PARTY.md",
    "docs/development/hello-world.md",
    "docs/zh-CN/hello-world.md",
    "docs/development/file-services.md",
    "docs/zh-CN/file-services.md",
    "docs/development/icons.md",
    "docs/development/original-objects.md",
    "docs/development/original-threads.md",
    "docs/development/sdk-original-model-3.1.md",
    "docs/development/native-app-distribution.md",
    "docs/zh-CN/native-app-distribution.md",
    "apps/README.md",
    "apps/build.py",
    "apps/generate_resources.py",
    "apps/app.ld",
    "apps/manifest.json",
    "apps/graphpad-update.json",
    "apps/resources/sdk.txt",
    "sdk/app.ld",
    "sdk/build_libraries.py",
    "sdk/build_overlay.py",
    "sdk/README.md",
    "sdk/README.zh-CN.md",
    "sdk/cpp_profile.py",
    "sdk/src/cpp_port.cpp",
    "sdk/cpp-profile.md",
    "sdk/examples/cpp-hello/manifest.json",
    "sdk/examples/cpp-hello/main.cpp",
    "sdk/examples/cpp-hello/README.md",
    "sdk/examples/cpp-sync/manifest.json",
    "sdk/examples/cpp-sync/main.cpp",
    "sdk/examples/cpp-sync/README.md",
    "sdk/src/newlib_port.c",
    "sdk/newlib_workers_profile.py",
    "sdk/newlib-workers.md",
    "sdk/src/newlib_threads.c",
    "sdk/src/newlib_threads_internal.h",
    "sdk/src/c_worker_arena.c",
    "sdk/src/c_worker_arena.h",
    "sdk/src/newlib_workers_config.c",
    "sdk/examples/c-workers/main.c",
    "sdk/examples/c-workers/manifest.json",
    "sdk/examples/c-workers/README.md",
    "sdk/examples/optional-libraries/manifest.json",
    "sdk/examples/optional-libraries/main.c",
    "sdk/examples/optional-libraries/README.md",
    "sdk/examples/optional-libraries/tests/check_optional_arm.py",
    "sdk/natural-math.md",
    "sdk/examples/natural-math/manifest.json",
    "sdk/examples/natural-math/main.c",
    "sdk/examples/natural-math/README.md",
    "sdk/examples/natural-math/check_natural_arm.py",
    "sdk/tests/check_mathedit_arm.py",
    "sdk/tests/mathedit_arm_fixture.c",
    "sdk/tests/math_linkage.cpp",
    "sdk/optional-libraries.md",
    "sdk/synchronization.md",
    "sdk/native-services.md",
    "sdk/paged-memory.md",
    "sdk/large-applications.md",
    "sdk/tests/check_paged.py",
    "sdk/tests/paged_test.c",
    "sdk/overlays.md",
    "sdk/overlay.ld",
    "sdk/examples/overlay-pipeline/build_pipeline.py",
    "sdk/examples/overlay-pipeline/check_pipeline_arm.py",
    "sdk/examples/overlay-pipeline/manifest.json",
    "sdk/examples/overlay-pipeline/main.c",
    "sdk/examples/overlay-pipeline/pipeline.c",
    "sdk/examples/overlay-pipeline/bytes.c",
    "sdk/examples/overlay-pipeline/phase.h",
    "sdk/examples/overlay-pipeline/analyze.c",
    "sdk/examples/overlay-pipeline/report.c",
    "sdk/examples/overlay-pipeline/overlay-input.csv",
    "sdk/examples/overlay-pipeline/README.md",
    "sdk/examples/paged-analysis/build_analysis.py",
    "sdk/examples/paged-analysis/check_analysis_arm.py",
    "sdk/examples/paged-analysis/manifest.json",
    "sdk/examples/paged-analysis/main.c",
    "sdk/examples/paged-analysis/pipeline.c",
    "sdk/examples/paged-analysis/phase.h",
    "sdk/examples/paged-analysis/import.c",
    "sdk/examples/paged-analysis/analyze.c",
    "sdk/examples/paged-analysis/README.md",
    "sdk/tests/check_overlay.py",
    "sdk/tests/overlay.c",
    "sdk/examples/original-objects/manifest.json",
    "sdk/examples/original-objects/main.c",
    "sdk/examples/home-input/bytes.c",
    "sdk/examples/threads/manifest.json",
    "sdk/examples/threads/main.c",
    "sdk/examples/thread-progress/manifest.json",
    "sdk/examples/thread-progress/main.c",
    "sdk/examples/thread-progress/README.md",
    "sdk/examples/sync-progress/manifest.json",
    "sdk/examples/sync-progress/main.c",
    "sdk/examples/sync-progress/README.md",
    "sdk/tests/sync_test.c",
    "sdk/tests/sync_example_test.c",
    "sdk/examples/hardware/manifest.json",
    "sdk/examples/hardware/main.c",
    "sdk/examples/hardware/README.md",
    "sdk/examples/packed-graphics/manifest.json",
    "sdk/examples/packed-graphics/main.c",
    "sdk/examples/packed-graphics/README.md",
    "sdk/examples/packed-graphics/check_packed_graphics_arm.py",
    "sdk/tests/graphics_test.c",
    "sdk/tests/softgfx_fixture.c",
    "sdk/tests/check_softgfx_arm.py",
    "services/HARDWARE.md",
    "sdk/examples/memory-benchmark/manifest.json",
    "sdk/examples/memory-benchmark/main.c",
    "sdk/examples/memory-benchmark/README.md",
    "services/include/aspex.h",
    "runtime/tools/axf.py",
    "runtime/tools/icons.py",
    "tools/arm_image.py",
    "tools/axrt.py",
    "tools/json_data.py",
    "tools/lcd_fixture.py",
    "toolchain/install.py",
    "toolchain/packages.json",
    "toolchain/install_cpp.py",
    "toolchain/cpp-packages.json",
    "toolchain/build_newlib_threads.py",
    "toolchain/newlib-threads.json",
    "toolchain/env.sh",
)
LICENSE_FILES = (
    "storage/LICENSE.FatFs",
    "sdk/licenses/newlib.txt",
    "sdk/licenses/GPL-3.txt",
    "sdk/licenses/gcc-runtime-exception.txt",
    "sdk/licenses/gcc-debian-packaging.txt",
    "sdk/licenses/libstdcxx-debian-packaging.txt",
    "sdk/licenses/README.md",
)
ARCHIVE_HOST_FILES = (
    "migration/__init__.py",
    "migration/msc_archive.py",
    "migration/msc_format.py",
    "migration/msc_v2.py",
    "migration/msc_v2_records.py",
    "migration/msc_handle_binding.py",
    "migration/msc_tree.py",
    "migration/msc_tree_records.py",
    "migration/msc_tree_stream.py",
    "migration/msc_v4.py",
    "migration/removal_protocol.py",
    "migration/journal_inspect.py",
    "migration/snapshot.py",
    "tools/json_data.py",
)
ARCHIVE_HELPER_SOURCES = (
    "apps/app.ld",
    "bootstrap/include/aspex_boot.h",
    "bootstrap/include/ax_sha256.h",
    "bootstrap/src/sha256.c",
    "integration/support.c",
    "migration/include/ax_archive_binding.h",
    "migration/include/ax_archive_cache17818.h",
    "migration/include/ax_archive_cache_read.h",
    "migration/include/ax_archive_cache_read_native.h",
    "migration/include/ax_archive_directory.h",
    "migration/include/ax_archive_directory_native.h",
    "migration/include/ax_archive_empty.h",
    "migration/include/ax_archive_empty_proof.h",
    "migration/include/ax_archive_fs_owner.h",
    "migration/include/ax_archive_fs_owner_native.h",
    "migration/include/ax_archive_tree.h",
    "migration/include/ax_archive_usb_ui.h",
    "migration/include/ax_archive_v2.h",
    "migration/include/ax_migration.h",
    "migration/include/ax_msc_archive.h",
    "migration/include/ax_uninstall.h",
    "migration/src/archive_binding.c",
    "migration/src/archive_binding_native.c",
    "migration/src/archive_cache_read.c",
    "migration/src/archive_cache_read_native.c",
    "migration/src/archive_directory.c",
    "migration/src/archive_directory_native.c",
    "migration/src/archive_empty.c",
    "migration/src/archive_fs_owner.c",
    "migration/src/archive_fs_owner_native.c",
    "migration/src/archive_stock19148.c",
    "migration/src/archive_tree.c",
    "migration/src/archive_tree_empty_producer.h",
    "migration/src/archive_tree_producer.h",
    "migration/src/archive_usb_ui.c",
    "migration/src/archive_v2.c",
    "runtime/include/ax_diagnostic.h",
    "runtime/include/ax_storage_view.h",
    "sdk/include/aspex_display.h",
    "sdk/include/aspex_lcd.h",
    "sdk/include/aspex_services.h",
    "sdk/include/aspex_system_information_service.h",
    "sdk/include/aspex_text.h",
    "sdk/include/aspex_text_service.h",
    "sdk/include/aspex_unicode.h",
    "sdk/include/ax_ui.h",
    "sdk/src/ax_ui.c",
    "sdk/src/unicode.c",
    "services/include/aspex.h",
    "services/include/ax_decimal.h",
    "services/include/lcd19148.h",
    "services/include/stock17818_profile.h",
    "services/include/stock19148_profile.h",
    "services/include/stock_assembly_profile.h",
    "services/include/stock_profile.h",
    "services/include/text19148.h",
    "services/include/text_services.h",
    "services/src/text19148.c",
    "services/src/text19148_call.c",
)
ARCHIVE_FEATURES = [
    "archive-only-v4",
    "startup-diagnostic-v1",
    "fat-archive-sink-v4",
    "raw-directory-observations-v2",
    "copied-font-usb-ui-v1",
    "checked-fs-owner-v1",
    "original-open-handle-binding-v1",
]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()


def member_name(name: str) -> str:
    path = PurePosixPath(name)
    if (
        not name
        or path.is_absolute()
        or ".." in path.parts
        or "\\" in name
        or ":" in name
        or any(ord(character) < 32 for character in name)
        or path.as_posix() != name
        or any(part.startswith(".") for part in path.parts)
    ):
        raise ValueError(f"Invalid platform archive path: {name}")
    return name


def public_member(name: str) -> None:
    path = PurePosixPath(member_name(name))
    if (
        {"inputs", "sysroot", "packages", "__pycache__", "logs"}.intersection(path.parts)
        or name.lower().endswith((".sb", ".bin.gz", ".deb", ".o", ".a", ".disasm.txt", ".log"))
        or (
            name.lower().endswith(".bin")
            and name not in {"bootstrap/addon.bin", "finalizer/template/addon.bin"}
        )
    ):
        raise ValueError(f"A private/build input cannot enter the public platform package: {name}")


def file_bytes(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular, non-symlink file: {path}")
    return path.read_bytes()


def verified(path: Path, expected: object) -> bytes:
    data = file_bytes(path)
    if sha256(data) != str_value(expected, f"checksum of {path.name}"):
        raise ValueError(f"Build artifact checksum differs: {path}")
    return data


def check_sources(record: dict[str, object], key: str) -> None:
    for relative, digest in object_value(record[key], "source checksums").items():
        source = ROOT / member_name(relative)
        if not source.resolve().is_relative_to(ROOT):
            raise ValueError("A release source must belong to this checkout")
        verified(source, digest)


def validate_target_newlib_report(data: bytes) -> None:
    report = decode_object(data, "target newlib report")
    if (
        report.get("status") != "PASS"
        or report.get("arm_newlib_execution") is not True
        or report.get("original_os_execution") is not False
    ):
        raise ValueError("The target-newlib report differs from its contract receipt")


def validate_large_resource(data: bytes, evidence: bytes) -> None:
    report = decode_object(evidence, "target newlib resource report")
    if report.get("large_resource_bytes") != len(data) or report.get(
        "large_resource_sha256"
    ) != sha256(data):
        raise ValueError("Large resource differs from the target-newlib tested fixture")


def target_newlib_contracts(
    build_dir: Path, reproduction: dict[str, object]
) -> tuple[dict[str, object], bytes]:
    contract = object_value(reproduction["target_newlib_contracts"], "target newlib contracts")
    if (
        contract.get("result") != "pass"
        or contract.get("original_os_execution") is not False
        or contract.get("report") != "sdk-checks/newlib-modes.json"
    ):
        raise ValueError("The build has no passing target-newlib contract receipt")
    data = file_bytes(build_dir / "sdk-checks/newlib-modes.json")
    validate_target_newlib_report(data)
    return {
        **contract,
        "report": "receipts/target-newlib.json",
        "sha256": sha256(data),
    }, data


def portable(value: object, build_dir: Path) -> object:
    """Retain command arguments while replacing machine-local root prefixes."""
    if isinstance(value, dict):
        return {key: portable(item, build_dir) for key, item in object_value(value).items()}
    if isinstance(value, list):
        return [portable(item, build_dir) for item in value]
    if isinstance(value, str):
        # Builds may resolve a locally shared toolchain symlink before recording
        # include/library arguments. Normalize only this known external input;
        # unrelated absolute paths must remain visible to the release audit.
        sysroot = str((ROOT / "toolchain/sysroot").resolve())
        value = re.sub(re.escape(sysroot) + r"(?=/|$)", "$ASPEX_SOURCE/toolchain/sysroot", value)
        return value.replace(str(build_dir), "$ASPEX_BUILD").replace(str(ROOT), "$ASPEX_SOURCE")
    return value


def source_identity() -> dict[str, object]:
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if re.fullmatch(r"[0-9a-f]{40,64}", revision) is None:
        raise ValueError("The checkout has no valid source revision")
    dirty = subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=normal"], cwd=ROOT, text=True
    )
    return {"revision": revision, "worktree_clean": not bool(dirty)}


def release_version() -> tuple[str, int]:
    versions = project_versions(ROOT)
    return versions.distribution, versions.runtime_module


def release_runtime(data: bytes, expected_module: int) -> RuntimeMetadata:
    parsed = parse_runtime(data)
    if parsed["module_version"] != expected_module:
        raise ValueError("Runtime version differs from the explicitly configured native version")
    return parsed


def validate_recovery(bootstrap: dict[str, object], binary: bytes, module: bytes) -> None:
    abi = object_value(bootstrap["abi"], "Bootstrap ABI")
    recovery = object_value(bootstrap.get("recovery_runtime"), "immutable recovery Runtime")
    minimum = int_value(bootstrap.get("minimum_runtime"), "minimum Runtime")
    if abi.get("major") != 1 or int_value(abi["minor"]) < 3 or minimum < 0x30000:
        raise ValueError("The native environment requires Bootstrap ABI 1.3 and Runtime 3.0")
    if (
        recovery.get("immutable") is not True
        or recovery.get("bytes") != len(module)
        or recovery.get("sha256") != sha256(module)
        or parse_runtime(module)["module_version"] < minimum
        or module not in binary
    ):
        raise ValueError("Bootstrap recovery payload differs from the independent Runtime")


def shell_contracts(
    build_dir: Path, reproduction: dict[str, object]
) -> tuple[dict[str, object], bytes]:
    contract = object_value(reproduction["host_shell_contracts"], "host Shell contracts")
    if contract.get("result") != "pass" or contract.get("report") != "shell-checks.json":
        raise ValueError("The build has no passing resident Shell contract receipt")
    data = file_bytes(build_dir / "shell-checks.json")
    report = decode_object(data, "resident Shell report")
    validate_shell_report(report)
    check_sources(report, "source_sha256")
    return {"result": "pass", "report": "receipts/shell.json", "sha256": sha256(data)}, data


def validate_shell_report(report: dict[str, object]) -> None:
    if (
        report.get("schema") != "aspex.shell.contract-checks.v1"
        or report.get("result") != "pass"
        or report.get("original_os_execution") is not False
        or report.get("arm_execution") is not False
    ):
        raise ValueError("The resident Shell contract report differs from its execution scope")


def check_published_application(data: bytes, history: dict[str, object] | None = None) -> None:
    """A rebuilt SDK must not silently change an already released app version."""
    if history is None:
        history = load_object(ROOT / "apps/published.json")
    if history.get("schema") != "aspex.published-applications.v1":
        raise ValueError("Invalid published application identity record")
    metadata = parse_application(data).metadata
    for value in list_value(history["applications"], "published applications"):
        record = object_value(value, "published application")
        if (
            int_value(record["app_id"]) == metadata["app_id"]
            and int_value(record["app_version"]) == metadata["app_version"]
            and str_value(record["sha256"]) != sha256(data)
        ):
            raise ValueError("Changed published application bytes require a newer app version")


def sdk_readme(version: str, revision: str) -> bytes:
    return f"""# Aspex SDK {version}

[简体中文](README.zh-CN.md) · [C API guide](sdk/README.md) ·
[Optional C++17](sdk/cpp-profile.md)

Build independent ARM AXF applications for the resident Aspex environment
on the original HP 39gII OS. The kit includes the application builder, complete
example sources, API headers, newlib adapter, linker scripts and dependency lock.
Recorded source, tests and acceptance records: https://github.com/maxmixalex/aspex/tree/{revision}

## Build applications

Use Python 3.12 or newer, Poetry 2.x and the pinned Linux x86-64 ARM GCC/newlib
toolchain. The pinned compiler needs glibc 2.38 or newer. These are development
requirements; prebuilt AXFs run without a compiler on the calculator.

```sh
poetry sync --only main
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run python apps/build.py --out build/apps --dist dist/apps
poetry run python runtime/tools/axf.py verify dist/apps/hello-world-3.0.0.axf
```

The normal build creates six ordinary AXFs: GraphPad, Standard C, Hello World,
Tally, System Information and Bounded Benchmark. It creates no original-App
envelope or Program installer. Full SDK guides: `sdk/README.md` (English) and
`sdk/README.zh-CN.md` (简体中文).
The full repository supplies tests and CI tasks; this focused kit supplies all
imports and source inputs needed by its application build.

The optional synchronous C++17 profile is documented in `sdk/cpp-profile.md`.
Its separate pinned dependencies are installed with `toolchain/install_cpp.py`;
`sdk/examples/cpp-hello/manifest.json` builds the independent C++ sample. Ordinary
C builds do not need those dependencies. Exceptions, RTTI, language TLS and
standard-library threads remain unavailable in this profile. The separately
queried original-task service supports the computation-only C++ synchronization
example in `sdk/examples/cpp-sync`.

The explicit [C numeric worker profile](sdk/newlib-workers.md) supplies a pinned
dynamic-newlib builder and `sdk/examples/c-workers`. It requires ID 6 v2 and
preallocated foreground/worker arenas; it does not change ordinary C builds.

Copy AXFs into `ASPEX:/Apps/`, safely eject USB, open the single original
**Aspex** entry and select **RUN** in its built-in Shell. `main` return or C
`exit` returns to the same Shell session. In split builds the Shell unloads for
the application and reloads after its resources retire; Core remains resident.

Relative filenames use `/Data/<eight-digit-hex-app-ID>/`. `ASPEX:/path`,
`aspex:/path` and `/path` address ordinary shared FAT files. Tally uses a private
counter and `/Documents/tally.dat`; Standard C checks private and public files,
random access, allocation-failure recovery and two external resources. Copy
`apps/resources/sdk.txt` unchanged to `/Resources/sdk.txt`. Reproduce the larger
resource with this standalone generator, then copy it to `/Resources/sdk-large.dat`:

```sh
python apps/generate_resources.py --output build/resources/sdk-large.dat
```

The generator refuses to overwrite an existing file. Its deterministic output
is 1 MiB + 513 bytes. Standard C checks every byte in 512-byte chunks, then
seeks across sector, cluster, 64 KiB, 1 MiB and EOF boundaries. Both resources
are ordinary shared FAT files and remain separate from the AXF.

For a separate application, choose a stable unused app ID and provide a manifest
whose source paths are relative to the manifest:

```sh
poetry run python apps/build.py --manifest /path/to/manifest.json --out build/my-app --dist dist/my-app
```

The same app ID retains data across AXF renames, moves and replacements.
`--include-test-fixtures` additionally builds the old loader fixtures; these
are excluded from normal application distributions.

Core application guides are included for offline reading:
[first C application](docs/development/hello-world.md)
([中文](docs/zh-CN/hello-world.md)),
[file API](docs/development/file-services.md)
([中文](docs/zh-CN/file-services.md)), [PNG icons](docs/development/icons.md)
and [AXF distribution](docs/development/native-app-distribution.md)
([中文](docs/zh-CN/native-app-distribution.md)).

Optional application libraries: [English / 中文](sdk/optional-libraries.md).
Select `unicode`, `softgfx`, `mathui`, `uikit`, `sync`, `paged`, `overlay` or `objects` with the manifest's `sdk_libraries`
array. The SDK contains their complete MIT source, headers and independent
archive builder; they are not linked into the resident Runtime. Build the
separate six-template example using its own manifest:

```sh
python apps/build.py --manifest sdk/examples/optional-libraries/manifest.json \\
  --out build/optional-example --dist dist/optional-example
```

The Gray8 software image does not imply 256 physical LCD gray levels. See the
library contracts for text, matrix and depth limits and verification scope.

`mathui` includes both natural templates and `ax_mathdoc.h` source-span navigation;
neither evaluates expressions. The [explicit paging guide](sdk/paged-memory.md)
uses offsets and short-lived page views with a bounded RAM cache. It does not
provide transparent pointer paging or make a large AXF fit ordinary RAM.
Build its separate example with `sdk/examples/memory-benchmark/manifest.json`.
The [synchronous overlay guide](sdk/overlays.md) describes explicit executable
phases, their complete source/linker inputs and unload ownership. Every live
phase still requires its complete image and BSS in ordinary RAM.

[Versioned services](sdk/native-services.md) must be queried at runtime. IDs 1/2/5
(original text, batch graphics, display request) remain disabled in default
Runtime builds; IDs 3/4 provide scoped temporary files and read-only storage
information. Optional development providers add computation tasks (ID6), read-only
configured clocks/raw counters (ID7), owned code publication (ID8), and copied
original object reads (ID9). They have
separate flags and lifecycle contracts; discovery availability does not
guarantee a provider or acceptance. A raw RTC counter is not a calendar date;
battery percentage and clock-control setters remain unavailable.

The guides link exact original-OS model evidence for the SDK math/graphics,
9-page C++ example and [128 KiB analysis plus natural UI](docs/development/sdk-original-model-3.1.md),
separately from host/ARM tests. Building this source kit does not establish
acceptance of a particular Runtime or CAS build.
Local guide links stay inside the kit when included; other documentation links
point to its recorded source revision. `sdk-source.json` records that revision
and hashes the distributed contents. Repository-wide test commands in the guides
are explicitly marked; they are not included in this focused source kit.

Keep the notices in `sdk/licenses/` with distributed linked applications.
No compiler archive, HP firmware or emulator is included. Build and unit-test
success do not establish original-OS or physical-device acceptance.
""".encode()


def sdk_readme_chinese(version: str) -> bytes:
    return f"""# Aspex SDK {version}

[English](README.md) · [中文入门与接口](sdk/README.zh-CN.md) ·
[C++17 配置](sdk/cpp-profile.md)

本地入门文档：[第一个 C 应用](docs/zh-CN/hello-world.md)、
[文件 API](docs/zh-CN/file-services.md)、[PNG 图标](docs/development/icons.md)、
[AXF 分发](docs/zh-CN/native-app-distribution.md)。这些教程随包提供，可离线阅读；
平台构建、验收和深入研究另外链接到记录的源码提交。

这是独立 C／可选 C++ 应用源码工具包，不包含 Runtime、Bootstrap、原厂固件、工具链
归档或模拟器。应用通过公开 API 构建 ARM AXF；运行已有 AXF 不需要在计算器上装编译器。
需要 Python 3.12+、Poetry 2.x，以及支持固定 Linux x86-64 工具链的宿主（glibc 2.38+）。
在解压后的本目录执行：

```sh
poetry sync --only main
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run python apps/build.py --out build/apps --dist dist/apps
poetry run python runtime/tools/axf.py verify dist/apps/hello-world-3.0.0.axf
```

默认构建六个普通 C AXF；C++ 需要另行安装固定输入：

```sh
poetry run python toolchain/install_cpp.py --download
poetry run python apps/build.py --manifest sdk/examples/cpp-hello/manifest.json \\
  --out build/cpp-hello --dist dist/cpp-hello
```

已有工具链可用 `--toolchain-prefix /path/to/arm-none-eabi-`；已有经核验的 C++ 目录
用 `--cpp-dir /path/to/cpp-sysroot`，不必复制依赖。正常 RAII 与可恢复分配失败有明确
合同；普通 new 的终止失败不执行异常展开。异常、RTTI、语言 TLS 和标准库线程未开放；
独立原厂任务服务可供计算型 C++ 同步示例使用。

| 要完成的工作 | 包内入口 |
|---|---|
| Unicode 编解码、软件图形、数学排版、屏幕控件与原文子表达式导航 | [可选 MIT 库](sdk/optional-libraries.md)、[数学图形示例](sdk/examples/optional-libraries/README.md) |
| 按明确阶段装入并卸载可执行代码 | [同步覆盖模块](sdk/overlays.md) |
| 有界缓存处理较大的逻辑数据 | [显式分页](sdk/paged-memory.md)、[Memory Benchmark](sdk/examples/memory-benchmark/README.md) |
| 查询字体、批量绘图、显示、临时文件与只读存储服务 | [版本化服务与生命周期](sdk/native-services.md) |
| 独立 C++17 容器、文件和 RAII | [C++ Hello](sdk/examples/cpp-hello/README.md) |
| C 数值工作线程、独立 errno 与作业内存失败恢复 | [显式 newlib 配置](sdk/newlib-workers.md)、[C workers](sdk/examples/c-workers/README.md) |

`unicode`、`softgfx`、`mathui`、`uikit`、`paged`、`overlay` 仅链接到显式选择它们的应用。数学库不求值，
不是 CAS 或原厂数学对象接口。分页通过偏移与短期 view 使用缓存，不改变 malloc/new、
MMU 或原厂 pager，也不能使大型 AXF 自动装入 RAM。Gray8 不代表 256 个物理灰阶。
服务 ID1/2/5 在默认 Runtime 中关闭；ID3/4 分别提供临时文件与只读存储信息。
实验提供程序另有原厂计算任务 ID6、配置时钟与原始计数只读查询 ID7、所属内存代码发布 ID8 与原厂对象纯复制读取 ID9，
各自有构建开关和生命周期契约。查询入口存在不代表具体服务可用或已经验收。
原始 RTC 计数不代表日历日期；不提供电量百分比或调频 setter。

通过 Shell 普通 USB 将 AXF 复制到 `/Apps` 并安全弹出，然后选择 RUN。新应用选择未用
稳定 ID；私有文件位于 `/Data/<八位十六进制ID>/`，AXF 移动或改名不改变数据身份。
Standard C 另需将 `apps/resources/sdk.txt` 及以下生成的文件复制到 `/Resources`：

```sh
poetry run python apps/generate_resources.py --output build/resources/sdk-large.dat
```

已有 SDK 数学图形、9 页 C++ 示例和[128 KiB 分析／自然界面](docs/development/sdk-original-model-3.1.md)
的原厂模型验收在各自指南中单独链接。构建源码包不代表某个 Runtime、CAS 或实体机
候选已经验收。宿主／ARM 夹具也不能替代
真实 LCD 证据。包内链接优先保留本地，未打包的仓库文档链接固定到源码提交；
`sdk-source.json` 记录提交和包内文件摘要。指南中标明“完整仓库”的门禁不属于本工具包。
分发链接产物时保留根 MIT 许可及 `sdk/licenses/` 中适用的 newlib／GCC 声明。
""".encode()


def sdk_document_links(entries: dict[str, bytes], revision: str) -> dict[str, bytes]:
    """Keep included guides local and bind omitted source references to a commit."""
    if re.fullmatch(r"[0-9a-f]{40,64}", revision) is None:
        raise ValueError("SDK documentation needs an exact source revision")
    result = dict(entries)
    inline_link = re.compile(r'\[[^\]\n]*\]\(([^\s)]+)(?:\s+"[^"]*")?\)')
    for name, data in entries.items():
        if not name.endswith(".md"):
            continue

        def rewrite(match: re.Match[str], document_name: str = name) -> str:
            target = urlsplit(match[1])
            if target.scheme or target.netloc or not target.path:
                return match[0]
            destination = (ROOT / document_name).parent.joinpath(unquote(target.path)).resolve()
            if not destination.is_relative_to(ROOT):
                raise ValueError(
                    f"SDK guide link escapes its source tree: {document_name}: {match[1]}"
                )
            relative = destination.relative_to(ROOT).as_posix()
            if relative in entries or any(key.startswith(relative + "/") for key in entries):
                return match[0]
            if not destination.exists():
                raise ValueError(
                    f"SDK guide link has no source target: {document_name}: {match[1]}"
                )
            kind = "tree" if destination.is_dir() else "blob"
            url = f"https://github.com/maxmixalex/aspex/{kind}/{revision}/{quote(relative)}"
            if target.query:
                url += "?" + target.query
            if target.fragment:
                url += "#" + target.fragment
            start, end = match.start(1) - match.start(), match.end(1) - match.start()
            return match[0][:start] + url + match[0][end:]

        # Markdown examples in fenced blocks are content, not navigable links.
        parts = re.split(r"(```.*?```|~~~.*?~~~)", data.decode(), flags=re.DOTALL)
        result[name] = "".join(
            part if index % 2 else inline_link.sub(rewrite, part)
            for index, part in enumerate(parts)
        ).encode()
    return result


def platform_readme(version: str, runtime_version: str) -> bytes:
    return f"""# Aspex {version} platform package

A resident ARM application environment inside the original HP 39gII OS.
[简体中文](README.zh-CN.md)

- `runtime/aspex-runtime.axrt`: independent Runtime {runtime_version}, including
  the built-in Shell, loader, application resource scopes and FAT services.
- `apps/`: six ordinary AXFs: GraphPad, Hello World, Tally, Standard C,
  System Information and Bounded Benchmark. Copy them to `ASPEX:/Apps/` and RUN.
- `bootstrap/`: permanent Aspex hooks, the single stock Aspex entry, Bootstrap
  versioned maintenance/Shell interfaces and an immutable recovery copy of the
  exact bundled Runtime.
- `Resources/sdk.txt`: unchanged input for Standard C's external-resource check;
  copy it to `ASPEX:/Resources/sdk.txt`.
- `Resources/sdk-large.dat`: reproducible 1 MiB + 513 byte resource for streamed
  content and seek checks; copy it to `ASPEX:/Resources/sdk-large.dat`.
- `symbols/`: exact application ELF files. The Runtime ELF is in `runtime/`.
- `SDK/`: standalone source/build kit with locked dependencies and licenses.
- `maintenance/`: the read-only AXDG archive helper, its build receipt, and a
  Python standard-library host tool for verified external MSC backups.
- `receipts/`: build and host/ARM contract evidence, with execution scope stated.
- `SHA256SUMS`: hashes of every other archive member.

## Use the environment

A compatible Bootstrap installation is required before using this package.
Open the single **Aspex** item in the original Apps Catalog, or use the supported
ALPHA+APPS shortcut. Both enter the same built-in Shell. The Shell's DISK menu
starts ordinary USB Mass Storage. Copy files, safely eject, return to the Shell,
then select an AXF and press RUN or ENTER. Each application's return disposes
its own resources and restores the same Shell directory and selection.

AXFs are ordinary FAT files and need no package registration or PPL wrapper.
Private data uses `/Data/<application-ID>/`; AXF rename/move leaves that data in
place. Public documents and resources use `/Documents` and `/Resources`.
Genuine first use asks you to confirm a volume size: 32 MiB by default, 16 MiB,
64 MiB or a custom whole-MiB size. Cancelling leaves file/disk tools available
and RUN blocked. The DISK menu can grow an existing volume when original storage
has enough free space. Existing volumes are never silently formatted.

## Back up, update and archive

Before changing versions, close applications and use **More → More → Disk →
USB transfer** to copy ordinary files to a new folder on the computer. Include
applications, `/Data`, `/Documents`, `/Resources` and `/System/Settings`. Verify
the copied files and retain matching application versions. A backup kept only
on the calculator's own volume is not an independent copy.

To update Runtime, copy an `.axrt` to `/System/Updates`, select it and confirm UPDATE.
Safely eject on the computer before selecting the package on the calculator.
The validated inactive bank is committed transactionally. Exit and reopen
Aspex to activate it. Bootstrap retains immutable recovery code if mutable
Runtime selection is unavailable. Updating an application or Runtime does not
require rebuilding the firmware for each app.

For original-system data archives, follow `maintenance/README.md`. The dedicated
AXDG is staged from Shell for controlled startup after normal OFF. Its host tool
reads the mounted USB volume and writes a new backup to another filesystem.
The separate Manager ZIP also exposes `archive-copy --mount PATH --capture CAPTURE
--out NEW` and `archive-verify BACKUP --receipt-sha256 HASH`, without installing
Python; its backup UI offers the same operation. The standalone script requires
Python 3.12+. Ordinary AXF use and standard USB file transfers require no PC
Manager or special host driver.
Retain the exact capture name and receipt hash. From `maintenance/host`, use
Python 3.12 or newer to run `python -S -m migration.msc_archive copy` with the
mount, capture and new output paths, then `python -S -m migration.msc_archive
verify` with that output and receipt hash; the complete commands are in the
[included archive guide](maintenance/README.md). This captures checked saved
files, not every unsaved edit or a complete raw NAND image.

## Removing an application or Aspex

Close an application before deleting its AXF through Shell or USB. Its private
`/Data/<application-ID>/` directory remains; back up and deliberately remove it
only when its saved data is no longer wanted. Shared resources may belong to
other applications. Deleting an AXF does not remove Bootstrap or Aspex itself.

Native two-stage removal and exact-stock restoration have passed on the
Rev 19148 original-OS model. This package's archive helper and Manager backup
commands export and verify data; they do not authorize or perform physical
removal. That path additionally requires supported updater transport, resident
proof output and separate device admission. Do not delete the native container,
Runtime banks or maintenance records to simulate uninstall. A model checkpoint
restores the checkpoint's old data timestamp, not later user changes.

The raw `bootstrap/addon.bin` is not a firmware-updater input. Initial Bootstrap
installation and recovery use the revision-specific deployment workflow and
verified original firmware supplied separately by its owner.

## Compatibility and evidence

This candidate targets the maintained Rev 19148 ARM original-OS profile.
A legacy monolithic Runtime uses Bootstrap ABI1.3; startup archive diagnostics
require ABI1.4 and split Core/Shell requires ABI1.5. Home input additionally
requires the optional ABI1.6 tail. The Runtime floor remains 3.0.0. The public
application API is ABI 1.8 with preserved earlier prefixes. Optional provider
discovery does not guarantee a provider is present; see
[SDK service discovery](SDK/sdk/native-services.md).
Model, host USB and physical-device
acceptance are separate. This package's build receipts do not assert complete
original-OS acceptance, Rev 17818 native support or physical deployment.
Consult the current acceptance record for exact binaries and completed operations.

English: https://github.com/maxmixalex/aspex/blob/main/docs/user/quickstart.md
中文: https://github.com/maxmixalex/aspex/blob/main/docs/zh-CN/quickstart.md
Architecture: https://github.com/maxmixalex/aspex/blob/main/docs/architecture.md
Acceptance: https://github.com/maxmixalex/aspex/blob/main/docs/acceptance/3.0.0.md

This public archive contains no HP firmware, integrated firmware image, NAND
state, compiler archive or emulator binary. Historical original-App/PPL tools
are not part of the normal 3.0 application distribution. Local command prefixes
in receipts use $ASPEX_SOURCE and $ASPEX_BUILD. Keep the included license notices.
""".encode()


def platform_readme_chinese(version: str, runtime_version: str) -> bytes:
    return f"""# Aspex {version} 平台发行包

在 HP 39gII 原厂系统中运行的 ARM 应用环境。[English](README.md)

| 包内位置 | 用途 |
|---|---|
| `runtime/aspex-runtime.axrt` | Runtime {runtime_version}，包含 Shell、加载器和文件服务 |
| `apps/` | 六个普通 AXF 应用，复制到 Aspex 卷的 `/Apps` 后运行 |
| `Resources/` | Standard C 所需的 `sdk.txt` 与 `sdk-large.dat`，两者都要复制 |
| `bootstrap/` | 永久入口和匹配的不可变恢复 Runtime；不是直接刷写的固件 |
| `SDK/` | 可独立解压使用的源码、构建脚本、依赖锁和许可 |
| `maintenance/` | 已保存原厂文件的归档 helper 与电脑端复制／核对工具 |
| `receipts/`、`SHA256SUMS` | 构建与测试范围、包内文件摘要 |

## 首次准备与日常使用

本包要求已经安装匹配的 Bootstrap。当前原生地址配置面向维护版 Rev 19148 ARM
模型；公开包不含 HP 固件、NAND 或模拟器，也不是已验收的真机安装包。
`bootstrap/addon.bin` 不能直接交给固件更新器。首次系统部署仍需受支持的原厂输入、
独立数据备份和对应版本的安装／恢复验收。

1. 从原厂 Apps 打开 **Aspex**，或按 **ALPHA + APPS**。
2. 真正首次缺盘时选择并确认容量：默认 32 MiB，可选 16 MiB、64 MiB 或自定义
   整数 MiB。取消会保留文件／磁盘工具并阻止 RUN；已有卷不会静默格式化。
3. 打开**更多 → 更多 → 磁盘 → USB 传输**，复制应用到 `/Apps`，资源到 `/Resources`。
4. 在电脑安全弹出，等待 Shell 恢复设备侧文件访问，再选 AXF 按 **RUN** 或 ENTER。
   应用退出后返回同一 Shell 会话；Shell 主界面按 ON/C 返回原厂系统。

AXF 是普通文件，不需要逐应用注册或 PPL 载体。私有数据按稳定应用 ID 放在
`/Data/<application-ID>/`，重命名或移动 AXF 不会移动它。公共文档放在 `/Documents`。

## 备份、更新与原厂数据归档

更新前关闭应用，经 USB 把应用、`/Data`、`/Documents`、`/Resources` 和
`/System/Settings` 复制到电脑上的新目录并核对，保留匹配的应用版本。只存在计算器
同一卷中的副本不是独立备份。恢复应用数据前也应先保留当前副本。

把匹配的 `.axrt` 放进 `/System/Updates`，电脑安全弹出后在 Shell 选中它并确认
**更新**。等待提交结果，退出再重新进入 Aspex 才启用新 Runtime。更新只提交经过
验证的非活动 Runtime 槽，不替换 Bootstrap；拒绝或失败不代表新版本已启用。

已保存原厂数据的完整操作见包内[归档指南](maintenance/README.md)。从 Shell 暂存
配套 `aspex-original-archive.axf`，确认启动归档，返回原厂并完成普通 OFF 保存，
下次启动选择 EXPORT，记下实际捕获目录再进入 USB。电脑需要 Python 3.12 或更新
版本；在 `maintenance/host` 运行指南中的 `migration.msc_archive copy`，输出必须
是另一文件系统中的新目录，再用 `verify` 和实际 receipt 摘要独立核对。也可使用独立
Manager ZIP 的备份界面或 `archive-copy`／`archive-verify` 命令，无需另装 Python。
归档涵盖核对成功的已保存文件，不等于所有未保存编辑或完整原始 NAND 克隆。
普通文件传输与 AXF 运行不需要 PC Manager 或额外驱动。

## 删除应用与完整卸载

先退出应用，再通过 Shell 或 USB 删除 AXF。其 `/Data/<application-ID>/` 私有目录
会保留；只有确认不再需要且已备份数据时才单独删除。共享资源可能仍被其他应用使用。
删除 AXF 不会移除 Bootstrap 或 Aspex 环境。

Rev 19148 原厂模型中的双阶段原生卸载与精确原厂还原已通过。本包归档 helper 及
Manager 备份命令负责导出／核对数据，不授予或执行实体卸载；该路径另需支持的
updater 传输、常驻证明输出和独立设备准入。不要手动删容器、Runtime 槽或维护记录来模拟卸载。旧模型 NAND 检查点
会恢复旧数据时刻，不会自动保留检查点之后的新数据。

## 兼容性与证据

旧单体 Runtime 使用 Bootstrap ABI1.3；启动归档需 ABI1.4，分离 Core/Shell 需
ABI1.5，可选 Home 输入还需 ABI1.6 尾部。Runtime 最低仍为 3.0.0。公共应用 API 为
ABI1.8 并保留早期前缀。可选服务须实际查询，不能从版本号推断存在，见
[服务说明](SDK/sdk/native-services.md)与[中文 SDK 指南](SDK/sdk/README.zh-CN.md)。
构建、原厂模型、USB 宿主和实体机结果分别记录；构建收据不代表 Rev 17818 原生安装
或任意真机部署已通过。请按确切二进制查看当前验收记录，保留包内许可和摘要。
""".encode()


def sdk_entries(version: str) -> dict[str, bytes]:
    sources = set(SDK_FILES)
    for members in (*LIBRARIES.values(), *LIBRARY_HEADERS.values()):
        sources.update(members)
    sources.add("apps/src/common.h")
    manifest = load_object(ROOT / "apps/manifest.json")
    for entry in list_value(manifest["apps"], "applications"):
        row = object_value(entry, "application")
        for value in list_value(row.get("sources", [row.get("source")]), "application sources"):
            source = (ROOT / "apps" / str_value(value)).resolve()
            if not source.is_relative_to(ROOT):
                raise ValueError("Bundled SDK application sources must belong to this checkout")
            sources.add(source.relative_to(ROOT).as_posix())
            for header in source.parent.iterdir():
                if header.is_file() and header.suffix in {".h", ".hpp"}:
                    if not header.resolve().is_relative_to(ROOT):
                        raise ValueError("Bundled application headers must belong to this checkout")
                    sources.add(header.relative_to(ROOT).as_posix())
    for directory, suffixes in (("sdk/include", {".h", ".hpp"}),):
        sources.update(
            str(path.relative_to(ROOT))
            for path in (ROOT / directory).iterdir()
            if path.suffix in suffixes
        )
    sources.update(LICENSE_FILES)
    identity = source_identity()
    revision = str_value(identity["revision"])
    entries = {member_name(relative): file_bytes(ROOT / relative) for relative in sorted(sources)}
    entries["README.md"] = sdk_readme(version, revision)
    entries["README.zh-CN.md"] = sdk_readme_chinese(version)
    entries = sdk_document_links(entries, revision)
    entries["sdk-source.json"] = json_bytes(
        {
            "schema": "aspex.sdk.source-kit.v1",
            "version": version,
            "source": identity,
            "files": {name: sha256(data) for name, data in sorted(entries.items())},
            "includes_toolchain_or_firmware": False,
            "packaging_executes_original_os": False,
        }
    )
    return entries


def verify_sdk_archive(path: Path) -> dict[str, object]:
    """Verify the independently distributable source kit, without device inputs."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if not names or len(names) != len(set(names)) or archive.testzip() is not None:
            raise ValueError("Empty, duplicate or corrupt SDK archive members")
        if any(stat.S_ISLNK(item.external_attr >> 16) for item in archive.infolist()):
            raise ValueError("Symbolic links are not SDK archive members")
        roots = {PurePosixPath(member_name(name)).parts[0] for name in names}
        if len(roots) != 1:
            raise ValueError("The SDK archive must have one enclosing directory")
        prefix = roots.pop() + "/"
        record = decode_object(archive.read(prefix + "sdk-source.json"), "SDK source receipt")
        version = str_value(record.get("version"), "SDK version")
        source = object_value(record.get("source"), "SDK source identity")
        if (
            re.fullmatch(VERSION_PATTERN, version) is None
            or prefix != f"AspexSDK-{version}/"
            or record.get("schema") != "aspex.sdk.source-kit.v1"
            or record.get("includes_toolchain_or_firmware") is not False
            or record.get("packaging_executes_original_os") is not False
            or re.fullmatch(r"[0-9a-f]{40,64}", str_value(source.get("revision"))) is None
            or not isinstance(source.get("worktree_clean"), bool)
        ):
            raise ValueError("The SDK version, source identity or execution scope differs")
        expected = object_value(record.get("files"), "SDK source checksums")
        if set(names) != {prefix + name for name in expected} | {
            prefix + "sdk-source.json",
            prefix + "SHA256SUMS",
        }:
            raise ValueError("SDK members differ from the source manifest")
        required = set(SDK_FILES) | set(LICENSE_FILES) | {"README.md", "README.zh-CN.md"}
        if not required.issubset(expected):
            raise ValueError("The SDK is missing required source, guide or license members")
        checksums: dict[str, str] = {}
        for name, value in expected.items():
            public_member("SDK/" + name)
            checksum = str_value(value, "SDK member checksum")
            if re.fullmatch(r"[0-9a-f]{64}", checksum) is None:
                raise ValueError("Invalid SDK source checksum")
            data = archive.read(prefix + name)
            if sha256(data) != checksum:
                raise ValueError("SDK source checksum differs: " + name)
            if name in {*LICENSE_FILES, "LICENSE", "README.md", "README.zh-CN.md"} and not data:
                raise ValueError("A required SDK license or guide is empty: " + name)
            checksums[name] = checksum
        checksums["sdk-source.json"] = sha256(archive.read(prefix + "sdk-source.json"))
        expected_text = "".join(f"{value}  {name}\n" for name, value in sorted(checksums.items()))
        if archive.read(prefix + "SHA256SUMS").decode("ascii") != expected_text:
            raise ValueError("SDK archive checksums differ from the complete source receipt")
    return {"members": len(names), "sha256": sha256(file_bytes(path)), "bytes": path.stat().st_size}


def build_sdk(output: Path) -> Path:
    """Package the same source kit as the platform, independently of ARM/device builds."""
    version, _ = release_version()
    entries = sdk_entries(version)
    entries["SHA256SUMS"] = "".join(
        f"{sha256(data)}  {name}\n" for name, data in sorted(entries.items())
    ).encode("ascii")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    destination = output / f"aspex-sdk-{version}.zip"
    descriptor, temporary_name = tempfile.mkstemp(prefix=".aspex-sdk-", dir=output)
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(entries.items()):
                info = zipfile.ZipInfo(
                    f"AspexSDK-{version}/{member_name(name)}", (1980, 1, 1, 0, 0, 0)
                )
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data)
        verification = verify_sdk_archive(temporary)
        with temporary.open("r+b") as stream:
            os.fsync(stream.fileno())
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    with (output / (destination.name + ".sha256")).open("x", encoding="ascii") as checksum:
        checksum.write(f"{verification['sha256']}  {destination.name}\n")
    print(json.dumps({"archive": str(destination), **verification}, indent=2))
    return destination


def validate_archive_helper(data: bytes, report: dict[str, object]) -> None:
    parsed = parse_application(data).metadata
    if (
        report.get("schema") != "aspex.native-migration-helper.v1"
        or report.get("mode") != ARCHIVE_HELPER_MODE
        or report.get("features") != ARCHIVE_FEATURES
        or report.get("artifact") != ARCHIVE_HELPER_BASENAME + ".axf"
        or report.get("physical_device_acceptance") is not False
        or report.get("original_os_execution_in_this_build") is not False
        or report.get("artifact_sha256") != sha256(data)
        or parsed["app_id"] != 0x41584447
        or parsed["app_version"] != 0x30004
        or parsed["abi"] != 0x10004
        or parsed["min_core"] != 0x10007
        or parsed["capabilities"] != 1058
        or parsed["entry_kind"] != 1
    ):
        raise ValueError("The platform requires the exact read-only startup archive helper")
    package = object_value(report.get("package"), "archive helper package")
    if (
        package.get("sha256") != sha256(data)
        or package.get("elf_sha256") != report.get("elf_sha256")
        or any(package.get(key) != value for key, value in parsed.items())
    ):
        raise ValueError("The archive helper metadata differs from its build receipt")
    sources = object_value(report.get("source_sha256"), "archive helper sources")
    if set(sources) != set(ARCHIVE_HELPER_SOURCES) or any(
        not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None
        for value in sources.values()
    ):
        raise ValueError("The archive helper source closure is incomplete")


def maintenance_entries(
    build_dir: Path, reproduction: dict[str, object]
) -> tuple[dict[str, object], dict[str, bytes]]:
    contract = object_value(reproduction.get("archive_helper"), "archive helper reproduction")
    report = load_object(build_dir / "archive-helper/build.json")
    if (
        contract.get("mode") != ARCHIVE_HELPER_MODE
        or contract.get("protocol_format") != ARCHIVE_PROTOCOL_FORMAT
        or contract.get("report") != "archive-helper/build.json"
        or contract.get("artifact_sha256") != report.get("artifact_sha256")
        or contract.get("original_os_execution_in_this_build") is not False
        or (
            "firmware_revision" in reproduction
            and (
                contract.get("firmware_revision") != reproduction["firmware_revision"]
                or report.get("firmware_revision") != reproduction["firmware_revision"]
            )
        )
    ):
        raise ValueError("The reproduced archive helper differs from its component receipt")
    hashes = object_value(reproduction["deliverable_sha256"], "deliverable checksums")
    entries: dict[str, bytes] = {}
    for extension, key, destination in (
        ("axf", "artifact_sha256", "maintenance/aspex-original-archive.axf"),
        ("elf", "elf_sha256", "symbols/aspex-original-archive.elf"),
    ):
        relative = "archive-helper/" + ARCHIVE_HELPER_BASENAME + "." + extension
        if hashes.get(relative) != report.get(key):
            raise ValueError("The archive helper artifact differs from its reproduction receipt")
        entries[destination] = verified(build_dir / relative, report[key])
    validate_archive_helper(entries["maintenance/aspex-original-archive.axf"], report)
    if object_value(report["package"]).get("elf_bytes") != len(
        entries["symbols/aspex-original-archive.elf"]
    ):
        raise ValueError("The archive helper symbol size differs from its build receipt")
    check_sources(report, "source_sha256")
    entries["maintenance/build.json"] = json_bytes(portable(report, build_dir))
    entries["maintenance/README.md"] = file_bytes(ROOT / "migration/ARCHIVE_USER.md")
    entries["maintenance/PROTOCOL.md"] = file_bytes(ROOT / "migration/MSC_ARCHIVE.md")
    host = {"maintenance/host/" + name: file_bytes(ROOT / name) for name in ARCHIVE_HOST_FILES}
    entries.update(host)
    return {
        "schema": "aspex.archive-tools.v1",
        "mode": ARCHIVE_HELPER_MODE,
        "protocol_format": ARCHIVE_PROTOCOL_FORMAT,
        "source_artifact": ARCHIVE_HELPER_BASENAME + ".axf",
        "helper": "maintenance/aspex-original-archive.axf",
        "helper_report": "maintenance/build.json",
        "helper_sha256": report["artifact_sha256"],
        "host_source_sha256": {name: sha256(data) for name, data in host.items()},
        "conversion_authorized": False,
        "packaging_executes_original_os": False,
    }, entries


def collect(
    build_dir: Path,
    expected_runtime: str | None,
    image_receipt: Path | None = None,
    finalizer_package: tuple[Path, Path, Path] | None = None,
) -> tuple[str, dict[str, bytes]]:
    version, module_version = release_version()
    runtime_version = (
        f"{module_version >> 16}.{(module_version >> 8) & 0xFF}.{module_version & 0xFF}"
    )
    reproduction = load_object(build_dir / "reproduce.json")
    if (
        reproduction.get("schema") != "aspex.reproducible-build.v1"
        or reproduction.get("status") != "built-and-host-contracts-passed"
    ):
        raise ValueError("Use one completed, successful reproduce.py output")
    hashes = object_value(reproduction["deliverable_sha256"], "built artifact checksums")
    bootstrap = load_object(build_dir / "bootstrap/build.json")
    runtime = load_object(build_dir / "runtime-build/build.json")
    applications = load_object(build_dir / "app-build/build-report.json")
    check_sources(bootstrap, "sources")
    check_sources(runtime, "sources")
    check_sources(applications, "source_sha256")
    if (
        bootstrap.get("runtime_linked") is not False
        or bootstrap.get("applications_linked") != []
        or runtime.get("applications_linked") != []
        or applications.get("core_link_inputs") != []
    ):
        raise ValueError("The Bootstrap, Runtime and applications must be independently linked")
    abi = object_value(bootstrap["abi"], "Bootstrap ABI")
    entries: dict[str, bytes] = {}

    def artifact(relative: str, destination: str, component_hash: object) -> bytes:
        relative = member_name(relative)
        destination = member_name(destination)
        if destination in entries:
            raise ValueError("Duplicate platform output member")
        if hashes.get(relative) != component_hash:
            raise ValueError(f"Reproduction/component checksum differs: {relative}")
        data = verified(build_dir / relative, component_hash)
        entries[destination] = data
        return data

    bootstrap_binary = artifact(
        "bootstrap/addon.bin", "bootstrap/addon.bin", bootstrap["binary_sha256"]
    )
    artifact("bootstrap/addon.elf", "bootstrap/addon.elf", bootstrap["elf_sha256"])
    module = artifact("runtime/aspex-runtime.axrt", "runtime/aspex-runtime.axrt", runtime["sha256"])
    parsed_runtime = release_runtime(module, module_version)
    if tuple(int(part) for part in version.split(".")) >= (3, 1, 0):
        from firmware.compatibility import load_profile, profile_path

        revision = parsed_runtime["firmware_revision"]
        profile = load_profile(revision)
        if (
            reproduction.get("build_profile") != "native-qualification"
            or reproduction.get("firmware_revision") != revision
            or bootstrap.get("stock_revision") != revision
            or bootstrap.get("original_firmware_sha256") != profile["original_sb_sha256"]
            or reproduction.get("firmware_profile_sha256")
            != sha256(profile_path(revision).read_bytes())
            or reproduction.get("native_profile")
            != native_profile_budget(runtime, module, module_version, revision=revision)
        ):
            raise ValueError("Aspex 3.1 requires the matched complete native qualification build")
    validate_recovery(bootstrap, bootstrap_binary, module)
    if expected_runtime is not None and sha256(module) != expected_runtime:
        raise ValueError("Runtime differs from the explicitly selected release binary")
    artifact(
        "runtime-build/aspex-runtime.elf",
        "runtime/aspex-runtime.elf",
        runtime["elf_sha256"],
    )
    entries["bootstrap/symbols.txt"] = file_bytes(build_dir / "bootstrap/symbols.txt")
    entries["runtime/symbols.txt"] = file_bytes(build_dir / "runtime-build/symbols.txt")
    reproduced_apps: dict[str, dict[str, object]] = {}
    for raw in list_value(reproduction["applications"], "reproduced applications"):
        row = object_value(raw, "reproduced application")
        name = str_value(row["artifact"], "application artifact")
        if name in reproduced_apps:
            raise ValueError("Duplicate reproduction application identity")
        reproduced_apps[name] = row
    package_records = []
    for raw in list_value(applications["applications"], "application build records"):
        record = object_value(raw, "application build record")
        if bool_value(record.get("test_only", False), "test_only"):
            continue
        name = str_value(record["artifact"])
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name) is None:
            raise ValueError("Invalid application artifact name")
        data = artifact(f"apps/{name}.axf", f"apps/{name}.axf", record["sha256"])
        check_published_application(data)
        metadata = parse_application(data).metadata
        reproduced = reproduced_apps.pop(name, None)
        if (
            metadata["app_id"] != record["app_id"]
            or metadata["app_version"] != record["app_version"]
            or metadata["entry_kind"] != 1
            or len(data) != record["file_bytes"]
            or record.get("core_link_inputs") != []
            or reproduced is None
            or any(
                reproduced.get(key) != record.get(key)
                for key in ("artifact", "app_id", "app_version", "sha256", "file_bytes")
            )
        ):
            raise ValueError("Application identity/link independence differs from its receipt")
        entries[f"symbols/{name}.elf"] = verified(
            build_dir / "app-build" / f"{name}.elf", record["elf_sha256"]
        )
        package_records.append(metadata)
    if reproduced_apps:
        raise ValueError("Reproduction/application receipt counts differ")
    entries["apps/manifest.json"] = json_bytes(package_records)
    for relative, destination in (
        ("bootstrap/build.json", "bootstrap/build.json"),
        ("runtime-build/build.json", "runtime/build.json"),
        ("app-build/build-report.json", "receipts/applications.json"),
    ):
        entries[destination] = json_bytes(portable(load_object(build_dir / relative), build_dir))
    if tuple(int(part) for part in version.split(".")) >= (3, 1, 0):
        from tools.platform_image import collect as image_recipe

        entries.update(image_recipe(build_dir, ROOT))
    if image_receipt is not None:
        from tools.platform_image import RECIPE_CANDIDATE, check_candidate_record

        candidate_raw = file_bytes(image_receipt)
        check_candidate_record(candidate_raw, file_bytes(build_dir / "bootstrap/build.json"))
        entries[RECIPE_CANDIDATE] = candidate_raw
    if finalizer_package is not None:
        from tools.platform_finalizer import collect as collect_finalizer

        entries.update(collect_finalizer(*finalizer_package))
    entries.update({"SDK/" + name: data for name, data in sdk_entries(version).items()})
    entries["Resources/sdk.txt"] = file_bytes(ROOT / "apps/resources/sdk.txt")
    entries["Resources/sdk-large.dat"] = resource_bytes()
    for relative in LICENSE_FILES:
        entries["licenses/" + Path(relative).name] = file_bytes(ROOT / relative)
    entries["LICENSE"] = file_bytes(ROOT / "LICENSE")
    entries["THIRD-PARTY.md"] = file_bytes(ROOT / "THIRD-PARTY.md")
    entries["README.md"] = platform_readme(version, runtime_version)
    entries["README.zh-CN.md"] = platform_readme_chinese(version, runtime_version)
    newlib_contracts, entries["receipts/target-newlib.json"] = target_newlib_contracts(
        build_dir, reproduction
    )
    validate_large_resource(
        entries["Resources/sdk-large.dat"], entries["receipts/target-newlib.json"]
    )
    host_shell, entries["receipts/shell.json"] = shell_contracts(build_dir, reproduction)
    archive_tools, maintenance = maintenance_entries(build_dir, reproduction)
    if entries.keys() & maintenance.keys():
        raise ValueError("Duplicate maintenance package member")
    entries.update(maintenance)
    entries["build.json"] = json_bytes(
        {
            "schema": "aspex.platform-distribution.v1",
            "version": version,
            "runtime_version": runtime_version,
            "source": source_identity(),
            "runtime": parsed_runtime,
            "build_profile": reproduction.get("build_profile", "historical"),
            "native_profile": reproduction.get("native_profile"),
            "bootstrap_abi": abi,
            "recovery_runtime": bootstrap["recovery_runtime"],
            "applications": len(package_records),
            "independent_build_check": reproduction["independent_build_check"],
            "host_loader_contracts": reproduction["host_loader_contracts"],
            "host_sdk_contracts": {"result": "pass"},
            "target_newlib_contracts": newlib_contracts,
            "host_shell_contracts": host_shell,
            "archive_tools": archive_tools,
            "packaging_executes_original_os": False,
            "includes_firmware": False,
            "includes_arm_toolchain": False,
            "includes_emulator": False,
            "source_reproduce_sha256": sha256(file_bytes(build_dir / "reproduce.json")),
        }
    )
    entries["SHA256SUMS"] = "".join(
        f"{sha256(data)}  {name}\n" for name, data in sorted(entries.items())
    ).encode("ascii")
    for name in entries:
        public_member(name)
    return version, entries


def verify_archived_newlib(archive: zipfile.ZipFile, prefix: str, expected: dict[str, str]) -> None:
    report_name = "receipts/target-newlib.json"
    record = (
        decode_object(archive.read(prefix + "build.json"), "platform build receipt")
        if "build.json" in expected
        else {}
    )
    versions = (record.get("version"), prefix.removeprefix("Aspex-").removesuffix("/"))
    required = any(
        isinstance(version, str)
        and re.fullmatch(VERSION_PATTERN, version) is not None
        and tuple(int(part) for part in version.split(".")) >= (2, 2, 5)
        for version in versions
    )
    if not (required or report_name in expected or "target_newlib_contracts" in record):
        return
    if report_name not in expected or "target_newlib_contracts" not in record:
        raise ValueError("The platform is missing its target-newlib evidence or receipt")
    contract = object_value(record["target_newlib_contracts"], "target newlib contracts")
    if (
        contract.get("result") != "pass"
        or contract.get("original_os_execution") is not False
        or contract.get("report") != report_name
        or contract.get("sha256") != expected[report_name]
    ):
        raise ValueError("The archived target-newlib report differs from its build receipt")
    evidence = archive.read(prefix + report_name)
    validate_target_newlib_report(evidence)
    if "Resources/sdk-large.dat" in expected:
        validate_large_resource(archive.read(prefix + "Resources/sdk-large.dat"), evidence)


def verify_archived_native(archive: zipfile.ZipFile, prefix: str, expected: dict[str, str]) -> None:
    receipt = (
        decode_object(archive.read(prefix + "build.json"), "platform receipt")
        if "build.json" in expected
        else {}
    )
    version = prefix.removeprefix("Aspex-").removesuffix("/")
    native = any(
        isinstance(value, str)
        and re.fullmatch(VERSION_PATTERN, value) is not None
        and int(value.split(".")[0]) >= 3
        for value in (version, receipt.get("version"))
    )
    if not native:
        return
    if receipt.get("version") != version:
        raise ValueError("The native platform version differs from its enclosing directory")
    required = (
        "build.json",
        "bootstrap/build.json",
        "bootstrap/addon.bin",
        "runtime/aspex-runtime.axrt",
        "receipts/shell.json",
    )
    if any(name not in expected for name in required):
        raise ValueError("The 3.0 platform is missing resident environment or recovery evidence")
    bootstrap = decode_object(archive.read(prefix + "bootstrap/build.json"), "Bootstrap receipt")
    module = archive.read(prefix + "runtime/aspex-runtime.axrt")
    binary = archive.read(prefix + "bootstrap/addon.bin")
    if (
        bootstrap.get("binary_sha256") != sha256(binary)
        or receipt.get("bootstrap_abi") != bootstrap.get("abi")
        or receipt.get("recovery_runtime") != bootstrap.get("recovery_runtime")
    ):
        raise ValueError("The archived Bootstrap differs from its recovery receipt")
    validate_recovery(bootstrap, binary, module)
    contract = object_value(receipt.get("host_shell_contracts"), "resident Shell contracts")
    name = "receipts/shell.json"
    if (
        contract.get("result") != "pass"
        or contract.get("report") != name
        or contract.get("sha256") != expected[name]
    ):
        raise ValueError("The archived Shell report differs from its build receipt")
    validate_shell_report(decode_object(archive.read(prefix + name), "resident Shell report"))


def verify_archived_maintenance(
    archive: zipfile.ZipFile, prefix: str, expected: dict[str, str]
) -> None:
    record = (
        decode_object(archive.read(prefix + "build.json"), "platform receipt")
        if "build.json" in expected
        else {}
    )
    present = {name for name in expected if name.startswith("maintenance/")}
    symbol = "symbols/aspex-original-archive.elf"
    if not present and "archive_tools" not in record and symbol not in expected:
        return
    host_names = {"maintenance/host/" + name for name in ARCHIVE_HOST_FILES}
    required = host_names | {
        "maintenance/aspex-original-archive.axf",
        "maintenance/build.json",
        "maintenance/README.md",
        "maintenance/PROTOCOL.md",
    }
    if present != required or symbol not in expected:
        raise ValueError("The maintenance package differs from its complete source allowlist")
    contract = object_value(record.get("archive_tools"), "archive tools receipt")
    if (
        contract.get("schema") != "aspex.archive-tools.v1"
        or contract.get("mode") != ARCHIVE_HELPER_MODE
        or contract.get("protocol_format") != ARCHIVE_PROTOCOL_FORMAT
        or contract.get("source_artifact") != ARCHIVE_HELPER_BASENAME + ".axf"
        or contract.get("helper") != "maintenance/aspex-original-archive.axf"
        or contract.get("helper_report") != "maintenance/build.json"
        or contract.get("conversion_authorized") is not False
        or contract.get("packaging_executes_original_os") is not False
    ):
        raise ValueError("The archive tools receipt changes its read-only execution scope")
    host_hashes = object_value(contract.get("host_source_sha256"), "archive host source hashes")
    if set(host_hashes) != host_names or any(
        host_hashes[name] != expected[name] for name in host_names
    ):
        raise ValueError("The standalone archive host sources differ from their receipt")
    data = archive.read(prefix + "maintenance/aspex-original-archive.axf")
    report = decode_object(archive.read(prefix + "maintenance/build.json"), "archive helper")
    if (
        contract.get("helper_sha256") != sha256(data)
        or report.get("elf_sha256") != expected[symbol]
    ):
        raise ValueError("The archive helper differs from its artifact receipt")
    validate_archive_helper(data, report)
    if object_value(report["package"]).get("elf_bytes") != len(archive.read(prefix + symbol)):
        raise ValueError("The archived helper symbol size differs from its build receipt")


def verify_archive(path: Path) -> dict[str, object]:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if not names or len(names) != len(set(names)):
            raise ValueError("Empty or duplicate platform archive members")
        if any(stat.S_ISLNK(item.external_attr >> 16) for item in archive.infolist()):
            raise ValueError("Symbolic links are not platform archive members")
        roots = {PurePosixPath(member_name(name)).parts[0] for name in names}
        if len(roots) != 1:
            raise ValueError("The platform archive must have one enclosing directory")
        prefix = roots.pop() + "/"
        checksum_text = archive.read(prefix + "SHA256SUMS").decode("ascii")
        expected: dict[str, str] = {}
        for line in checksum_text.splitlines():
            digest, separator, relative = line.partition("  ")
            if not separator or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
                raise ValueError("Invalid platform checksum record")
            member_name(relative)
            if relative in expected:
                raise ValueError("Duplicate platform checksum record")
            expected[relative] = digest
        if set(names) != {prefix + name for name in expected} | {prefix + "SHA256SUMS"}:
            raise ValueError("Platform members differ from the checksum manifest")
        for relative, digest in expected.items():
            public_member(relative)
            if sha256(archive.read(prefix + relative)) != digest:
                raise ValueError(f"Distributed platform member checksum differs: {relative}")
            if relative.endswith(".axf"):
                parse_application(archive.read(prefix + relative))
            elif relative.endswith(".axrt"):
                parse_runtime(archive.read(prefix + relative))
            elif relative.lower().endswith((".axapp", ".hpapp", ".ppl", ".hpprgm")):
                raise ValueError(
                    "Legacy original-App/PPL distribution is not a 3.0 platform member"
                )
        verify_archived_newlib(archive, prefix, expected)
        verify_archived_native(archive, prefix, expected)
        verify_archived_maintenance(archive, prefix, expected)
        if any(name.startswith("installation/") for name in expected):
            from tools.platform_image import validate as validate_image_recipe

            validate_image_recipe(lambda name: archive.read(prefix + name))
            if "installation/candidate.json" in expected:
                from tools.platform_image import RECIPE_BOOTSTRAP, check_candidate_record

                check_candidate_record(
                    archive.read(prefix + "installation/candidate.json"),
                    archive.read(prefix + RECIPE_BOOTSTRAP),
                )
        if any(name.startswith("finalizer/") for name in expected):
            from tools.platform_finalizer import validate as validate_finalizer

            validate_finalizer(lambda name: archive.read(prefix + name))
        for relative in (
            "LICENSE",
            "licenses/LICENSE.FatFs",
            "licenses/newlib.txt",
            "licenses/gcc-runtime-exception.txt",
        ):
            if relative not in expected:
                raise ValueError(f"A required platform license notice is missing: {relative}")
            if not archive.read(prefix + relative):
                raise ValueError("A required platform license notice is empty")
    return {"members": len(names), "sha256": sha256(file_bytes(path)), "bytes": path.stat().st_size}


def build(
    build_dir: Path,
    output: Path,
    expected_runtime: str | None = None,
    *,
    image_receipt: Path | None = None,
    finalizer_package: tuple[Path, Path, Path] | None = None,
) -> Path:
    build_dir, output = build_dir.resolve(), output.resolve()
    version, entries = collect(build_dir, expected_runtime, image_receipt, finalizer_package)
    output.mkdir(parents=True, exist_ok=True)
    destination = output / f"aspex-platform-{version}.zip"
    descriptor, temporary_name = tempfile.mkstemp(prefix=".aspex-platform-", dir=output)
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(entries.items()):
                info = zipfile.ZipInfo(
                    f"Aspex-{version}/{member_name(name)}", (1980, 1, 1, 0, 0, 0)
                )
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data)
        verification = verify_archive(temporary)
        with temporary.open("r+b") as stream:
            os.fsync(stream.fileno())
        # Atomic no-clobber publication. Unsupported filesystems fail closed.
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    with (output / (destination.name + ".sha256")).open("x", encoding="ascii") as checksum:
        checksum.write(f"{verification['sha256']}  {destination.name}\n")
    print(json.dumps({"archive": str(destination), **verification}, indent=2))
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--sdk-only", action="store_true", help="package the standalone SDK without an ARM build"
    )
    mode.add_argument("--build-dir", type=Path, help="completed reproduce.py output")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runtime-sha256", help="require the exact accepted AXRT binary")
    parser.add_argument(
        "--image-receipt",
        type=Path,
        help="retain an existing reviewed image receipt, without firmware or issuing a review",
    )
    for name in ("component", "template", "program"):
        parser.add_argument("--finalizer-" + name, type=Path)
    args = parser.parse_args()
    finalizer = (args.finalizer_component, args.finalizer_template, args.finalizer_program)
    if any(finalizer) and not all(finalizer):
        parser.error("Select the complete finalizer component, template and existing program proof")
    if args.sdk_only:
        if args.runtime_sha256 or args.image_receipt or any(finalizer):
            parser.error("Runtime/image selection is only valid with --build-dir")
        build_sdk(args.out)
    else:
        build(
            args.build_dir,
            args.out,
            args.runtime_sha256,
            image_receipt=args.image_receipt,
            finalizer_package=finalizer if all(finalizer) else None,
        )


if __name__ == "__main__":
    main()
