from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.release import Release, assemble, check_tag, expected_packages


class ReleasePackages(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.incoming = self.root / "incoming"
        self.incoming.mkdir()
        self.output = self.root / "published"
        self.release = Release("v2.1.0", "2.1.0", "a" * 40, "docs/releases/2.1.0.md")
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
        if kind == "platform":
            prefix = "Aspex-" + self.release.version
            record["includes_emulator"] = False
            members = {
                "LICENSE": b"Aspex license",
                "licenses/newlib.txt": b"newlib license",
                "licenses/gcc-runtime-exception.txt": b"GCC runtime exception",
            }
        else:
            prefix = "AspexManager"
            record.update(
                platform=kind,
                poetry_lock_sha256=self.lock,
                smoke={"http_ui": True, "clean_shutdown": True, "synthetic_axf_inspection": True},
            )
            executable = "AspexManager.exe" if kind == "windows" else "AspexManager"
            members = {
                executable: b"test fixture, not an executable",
                "licenses/Aspex-MIT.txt": b"Aspex license",
                "licenses/Python-LICENSE.txt": b"Python license",
                "licenses/ISx-MIT.txt": b"ISx license",
            }
        record.update(overrides or {})
        members["build.json"] = json.dumps(record).encode()
        members.update(extra or {})
        with zipfile.ZipFile(self.incoming / name, "w") as archive:
            for relative, contents in members.items():
                archive.writestr(prefix + "/" + relative, contents)

    def test_exact_packages_produce_checksums_and_source_provenance(self) -> None:
        manifest = assemble(self.incoming, self.output, self.release, self.root)
        self.assertEqual(manifest["commit"], self.release.commit)
        self.assertFalse(manifest["includes_firmware"])
        self.assertFalse(manifest["packaging_establishes_hardware_support"])
        for line in (self.output / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split("  ", 1)
            self.assertEqual(hashlib.sha256((self.output / name).read_bytes()).hexdigest(), digest)
        self.assertEqual(len(list(self.output.iterdir())), 5)
        with self.assertRaises(FileExistsError):
            assemble(self.incoming, self.output, self.release, self.root)

    def test_missing_extra_and_duplicate_inputs_cannot_be_published(self) -> None:
        name = "aspex-manager-2.1.0-linux-x86_64.zip"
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
        name = "aspex-manager-2.1.0-windows-x86_64.zip"
        for relative in ("firmware.sb", "state.BIN", "../escape", "data\\outside", "seed.bin.gz"):
            with self.subTest(relative=relative):
                self.bundle(name, "windows", extra={relative: b"unwanted input"})
                with self.assertRaisesRegex(ValueError, "private"):
                    assemble(self.incoming, self.output, self.release, self.root)
                self.assertFalse(self.output.exists())

    def test_version_source_lock_and_failed_smoke_cannot_be_mixed(self) -> None:
        name = "aspex-manager-2.1.0-linux-x86_64.zip"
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

    def test_missing_license_and_wrong_platform_receipt_fail(self) -> None:
        name = "aspex-platform-2.1.0.zip"
        self.bundle(name, "platform", extra={"licenses/newlib.txt": b""})
        with self.assertRaisesRegex(ValueError, "empty"):
            assemble(self.incoming, self.output, self.release, self.root)
        self.bundle(name, "platform", {"includes_emulator": True})
        with self.assertRaisesRegex(ValueError, "emulator"):
            assemble(self.incoming, self.output, self.release, self.root)


class ReleaseTag(unittest.TestCase):
    def test_existing_and_proposed_tags_require_the_exact_clean_source(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "pyproject.toml").write_text('[project]\nversion = "2.1.0"\n')
            (root / "docs/releases").mkdir(parents=True)
            (root / "docs/releases/2.1.0.md").write_text("Release notes\n")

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
                check_tag("v2.1.0", root)
            proposed = check_tag("v2.1.0", root, allow_new_tag=True)
            self.assertFalse(proposed.tag_preexisting)
            self.assertEqual(proposed.commit, git("rev-parse", "HEAD"))
            self.assertEqual(git("tag", "--list"), "")
            git("tag", "v2.1.0")
            release = check_tag("v2.1.0", root)
            self.assertTrue(release.tag_preexisting)
            self.assertEqual(release.commit, git("rev-parse", "HEAD"))
            for tag in ("main", "v2.0.3", "v02.1.0", "v2.1.0\nname=bad"):
                with self.subTest(tag=tag), self.assertRaises(ValueError):
                    check_tag(tag, root)
            (root / "untracked.txt").write_text("local change")
            with self.assertRaisesRegex(ValueError, "clean"):
                check_tag("v2.1.0", root)
            git("add", ".")
            git("commit", "-qm", "Different commit")
            with self.assertRaisesRegex(ValueError, "exact commit"):
                check_tag("v2.1.0", root)
            with self.assertRaisesRegex(ValueError, "exact commit"):
                check_tag("v2.1.0", root, allow_new_tag=True)


if __name__ == "__main__":
    unittest.main()
