"""Public platform packages must retain licenses and exclude private inputs."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from apps.generate_resources import RESOURCE_BYTES, resource_bytes, resource_chunks
from catalog.tools.hpapp import package as app_distribution
from sdk.build_libraries import HEADERS as LIBRARY_HEADERS
from sdk.build_libraries import LIBRARIES
from tests.test_axrt import package
from tests.test_distribution import executable
from tools.bundle_platform import (
    LICENSE_FILES,
    ROOT,
    SDK_FILES,
    build,
    build_sdk,
    check_published_application,
    check_sources,
    collect,
    platform_readme,
    platform_readme_chinese,
    portable,
    public_member,
    release_runtime,
    release_version,
    sdk_document_links,
    sdk_entries,
    sha256,
    target_newlib_contracts,
    validate_recovery,
    verify_archive,
    verify_sdk_archive,
)


def members() -> dict[str, bytes]:
    return {
        "LICENSE": b"Aspex MIT license fixture",
        "licenses/LICENSE.FatFs": b"FatFs ChaN notice fixture",
        "licenses/newlib.txt": b"newlib notices fixture",
        "licenses/gcc-runtime-exception.txt": b"GCC runtime exception fixture",
        "runtime/aspex-runtime.axrt": bytes(package()),
    }


def checksums(entries: dict[str, bytes]) -> bytes:
    return "".join(f"{sha256(data)}  {name}\n" for name, data in sorted(entries.items())).encode()


def native_members() -> dict[str, bytes]:
    entries = members()
    runtime = bytes(package(module_version=0x30000))
    binary = b"permanent bootstrap fixture" + runtime
    bootstrap: dict[str, object] = {
        "abi": {"major": 1, "minor": 3, "bytes": 32},
        "minimum_runtime": 0x30000,
        "binary_sha256": sha256(binary),
        "recovery_runtime": {"bytes": len(runtime), "sha256": sha256(runtime), "immutable": True},
    }
    shell = json.dumps(
        {
            "schema": "aspex.shell.contract-checks.v1",
            "result": "pass",
            "arm_execution": False,
            "original_os_execution": False,
        }
    ).encode()
    newlib = json.dumps(
        {
            "status": "PASS",
            "arm_newlib_execution": True,
            "original_os_execution": False,
            "large_resource_bytes": RESOURCE_BYTES,
            "large_resource_sha256": sha256(resource_bytes()),
        }
    ).encode()
    receipt = {
        "version": "3.0.0",
        "bootstrap_abi": bootstrap["abi"],
        "recovery_runtime": bootstrap["recovery_runtime"],
        "host_shell_contracts": {
            "result": "pass",
            "report": "receipts/shell.json",
            "sha256": sha256(shell),
        },
        "target_newlib_contracts": {
            "result": "pass",
            "report": "receipts/target-newlib.json",
            "sha256": sha256(newlib),
            "original_os_execution": False,
        },
    }
    entries.update(
        {
            "runtime/aspex-runtime.axrt": runtime,
            "bootstrap/addon.bin": binary,
            "bootstrap/build.json": json.dumps(bootstrap).encode(),
            "receipts/shell.json": shell,
            "receipts/target-newlib.json": newlib,
            "build.json": json.dumps(receipt).encode(),
        }
    )
    return entries


def archive_at(
    path: Path, entries: dict[str, bytes], checksum: bytes | None = None, *, version: str = "2.1.0"
) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries.items():
            archive.writestr(f"Aspex-{version}/" + name, data)
        archive.writestr(
            f"Aspex-{version}/SHA256SUMS", checksums(entries) if checksum is None else checksum
        )


class PlatformDistribution(unittest.TestCase):
    def test_standalone_sdk_packages_without_arm_build_and_extracts_usable_links(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, contextlib.redirect_stdout(io.StringIO()):
            directory = Path(temporary)
            path = build_sdk(directory / "dist")
            result = verify_sdk_archive(path)
            self.assertEqual(result["sha256"], sha256(path.read_bytes()))
            with zipfile.ZipFile(path) as archive:
                archive.extractall(directory / "unpacked")
            root = next((directory / "unpacked").iterdir())
            receipt = json.loads((root / "sdk-source.json").read_text())
            self.assertEqual(receipt["version"], release_version()[0])
            self.assertTrue(set(SDK_FILES).issubset(receipt["files"]))
            for document in root.rglob("*.md"):
                for link in re.findall(r"\[[^\]\n]*\]\(([^\s)]+)\)", document.read_text()):
                    target = urlsplit(link)
                    if not target.scheme and target.path:
                        self.assertTrue((document.parent / target.path).exists(), (document, link))
            completed = subprocess.run(
                [sys.executable, "-I", "apps/build.py", "--help"],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            with self.assertRaises(FileExistsError):
                build_sdk(directory / "dist")

    def test_standalone_sdk_rejects_changed_source_and_private_members(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, contextlib.redirect_stdout(io.StringIO()):
            directory = Path(temporary)
            path = build_sdk(directory / "dist")
            with zipfile.ZipFile(path) as archive:
                original = {name: archive.read(name) for name in archive.namelist()}
            prefix = next(iter(original)).split("/", 1)[0] + "/"
            for private in (False, True):
                entries = dict(original)
                receipt = json.loads(entries[prefix + "sdk-source.json"])
                if private:
                    entries[prefix + "firmware.sb"] = b"forbidden private fixture"
                    receipt["files"]["firmware.sb"] = sha256(entries[prefix + "firmware.sb"])
                    entries[prefix + "sdk-source.json"] = json.dumps(receipt).encode()
                else:
                    entries[prefix + "apps/build.py"] += b"\nchanged after packaging"
                changed = directory / "changed.zip"
                with zipfile.ZipFile(changed, "w") as archive:
                    for name, data in entries.items():
                        archive.writestr(name, data)
                with (
                    self.subTest(private=private),
                    self.assertRaisesRegex(
                        ValueError, "private/build input" if private else "source checksum differs"
                    ),
                ):
                    verify_sdk_archive(changed)

    def test_platform_readmes_have_working_local_links_after_extraction(self) -> None:
        entries = {"SDK/" + name: data for name, data in sdk_entries("3.1.0").items()}
        entries["README.md"] = platform_readme("3.1.0", "3.1.50")
        entries["README.zh-CN.md"] = platform_readme_chinese("3.1.0", "3.1.50")
        entries["maintenance/README.md"] = (ROOT / "migration/ARCHIVE_USER.md").read_bytes()
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            archive = directory / "documentation.zip"
            with zipfile.ZipFile(archive, "w") as stream:
                for name, data in entries.items():
                    stream.writestr(name, data)
            extracted = directory / "unpacked"
            with zipfile.ZipFile(archive) as stream:
                stream.extractall(extracted)
            for name in ("README.md", "README.zh-CN.md"):
                document = extracted / name
                links = re.findall(r"\[[^\]\n]*\]\(([^\s)]+)\)", document.read_text())
                self.assertTrue(links)
                for link in links:
                    target = urlsplit(link)
                    if not target.scheme and target.path:
                        self.assertTrue((document.parent / target.path).is_file(), (name, link))

    def test_native_receipt_cannot_bypass_recovery_checks_with_old_directory_name(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "platform.zip"
            entries = native_members()
            del entries["receipts/shell.json"]
            archive_at(path, entries, version="2.2.5")
            with self.assertRaisesRegex(ValueError, "version differs"):
                verify_archive(path)

    def test_target_newlib_report_retains_execution_scope_and_exact_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sdk-checks").mkdir()
            data = (
                b'{"status":"PASS","arm_newlib_execution":true,'
                b'"original_os_execution":false,"stdio_modes_per_namespace":13}\n'
            )
            (root / "sdk-checks/newlib-modes.json").write_bytes(data)
            reproduction: dict[str, object] = {
                "target_newlib_contracts": {
                    "result": "pass",
                    "report": "sdk-checks/newlib-modes.json",
                    "original_os_execution": False,
                }
            }
            receipt, preserved = target_newlib_contracts(root, reproduction)
            self.assertEqual(preserved, data)
            self.assertEqual(receipt["report"], "receipts/target-newlib.json")
            self.assertEqual(receipt["sha256"], sha256(data))
            self.assertIs(receipt["original_os_execution"], False)

    def test_target_newlib_evidence_cannot_claim_failure_or_original_os_execution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sdk-checks").mkdir()
            report: dict[str, object] = {
                "status": "PASS",
                "arm_newlib_execution": True,
                "original_os_execution": False,
            }
            contract: dict[str, object] = {
                "result": "pass",
                "report": "sdk-checks/newlib-modes.json",
                "original_os_execution": False,
            }
            for key, value in (
                ("status", "FAIL"),
                ("arm_newlib_execution", False),
                ("original_os_execution", True),
            ):
                (root / "sdk-checks/newlib-modes.json").write_text(
                    json.dumps({**report, key: value})
                )
                with self.subTest(report_field=key), self.assertRaises(ValueError):
                    target_newlib_contracts(root, {"target_newlib_contracts": contract})
            (root / "sdk-checks/newlib-modes.json").write_text(json.dumps(report))
            for key, value in (
                ("result", "fail"),
                ("report", "../unrelated.json"),
                ("original_os_execution", True),
            ):
                with self.subTest(receipt_field=key), self.assertRaises(ValueError):
                    target_newlib_contracts(
                        root, {"target_newlib_contracts": {**contract, key: value}}
                    )

    def test_archive_requires_matching_target_newlib_evidence_for_current_packages(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "platform.zip"
            name = "receipts/target-newlib.json"
            report: dict[str, object] = {
                "status": "PASS",
                "arm_newlib_execution": True,
                "original_os_execution": False,
            }
            data = json.dumps(report).encode()
            contract: dict[str, object] = {
                "result": "pass",
                "original_os_execution": False,
                "report": name,
                "sha256": sha256(data),
            }
            record: dict[str, object] = {"version": "2.2.5", "target_newlib_contracts": contract}
            entries = members()
            entries["build.json"] = json.dumps(record).encode()
            entries[name] = data
            archive_at(path, entries, version="2.2.5")
            verify_archive(path)

            missing = dict(entries)
            del missing[name]
            archive_at(path, missing, version="2.2.5")
            with self.assertRaisesRegex(ValueError, "missing its target-newlib"):
                verify_archive(path)
            missing["build.json"] = b'{"version":"2.2.5"}'
            archive_at(path, missing, version="2.2.5")
            with self.assertRaisesRegex(ValueError, "missing its target-newlib"):
                verify_archive(path)
            del missing["build.json"]
            archive_at(path, missing, version="2.2.5")
            with self.assertRaisesRegex(ValueError, "missing its target-newlib"):
                verify_archive(path)
            missing[name] = data
            archive_at(path, missing, version="2.2.5")
            with self.assertRaisesRegex(ValueError, "missing its target-newlib"):
                verify_archive(path)

            # Recomputed archive checksums do not repair an inconsistent build receipt.
            for key, value in (
                ("result", "fail"),
                ("original_os_execution", True),
                ("report", "receipts/unrelated.json"),
                ("sha256", "0" * 64),
            ):
                changed = {**record, "target_newlib_contracts": {**contract, key: value}}
                entries["build.json"] = json.dumps(changed).encode()
                archive_at(path, entries, version="2.2.5")
                with (
                    self.subTest(receipt_field=key),
                    self.assertRaisesRegex(ValueError, "target-newlib report differs"),
                ):
                    verify_archive(path)

            for key, value in (
                ("status", "FAIL"),
                ("arm_newlib_execution", False),
                ("original_os_execution", True),
            ):
                changed_data = json.dumps({**report, key: value}).encode()
                entries[name] = changed_data
                changed = {
                    **record,
                    "target_newlib_contracts": {**contract, "sha256": sha256(changed_data)},
                }
                entries["build.json"] = json.dumps(changed).encode()
                archive_at(path, entries, version="2.2.5")
                with (
                    self.subTest(report_field=key),
                    self.assertRaisesRegex(ValueError, "target-newlib report differs"),
                ):
                    verify_archive(path)

    def test_receipts_normalize_the_known_external_toolchain_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "checkout"
            external = Path(directory) / "shared" / "sysroot"
            build_dir = root / "build" / "release"
            receipt = {
                "commands": [
                    str(external / "usr/include/newlib"),
                    "-L" + str(external / "usr/lib/arm-none-eabi/newlib"),
                    str(root / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"),
                    str(build_dir / "runtime/module.o"),
                    str(external) + "-unrelated/private-file",
                    str(Path(directory) / "unknown/private-file"),
                ]
            }
            with (
                patch("tools.bundle_platform.ROOT", root),
                patch.object(Path, "resolve", return_value=external),
            ):
                actual = portable(receipt, build_dir)
            self.assertEqual(
                actual,
                {
                    "commands": [
                        "$ASPEX_SOURCE/toolchain/sysroot/usr/include/newlib",
                        "-L$ASPEX_SOURCE/toolchain/sysroot/usr/lib/arm-none-eabi/newlib",
                        "$ASPEX_SOURCE/toolchain/sysroot/usr/bin/arm-none-eabi-gcc",
                        "$ASPEX_BUILD/runtime/module.o",
                        receipt["commands"][4],
                        receipt["commands"][5],
                    ]
                },
            )

    def test_rebuilt_sdk_cannot_replace_a_published_app_version(self) -> None:
        original = executable()
        history: dict[str, object] = {
            "schema": "aspex.published-applications.v1",
            "applications": [{"app_id": 9, "app_version": 0x10000, "sha256": sha256(original)}],
        }
        check_published_application(original, history)
        check_published_application(executable(0x10001, code=0xE3A00000), history)
        with self.assertRaisesRegex(ValueError, "newer app version"):
            check_published_application(executable(code=0xE3A00000), history)

    def test_original_app_and_program_wrappers_cannot_enter_the_platform(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "platform.zip"
            entries = members()
            entries["apps/example.axf"] = executable()
            for suffix in (".axapp", ".hpapp", ".ppl", ".PPL", ".hpprgm"):
                wrapped = {
                    **entries,
                    "apps/example" + suffix: app_distribution(executable()).item.message,
                }
                archive_at(path, wrapped)
                with (
                    self.subTest(suffix=suffix),
                    self.assertRaisesRegex(ValueError, "Legacy original-App/PPL"),
                ):
                    verify_archive(path)

    def test_native_archive_binds_the_embedded_recovery_and_shell_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "platform.zip"
            entries = native_members()
            archive_at(path, entries, version="3.0.0")
            verify_archive(path)
            for name in ("bootstrap/addon.bin", "bootstrap/build.json", "receipts/shell.json"):
                changed = dict(entries)
                del changed[name]
                archive_at(path, changed, version="3.0.0")
                with (
                    self.subTest(missing=name),
                    self.assertRaisesRegex(ValueError, "missing resident"),
                ):
                    verify_archive(path)
            # Even a coherently rehashed receipt cannot claim a nonexistent
            # recovery image is embedded in the permanent Bootstrap bytes.
            changed = dict(entries)
            changed["bootstrap/addon.bin"] = b"bootstrap without recovery"
            bootstrap = json.loads(changed["bootstrap/build.json"])
            bootstrap["binary_sha256"] = sha256(changed["bootstrap/addon.bin"])
            changed["bootstrap/build.json"] = json.dumps(bootstrap).encode()
            archive_at(path, changed, version="3.0.0")
            with self.assertRaisesRegex(ValueError, "recovery payload differs"):
                verify_archive(path)
            changed = dict(entries)
            shell = json.loads(changed["receipts/shell.json"])
            shell["original_os_execution"] = True
            changed["receipts/shell.json"] = json.dumps(shell).encode()
            receipt = json.loads(changed["build.json"])
            receipt["host_shell_contracts"]["sha256"] = sha256(changed["receipts/shell.json"])
            changed["build.json"] = json.dumps(receipt).encode()
            archive_at(path, changed, version="3.0.0")
            with self.assertRaisesRegex(ValueError, "execution scope"):
                verify_archive(path)

    def test_recovery_requires_the_runtime_floor_and_immutable_exact_bytes(self) -> None:
        entries = native_members()
        bootstrap = json.loads(entries["bootstrap/build.json"])
        binary, runtime = entries["bootstrap/addon.bin"], entries["runtime/aspex-runtime.axrt"]
        validate_recovery(bootstrap, binary, runtime)
        for key, value in (("bytes", 1), ("sha256", "0" * 64), ("immutable", False)):
            changed = {
                **bootstrap,
                "recovery_runtime": {**bootstrap["recovery_runtime"], key: value},
            }
            with (
                self.subTest(field=key),
                self.assertRaisesRegex(ValueError, "recovery payload differs"),
            ):
                validate_recovery(changed, binary, runtime)
        for changed in (
            {**bootstrap, "abi": {"major": 1, "minor": 2}},
            {**bootstrap, "minimum_runtime": 0x20205},
        ):
            with self.assertRaisesRegex(ValueError, "ABI 1.3"):
                validate_recovery(changed, binary, runtime)

    def test_host_maintenance_version_keeps_the_explicit_native_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pyproject.toml").write_text(
                '[project]\nversion = "2.1.1"\n[tool.aspex]\nruntime-version = "2.1.0"\n'
            )
            with patch("tools.bundle_platform.ROOT", root):
                version, native = release_version()
            self.assertEqual(version, "2.1.1")
            self.assertEqual(native, 0x20100)
            self.assertEqual(release_runtime(bytes(package()), native)["module_version"], native)
            with self.assertRaisesRegex(ValueError, "configured native version"):
                release_runtime(bytes(package(module_version=0x20101)), native)

    def test_public_package_refuses_private_and_unsafe_paths(self) -> None:
        for name in (
            "inputs/firmware.sb",
            "SDK/toolchain/sysroot/usr/bin/arm-none-eabi-gcc",
            "SDK/toolchain/packages/compiler.deb",
            "trace.disasm.txt",
            "logs/run.log",
            "symbols/module.o",
            "SDK/newlib/libc.a",
            "snapshot.bin",
            "../LICENSE",
            "/LICENSE",
            "SDK/../LICENSE",
            "SDK\\LICENSE",
            "C:LICENSE",
            "SDK//LICENSE",
            "SDK/./LICENSE",
            "README\x00.md",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                public_member(name)
        for name in ("bootstrap/addon.bin", "SDK/toolchain/packages.json", "symbols/hello.elf"):
            public_member(name)

    def test_archive_validates_hashes_required_notices_and_runtime_format(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "platform.zip"
            entries = members()
            archive_at(path, entries)
            result = verify_archive(path)
            self.assertEqual(result["members"], 6)
            self.assertEqual(result["sha256"], sha256(path.read_bytes()))
            damaged = dict(entries, LICENSE=b"changed after checksum generation")
            archive_at(path, damaged, checksums(entries))
            with self.assertRaisesRegex(ValueError, "checksum differs"):
                verify_archive(path)
            empty_notice = dict(entries)
            empty_notice["licenses/newlib.txt"] = b""
            archive_at(path, empty_notice)
            with self.assertRaisesRegex(ValueError, "license notice is empty"):
                verify_archive(path)
            missing_notice = dict(entries)
            del missing_notice["licenses/LICENSE.FatFs"]
            archive_at(path, missing_notice)
            with self.assertRaisesRegex(ValueError, "license notice is missing"):
                verify_archive(path)
            bad_runtime = dict(entries)
            bad_runtime["runtime/aspex-runtime.axrt"] = b"not an AXRT package"
            archive_at(path, bad_runtime)
            with self.assertRaises(ValueError):
                verify_archive(path)

    def test_checksum_list_cannot_hide_extra_members_or_include_firmware(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "platform.zip"
            entries = members()
            changed = dict(entries)
            changed["firmware.sb"] = b"private input fixture"
            archive_at(path, changed, checksums(entries))
            with self.assertRaisesRegex(ValueError, "members differ"):
                verify_archive(path)
            archive_at(path, changed)
            with self.assertRaisesRegex(ValueError, "private/build input"):
                verify_archive(path)
            duplicate = checksums(entries) + checksums({"LICENSE": entries["LICENSE"]})
            archive_at(path, entries, duplicate)
            with self.assertRaisesRegex(ValueError, "Duplicate platform checksum"):
                verify_archive(path)

    def test_sdk_contains_its_build_sources_and_complete_license_inputs(self) -> None:
        entries = sdk_entries("3.0.0")
        self.assertTrue(set(SDK_FILES).issubset(entries))
        self.assertTrue(set(LICENSE_FILES).issubset(entries))
        for members in (*LIBRARIES.values(), *LIBRARY_HEADERS.values()):
            for name in members:
                self.assertEqual(entries[name], (ROOT / name).read_bytes(), name)
        for name in (
            "apps/src/common.h",
            "apps/src/hello.c",
            "apps/src/tally.c",
            "apps/generate_resources.py",
            "sdk/include/aspex_sdk.h",
            "sdk/include/aspex_text.h",
            "sdk/include/aspex_unicode.h",
            "sdk/include/aspex_cpp.hpp",
            "sdk/include/aspex_sync.hpp",
            "sdk/src/cpp_port.cpp",
            "sdk/cpp_profile.py",
            "toolchain/install_cpp.py",
            "toolchain/cpp-packages.json",
            "sdk/examples/cpp-hello/main.cpp",
            "sdk/examples/cpp-sync/main.cpp",
            "sdk/examples/cpp-sync/manifest.json",
            "sdk/examples/cpp-sync/README.md",
            "sdk/newlib_workers_profile.py",
            "sdk/newlib-workers.md",
            "sdk/src/newlib_threads.c",
            "sdk/src/newlib_threads_internal.h",
            "sdk/src/c_worker_arena.c",
            "sdk/src/c_worker_arena.h",
            "sdk/src/newlib_workers_config.c",
            "sdk/include/aspex_c_workers.h",
            "sdk/examples/c-workers/main.c",
            "sdk/examples/c-workers/manifest.json",
            "sdk/examples/c-workers/README.md",
            "toolchain/build_newlib_threads.py",
            "toolchain/newlib-threads.json",
            "sdk/include/ax_softgfx.h",
            "sdk/include/ax_mathui.h",
            "sdk/include/ax_mathdoc.h",
            "sdk/include/ax_mathedit.h",
            "sdk/natural-math.md",
            "sdk/examples/natural-math/main.c",
            "sdk/examples/natural-math/manifest.json",
            "sdk/examples/natural-math/README.md",
            "sdk/examples/natural-math/check_natural_arm.py",
            "sdk/tests/check_mathedit_arm.py",
            "sdk/tests/mathedit_arm_fixture.c",
            "sdk/tests/math_linkage.cpp",
            "sdk/examples/optional-libraries/main.c",
            "sdk/examples/optional-libraries/tests/check_optional_arm.py",
            "sdk/optional-libraries.md",
            "sdk/README.zh-CN.md",
            "sdk/paged-memory.md",
            "sdk/large-applications.md",
            "sdk/tests/check_paged.py",
            "sdk/tests/paged_test.c",
            "sdk/overlays.md",
            "sdk/overlay.ld",
            "sdk/build_overlay.py",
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
            "sdk/include/ax_overlay.h",
            "sdk/include/aspex_executable_memory_service.h",
            "sdk/src/ax_overlay.c",
            "sdk/tests/check_overlay.py",
            "sdk/tests/overlay.c",
            "sdk/include/aspex_objects.h",
            "sdk/examples/original-objects/main.c",
            "sdk/examples/threads/main.c",
            "sdk/include/ax_sync.h",
            "sdk/src/ax_sync.c",
            "sdk/synchronization.md",
            "sdk/examples/sync-progress/main.c",
            "sdk/examples/sync-progress/manifest.json",
            "sdk/examples/sync-progress/README.md",
            "sdk/tests/sync_test.c",
            "sdk/tests/sync_example_test.c",
            "sdk/examples/memory-benchmark/main.c",
            "sdk/examples/memory-benchmark/manifest.json",
            "services/examples/storage.c",
        ):
            self.assertTrue(entries[name], name)
        for name in entries:
            public_member("SDK/" + name)
        manifest = json.loads((ROOT / "apps/manifest.json").read_text())
        for app in manifest["apps"]:
            for source in app.get("sources", [app.get("source")]):
                directory = (ROOT / "apps" / source).resolve().parent
                for header in directory.iterdir():
                    if header.is_file() and header.suffix in {".h", ".hpp"}:
                        name = header.relative_to(ROOT).as_posix()
                        self.assertEqual(entries[name], header.read_bytes(), name)
        self.assertGreater(len(entries["sdk/licenses/newlib.txt"]), 1000)
        self.assertNotIn("apps/src/files.c", entries)
        self.assertFalse(any(name.startswith("companions/") for name in entries))
        natural = json.loads(entries["sdk/examples/natural-math/manifest.json"])["apps"][0]
        self.assertEqual(natural["sdk_libraries"], ["mathui", "softgfx", "uikit"])
        self.assertNotIn("cxx_profile", natural)

    def test_sdk_guides_have_closed_links_and_a_content_receipt(self) -> None:
        entries = sdk_entries("3.1.0")
        receipt = json.loads(entries["sdk-source.json"])
        self.assertEqual(receipt["schema"], "aspex.sdk.source-kit.v1")
        self.assertEqual(
            receipt["files"],
            {name: sha256(data) for name, data in entries.items() if name != "sdk-source.json"},
        )
        self.assertFalse(receipt["includes_toolchain_or_firmware"])
        self.assertFalse(receipt["packaging_executes_original_os"])
        revision = receipt["source"]["revision"]
        self.assertRegex(revision, r"^[0-9a-f]{40,64}$")
        self.assertIn(b"sdk/README.zh-CN.md", entries["README.zh-CN.md"])
        self.assertIn(b"paged", entries["README.md"])
        self.assertIn(b"ax_mathdoc.h", entries["sdk/optional-libraries.md"])
        self.assertIn(
            f"/blob/{revision}/docs/acceptance/cpp-30106.md".encode(),
            entries["sdk/examples/cpp-hello/README.md"],
        )
        for name, data in entries.items():
            if not name.endswith(".md"):
                continue
            for match in re.finditer(r"\[[^\]\n]*\]\(([^\s)]+)\)", data.decode()):
                target = urlsplit(match[1])
                if target.scheme or not target.path:
                    continue
                destination = (ROOT / name).parent.joinpath(target.path).resolve()
                self.assertTrue(destination.is_relative_to(ROOT), (name, match[1]))
                relative = destination.relative_to(ROOT).as_posix()
                self.assertTrue(
                    relative in entries or any(key.startswith(relative + "/") for key in entries),
                    (name, match[1]),
                )

    def test_sdk_core_tutorials_are_readable_offline(self) -> None:
        entries = sdk_entries("3.1.0")
        self.assertTrue(entries["apps/README.md"])
        self.assertIn(b"](../apps/README.md)", entries["sdk/README.md"])
        for language in ("development", "zh-CN"):
            for guide in ("hello-world.md", "file-services.md", "native-app-distribution.md"):
                name = f"docs/{language}/{guide}"
                self.assertTrue(entries[name], name)
            tutorial = entries[f"docs/{language}/hello-world.md"]
            self.assertIn(b"](file-services.md)", tutorial)
            self.assertIn(b"](native-app-distribution.md)", tutorial)
            self.assertIn(b"](../../apps/src/hello.c)", tutorial)
            self.assertIn(b"](../../sdk/README", tutorial)
        self.assertTrue(entries["docs/development/icons.md"])
        self.assertIn(b"](icons.md)", entries["docs/development/hello-world.md"])
        self.assertIn(b"](../docs/development/file-services.md)", entries["sdk/README.md"])
        for readme, language in (("README.md", "development"), ("README.zh-CN.md", "zh-CN")):
            for guide in ("hello-world.md", "file-services.md", "native-app-distribution.md"):
                self.assertIn(f"](docs/{language}/{guide})".encode(), entries[readme])
        self.assertIn(b"](docs/development/icons.md)", entries["README.md"])

    def test_sdk_omitted_guide_links_preserve_fragments_and_reject_missing_sources(self) -> None:
        revision = "1" * 40
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "docs").mkdir()
            (root / "docs/detail.md").write_text("# Details\n")
            source = (
                b'[Local](local.md) [Details](../docs/detail.md#details "More")\n'
                b"```md\n[Example](not-a-guide.md)\n```\n"
            )
            entries = {"sdk/guide.md": source, "sdk/local.md": b"# Local\n"}
            with patch("tools.bundle_platform.ROOT", root):
                actual = sdk_document_links(entries, revision)
                self.assertIn(b"[Local](local.md)", actual["sdk/guide.md"])
                self.assertIn(
                    f'/blob/{revision}/docs/detail.md#details "More")'.encode(),
                    actual["sdk/guide.md"],
                )
                self.assertIn(b"[Example](not-a-guide.md)", actual["sdk/guide.md"])
                for target, message in (
                    ("missing.md", "no source target"),
                    ("../../outside.md", "escapes its source tree"),
                ):
                    with self.subTest(target=target), self.assertRaisesRegex(ValueError, message):
                        sdk_document_links(
                            {"sdk/guide.md": f"[Invalid]({target})".encode()}, revision
                        )
                with self.assertRaisesRegex(ValueError, "exact source revision"):
                    sdk_document_links(entries, "main")

    def test_extracted_sdk_commands_import_without_the_repository(self) -> None:
        entries = sdk_entries("3.0.0")
        with tempfile.TemporaryDirectory() as temporary:
            kit = Path(temporary) / "SDK"
            for name, data in entries.items():
                path = kit / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            for script in (
                "apps/build.py",
                "apps/generate_resources.py",
                "sdk/build_libraries.py",
                "sdk/build_overlay.py",
                "sdk/examples/overlay-pipeline/build_pipeline.py",
                "sdk/examples/paged-analysis/build_analysis.py",
                "sdk/examples/paged-analysis/check_analysis_arm.py",
                "sdk/tests/check_overlay.py",
                "sdk/tests/check_paged.py",
                "sdk/examples/optional-libraries/tests/check_optional_arm.py",
                "sdk/examples/natural-math/check_natural_arm.py",
                "sdk/tests/check_mathedit_arm.py",
                "runtime/tools/axf.py",
                "tools/axrt.py",
                "toolchain/install.py",
                "toolchain/install_cpp.py",
            ):
                completed = subprocess.run(
                    [sys.executable, "-I", str(kit / script), "--help"],
                    cwd=temporary,
                    capture_output=True,
                    text=True,
                    check=False,
                    env=dict(os.environ, PYTHONPATH="", PYTHONDONTWRITEBYTECODE="1"),
                )
                self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            overlay = subprocess.run(
                [sys.executable, "-I", str(kit / "sdk/tests/check_overlay.py")],
                cwd=temporary,
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, PYTHONPATH="", PYTHONDONTWRITEBYTECODE="1"),
            )
            self.assertEqual(overlay.returncode, 0, overlay.stdout + overlay.stderr)
            self.assertIn("overlay checks=41 PASS", overlay.stdout)
            paged = subprocess.run(
                [sys.executable, "-I", str(kit / "sdk/tests/check_paged.py")],
                cwd=temporary,
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, PYTHONPATH="", PYTHONDONTWRITEBYTECODE="1"),
            )
            self.assertEqual(paged.returncode, 0, paged.stdout + paged.stderr)
            self.assertIn("1500 random file-backed operations", paged.stdout)
            self.assertIn("cleanup PASS", paged.stdout)
            output = Path(temporary) / "Resources/sdk-large.dat"
            command = [
                sys.executable,
                "-I",
                str(kit / "apps/generate_resources.py"),
                "--output",
                str(output),
            ]
            generated = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertEqual(generated.returncode, 0, generated.stdout + generated.stderr)
            self.assertEqual(output.read_bytes(), resource_bytes())
            attempted = subprocess.run(command, capture_output=True, text=True, check=False)
            self.assertNotEqual(attempted.returncode, 0)
            self.assertEqual(output.read_bytes(), resource_bytes())
            manifest = json.loads(entries["apps/manifest.json"])
            for row in manifest["apps"]:
                for source in row.get("sources", [row.get("source")]):
                    self.assertTrue((kit / "apps" / source).is_file(), source)

    def test_collection_excludes_fixtures_and_checks_exact_application_receipts(self) -> None:
        entries = native_members()
        application = executable()
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            artifacts = {
                "bootstrap/addon.bin": entries["bootstrap/addon.bin"],
                "bootstrap/addon.elf": b"bootstrap symbol ELF fixture",
                "runtime/aspex-runtime.axrt": entries["runtime/aspex-runtime.axrt"],
                "runtime-build/aspex-runtime.elf": b"Runtime symbol ELF fixture",
                "apps/example.axf": application,
            }
            for name, data in artifacts.items():
                path = directory / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            for name in (
                "bootstrap/symbols.txt",
                "runtime-build/symbols.txt",
                "app-build/example.elf",
            ):
                path = directory / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"exact symbols fixture")
            bootstrap = json.loads(entries["bootstrap/build.json"])
            bootstrap.update(
                sources={},
                runtime_linked=False,
                applications_linked=[],
                elf_sha256=sha256(artifacts["bootstrap/addon.elf"]),
            )
            runtime = {
                "sources": {},
                "applications_linked": [],
                "sha256": sha256(artifacts["runtime/aspex-runtime.axrt"]),
                "elf_sha256": sha256(artifacts["runtime-build/aspex-runtime.elf"]),
            }
            record = {
                "artifact": "example",
                "app_id": 9,
                "app_version": 0x10000,
                "sha256": sha256(application),
                "file_bytes": len(application),
                "elf_sha256": sha256(b"exact symbols fixture"),
                "core_link_inputs": [],
                "test_only": False,
            }
            apps = {
                "source_sha256": {},
                "core_link_inputs": [],
                "applications": [
                    record,
                    {"artifact": "fixture-not-distributed", "test_only": True},
                ],
            }
            reproduced = {
                "schema": "aspex.reproducible-build.v1",
                "status": "built-and-host-contracts-passed",
                "deliverable_sha256": {name: sha256(data) for name, data in artifacts.items()},
                "applications": [record],
                "independent_build_check": {},
                "host_loader_contracts": {},
                "host_shell_contracts": {"result": "pass", "report": "shell-checks.json"},
                "target_newlib_contracts": {
                    "result": "pass",
                    "original_os_execution": False,
                    "report": "sdk-checks/newlib-modes.json",
                },
            }
            shell = json.loads(entries["receipts/shell.json"])
            shell["source_sha256"] = {}
            files = {
                "bootstrap/build.json": bootstrap,
                "runtime-build/build.json": runtime,
                "app-build/build-report.json": apps,
                "reproduce.json": reproduced,
                "shell-checks.json": shell,
                "sdk-checks/newlib-modes.json": json.loads(entries["receipts/target-newlib.json"]),
            }
            for name, value in files.items():
                path = directory / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(value))
            with (
                patch("tools.bundle_platform.release_version", return_value=("3.0.0", 0x30000)),
                patch("tools.bundle_platform.sdk_entries", return_value={}),
                patch("tools.bundle_platform.maintenance_entries", return_value=({}, {})),
            ):
                version, collected = collect(directory, None)
                self.assertEqual(version, "3.0.0")
                self.assertIn("apps/example.axf", collected)
                self.assertNotIn("apps/fixture-not-distributed.axf", collected)
                self.assertIn("Resources/sdk.txt", collected)
                self.assertEqual(collected["Resources/sdk-large.dat"], resource_bytes())
                self.assertIn("receipts/shell.json", collected)
                self.assertIn("README.zh-CN.md", collected)
                self.assertFalse(
                    any(name.lower().endswith((".axapp", ".hpapp", ".ppl")) for name in collected)
                )
                with (
                    patch("tools.bundle_platform.release_version", return_value=("3.1.0", 0x30000)),
                    self.assertRaisesRegex(ValueError, "matched complete native qualification"),
                ):
                    collect(directory, None)
                reproduced["applications"] = [{**record, "app_version": 0x10001}]
                (directory / "reproduce.json").write_text(json.dumps(reproduced))
                with self.assertRaisesRegex(ValueError, "identity/link independence"):
                    collect(directory, None)

    def test_large_resource_fixture_has_fixed_bytes_and_bounded_generator_chunks(self) -> None:
        chunks = list(resource_chunks())
        self.assertEqual(RESOURCE_BYTES, 1024 * 1024 + 513)
        self.assertTrue(all(len(chunk) == 512 for chunk in chunks[:-1]))
        self.assertEqual(len(chunks[-1]), 1)
        data = b"".join(chunks)
        self.assertEqual(len(data), RESOURCE_BYTES)
        self.assertEqual(
            sha256(data), "f343f951c6654e63833de5db7e77ac266fa721ed4477f76437f5611c08759050"
        )
        self.assertEqual(data, resource_bytes())
        public_member("Resources/sdk-large.dat")
        with self.assertRaisesRegex(ValueError, "private/build input"):
            public_member("Resources/sdk-large.bin")

    def test_packaged_large_resource_matches_the_target_executed_fixture(self) -> None:
        entries = native_members()
        entries["Resources/sdk-large.dat"] = resource_bytes()
        with tempfile.TemporaryDirectory() as temporary:
            archive = Path(temporary) / "Aspex.zip"
            archive_at(archive, entries, version="3.0.0")
            verify_archive(archive)
            entries["Resources/sdk-large.dat"] = b"changed after target validation"
            archive_at(archive, entries, version="3.0.0")
            with self.assertRaisesRegex(ValueError, "target-newlib tested fixture"):
                verify_archive(archive)

    def test_stale_compiled_source_is_rejected_before_release(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "runtime.c"
            source.write_bytes(b"source used for the accepted binary")
            receipt: dict[str, object] = {"sources": {"runtime.c": sha256(source.read_bytes())}}
            with patch("tools.bundle_platform.ROOT", root):
                check_sources(receipt, "sources")
                source.write_bytes(b"changed after building")
                with self.assertRaisesRegex(ValueError, "checksum differs"):
                    check_sources(receipt, "sources")

    def test_publication_is_complete_and_never_overwrites_an_existing_package(self) -> None:
        entries = members()
        entries["SHA256SUMS"] = checksums(entries)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            with (
                patch("tools.bundle_platform.collect", return_value=("2.1.0", entries)),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                archive = build(output / "input", output / "dist")
                original = archive.read_bytes()
                self.assertEqual(verify_archive(archive)["members"], 6)
                self.assertEqual(
                    archive.with_suffix(".zip.sha256").read_text(encoding="ascii"),
                    f"{sha256(original)}  {archive.name}\n",
                )
                with self.assertRaises(FileExistsError):
                    build(output / "input", output / "dist")
                self.assertEqual(archive.read_bytes(), original)
                self.assertEqual(
                    sorted(path.name for path in archive.parent.iterdir()),
                    [archive.name, archive.name + ".sha256"],
                )


if __name__ == "__main__":
    unittest.main()
