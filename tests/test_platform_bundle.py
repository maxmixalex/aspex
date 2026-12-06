"""Public platform packages must retain licenses and exclude private inputs."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from catalog.tools.hpapp import package as app_distribution
from tests.test_axrt import package
from tests.test_distribution import executable
from tools.bundle_platform import (
    LICENSE_FILES,
    SDK_FILES,
    build,
    check_published_application,
    check_sources,
    portable,
    public_member,
    release_runtime,
    release_version,
    sdk_entries,
    sha256,
    target_newlib_contracts,
    verify_archive,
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

    def test_complete_app_distribution_matches_the_independent_executable(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "platform.zip"
            entries = members()
            entries["apps/example.axf"] = executable()
            entries["apps/example.axapp"] = app_distribution(executable()).item.message
            archive_at(path, entries)
            self.assertEqual(verify_archive(path)["members"], 8)
            entries["apps/example.axf"] = executable(0x10001)
            archive_at(path, entries)
            with self.assertRaisesRegex(ValueError, "differs from its independent AXF"):
                verify_archive(path)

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
        entries = sdk_entries("2.1.0")
        self.assertTrue(set(SDK_FILES).issubset(entries))
        self.assertTrue(set(LICENSE_FILES).issubset(entries))
        for name in (
            "apps/src/common.h",
            "apps/src/hello.c",
            "apps/src/tally.c",
            "sdk/include/aspex_sdk.h",
            "sdk/include/aspex_text.h",
            "services/examples/storage.c",
        ):
            self.assertTrue(entries[name], name)
        for name in entries:
            public_member("SDK/" + name)
        self.assertGreater(len(entries["sdk/licenses/newlib.txt"]), 1000)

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
