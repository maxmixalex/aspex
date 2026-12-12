from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from catalog.tools.hpapp import package as app_distribution
from tests.test_axrt import package
from tests.test_distribution import executable
from tests.test_native_licenses import native_fixture
from tools.axrt import parse as parse_runtime
from tools.bundle_platform import LICENSE_FILES, SDK_FILES
from tools.json_data import decode_object, list_value
from tools.platform_finalizer import FIXED_MEMBERS as FINALIZER_MEMBERS
from tools.platform_finalizer import members as finalizer_members
from tools.platform_finalizer import validate as validate_finalizer
from tools.release import (
    Release,
    assemble,
    check_tag,
    expected_packages,
    inspect_bundle,
    verify_download,
)


class ReleasePackages(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.incoming = self.root / "incoming"
        self.incoming.mkdir()
        self.output = self.root / "published"
        self.release = Release(
            "v2.1.1", "2.1.1", "a" * 40, "docs/releases/2.1.1.md", runtime_version="2.1.0"
        )
        (self.root / "poetry.lock").write_text("locked dependencies\n")
        self.lock = hashlib.sha256((self.root / "poetry.lock").read_bytes()).hexdigest()
        for name, kind in expected_packages(self.release.version).items():
            self.bundle(name, kind)

    def bundle(
        self,
        name: str,
        kind: str,
        overrides: dict[str, object] | None = None,
        extra: dict[str, bytes] | None = None,
    ) -> None:
        record: dict[str, object] = {
            "schema": "aspex.platform-distribution.v1"
            if kind == "platform"
            else "aspex.desktop-distribution.v1",
            "version": self.release.version,
            "source": {"revision": self.release.commit, "worktree_clean": True},
            "includes_firmware": False,
            "includes_arm_toolchain": False,
        }
        if kind == "sdk":
            prefix = "AspexSDK-" + self.release.version
            members = dict.fromkeys((*SDK_FILES, *LICENSE_FILES), b"SDK source fixture\n")
            members.update({"README.md": b"English guide", "README.zh-CN.md": b"Chinese guide"})
            members["poetry.lock"] = (self.root / "poetry.lock").read_bytes()
            record.update(
                schema="aspex.sdk.source-kit.v1",
                includes_toolchain_or_firmware=False,
                packaging_executes_original_os=False,
            )
        elif kind == "platform":
            prefix = "Aspex-" + self.release.version
            record["includes_emulator"] = False
            runtime = bytes(package())
            record["runtime_version"] = "2.1.0"
            record["runtime"] = parse_runtime(runtime)
            application = executable()
            members = {
                "runtime/aspex-runtime.axrt": runtime,
                "apps/example.axf": application,
                "LICENSE": b"Aspex license",
                "licenses/newlib.txt": b"newlib license",
                "licenses/gcc-runtime-exception.txt": b"GCC runtime exception",
                "licenses/LICENSE.FatFs": b"FatFs license",
            }
        else:
            prefix = "AspexManager"
            record.update(
                platform=kind,
                poetry_lock_sha256=self.lock,
                smoke={
                    "http_ui": True,
                    "clean_shutdown": True,
                    "synthetic_axf_inspection": True,
                    "lcd_ppm_png": True,
                },
            )
            members = native_fixture(kind)
            record.update(decode_object(members.pop("build.json")))
            members.update(
                {
                    "licenses/Aspex-MIT.txt": b"Aspex license",
                    "licenses/Python-LICENSE.txt": b"Python license",
                    "licenses/ISx-MIT.txt": b"ISx license",
                }
            )
        record.update(overrides or {})
        members.update(extra or {})
        if kind == "sdk":
            record["files"] = {
                name: hashlib.sha256(data).hexdigest() for name, data in members.items()
            }
            members["sdk-source.json"] = json.dumps(record).encode()
        else:
            members["build.json"] = json.dumps(record).encode()
        if kind in ("platform", "sdk"):
            members["SHA256SUMS"] = "".join(
                f"{hashlib.sha256(contents).hexdigest()}  {relative}\n"
                for relative, contents in sorted(members.items())
            ).encode("ascii")
        with zipfile.ZipFile(self.incoming / name, "w") as archive:
            for relative, contents in members.items():
                archive.writestr(prefix + "/" + relative, contents)

    def test_exact_packages_produce_checksums_and_source_provenance(self) -> None:
        manifest = assemble(self.incoming, self.output, self.release, self.root)
        self.assertEqual(manifest["commit"], self.release.commit)
        self.assertEqual(manifest["runtime_version"], "2.1.0")
        self.assertFalse(manifest["includes_firmware"])
        self.assertFalse(manifest["packaging_establishes_hardware_support"])
        for line in (self.output / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split("  ", 1)
            self.assertEqual(hashlib.sha256((self.output / name).read_bytes()).hexdigest(), digest)
        self.assertEqual(len(list(self.output.iterdir())), 6)
        with self.assertRaises(FileExistsError):
            assemble(self.incoming, self.output, self.release, self.root)

    def test_downloaded_assets_match_the_assembled_source_and_all_six_files(self) -> None:
        assemble(self.incoming, self.output, self.release, self.root)
        downloaded = self.root / "downloaded"
        shutil.copytree(self.output, downloaded)
        result = verify_download(downloaded, self.output)
        self.assertEqual(result["commit"], self.release.commit)
        self.assertEqual(result["tag"], self.release.tag)
        self.assertIs(result["matches_assembled_release"], True)
        self.assertEqual(len(list_value(result["assets"])), 6)
        with self.assertRaisesRegex(ValueError, "separate directory"):
            verify_download(self.output, self.output)

    def test_download_cannot_replace_both_asset_and_its_checksum_records(self) -> None:
        assemble(self.incoming, self.output, self.release, self.root)
        downloaded = self.root / "downloaded"
        shutil.copytree(self.output, downloaded)
        changed = downloaded / "aspex-platform-2.1.1.zip"
        changed.write_bytes(changed.read_bytes() + b"changed after publication")
        manifest = json.loads((downloaded / "release.json").read_text())
        for record in manifest["packages"]:
            if record["name"] == changed.name:
                record["bytes"] = changed.stat().st_size
                record["sha256"] = hashlib.sha256(changed.read_bytes()).hexdigest()
        (downloaded / "release.json").write_text(json.dumps(manifest) + "\n")
        (downloaded / "SHA256SUMS").write_text(
            "".join(
                f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
                for path in sorted(downloaded.iterdir())
                if path.name != "SHA256SUMS"
            )
        )
        with self.assertRaisesRegex(ValueError, "differs from the assembled bytes"):
            verify_download(downloaded, self.output)

    def test_download_requires_the_complete_exact_asset_inventory(self) -> None:
        assemble(self.incoming, self.output, self.release, self.root)
        downloaded = self.root / "downloaded"
        shutil.copytree(self.output, downloaded)
        for name in ("release.json", "SHA256SUMS", "aspex-platform-2.1.1.zip"):
            path = downloaded / name
            original = path.read_bytes()
            path.unlink()
            with self.subTest(missing=name), self.assertRaisesRegex(ValueError, "six final"):
                verify_download(downloaded, self.output)
            path.mkdir()
            with self.subTest(directory=name), self.assertRaisesRegex(ValueError, "regular files"):
                verify_download(downloaded, self.output)
            path.rmdir()
            path.write_bytes(original)
        (downloaded / "unrequested.txt").write_text("extra asset")
        with self.assertRaisesRegex(ValueError, "six final"):
            verify_download(downloaded, self.output)

    def test_release_assembly_runs_without_installed_build_dependencies(self) -> None:
        script = """
import json
import sys
from pathlib import Path
from tools.release import Release, assemble

assemble(Path(sys.argv[1]), Path(sys.argv[2]), Release(**json.loads(sys.argv[4])), Path(sys.argv[3]))
"""
        result = subprocess.run(
            [
                sys.executable,
                "-S",
                "-c",
                script,
                str(self.incoming),
                str(self.output),
                str(self.root),
                json.dumps(asdict(self.release)),
            ],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads((self.output / "release.json").read_text())
        self.assertEqual(manifest["commit"], self.release.commit)

    def test_missing_extra_and_duplicate_inputs_cannot_be_published(self) -> None:
        name = "aspex-manager-2.1.1-linux-x86_64.zip"
        (self.incoming / name).unlink()
        with self.assertRaisesRegex(ValueError, "exactly"):
            assemble(self.incoming, self.output, self.release, self.root)
        self.bundle(name, "linux")
        (self.incoming / "trace.log").write_text("unwanted intermediate")
        with self.assertRaisesRegex(ValueError, "exactly"):
            assemble(self.incoming, self.output, self.release, self.root)
        (self.incoming / "trace.log").unlink()
        (self.incoming / "duplicate").mkdir()
        (self.incoming / "duplicate" / name).write_bytes((self.incoming / name).read_bytes())
        with self.assertRaisesRegex(ValueError, "exactly"):
            assemble(self.incoming, self.output, self.release, self.root)
        self.assertFalse(self.output.exists())

    def test_private_and_unsafe_archive_members_are_rejected(self) -> None:
        name = "aspex-manager-2.1.1-windows-x86_64.zip"
        for relative in ("firmware.sb", "state.BIN", "../escape", "data\\outside", "seed.bin.gz"):
            with self.subTest(relative=relative):
                self.bundle(name, "windows", extra={relative: b"unwanted input"})
                with self.assertRaisesRegex(ValueError, "private"):
                    assemble(self.incoming, self.output, self.release, self.root)
                self.assertFalse(self.output.exists())

    def test_finalizer_template_requires_complete_platform_verification(self) -> None:
        name = "aspex-platform-2.1.1.zip"
        self.bundle(name, "platform", extra={"finalizer/template/addon.bin": b"template"})
        path = self.incoming / name
        with patch("tools.release.verify_platform_archive", autospec=True) as verify:
            inspect_bundle(path, "platform", self.release, self.lock)
        verify.assert_called_once_with(path)
        with self.assertRaisesRegex(KeyError, "finalizer/program-qualification.json"):
            inspect_bundle(path, "platform", self.release, self.lock)

    def test_31_release_requires_complete_matching_finalizers(self) -> None:
        self.release = Release(
            "v3.1.0", "3.1.0", "a" * 40, "docs/releases/3.1.0.md", runtime_version="3.1.58"
        )
        for revision in (17818, 19148):
            name = f"aspex-platform-3.1.0-rev{revision}.zip"
            raw = bytes(package(module_version=0x3013A, revision=revision))
            overrides: dict[str, object] = {
                "runtime_version": "3.1.58",
                "runtime": parse_runtime(raw),
            }
            complete = dict.fromkeys(FINALIZER_MEMBERS, b"preserved member")
            complete[FINALIZER_MEMBERS[0]] = json.dumps({"facts": {"revision": revision}}).encode()
            cases: list[tuple[str, dict[str, bytes]]] = [("absent directory", {})]
            for member in FINALIZER_MEMBERS:
                cases.append(
                    ("missing " + member, {k: v for k, v in complete.items() if k != member})
                )
                cases.append(("empty " + member, {**complete, member: b""}))
            for description, selected in cases:
                with self.subTest(revision=revision, case=description):
                    self.bundle(
                        name,
                        "platform",
                        overrides,
                        {
                            "runtime/aspex-runtime.axrt": raw,
                            **selected,
                        },
                    )
                    with patch("tools.release.verify_platform_archive", autospec=True) as verify:
                        with self.assertRaisesRegex(ValueError, "complete reviewed finalizer"):
                            inspect_bundle(
                                self.incoming / name,
                                f"platform-{revision}",
                                self.release,
                                self.lock,
                            )
                        verify.assert_not_called()
            self.bundle(
                name,
                "platform",
                overrides,
                {
                    "runtime/aspex-runtime.axrt": raw,
                    **complete,
                },
            )
            with patch("tools.release.verify_platform_archive", autospec=True) as verify:
                inspect_bundle(
                    self.incoming / name, f"platform-{revision}", self.release, self.lock
                )
                verify.assert_called_once_with(self.incoming / name)
            complete[FINALIZER_MEMBERS[0]] = json.dumps(
                {"facts": {"revision": 19148 if revision == 17818 else 17818}}
            ).encode()
            self.bundle(
                name,
                "platform",
                overrides,
                {
                    "runtime/aspex-runtime.axrt": raw,
                    **complete,
                },
            )
            with self.assertRaisesRegex(ValueError, "match the platform revision"):
                inspect_bundle(
                    self.incoming / name, f"platform-{revision}", self.release, self.lock
                )

    def test_reviewed_finalizer_inputs_match_the_release_source(self) -> None:
        directory = Path(__file__).resolve().parents[1] / "release/reviewed-finalizers"
        selected: dict[str, str] = {}
        for line in (directory / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split("  ", 1)
            self.assertNotIn(name, selected)
            selected[name] = digest
        self.assertEqual(set(selected), {"rev17818.zip", "rev19148.zip"})
        for revision in (17818, 19148):
            path = directory / f"rev{revision}.zip"
            with self.subTest(revision=revision):
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), selected[path.name])
                with zipfile.ZipFile(path) as archive:
                    self.assertIsNone(archive.testzip())
                    self.assertEqual(len(archive.namelist()), len(set(archive.namelist())))
                    self.assertEqual(set(archive.namelist()), set(finalizer_members(archive.read)))
                    facts = validate_finalizer(archive.read)
                    self.assertEqual(facts["revision"], revision)

    def test_finalizer_binary_exception_is_exact_and_platform_only(self) -> None:
        for relative in (
            "finalizer/template/other.bin",
            "finalizer/template/addon.BIN",
            "finalizer/addon.bin",
        ):
            with self.subTest(relative=relative):
                name = "aspex-platform-2.1.1.zip"
                self.bundle(name, "platform", extra={relative: b"not an allowed template"})
                with self.assertRaisesRegex(ValueError, "private"):
                    inspect_bundle(self.incoming / name, "platform", self.release, self.lock)
        name = "aspex-manager-2.1.1-windows-x86_64.zip"
        self.bundle(name, "windows", extra={"finalizer/template/addon.bin": b"not a platform"})
        with self.assertRaisesRegex(ValueError, "private"):
            inspect_bundle(self.incoming / name, "windows", self.release, self.lock)

    def test_version_source_lock_and_failed_smoke_cannot_be_mixed(self) -> None:
        name = "aspex-manager-2.1.1-linux-x86_64.zip"
        cases: tuple[dict[str, object], ...] = (
            {"version": "2.0.3"},
            {"source": {"revision": "b" * 40, "worktree_clean": True}},
            {"source": {"revision": self.release.commit, "worktree_clean": False}},
            {"poetry_lock_sha256": "0" * 64},
            {"smoke": {"http_ui": True, "clean_shutdown": False}},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                self.bundle(name, "linux", overrides)
                with self.assertRaises(ValueError):
                    assemble(self.incoming, self.output, self.release, self.root)
                self.assertFalse(self.output.exists())

    def test_standalone_sdk_requires_the_same_clean_source_and_dependency_lock(self) -> None:
        name = "aspex-sdk-2.1.1.zip"
        cases: tuple[dict[str, object], ...] = (
            {"version": "2.1.0"},
            {"source": {"revision": "b" * 40, "worktree_clean": True}},
            {"source": {"revision": self.release.commit, "worktree_clean": False}},
            {"includes_toolchain_or_firmware": True},
        )
        for overrides in cases:
            with self.subTest(overrides=overrides):
                self.bundle(name, "sdk", overrides)
                with self.assertRaises(ValueError):
                    assemble(self.incoming, self.output, self.release, self.root)
                self.assertFalse(self.output.exists())
        self.bundle(name, "sdk", extra={"poetry.lock": b"different dependency lock"})
        with self.assertRaisesRegex(ValueError, "dependency lock"):
            assemble(self.incoming, self.output, self.release, self.root)

    def test_missing_license_and_wrong_platform_receipt_fail(self) -> None:
        name = "aspex-platform-2.1.1.zip"
        for license_name in ("licenses/newlib.txt", "licenses/LICENSE.FatFs"):
            with self.subTest(license=license_name):
                self.bundle(name, "platform", extra={license_name: b""})
                with self.assertRaisesRegex(ValueError, "empty"):
                    assemble(self.incoming, self.output, self.release, self.root)
        self.bundle(name, "platform", {"includes_emulator": True})
        with self.assertRaisesRegex(ValueError, "emulator"):
            assemble(self.incoming, self.output, self.release, self.root)

    def test_host_patch_cannot_relabel_or_replace_the_declared_runtime(self) -> None:
        name = "aspex-platform-2.1.1.zip"
        self.bundle(name, "platform", {"runtime_version": "2.1.1"})
        with self.assertRaisesRegex(ValueError, "declared native Runtime"):
            assemble(self.incoming, self.output, self.release, self.root)
        self.bundle(
            name,
            "platform",
            extra={"runtime/aspex-runtime.axrt": bytes(package(module_version=0x20101))},
        )
        with self.assertRaisesRegex(ValueError, "binary and receipt"):
            assemble(self.incoming, self.output, self.release, self.root)

    def test_an_unlicensed_native_library_stops_publication(self) -> None:
        self.bundle(
            "aspex-manager-2.1.1-linux-x86_64.zip",
            "linux",
            extra={"_internal/unreviewed.so": b"\x7fELFnew library"},
        )
        with self.assertRaisesRegex(ValueError, "uncovered"):
            assemble(self.incoming, self.output, self.release, self.root)
        self.assertFalse(self.output.exists())

    def test_platform_changes_after_packaging_cannot_be_published(self) -> None:
        name = "aspex-platform-2.1.1.zip"
        source = "SDK/apps/src/example.c"
        for index, relative in enumerate((source, "SDK/unlisted.txt")):
            with self.subTest(member=relative):
                output = self.root / f"published-{index}"
                self.bundle(name, "platform", extra={source: b"reviewed source\n"})
                path = self.incoming / name
                with zipfile.ZipFile(path) as archive:
                    members = {member: archive.read(member) for member in archive.namelist()}
                members[f"Aspex-{self.release.version}/{relative}"] = b"changed after packaging\n"
                with zipfile.ZipFile(path, "w") as archive:
                    for member, contents in members.items():
                        archive.writestr(member, contents)
                with self.assertRaisesRegex(ValueError, "checksum differs|members differ"):
                    assemble(self.incoming, output, self.release, self.root)
                self.assertFalse(output.exists())

    def test_legacy_app_wrapper_fails_even_with_valid_checksums(self) -> None:
        self.bundle(
            "aspex-platform-2.1.1.zip",
            "platform",
            extra={"apps/example.axapp": app_distribution(executable()).item.message},
        )
        with self.assertRaisesRegex(ValueError, "Legacy original-App/PPL"):
            assemble(self.incoming, self.output, self.release, self.root)
        self.assertFalse(self.output.exists())


class ReleaseTag(unittest.TestCase):
    def test_existing_and_proposed_tags_require_the_exact_clean_source(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "pyproject.toml").write_text(
                '[project]\nversion = "2.1.1"\n[tool.aspex]\nruntime-version = "2.1.0"\n'
            )
            (root / "docs/releases").mkdir(parents=True)
            (root / "docs/releases/2.1.1.md").write_text("Release notes\n")

            def git(*arguments: str) -> str:
                return subprocess.check_output(
                    [
                        "git",
                        "-c",
                        "user.name=Aspex test",
                        "-c",
                        "user.email=test@example.invalid",
                        "-c",
                        "commit.gpgsign=false",
                        "-c",
                        "tag.gpgsign=false",
                        *arguments,
                    ],
                    cwd=root,
                    text=True,
                    stderr=subprocess.DEVNULL,
                ).strip()

            git("init", "-q")
            git("add", ".")
            git("commit", "-qm", "Release fixture")
            with self.assertRaisesRegex(ValueError, "existing"):
                check_tag("v2.1.1", root)
            proposed = check_tag("v2.1.1", root, allow_new_tag=True)
            self.assertFalse(proposed.tag_preexisting)
            self.assertEqual(proposed.commit, git("rev-parse", "HEAD"))
            self.assertEqual(git("tag", "--list"), "")
            git("tag", "v2.1.1")
            release = check_tag("v2.1.1", root)
            self.assertTrue(release.tag_preexisting)
            self.assertEqual(release.commit, git("rev-parse", "HEAD"))
            for tag in ("main", "v2.0.3", "v02.1.1", "v2.1.1\nname=bad"):
                with self.subTest(tag=tag), self.assertRaises(ValueError):
                    check_tag(tag, root)
            (root / "untracked.txt").write_text("local change")
            with self.assertRaisesRegex(ValueError, "clean"):
                check_tag("v2.1.1", root)
            git("add", ".")
            git("commit", "-qm", "Different commit")
            with self.assertRaisesRegex(ValueError, "exact commit"):
                check_tag("v2.1.1", root)
            with self.assertRaisesRegex(ValueError, "exact commit"):
                check_tag("v2.1.1", root, allow_new_tag=True)


if __name__ == "__main__":
    unittest.main()
