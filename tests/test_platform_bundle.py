"""Public platform packages must retain licenses and exclude private inputs."""

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tests.test_axrt import package
from tools.bundle_platform import (
    LICENSE_FILES,
    SDK_FILES,
    build,
    check_sources,
    public_member,
    release_runtime,
    release_version,
    sdk_entries,
    sha256,
    verify_archive,
)


def members() -> dict[str, bytes]:
    return {
        "LICENSE": b"Aspex MIT license fixture",
        "licenses/newlib.txt": b"newlib notices fixture",
        "licenses/gcc-runtime-exception.txt": b"GCC runtime exception fixture",
        "runtime/aspex-runtime.axrt": bytes(package()),
    }


def checksums(entries: dict[str, bytes]) -> bytes:
    return "".join(f"{sha256(data)}  {name}\n" for name, data in sorted(entries.items())).encode()


def archive_at(path: Path, entries: dict[str, bytes], checksum: bytes | None = None) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in entries.items():
            archive.writestr("Aspex-2.1.0/" + name, data)
        archive.writestr(
            "Aspex-2.1.0/SHA256SUMS", checksums(entries) if checksum is None else checksum
        )


class PlatformDistribution(unittest.TestCase):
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
            self.assertEqual(result["members"], 5)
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
                self.assertEqual(verify_archive(archive)["members"], 5)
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
