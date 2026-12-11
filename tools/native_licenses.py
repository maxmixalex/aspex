"""Bind every collected desktop native binary to its original license notices.

The build uses PyInstaller's actual collection provenance. Archive validation
uses only the packaged inventory and hashes, never the recipient's package DB.
"""

from __future__ import annotations

import ast
import gzip
import hashlib
import importlib.metadata
import json
import platform
import posixpath
import re
import subprocess
import sys
import sysconfig
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from tools.json_data import decode_object, list_value, load_object, object_value, str_value

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "tools/licenses/desktop"
INVENTORY = "licenses/native-components.json"
SCHEMA = "aspex.native-license-closure.v1"
FORBIDDEN = re.compile(
    r"(?:^|/)(?:lib(?:readline|history|ncurses\w*|tinfo|avif|aom|dav1d|yuv)[-.]|"
    r"(?:readline|_curses\w*|_avif|_webp|_imagingcms|_imagingtk)[.])",
    re.IGNORECASE,
)
SYSTEM_LIBRARIES: dict[str, tuple[str, ...]] = {
    "libgcc_s.so.1": ("libgcc-s1",),
    "libstdc++.so.6": ("libstdc++6",),
    "libz.so.1": ("zlib1g",),
    "libbz2.so.1.0": ("libbz2-1.0",),
    "libcrypto.so.3": ("libssl3t64", "libssl3"),
    "libssl.so.3": ("libssl3t64", "libssl3"),
    "libffi.so.8": ("libffi8",),
    "liblzma.so.5": ("liblzma5",),
    "libexpat.so.1": ("libexpat1",),
    "libmpdec.so.3": ("libmpdec3",),
    "libmpdec.so.4": ("libmpdec4",),
    "libuuid.so.1": ("libuuid1",),
}
WHEELS = {"Pillow": "13.0.0", "cryptography": "50.0.0", "cffi": "2.1.1"}


def checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def native_header(data: bytes) -> bool:
    return data.startswith((b"\x7fELF", b"MZ"))


def relative_name(value: str) -> str:
    path = PurePosixPath(value)
    if (
        not value
        or not path.parts
        or path.is_absolute()
        or ".." in path.parts
        or "\\" in value
        or ":" in value
        or path.as_posix() != value
        or any(ord(character) < 32 for character in value)
    ):
        raise ValueError("Invalid native-license inventory path")
    return value


def binary_profile(profiles: dict[str, object], name: str, system: str) -> dict[str, object]:
    """PE dependency names and Windows on-disk filenames can differ in case."""
    if system == "Windows":
        matches = [value for key, value in profiles.items() if key.casefold() == name.casefold()]
        if len(matches) != 1:
            raise ValueError(f"Native input has no unambiguous reviewed profile: {name}")
        return object_value(matches[0], "reviewed native binary")
    return object_value(profiles.get(name), "reviewed native binary")


@dataclass(frozen=True)
class NativeInput:
    name: str
    source: Path
    kind: str
    link_target: str | None = None


def collection_inputs(path: Path) -> list[NativeInput]:
    """Read the pinned PyInstaller COLLECT receipt, without evaluating code."""
    raw: object = ast.literal_eval(path.read_text(encoding="utf-8"))
    if not isinstance(raw, tuple) or len(raw) != 1 or not isinstance(raw[0], list):
        raise ValueError("Unsupported PyInstaller collection receipt")
    entries: dict[str, tuple[str, str]] = {}
    for row in raw[0]:
        if not isinstance(row, tuple) or len(row) != 3:
            raise ValueError("Invalid PyInstaller collection entry")
        name, source, kind = row
        if not isinstance(name, str) or not isinstance(source, str) or not isinstance(kind, str):
            raise TypeError("Invalid PyInstaller collection entry types")
        name = relative_name(name.replace("\\", "/"))
        if name in entries:
            raise ValueError("Duplicate PyInstaller collection destination")
        entries[name] = (source, kind)

    def resolve(name: str, chain: frozenset[str]) -> NativeInput | None:
        if name in chain or name not in entries:
            raise ValueError("Invalid PyInstaller symbolic-link target")
        source, kind = entries[name]
        if kind in {"BINARY", "EXTENSION", "EXECUTABLE"}:
            return NativeInput(name, Path(source), kind)
        if kind != "SYMLINK":
            return None
        target = relative_name(
            posixpath.normpath(posixpath.join(posixpath.dirname(name), source.replace("\\", "/")))
        )
        original = resolve(target, chain | {name})
        if original is None:
            return None
        return NativeInput(name, original.source, original.kind, source)

    result = []
    for name in entries:
        item = resolve(name, frozenset())
        if item is not None:
            result.append(item)
    return result


def installed_package(source: Path, allowed: tuple[str, ...]) -> dict[str, str]:
    """Require actual dpkg ownership and version, including merged-/usr aliases."""
    candidates = {str(source), str(source.resolve())}
    for candidate in tuple(candidates):
        if candidate.startswith("/usr/lib/"):
            candidates.add(candidate.removeprefix("/usr"))
        elif candidate.startswith("/lib/"):
            candidates.add("/usr" + candidate)
    owners: set[str] = set()
    for candidate in sorted(candidates):
        found = subprocess.run(
            ["dpkg-query", "--search", candidate], capture_output=True, text=True, check=False
        )
        if found.returncode:
            continue
        for line in found.stdout.splitlines():
            owner, separator, filename = line.rpartition(": ")
            if separator and filename == candidate and owner.split(":", 1)[0] in allowed:
                owners.add(owner)
    if len(owners) != 1:
        raise ValueError(f"Cannot establish exact host-package ownership of {source.name}")
    owner = owners.pop()
    fields = (
        subprocess.check_output(
            [
                "dpkg-query",
                "--show",
                "--showformat=${Package}\t${Version}\t${source:Package}\t${source:Version}",
                owner,
            ],
            text=True,
        )
        .strip()
        .split("\t")
    )
    if len(fields) != 4 or any(not field for field in fields):
        raise ValueError("The host package lacks exact source/version metadata")
    return dict(
        zip(("package", "version", "source_package", "source_version"), fields, strict=True)
    )


def common_license_names(copyright_text: str) -> list[str]:
    references = []
    for reference in re.findall(r"/usr/share/common-licenses/([A-Za-z0-9.+{},-]+)", copyright_text):
        references.extend(reference.rstrip(".").strip("{}").split(","))
    return sorted(set(references))


class Collector:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.components: dict[str, dict[str, object]] = {}
        self.assets = load_object(ASSETS / "manifest.json")
        self.notice(ASSETS / "manifest.json", "licenses/desktop/manifest.json")
        self.wheel_inputs: dict[Path, tuple[str, str]] = {}
        for name, expected in WHEELS.items():
            distribution = importlib.metadata.distribution(name)
            if distribution.version != expected:
                raise ValueError(f"Review native notices before changing {name} {expected}")
            for item in distribution.files or ():
                source = Path(str(distribution.locate_file(item))).resolve()
                self.wheel_inputs[source] = (name, distribution.version)

    def notice(self, source: Path, destination: str, *, compressed: bool = False) -> str:
        destination = relative_name(destination)
        target = self.folder / destination
        target.parent.mkdir(parents=True, exist_ok=True)
        data = gzip.decompress(source.read_bytes()) if compressed else source.read_bytes()
        if not data:
            raise ValueError(f"Empty native license notice: {source}")
        if target.exists() and target.read_bytes() != data:
            raise ValueError("Conflicting native license notice")
        target.write_bytes(data)
        return destination

    def asset_group(self, key: str) -> list[str]:
        groups = object_value(self.assets["groups"], "reviewed license groups")
        group = object_value(groups.get(key), f"reviewed notice group {key}")
        notices = []
        for raw in list_value(group["files"], "reviewed notices"):
            row = object_value(raw)
            relative = relative_name(str_value(row["file"]))
            source = ASSETS / relative
            if checksum(source) != row["sha256"]:
                raise ValueError(f"Reviewed notice changed: {relative}")
            notices.append(self.notice(source, "licenses/desktop/" + relative))
        if not notices:
            raise ValueError(f"No original notices for {key}")
        return notices

    def add(self, key: str, origin: dict[str, object], notices: list[str]) -> str:
        if key not in self.components:
            unique = sorted(set(notices))
            if not unique:
                raise ValueError(f"No license coverage for native component {key}")
            self.components[key] = {
                "origin": origin,
                "notices": [
                    {"path": name, "sha256": checksum(self.folder / name)} for name in unique
                ],
            }
        return key

    def wheel(self, source: Path, name: str, version: str) -> str:
        profiles = object_value(self.assets["native_profiles"])
        profile = object_value(profiles.get(platform.system()), "supported wheel platform")
        binary = binary_profile(profile, source.name, platform.system())
        if (
            binary.get("sha256") != checksum(source)
            or binary.get("package") != name
            or binary.get("version") != version
        ):
            raise ValueError(
                f"Review native component source and notices before changing {source.name}"
            )
        key = "wheel:" + name + "@" + version
        if key in self.components:
            return key
        directory = self.folder / "licenses" / name
        notices = [
            path.relative_to(self.folder).as_posix()
            for path in directory.rglob("*")
            if path.is_file()
        ]
        notices.extend(self.asset_group(name + "-" + version))
        group = object_value(object_value(self.assets["groups"])[name + "-" + version])
        for raw in list_value(group.get("wheel_license_files", [])):
            original = object_value(raw)
            if original["platform"] != platform.system():
                continue
            member = relative_name(str_value(original["member"]))
            notice = "licenses/" + name + "/" + member
            if notice not in notices or checksum(self.folder / notice) != original["sha256"]:
                raise ValueError(f"The original {name} wheel license is missing or changed")
        return self.add(
            key,
            {
                "kind": "wheel",
                "package": name,
                "version": version,
                "source": f"https://pypi.org/project/{name}/{version}/",
                "collection": "installed wheel RECORD",
            },
            notices,
        )

    def python(self, source: Path) -> str:
        version = platform.python_version()
        profiles = object_value(self.assets["python_profiles"])
        profile = object_value(profiles.get(platform.system()), "supported Python platform")
        binaries = object_value(profile["binaries"])
        binary = binary_profile(binaries, source.name, platform.system())
        if profile.get("version") != version or binary.get("sha256") != checksum(source):
            raise ValueError(
                f"Review the CPython build and incorporated notices before changing {source.name}"
            )
        key = "python:" + version
        if key in self.components:
            return key
        # This host has no complete redistributable dependency metadata for a
        # statically assembled interpreter. Do not guess from its PSF license.
        if (
            "_ssl" in sys.builtin_module_names
            or sysconfig.get_config_var("MODULE_BUILDTYPE") == "static"
        ):
            raise ValueError(
                "Use a modular CPython distribution with traceable native dependencies"
            )
        group_names = ["python-" + version]
        notices = ["licenses/Python-LICENSE.txt", *self.asset_group(group_names[0])]
        if platform.system() == "Windows":
            text = (self.folder / "licenses/Python-LICENSE.txt").read_text(encoding="utf-8")
            for marker in ("Microsoft Distributable Code", "libffi", "libbzip2"):
                if marker not in text:
                    raise ValueError(
                        "The Windows Python distribution omits required original notices"
                    )
            notices.extend(self.asset_group("python-windows-" + version))
            group_names.append("python-windows-" + version)
        return self.add(
            key,
            {
                "kind": "cpython",
                "version": version,
                "source": f"https://github.com/python/cpython/tree/v{version}",
                "reviewed_components": {
                    name: object_value(self.assets["groups"])[name] for name in group_names
                },
                "native_profile": platform.system() + "/" + version,
            },
            notices,
        )

    def system(self, source: Path, name: str) -> str:
        allowed = SYSTEM_LIBRARIES.get(name)
        if allowed is None:
            raise ValueError(f"Unreviewed host native dependency: {name}")
        package = installed_package(source, allowed)
        key = "dpkg:" + package["package"] + "@" + package["version"]
        if key in self.components:
            return key
        document = Path("/usr/share/doc") / package["package"] / "copyright"
        if not document.is_file():
            raise FileNotFoundError(f"Missing original package copyright: {document}")
        directory = "licenses/system/" + package["package"]
        notices = [self.notice(document, directory + "/copyright")]
        copyright_text = document.read_text(encoding="utf-8")
        for license_name in common_license_names(copyright_text):
            original = Path("/usr/share/common-licenses") / license_name
            if not original.is_file():
                raise FileNotFoundError(f"Package copyright refers to missing {original}")
            notices.append(self.notice(original, "licenses/system/common/" + license_name))
        for original in document.parent.iterdir():
            if original.is_file() and original.name.upper() in {
                "NOTICE",
                "NOTICE.TXT",
                "NOTICE.GZ",
            }:
                compressed = original.suffix == ".gz"
                notices.append(
                    self.notice(
                        original,
                        directory + "/" + original.name.removesuffix(".gz"),
                        compressed=compressed,
                    )
                )
        if name in {"libgcc_s.so.1", "libstdc++.so.6"}:
            for filename in ("GPL-3.txt", "gcc-runtime-exception.txt"):
                notices.append(
                    self.notice(ROOT / "sdk/licenses" / filename, "licenses/system/" + filename)
                )
        return self.add(
            key,
            {
                "kind": "dpkg",
                **package,
                "distribution": platform.freedesktop_os_release().get("ID", "unknown"),
                "copyright": str(document),
                "collection": "dpkg-query exact file ownership",
            },
            notices,
        )

    def identify(self, item: NativeInput) -> str:
        if item.kind == "EXECUTABLE":
            notices = ["licenses/Aspex-MIT.txt"]
            notices.extend(
                path.relative_to(self.folder).as_posix()
                for path in (self.folder / "licenses/PyInstaller").rglob("*")
                if path.is_file()
            )
            return self.add(
                "pyinstaller-bootloader",
                {"kind": "pyinstaller", "version": importlib.metadata.version("PyInstaller")},
                notices,
            )
        source = item.source.resolve(strict=True)
        wheel = self.wheel_inputs.get(source)
        if wheel is not None:
            return self.wheel(source, *wheel)
        python_base = Path(sys.base_prefix).resolve()
        if source.is_relative_to(python_base):
            return self.python(source)
        if platform.system() == "Linux":
            return self.system(source, Path(item.name).name)
        name = source.name.lower()
        if re.fullmatch(r"(?:api-ms-win-[a-z0-9-]+|ucrtbase|vcruntime140(?:_1)?)\.dll", name):
            normalized = source.as_posix().lower()
            if "/redist/" not in normalized and "/redist/" not in normalized.replace("\\", "/"):
                raise ValueError(
                    f"Microsoft binary is not from a redistributable SDK location: {source}"
                )
            python_component = self.python(source)
            notices = [
                str_value(row["path"])
                for row in [
                    object_value(raw)
                    for raw in list_value(self.components[python_component]["notices"])
                ]
            ]
            return self.add(
                "microsoft-python-redistributables",
                {
                    "kind": "microsoft-redistributable",
                    "source": "CPython Windows redistribution conditions and SDK Redist inputs",
                    "version": platform.python_version(),
                },
                notices,
            )
        raise ValueError(f"Native dependency has no reviewed provenance: {source}")


def collect(folder: Path, receipt: Path) -> dict[str, object]:
    collector = Collector(folder)
    entries = []
    for item in collection_inputs(receipt):
        relative = item.name if item.kind == "EXECUTABLE" else "_internal/" + item.name
        if FORBIDDEN.search(relative):
            raise ValueError(f"Unused terminal/codec native dependency was collected: {relative}")
        target = folder / relative
        if not target.is_file():
            raise FileNotFoundError(f"Collected native file is absent: {relative}")
        component = collector.identify(item)
        actual = checksum(target)
        original = checksum(item.source)
        if item.kind != "EXECUTABLE" and actual != original:
            raise ValueError(f"Collected native bytes changed from the licensed source: {relative}")
        entries.append(
            {
                "path": relative,
                "sha256": actual,
                "source_sha256": original,
                "collection_source": str(item.source),
                "collection_resolved_source": str(item.source.resolve()),
                "collection_type": "SYMLINK" if item.link_target is not None else item.kind,
                "collection_link": item.link_target,
                "component": component,
            }
        )
    record: dict[str, object] = {
        "schema": SCHEMA,
        "platform": platform.system(),
        "reviewed_sources": {
            "path": "licenses/desktop/manifest.json",
            "sha256": checksum(ASSETS / "manifest.json"),
        },
        "components": collector.components,
        "binaries": entries,
    }
    (folder / INVENTORY).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(
        f"Native license closure: {len(entries)} binaries, {len(collector.components)} components",
        flush=True,
    )
    for name in sorted(collector.components):
        component_record = collector.components[name]
        print(
            f"  {name}: {len(list_value(component_record['notices']))} original notice files",
            flush=True,
        )
    return record


def verify_archive_licenses(archive: zipfile.ZipFile) -> dict[str, object]:
    prefix = "AspexManager/"
    inventory = archive.read(prefix + INVENTORY)
    record = decode_object(inventory, "native-license inventory")
    if record.get("schema") != SCHEMA:
        raise ValueError("Missing supported native-license inventory")
    build = decode_object(archive.read(prefix + "build.json"), "desktop build receipt")
    if build.get("native_license_inventory_sha256") != hashlib.sha256(inventory).hexdigest():
        raise ValueError("Native license inventory differs from its build receipt")
    platform_name = str_value(record["platform"])
    if platform_name not in {"Linux", "Windows"} or build.get("platform") != platform_name.lower():
        raise ValueError("Unsupported native license platform")
    reviewed = object_value(record["reviewed_sources"])
    if reviewed.get("path") != "licenses/desktop/manifest.json":
        raise ValueError("Missing reviewed native source profiles")
    reviewed_bytes = archive.read(prefix + str_value(reviewed["path"]))
    if hashlib.sha256(reviewed_bytes).hexdigest() != reviewed["sha256"]:
        raise ValueError("Reviewed native sources have changed")
    profiles = decode_object(reviewed_bytes, "reviewed native profiles")
    components = object_value(record["components"], "native license components")
    names = set(archive.namelist())
    if len(names) != len(archive.namelist()):
        raise ValueError("Duplicate native license archive member")
    covered: set[str] = set()
    for entry in list_value(record["binaries"], "native binaries"):
        row = object_value(entry)
        relative = relative_name(str_value(row["path"]))
        name = prefix + relative
        if name in covered or FORBIDDEN.search(relative):
            raise ValueError("Duplicate or forbidden native binary in license inventory")
        if name not in names or hashlib.sha256(archive.read(name)).hexdigest() != row["sha256"]:
            raise ValueError(f"Native binary differs from its license inventory: {relative}")
        component = object_value(components.get(str_value(row["component"])), "native component")
        origin = object_value(component["origin"])
        kind = origin.get("kind")
        if kind not in {"wheel", "cpython", "dpkg", "pyinstaller", "microsoft-redistributable"}:
            raise ValueError("Native binary has no recognized provenance")
        for field in ("collection_source", "collection_resolved_source"):
            if not str_value(row[field]):
                raise ValueError("Native collection source was not recorded")
        if not re.fullmatch(r"[a-f0-9]{64}", str_value(row["source_sha256"])):
            raise ValueError("Native collection source lacks a checksum")
        if row.get("collection_type") not in {"BINARY", "EXTENSION", "EXECUTABLE", "SYMLINK"}:
            raise ValueError("Native collection source has an unsupported type")
        if kind != "pyinstaller" and row["source_sha256"] != row["sha256"]:
            raise ValueError("Native binary differs from its reviewed input bytes")
        basename = PurePosixPath(relative).name
        required_groups: list[str] = []
        if kind == "wheel":
            package = str_value(origin["package"])
            version = str_value(origin["version"])
            native_profiles = object_value(profiles["native_profiles"])
            reviewed_binary = binary_profile(
                object_value(native_profiles[platform_name]), basename, platform_name
            )
            if (
                reviewed_binary.get("sha256") != row["source_sha256"]
                or reviewed_binary.get("package") != package
                or reviewed_binary.get("version") != version
            ):
                raise ValueError("Wheel binary differs from its reviewed native profile")
            required_groups.append(package + "-" + version)
        elif kind in {"cpython", "microsoft-redistributable"}:
            python_profiles = object_value(profiles["python_profiles"])
            python_profile = object_value(python_profiles[platform_name])
            binaries = object_value(python_profile["binaries"])
            reviewed_binary = binary_profile(binaries, basename, platform_name)
            version = str_value(origin["version"])
            if (
                reviewed_binary.get("sha256") != row["source_sha256"]
                or python_profile.get("version") != version
            ):
                raise ValueError("Python binary differs from its reviewed native profile")
            required_groups.append("python-" + version)
            if platform_name == "Windows":
                required_groups.append("python-windows-" + version)
        elif kind == "dpkg":
            if str_value(origin["package"]) not in SYSTEM_LIBRARIES.get(basename, ()):
                raise ValueError("Unreviewed host native dependency in archive")
            for field in ("version", "source_package", "source_version", "copyright"):
                if not str_value(origin[field]):
                    raise ValueError("Host native dependency lacks exact source metadata")
        elif relative not in {"AspexManager", "AspexManager.exe"}:
            raise ValueError("Unexpected bootloader path")
        notices = list_value(component["notices"], "native notices")
        if not notices:
            raise ValueError("Native binary has no license notices")
        notice_hashes: dict[str, str] = {}
        for item in notices:
            notice = object_value(item)
            notice_path = relative_name(str_value(notice["path"]))
            if not notice_path.startswith("licenses/") or prefix + notice_path not in names:
                raise ValueError("Native license notice is absent or outside the license directory")
            data = archive.read(prefix + notice_path)
            if not data or hashlib.sha256(data).hexdigest() != notice["sha256"]:
                raise ValueError("Native license notice is empty or has changed")
            notice_hashes[notice_path] = str_value(notice["sha256"])
        for group_name in required_groups:
            group = object_value(object_value(profiles["groups"]).get(group_name))
            for item in list_value(group["files"]):
                original = object_value(item)
                notice_name = "licenses/desktop/" + relative_name(str_value(original["file"]))
                if notice_hashes.get(notice_name) != original["sha256"]:
                    raise ValueError("Native component is missing a reviewed original notice")
            for item in list_value(group.get("wheel_license_files", [])):
                original = object_value(item)
                if original["platform"] != platform_name:
                    continue
                wheel_license = (
                    "licenses/"
                    + str_value(origin["package"])
                    + "/"
                    + relative_name(str_value(original["member"]))
                )
                if notice_hashes.get(wheel_license) != original["sha256"]:
                    raise ValueError("Native component is missing its original wheel license")
        if kind == "dpkg":
            copyright_name = "licenses/system/" + str_value(origin["package"]) + "/copyright"
            if copyright_name not in notice_hashes:
                raise ValueError("Host package copyright is not included")
            copyright_text = archive.read(prefix + copyright_name).decode("utf-8")
            for license_name in common_license_names(copyright_text):
                if "licenses/system/common/" + license_name not in notice_hashes:
                    raise ValueError("Host package is missing a referenced complete license")
        covered.add(name)
    actual: set[str] = set()
    for name in names:
        if name.endswith("/"):
            continue
        with archive.open(name) as source:
            if native_header(source.read(4)):
                actual.add(name)
    if not covered or actual != covered:
        raise ValueError(
            f"Native license coverage differs: uncovered={sorted(actual - covered)}; non_native={sorted(covered - actual)}"
        )
    return {
        "schema": SCHEMA,
        "native_binaries": len(covered),
        "components": len(components),
        "all_collected_native_files_covered": True,
        "forbidden_terminal_or_avif_binaries": False,
    }
