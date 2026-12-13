from __future__ import annotations

import hashlib
import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tools.json_data import decode_object, list_value, load_object, object_value, str_value
from tools.native_licenses import (
    ASSETS,
    INVENTORY,
    SCHEMA,
    binary_profile,
    collection_inputs,
    installed_package,
    verify_archive_licenses,
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def native_fixture(target_os: str = "linux") -> dict[str, bytes]:
    """Small format fixtures; these bytes are deliberately not executable code."""
    executable = "AspexManager.exe" if target_os == "windows" else "AspexManager"
    extension = "_rust.pyd" if target_os == "windows" else "_rust.abi3.so"
    marker = b"MZ" if target_os == "windows" else b"\x7fELF"
    native = marker + b"test fixture only"
    notice = b"Original test author; permission and disclaimer fixture.\n"
    group = "cryptography-50.0.0"
    profiles = {
        "groups": {group: {"files": [{"file": "test-license.txt", "sha256": digest(notice)}]}},
        "native_profiles": {
            target_os.title(): {
                extension: {
                    "package": "cryptography",
                    "version": "50.0.0",
                    "sha256": digest(native),
                }
            }
        },
    }
    profile_bytes = json.dumps(profiles).encode()
    entries: list[dict[str, object]] = []
    for path, component, kind in (
        (executable, "bootloader", "EXECUTABLE"),
        ("_internal/cryptography/" + extension, "crypto", "EXTENSION"),
    ):
        entries.append(
            {
                "path": path,
                "sha256": digest(native),
                "source_sha256": digest(native),
                "collection_source": "/build/" + path,
                "collection_resolved_source": "/build/" + path,
                "collection_type": kind,
                "collection_link": None,
                "component": component,
            }
        )
    notice_row = {"path": "licenses/desktop/test-license.txt", "sha256": digest(notice)}
    inventory = {
        "schema": SCHEMA,
        "platform": target_os.title(),
        "reviewed_sources": {
            "path": "licenses/desktop/manifest.json",
            "sha256": digest(profile_bytes),
        },
        "components": {
            "bootloader": {
                "origin": {"kind": "pyinstaller", "version": "6.22.3"},
                "notices": [notice_row],
            },
            "crypto": {
                "origin": {"kind": "wheel", "package": "cryptography", "version": "50.0.0"},
                "notices": [notice_row],
            },
        },
        "binaries": entries,
    }
    inventory_bytes = json.dumps(inventory).encode()
    return {
        executable: native,
        "_internal/cryptography/" + extension: native,
        "licenses/desktop/test-license.txt": notice,
        "licenses/desktop/manifest.json": profile_bytes,
        INVENTORY: inventory_bytes,
        "build.json": json.dumps(
            {
                "platform": target_os,
                "native_license_inventory_sha256": digest(inventory_bytes),
            }
        ).encode(),
    }


def replace_inventory(members: dict[str, bytes], record: dict[str, object]) -> None:
    data = json.dumps(record).encode()
    members[INVENTORY] = data
    build = decode_object(members["build.json"])
    build["native_license_inventory_sha256"] = digest(data)
    members["build.json"] = json.dumps(build).encode()


def verify(members: dict[str, bytes]) -> dict[str, object]:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name, content in members.items():
            archive.writestr("AspexManager/" + name, content)
    with zipfile.ZipFile(data) as archive:
        return verify_archive_licenses(archive)


class NativeLicenseClosure(unittest.TestCase):
    def test_downloaded_archives_need_no_host_package_database(self) -> None:
        with patch("tools.native_licenses.subprocess.run") as process:
            for system in ("linux", "windows"):
                result = verify(native_fixture(system))
                self.assertTrue(result["all_collected_native_files_covered"])
                self.assertEqual(result["native_binaries"], 2)
            process.assert_not_called()

    def test_an_uninventoried_native_dependency_is_rejected(self) -> None:
        members = native_fixture()
        members["_internal/libnew.so.1"] = b"\x7fELFnew dependency"
        with self.assertRaisesRegex(ValueError, "uncovered"):
            verify(members)

    def test_original_notices_cannot_be_missing_empty_or_replaced(self) -> None:
        for replacement in (None, b"", b"unrelated license"):
            members = native_fixture()
            path = "licenses/desktop/test-license.txt"
            if replacement is None:
                del members[path]
            else:
                members[path] = replacement
            with (
                self.subTest(replacement=replacement),
                self.assertRaisesRegex(ValueError, "notice"),
            ):
                verify(members)

    def test_native_bytes_and_inventory_are_bound_to_the_build(self) -> None:
        for path in ("_internal/cryptography/_rust.abi3.so", INVENTORY):
            members = native_fixture()
            members[path] += b"changed"
            with self.subTest(path=path), self.assertRaises(ValueError):
                verify(members)

    def test_forged_origin_source_or_original_profile_cannot_pass(self) -> None:
        for field, value in (("collection_source", ""), ("source_sha256", "0" * 64)):
            members = native_fixture()
            record = decode_object(members[INVENTORY])
            object_value(list_value(record["binaries"])[1])[field] = value
            replace_inventory(members, record)
            with self.subTest(field=field), self.assertRaises(ValueError):
                verify(members)
        members = native_fixture()
        record = decode_object(members[INVENTORY])
        component = object_value(object_value(record["components"])["crypto"])
        object_value(component["origin"])["kind"] = "unreviewed"
        replace_inventory(members, record)
        with self.assertRaisesRegex(ValueError, "provenance"):
            verify(members)

    def test_missing_required_notice_fails_even_with_other_notices(self) -> None:
        members = native_fixture()
        record = decode_object(members[INVENTORY])
        component = object_value(object_value(record["components"])["crypto"])
        component["notices"] = [{"path": "licenses/other.txt", "sha256": digest(b"other")}]
        members["licenses/other.txt"] = b"other"
        replace_inventory(members, record)
        with self.assertRaisesRegex(ValueError, "reviewed original"):
            verify(members)

    def test_uuid_package_requires_original_copyright_and_referenced_complete_texts(self) -> None:
        members = native_fixture()
        record = decode_object(members[INVENTORY])
        binary = b"\x7fELFuuid fixture only"
        copyright_name = "licenses/system/libuuid1/copyright"
        license_name = "licenses/system/common/GPL-2"
        members["_internal/libuuid.so.1"] = binary
        members[copyright_name] = (
            b"Original util-linux package copyright fixture.\n"
            b"See /usr/share/common-licenses/GPL-2 for the complete terms.\n"
        )
        members[license_name] = b"Complete referenced license fixture.\n"
        component = {
            "origin": {
                "kind": "dpkg",
                "package": "libuuid1",
                "version": "fixture",
                "source_package": "util-linux",
                "source_version": "fixture",
                "copyright": "/usr/share/doc/libuuid1/copyright",
            },
            "notices": [
                {"path": name, "sha256": digest(members[name])}
                for name in (copyright_name, license_name)
            ],
        }
        object_value(record["components"])["uuid"] = component
        list_value(record["binaries"]).append(
            {
                "path": "_internal/libuuid.so.1",
                "sha256": digest(binary),
                "source_sha256": digest(binary),
                "collection_source": "/lib/libuuid.so.1",
                "collection_resolved_source": "/lib/libuuid.so.1.3.0",
                "collection_type": "BINARY",
                "collection_link": None,
                "component": "uuid",
            }
        )
        replace_inventory(members, record)
        self.assertEqual(verify(members)["native_binaries"], 3)
        for notice, error in ((copyright_name, "copyright"), (license_name, "complete license")):
            component["notices"] = [
                {"path": name, "sha256": digest(members[name])}
                for name in (copyright_name, license_name)
                if name != notice
            ]
            replace_inventory(members, record)
            with self.subTest(notice=notice), self.assertRaisesRegex(ValueError, error):
                verify(members)

    def test_terminal_and_unused_codec_libraries_are_forbidden(self) -> None:
        for name in ("readline.so", "libreadline.so.8", "libtinfo.so.6", "PIL/_avif.pyd"):
            members = native_fixture()
            original = "_internal/cryptography/_rust.abi3.so"
            replacement = "_internal/" + name
            members[replacement] = members.pop(original)
            record = decode_object(members[INVENTORY])
            object_value(list_value(record["binaries"])[1])["path"] = replacement
            replace_inventory(members, record)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "forbidden"):
                verify(members)


class CollectionProvenance(unittest.TestCase):
    def receipt(self, directory: Path, rows: list[tuple[str, str, str]]) -> Path:
        path = directory / "COLLECT-00.toc"
        path.write_text(repr((rows,)), encoding="utf-8")
        return path

    def test_native_aliases_retain_the_real_source_and_collection_link(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = self.receipt(
                Path(temporary),
                [
                    ("vendor/library.so.1", "/host/lib/library.so.1", "BINARY"),
                    ("library.so.1", "vendor/library.so.1", "SYMLINK"),
                    ("vendor/library.so", "library.so.1", "SYMLINK"),
                    ("data.json", "/host/data.json", "DATA"),
                ],
            )
            collected = collection_inputs(path)
            self.assertEqual(len(collected), 3)
            self.assertTrue(
                all(item.source == Path("/host/lib/library.so.1") for item in collected)
            )
            self.assertEqual(collected[1].link_target, "vendor/library.so.1")
            self.assertEqual(collected[2].name, "vendor/library.so")

    def test_windows_destination_separators_are_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = self.receipt(Path(temporary), [(r"PIL\_imaging.pyd", "source.pyd", "EXTENSION")])
            self.assertEqual(collection_inputs(path)[0].name, "PIL/_imaging.pyd")

    def test_windows_dependency_case_preserves_one_exact_reviewed_identity(self) -> None:
        profiles: dict[str, object] = {"VCRUNTIME140.dll": {"sha256": "reviewed bytes"}}
        self.assertEqual(
            binary_profile(profiles, "vcruntime140.dll", "Windows")["sha256"], "reviewed bytes"
        )
        profiles["vcruntime140.dll"] = {"sha256": "ambiguous bytes"}
        with self.assertRaisesRegex(ValueError, "unambiguous"):
            binary_profile(profiles, "VCRUNTIME140.dll", "Windows")

    def test_invalid_symbolic_links_and_duplicate_destinations_fail(self) -> None:
        cases = (
            [("a.so", "a.so", "SYMLINK")],
            [("a.so", "../outside.so", "SYMLINK")],
            [("a.so", "source", "BINARY"), ("a.so", "other", "BINARY")],
        )
        with tempfile.TemporaryDirectory() as temporary:
            for rows in cases:
                with self.subTest(rows=rows), self.assertRaises(ValueError):
                    collection_inputs(self.receipt(Path(temporary), rows))

    def test_unowned_host_library_cannot_inherit_an_unrelated_license(self) -> None:
        missing = subprocess.CompletedProcess(["dpkg-query"], 1, "", "not installed")
        with patch("tools.native_licenses.subprocess.run", return_value=missing):
            with self.assertRaisesRegex(ValueError, "ownership"):
                installed_package(Path("/host/libssl.so.3"), ("libssl3t64",))

    def test_checkout_retains_exact_original_notice_bytes(self) -> None:
        manifest = load_object(ASSETS / "manifest.json")
        for group in object_value(manifest["groups"]).values():
            for item in list_value(object_value(group)["files"]):
                original = object_value(item)
                relative = str_value(original["file"])
                with self.subTest(notice=relative):
                    self.assertEqual(digest((ASSETS / relative).read_bytes()), original["sha256"])
                    self.assertTrue(str_value(original["source"]).startswith("https://"))


if __name__ == "__main__":
    unittest.main()
