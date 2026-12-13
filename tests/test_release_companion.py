"""Release rejects missing, mixed or private standalone CAS/source assets."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import struct
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from runtime.tools.axf import HEADER, checksum, parse
from tests.test_axrt import package
from tests.test_distribution import executable
from tools.axrt import parse as parse_module
from tools.release import Release, assemble, expected_packages, verify_download
from tools.release_companion import inspect_companion


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class CompanionRelease(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.binary = self.root / "cas.zip"
        self.source = self.root / "cas-source.tar.gz"
        self.inputs = {
            "pyproject.toml": b'[project]\nversion = "3.1.51"\n',
            "poetry.lock": b"locked\n",
            "LICENSE": b"Aspex MIT license\n",
            "sdk/include/aspex_sdk.h": b"SDK fixture\n",
            "sdk/licenses/newlib.txt": b"newlib license\n",
            "companions/eigen-cas/compact/build.py": b"# fixture build source\n",
            "companions/eigen-cas/compact/math_ops.h": b"enum cas_math_operation { CAS_MATH_LOG, CAS_MATH_COUNT };",
            "companions/eigen-cas/eigenmath-port/LICENSE": b"GPL v2 license\n",
        }
        for name, data in self.inputs.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        self.write_pair()

    def write_pair(
        self,
        *,
        private_source: bool = False,
        private_payload: bool = False,
        module_revision: int = 19148,
        omit_module: str | None = None,
        extra_module: str | None = None,
    ) -> None:
        blob = bytearray(executable(0x30101))
        header = list(HEADER.unpack_from(blob))
        header[7] = 0x43415331
        HEADER.pack_into(blob, 0, *header)
        struct.pack_into("<I", blob, 84, checksum(blob))
        parsed = parse(bytes(blob))
        app: dict[str, object] = {
            **parsed.metadata,
            "sha256": parsed.sha256,
            "elf_sha256": "a" * 64,
        }
        payload = {"Apps/eigen-cas.axf": bytes(blob)}
        modules = {}
        names: tuple[str, ...] = (
            "engine",
            "ui",
            "eigensym",
            "nroots",
            "persistence",
            "math-log",
            "math-j0",
            "math-j1",
            "math-y0",
            "math-y1",
        )
        if extra_module is not None:
            names += (extra_module,)
        for name in names:
            if name == omit_module:
                continue
            data = bytes(package(revision=module_revision))
            payload[f"Resources/CAS/{name}.axrt"] = data
            modules[name] = dict(parse_module(data))
        payload["Resources/CAS/integral-rules.bin"] = b"rules fixture\n"
        resources = {
            name.removeprefix("Resources/CAS/"): sha(data)
            for name, data in payload.items()
            if name.startswith("Resources/CAS/")
        }
        companion_names = ("compact/build.py", "compact/math_ops.h", "eigenmath-port/LICENSE")
        sdk_names = ("sdk/include/aspex_sdk.h", "LICENSE")
        receipt: dict[str, object] = {
            "firmware_revision": 19148,
            "application": app,
            "modules": modules,
            "resources": resources,
            "profile": {"fixture": True},
            "contract_elf_sha256": "b" * 64,
            "companion_sources": {
                name: sha(self.inputs["companions/eigen-cas/" + name]) for name in companion_names
            },
            "sdk_sources": {name: sha(self.inputs[name]) for name in sdk_names},
        }
        sources = {name: self.inputs["companions/eigen-cas/" + name] for name in companion_names}
        sources.update(
            {
                "aspex-sdk-snapshot/" + name: self.inputs[name]
                for name in (*sdk_names, "pyproject.toml", "poetry.lock")
            }
        )
        sources["receipts/build.json"] = json.dumps(receipt).encode()
        phases = [
            {"status": "PASS", "arena_offset": offset, "elf_sha256": "b" * 64}
            for offset in (0, 4096)
        ]
        for phase in phases:
            sources[f"receipts/phase-contract-{phase['arena_offset']}.json"] = json.dumps(
                phase
            ).encode()
        if private_source:
            sources["private/firmware.sb"] = b"must never publish"
        sources["SOURCE-MANIFEST.json"] = json.dumps(
            {name: sha(data) for name, data in sources.items()}
        ).encode()
        output = io.BytesIO()
        with gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as archive:
                for name, data in sources.items():
                    entry = tarfile.TarInfo("eigen-cas-source/" + name)
                    entry.size = len(data)
                    archive.addfile(entry, io.BytesIO(data))
        self.source.write_bytes(output.getvalue())
        source_name = "eigen-cas-compact-3.1.1-rev19148-source.tar.gz"
        payload["source/" + source_name] = output.getvalue()
        payload["README.md"] = b"CAS fixture"
        payload["LICENSE-GPL-2.txt"] = self.inputs["companions/eigen-cas/eigenmath-port/LICENSE"]
        payload["LICENSE-Aspex-MIT.txt"] = self.inputs["LICENSE"]
        payload["runtime-notices/newlib.txt"] = self.inputs["sdk/licenses/newlib.txt"]
        if private_payload:
            payload["firmware.sb"] = b"must never publish"
        manifest = {
            "schema": "aspex.eigen-cas.compact-distribution.v1",
            "version": "3.1.1",
            "firmware_revision": 19148,
            "license": "GPL-2.0-or-later",
            "source_regeneration_verified": True,
            "isolated_binary_rebuild_verified": True,
            "source_file_count": len(sources),
            "source_archive_sha256": sha(output.getvalue()),
            "application": app,
            "resources": resources,
            "modules": modules,
            "profile": receipt["profile"],
            "isolated_checks": {"axf_sha256": app["sha256"], "contract_elf_sha256": "b" * 64},
            "arm_phase_contracts": phases,
            "files": {
                name: {"bytes": len(data), "sha256": sha(data)} for name, data in payload.items()
            },
        }
        payload["manifest.json"] = json.dumps(manifest).encode()
        with zipfile.ZipFile(self.binary, "w") as archive:
            for name, data in payload.items():
                archive.writestr(name, data)

    def test_matching_pair_is_bound_to_checkout_and_revision(self) -> None:
        result = inspect_companion(self.binary, self.source, 19148, self.root)
        self.assertEqual(result["application_version"], "3.1.1")
        self.assertEqual(result["source_archive_sha256"], sha(self.source.read_bytes()))
        with self.assertRaisesRegex(ValueError, "revision"):
            inspect_companion(self.binary, self.source, 17818, self.root)
        (self.root / "companions/eigen-cas/compact/build.py").write_text("changed source")
        with self.assertRaisesRegex(ValueError, "release checkout"):
            inspect_companion(self.binary, self.source, 19148, self.root)

    def test_each_numeric_base_is_required_with_matching_manifests(self) -> None:
        for name in ("math-j0", "math-j1", "math-y0", "math-y1"):
            with self.subTest(module=name):
                self.write_pair(omit_module=name)
                with self.assertRaisesRegex(ValueError, "complete CAS module set"):
                    inspect_companion(self.binary, self.source, 19148, self.root)

    def test_unknown_module_is_rejected_with_matching_manifests(self) -> None:
        self.write_pair(extra_module="math-unlisted")
        with self.assertRaisesRegex(ValueError, "complete CAS module set"):
            inspect_companion(self.binary, self.source, 19148, self.root)

    def test_binary_and_source_must_be_the_same_pair(self) -> None:
        self.source.write_bytes(self.source.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "do not match"):
            inspect_companion(self.binary, self.source, 19148, self.root)

    def test_wrong_module_revision_is_not_hidden_by_matching_checksums(self) -> None:
        self.write_pair(module_revision=17818)
        with self.assertRaisesRegex(ValueError, "module revision"):
            inspect_companion(self.binary, self.source, 19148, self.root)

    def test_private_members_are_rejected_even_with_matching_manifests(self) -> None:
        for private_source in (True, False):
            with self.subTest(source=private_source):
                self.write_pair(private_source=private_source, private_payload=not private_source)
                with self.assertRaisesRegex(ValueError, "private"):
                    inspect_companion(self.binary, self.source, 19148, self.root)


class CompleteReleaseSet(unittest.TestCase):
    def test_four_legacy_packages_cannot_publish_as_31(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            incoming = root / "incoming"
            incoming.mkdir()
            for name in (
                "aspex-platform-3.1.51.zip",
                "aspex-sdk-3.1.51.zip",
                "aspex-manager-3.1.51-linux-x86_64.zip",
                "aspex-manager-3.1.51-windows-x86_64.zip",
            ):
                (incoming / name).write_bytes(b"old package set")
            with self.assertRaisesRegex(ValueError, "exactly"):
                assemble(
                    incoming,
                    root / "published",
                    Release("v3.1.51", "3.1.51", "a" * 40, "notes"),
                    root,
                )
            self.assertFalse((root / "published").exists())

    def test_both_companion_pairs_are_checked_before_any_publication(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            incoming = root / "incoming"
            incoming.mkdir()
            (root / "poetry.lock").write_text("lock")
            release = Release("v3.1.51", "3.1.51", "a" * 40, "notes")
            for name in expected_packages(release.version):
                (incoming / name).write_bytes(b"fixture package")
            with (
                patch("tools.release.inspect_bundle"),
                patch(
                    "tools.release.inspect_companion", side_effect=[{}, ValueError("second pair")]
                ) as inspect,
                self.assertRaisesRegex(ValueError, "second pair"),
            ):
                assemble(incoming, root / "published", release, root)
            self.assertEqual([call.args[2] for call in inspect.call_args_list], [17818, 19148])
            self.assertFalse((root / "published").exists())

    def test_download_inventory_keeps_both_external_sources(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            expected, downloaded = root / "expected", root / "downloaded"
            expected.mkdir()
            downloaded.mkdir()
            names = {*expected_packages("3.1.51"), "release.json", "SHA256SUMS"}
            for name in names:
                data = (
                    json.dumps(
                        {
                            "schema": "aspex.release.v1",
                            "tag": "v3.1.51",
                            "version": "3.1.51",
                            "commit": "a" * 40,
                        }
                    ).encode()
                    if name == "release.json"
                    else name.encode()
                )
                (expected / name).write_bytes(data)
                (downloaded / name).write_bytes(data)
            self.assertTrue(verify_download(downloaded, expected)["matches_assembled_release"])
            (downloaded / "aspex-cas-3.1.51-rev17818-source.tar.gz").unlink()
            with self.assertRaisesRegex(ValueError, "regular files"):
                verify_download(downloaded, expected)
