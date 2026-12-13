"""Corresponding-source packages reject mismatched files and private inputs."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Protocol, cast

from runtime.tools.axf import parse as parse_application
from tests.test_axrt import package
from tests.test_distribution import executable
from tools.axrt import parse as parse_module

ROOT = Path(__file__).resolve().parents[1]


class BundleAPI(Protocol):
    def build_options(self, receipt: dict[str, object]) -> list[str]: ...
    def source_member(self, members: dict[str, bytes], name: str, data: bytes) -> None: ...
    def pinned_files(self, root: Path, identities: object) -> dict[str, bytes]: ...
    def tar_bytes(self, members: dict[str, bytes]) -> bytes: ...
    def zip_bytes(self, members: dict[str, bytes]) -> bytes: ...
    def validate_binaries(self, build: Path, receipt: dict[str, object]) -> dict[str, bytes]: ...


spec = importlib.util.spec_from_file_location(
    "compact_cas_bundle", ROOT / "companions/eigen-cas/compact/bundle.py"
)
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
bundler = cast(BundleAPI, module)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_fixture(root: Path, revision: int = 19148) -> dict[str, object]:
    axf, elf, rules = executable(), b"fixture ELF identity", b"generated rules"
    (root / "app").mkdir()
    (root / "app/eigen-cas.elf").write_bytes(elf)
    (root / "eigen-cas.axf").write_bytes(axf)
    (root / "source").mkdir()
    (root / "source/integral-rules.bin").write_bytes(rules)
    (root / "resources").mkdir()
    (root / "resources/integral-rules.bin").write_bytes(rules)
    modules: dict[str, object] = {}
    resources: dict[str, str] = {"integral-rules.bin": sha(rules)}
    math_names = (
        "acos",
        "asin",
        "atan",
        "cos",
        "cosh",
        "sin",
        "sinh",
        "tan",
        "tanh",
        "exp",
        "log",
        "pow",
        "sqrt",
        "ceil",
        "floor",
        "fabs",
        "fmod",
        "atan2",
        "erf",
        "erfc",
        "jn",
        "yn",
        "tgamma",
    )
    for name in (
        "engine",
        "ui",
        "eigensym",
        "nroots",
        "persistence",
        *("math-" + name for name in math_names),
        "math-j0",
        "math-j1",
        "math-y0",
        "math-y1",
    ):
        data = bytes(package(revision=revision))
        (root / "resources" / (name + ".axrt")).write_bytes(data)
        (root / name).mkdir()
        (root / name / (name + ".elf")).write_bytes(elf)
        modules[name] = {**parse_module(data), "elf_sha256": sha(elf)}
        resources[name + ".axrt"] = sha(data)
    parsed = parse_application(axf)
    return {
        "firmware_revision": revision,
        "application": {**parsed.metadata, "sha256": parsed.sha256, "elf_sha256": sha(elf)},
        "modules": modules,
        "resources": resources,
        "companion_sources": {
            "compact/" + name: sha((ROOT / "companions/eigen-cas/compact" / name).read_bytes())
            for name in (
                "math_ops.h",
                "phase.h",
                "eigensym_api.h",
                "nroots_api.h",
                "persistence.h",
                "bessel.h",
            )
        },
    }


class CompactBundleTests(unittest.TestCase):
    def test_source_rebuild_preserves_each_declared_profile(self) -> None:
        for revision in (17818, 19148):
            for policy in ("auto", "paged", "legacy-paged"):
                receipt: dict[str, object] = {
                    "firmware_revision": revision,
                    "jobs": 2,
                    "profile": {"matrix_policy": policy},
                }
                self.assertEqual(
                    bundler.build_options(receipt),
                    ["--revision", str(revision), "--jobs", "2", "--matrix-policy", policy],
                )

    def test_source_rebuild_rejects_unknown_profile(self) -> None:
        for change in (
            {"firmware_revision": 19147},
            {"jobs": 0},
            {"jobs": 5},
            {"profile": {"matrix_policy": "implicit"}},
        ):
            receipt: dict[str, object] = {
                "firmware_revision": 19148,
                "jobs": 1,
                "profile": {"matrix_policy": "auto"},
                **change,
            }
            with self.subTest(change=change), self.assertRaises(ValueError):
                bundler.build_options(receipt)

    def test_source_rebuild_rejects_missing_profile(self) -> None:
        with self.assertRaises(TypeError):
            bundler.build_options({})

    def test_complete_rev17818_resources_are_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            receipt = build_fixture(root, 17818)
            self.assertEqual(len(bundler.validate_binaries(root, receipt)), 34)

    def test_self_consistent_modules_cannot_change_declared_revision(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            receipt = build_fixture(root, 17818)
            receipt["firmware_revision"] = 19148
            with self.assertRaisesRegex(ValueError, "firmware revision differs"):
                bundler.validate_binaries(root, receipt)

    def test_public_include_fragment_retained_exactly(self) -> None:
        members: dict[str, bytes] = {}
        source = b"/* GPL include fragment */\nstatic int display_mode;\n"
        bundler.source_member(members, "compact/display_port.inc", source)
        self.assertEqual(members, {"compact/display_port.inc": source})

    def test_source_allowlist_rejects_private_and_binary_inputs(self) -> None:
        for name in ("firmware.sb", "nand.bin", "raw.log", "reverse.idb", "module.axrt"):
            members: dict[str, bytes] = {}
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "allowed public"):
                bundler.source_member(members, name, b"not public source")
            self.assertFalse(members)

    def test_archives_reject_unsafe_member_names(self) -> None:
        for name in ("../escape.c", "/absolute.c", "C:\\file.c", "a//file.c", "a/./file.c"):
            for create in (bundler.tar_bytes, bundler.zip_bytes):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "Unsafe"):
                    create({name: b"source"})

    def test_source_hashes_and_symlink_boundaries_are_checked(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "source"
            root.mkdir()
            (root / "main.c").write_bytes(b"original")
            self.assertEqual(
                bundler.pinned_files(root, {"main.c": sha(b"original")}), {"main.c": b"original"}
            )
            (root / "main.c").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "changed since"):
                bundler.pinned_files(root, {"main.c": sha(b"original")})
            outside = base / "outside.c"
            outside.write_bytes(b"external")
            (root / "escape.c").symlink_to(outside)
            with self.assertRaisesRegex(ValueError, "escapes"):
                bundler.pinned_files(root, {"escape.c": sha(b"external")})

    def test_archive_bytes_do_not_depend_on_input_order_or_file_metadata(self) -> None:
        first = {"b.c": b"second", "a.c": b"first"}
        second = dict(reversed(first.items()))
        self.assertEqual(bundler.tar_bytes(first), bundler.tar_bytes(second))
        self.assertEqual(bundler.zip_bytes(first), bundler.zip_bytes(second))
        with tarfile.open(fileobj=io.BytesIO(bundler.tar_bytes(first))) as tar:
            self.assertEqual(tar.getnames(), ["eigen-cas-source/a.c", "eigen-cas-source/b.c"])
            for member in tar.getmembers():
                self.assertEqual((member.uid, member.gid, member.mtime), (0, 0, 0))
                self.assertTrue(member.isfile())
        with zipfile.ZipFile(io.BytesIO(bundler.zip_bytes(first))) as archive:
            self.assertEqual(archive.namelist(), ["a.c", "b.c"])
            self.assertEqual(archive.read("a.c"), b"first")

    def test_complete_binary_identity_set_and_changed_resource_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            receipt = build_fixture(root)
            payload = bundler.validate_binaries(root, receipt)
            self.assertEqual(len(payload), 34)
            self.assertIn("Apps/eigen-cas.axf", payload)
            path = root / "resources/engine.axrt"
            path.write_bytes(path.read_bytes()[:-1] + b"\xff")
            with self.assertRaisesRegex(ValueError, "changed since"):
                bundler.validate_binaries(root, receipt)

    def test_unlisted_resource_cannot_enter_distribution(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            receipt = build_fixture(root)
            (root / "resources/firmware.sb").write_bytes(b"private")
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                bundler.validate_binaries(root, receipt)

    def test_matching_receipt_cannot_omit_a_required_numeric_leaf(self) -> None:
        for name in ("math-tgamma", "math-j0", "math-j1", "math-y0", "math-y1"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                receipt = build_fixture(root)
                cast(dict[str, object], receipt["resources"]).pop(name + ".axrt")
                cast(dict[str, object], receipt["modules"]).pop(name)
                (root / "resources" / (name + ".axrt")).unlink()
                with self.assertRaisesRegex(ValueError, "complete matched CAS resource set"):
                    bundler.validate_binaries(root, receipt)

    def test_changed_elf_cannot_reuse_binary_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            receipt = build_fixture(root)
            (root / "app/eigen-cas.elf").write_bytes(b"other ELF")
            with self.assertRaisesRegex(ValueError, "ELF differs"):
                bundler.validate_binaries(root, receipt)

    def test_required_overlay_cannot_be_omitted_with_an_edited_receipt(self) -> None:
        for name in ("eigensym", "nroots", "persistence"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                receipt = build_fixture(root)
                cast(dict[str, object], receipt["resources"]).pop(name + ".axrt")
                cast(dict[str, object], receipt["modules"]).pop(name)
                (root / "resources" / (name + ".axrt")).unlink()
                with self.assertRaisesRegex(ValueError, "complete matched"):
                    bundler.validate_binaries(root, receipt)

    def test_missing_source_abi_identity_is_rejected(self) -> None:
        for name in ("nroots_api.h", "bessel.h"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                receipt = build_fixture(root)
                cast(dict[str, object], receipt["companion_sources"]).pop("compact/" + name)
                with self.assertRaisesRegex(ValueError, "host ABI differs"):
                    bundler.validate_binaries(root, receipt)


if __name__ == "__main__":
    unittest.main()
