#!/usr/bin/env python3
"""Validate a release tag and assemble the final, firmware-free packages."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import stat
import subprocess
import sys
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.bundle_platform import verify_archive as verify_platform_archive
from tools.bundle_platform import verify_sdk_archive
from tools.json_data import decode_object, object_value, str_value
from tools.native_licenses import verify_archive_licenses
from tools.platform_finalizer import FIXED_MEMBERS as FINALIZER_MEMBERS
from tools.release_companion import inspect_companion
from tools.release_reader import inspect_reader
from tools.versions import module_version, project_versions

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Release:
    tag: str
    version: str
    commit: str
    notes: str
    tag_preexisting: bool = True
    runtime_version: str | None = None


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_identity(root: Path = ROOT) -> dict[str, object]:
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if re.fullmatch(r"[0-9a-f]{40,64}", commit) is None:
        raise ValueError("The checkout has no valid source revision")
    dirty = subprocess.check_output(["git", "status", "--porcelain"], cwd=root, text=True)
    return {"revision": commit, "worktree_clean": not bool(dirty.strip())}


def check_tag(tag: str, root: Path = ROOT, *, allow_new_tag: bool = False) -> Release:
    if re.fullmatch(r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", tag) is None:
        raise ValueError("Use a vMAJOR.MINOR.PATCH release tag")
    versions = project_versions(root)
    version = versions.distribution
    if tag != "v" + version:
        raise ValueError("The release tag must match the checked-out project version")
    notes = Path("docs/releases") / (version + ".md")
    if not (root / notes).is_file() or not (root / notes).read_text(encoding="utf-8").strip():
        raise ValueError("Add maintained release notes before publishing this version")
    source = source_identity(root)
    head = str_value(source["revision"])
    if source["worktree_clean"] is not True:
        raise ValueError("Release assembly requires a clean source checkout")
    tag_lookup = subprocess.run(
        ["git", "show-ref", "--verify", "--quiet", f"refs/tags/{tag}"],
        cwd=root,
        check=False,
    )
    if tag_lookup.returncode not in (0, 1):
        raise RuntimeError("The source repository's release tag could not be inspected")
    exists = tag_lookup.returncode == 0
    if exists:
        commit = subprocess.check_output(
            ["git", "rev-parse", "--verify", "--end-of-options", f"refs/tags/{tag}^{{commit}}"],
            cwd=root,
            text=True,
        ).strip()
        if commit != head:
            raise ValueError("Check out the exact commit identified by the existing release tag")
    elif not allow_new_tag:
        raise ValueError("This operation requires an existing release tag")
    return Release(tag, version, head, notes.as_posix(), exists, versions.runtime)


def release_revisions(version: str) -> tuple[int, ...]:
    major, minor, _ = (int(part) for part in version.split("."))
    return (17818, 19148) if (major, minor) >= (3, 1) else ()


def expected_packages(version: str) -> dict[str, str]:
    result = {
        f"aspex-manager-{version}-linux-x86_64.zip": "linux",
        f"aspex-manager-{version}-windows-x86_64.zip": "windows",
        f"aspex-sdk-{version}.zip": "sdk",
    }
    revisions = release_revisions(version)
    if not revisions:
        result[f"aspex-platform-{version}.zip"] = "platform"
    if revisions:
        result[f"aspex-reader-{version}-windows.zip"] = "reader-windows"
        result[f"aspex-reader-{version}-source.zip"] = "reader-source"
    for revision in revisions:
        result[f"aspex-platform-{version}-rev{revision}.zip"] = f"platform-{revision}"
        result[f"aspex-cas-{version}-rev{revision}.zip"] = f"cas-{revision}"
        result[f"aspex-cas-{version}-rev{revision}-source.tar.gz"] = f"cas-source-{revision}"
    return result


def inspect_bundle(path: Path, kind: str, release: Release, lock_digest: str) -> None:
    revision = int(kind.removeprefix("platform-")) if kind.startswith("platform-") else None
    if revision is not None:
        kind = "platform"
    if kind == "sdk":
        verify_sdk_archive(path)
        prefix = f"AspexSDK-{release.version}/"
        with zipfile.ZipFile(path) as archive:
            record = decode_object(archive.read(prefix + "sdk-source.json"), "SDK source receipt")
            source = object_value(record["source"], "SDK source identity")
            if (
                record.get("version") != release.version
                or source.get("revision") != release.commit
                or source.get("worktree_clean") is not True
                or hashlib.sha256(archive.read(prefix + "poetry.lock")).hexdigest() != lock_digest
            ):
                raise ValueError("The SDK differs from the clean release source or dependency lock")
        return
    prefix = f"Aspex-{release.version}" if kind == "platform" else "AspexManager"
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if not names or len(names) != len(set(names)) or archive.testzip() is not None:
            raise ValueError("A release ZIP is empty, duplicated or corrupt")
        for item in archive.infolist():
            name = item.filename
            relative = PurePosixPath(name)
            if (
                not relative.parts
                or relative.is_absolute()
                or ".." in relative.parts
                or "\\" in name
                or ":" in name
                or any(ord(character) < 32 for character in name)
                or relative.parts[0] != prefix
                or relative.as_posix() != name.rstrip("/")
                or stat.S_ISLNK(item.external_attr >> 16)
                or {".git", "__pycache__", "sysroot"}.intersection(relative.parts)
                or name.lower().endswith((".sb", ".bin.gz", ".nand", ".deb", ".o", ".a", ".log"))
                or (
                    name.lower().endswith(".bin")
                    and name != prefix + "/bootstrap/addon.bin"
                    and not (
                        kind == "platform" and name == prefix + "/finalizer/template/addon.bin"
                    )
                )
            ):
                raise ValueError(f"Unexpected or private release member: {name}")
        record = decode_object(archive.read(prefix + "/build.json"), "release package receipt")
        schema = (
            "aspex.platform-distribution.v1"
            if kind == "platform"
            else "aspex.desktop-distribution.v1"
        )
        if (
            record.get("schema") != schema
            or record.get("version") != release.version
            or record.get("includes_firmware") is not False
            or record.get("includes_arm_toolchain") is not False
        ):
            raise ValueError("A package version or public-content receipt differs")
        source = object_value(record["source"], "package source identity")
        if source.get("revision") != release.commit or source.get("worktree_clean") is not True:
            raise ValueError("A package was not built from this clean release commit")
        required: tuple[str, ...]
        if kind == "platform":
            if record.get("includes_emulator") is not False:
                raise ValueError("The platform release must not bundle an emulator")
            runtime_version = str_value(record["runtime_version"], "native Runtime version")
            if release.runtime_version is not None and runtime_version != release.runtime_version:
                raise ValueError("The package differs from the declared native Runtime version")
            expected_module = module_version(runtime_version)
            runtime = object_value(record["runtime"], "Runtime receipt")
            raw = archive.read(prefix + "/runtime/aspex-runtime.axrt")
            if (
                len(raw) < 64
                or raw[:4] != b"AXRT"
                or int.from_bytes(raw[16:20], "little") != expected_module
                or runtime.get("module_version") != expected_module
                or runtime.get("sha256") != hashlib.sha256(raw).hexdigest()
                or (revision is not None and int.from_bytes(raw[12:16], "little") != revision)
            ):
                raise ValueError("Native Runtime version, binary and receipt do not agree")
            if tuple(int(part) for part in release.version.split(".")) >= (3, 1, 0):
                if any(
                    prefix + "/" + member not in names or not archive.read(prefix + "/" + member)
                    for member in FINALIZER_MEMBERS
                ):
                    raise ValueError(
                        "A 3.1 release platform requires its complete reviewed finalizer"
                    )
                program = decode_object(archive.read(prefix + "/" + FINALIZER_MEMBERS[0]))
                if object_value(program.get("facts")).get("revision") != int.from_bytes(
                    raw[12:16], "little"
                ):
                    raise ValueError("The release finalizer must match the platform revision")
            verify_platform_archive(path)
            required = (
                "LICENSE",
                "licenses/newlib.txt",
                "licenses/gcc-runtime-exception.txt",
                "licenses/LICENSE.FatFs",
            )
        else:
            if record.get("platform") != kind or record.get("poetry_lock_sha256") != lock_digest:
                raise ValueError("The desktop package used a different platform or dependency lock")
            smoke = object_value(record["smoke"], "desktop smoke result")
            for name in ("http_ui", "clean_shutdown", "synthetic_axf_inspection", "lcd_ppm_png"):
                if smoke.get(name) is not True:
                    raise ValueError("The desktop package did not pass its executable smoke check")
            verify_archive_licenses(archive)
            executable = "AspexManager.exe" if kind == "windows" else "AspexManager"
            required = (
                executable,
                "licenses/Aspex-MIT.txt",
                "licenses/Python-LICENSE.txt",
                "licenses/ISx-MIT.txt",
            )
        for name in required:
            if not archive.read(prefix + "/" + name):
                raise ValueError(f"A required release member is empty: {name}")


def assemble(
    incoming: Path, output: Path, release: Release, root: Path = ROOT
) -> dict[str, object]:
    expected = expected_packages(release.version)
    files = [path for path in incoming.rglob("*") if path.is_file()]
    if (
        len(files) != len(expected)
        or {path.name for path in files} != set(expected)
        or any(path.is_symlink() for path in files)
    ):
        raise ValueError("Release input must contain exactly the final packages for this version")
    lock_digest = digest(root / "poetry.lock")
    packages: list[dict[str, object]] = []
    for path in sorted(files):
        if not expected[path.name].startswith(("cas-", "reader-")):
            inspect_bundle(path, expected[path.name], release, lock_digest)
        packages.append({"name": path.name, "bytes": path.stat().st_size, "sha256": digest(path)})
    by_name = {path.name: path for path in files}
    companions = [
        inspect_companion(
            by_name[f"aspex-cas-{release.version}-rev{revision}.zip"],
            by_name[f"aspex-cas-{release.version}-rev{revision}-source.tar.gz"],
            revision,
            root,
        )
        for revision in release_revisions(release.version)
    ]
    reader = (
        inspect_reader(
            by_name[f"aspex-reader-{release.version}-windows.zip"],
            by_name[f"aspex-reader-{release.version}-source.zip"],
            release.version,
            release.commit,
            root,
        )
        if release_revisions(release.version)
        else None
    )
    manifest = {
        "schema": "aspex.release.v1",
        **asdict(release),
        "poetry_lock_sha256": lock_digest,
        "packages": packages,
        "companions": companions,
        "windows_reader": reader,
        "includes_firmware": False,
        "includes_nand": False,
        "packaging_establishes_hardware_support": False,
    }
    output.mkdir(parents=True, exist_ok=False)
    for path in files:
        shutil.copyfile(path, output / path.name)
    (output / "release.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (output / "SHA256SUMS").write_text(
        "".join(f"{digest(path)}  {path.name}\n" for path in sorted(output.iterdir())),
        encoding="ascii",
    )
    return manifest


def verify_download(downloaded: Path, expected: Path) -> dict[str, object]:
    """Bind freshly downloaded assets to the same job's assembled release."""
    if downloaded.resolve() == expected.resolve():
        raise ValueError("Download verification requires a separate directory of received assets")
    manifest = decode_object((expected / "release.json").read_bytes(), "assembled release")
    if manifest.get("schema") != "aspex.release.v1":
        raise ValueError("The download comparison requires an assembled release manifest")
    version = str_value(manifest["version"], "release version")
    names = {*expected_packages(version), "release.json", "SHA256SUMS"}
    for directory in (expected, downloaded):
        members = list(directory.iterdir())
        if {path.name for path in members} != names or any(
            path.is_symlink() or not path.is_file() for path in members
        ):
            count = "six" if len(names) == 6 else str(len(names))
            raise ValueError(
                f"Release verification requires exactly the {count} final regular files"
            )
    assets: list[dict[str, object]] = []
    for name in sorted(names):
        original, received = expected / name, downloaded / name
        checksum = digest(received)
        if checksum != digest(original):
            raise ValueError(f"Downloaded release asset differs from the assembled bytes: {name}")
        assets.append({"name": name, "bytes": received.stat().st_size, "sha256": checksum})
    return {
        "schema": "aspex.release-download-verification.v1",
        "tag": manifest["tag"],
        "version": version,
        "commit": manifest["commit"],
        "assets": assets,
        "matches_assembled_release": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="verify an existing tag and the source checkout")
    check.add_argument("--tag", required=True)
    check.add_argument("--github-output", type=Path)
    check.add_argument(
        "--allow-new-tag", action="store_true", help="validate a proposed tag without creating it"
    )
    collect = commands.add_parser("assemble", help="verify and collect the final release assets")
    collect.add_argument("--tag", required=True)
    collect.add_argument("--incoming", type=Path, required=True)
    collect.add_argument("--out", type=Path, required=True)
    collect.add_argument("--allow-new-tag", action="store_true")
    download = commands.add_parser(
        "verify-download", help="compare fresh downloads with the assembled release assets"
    )
    download.add_argument("--downloaded", type=Path, required=True)
    download.add_argument("--expected", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "verify-download":
        print(json.dumps(verify_download(args.downloaded, args.expected), indent=2))
        return
    release = check_tag(args.tag, allow_new_tag=args.allow_new_tag)
    if args.command == "check":
        result: object = asdict(release)
        if args.github_output:
            with args.github_output.open("a", encoding="utf-8") as stream:
                for key, value in asdict(release).items():
                    rendered = str(value).lower() if isinstance(value, bool) else value
                    stream.write(f"{key}={rendered}\n")
    else:
        result = assemble(args.incoming, args.out, release)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
