#!/usr/bin/env python3
"""Package verified Aspex binaries and a standalone SDK without HP firmware.

Inputs come from one completed reproduce.py output. This is an allowlist
packager, not a workspace archive. It never copies firmware, NAND, compiler
archives, build intermediates, disassembly or emulator binaries.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aspex_manager.app_transfer import NativeWorkspace
from runtime.tools.axf import parse as parse_application
from tools.axrt import RuntimeMetadata
from tools.axrt import parse as parse_runtime
from tools.json_data import (
    decode_object,
    int_value,
    list_value,
    load_object,
    object_value,
    str_value,
)
from tools.versions import VERSION_PATTERN, project_versions

ROOT = Path(__file__).resolve().parents[1]
SDK_FILES = (
    "pyproject.toml",
    "poetry.lock",
    "LICENSE",
    "THIRD-PARTY.md",
    "apps/build.py",
    "apps/app.ld",
    "apps/manifest.json",
    "apps/graphpad-update.json",
    "apps/resources/sdk.txt",
    "apps/tools/make_installer.py",
    "sdk/app.ld",
    "sdk/src/newlib_port.c",
    "services/include/aspex.h",
    "runtime/tools/axf.py",
    "runtime/tools/icons.py",
    "catalog/tools/hpapp.py",
    "aspex_manager/__init__.py",
    "aspex_manager/app_transfer.py",
    "aspex_manager/protocol.py",
    "tools/arm_image.py",
    "tools/axrt.py",
    "tools/json_data.py",
    "toolchain/install.py",
    "toolchain/packages.json",
    "toolchain/env.sh",
)
LICENSE_FILES = (
    "storage/LICENSE.FatFs",
    "sdk/licenses/newlib.txt",
    "sdk/licenses/GPL-3.txt",
    "sdk/licenses/gcc-runtime-exception.txt",
    "sdk/licenses/gcc-debian-packaging.txt",
    "sdk/licenses/README.md",
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()


def member_name(name: str) -> str:
    path = PurePosixPath(name)
    if (
        not name
        or path.is_absolute()
        or ".." in path.parts
        or "\\" in name
        or ":" in name
        or any(ord(character) < 32 for character in name)
        or path.as_posix() != name
        or any(part.startswith(".") for part in path.parts)
    ):
        raise ValueError(f"Invalid platform archive path: {name}")
    return name


def public_member(name: str) -> None:
    path = PurePosixPath(member_name(name))
    if (
        {"inputs", "sysroot", "packages", "__pycache__", "logs"}.intersection(path.parts)
        or name.endswith((".sb", ".bin.gz", ".deb", ".o", ".a", ".disasm.txt", ".log"))
        or (name.endswith(".bin") and name != "bootstrap/addon.bin")
    ):
        raise ValueError(f"A private/build input cannot enter the public platform package: {name}")


def file_bytes(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular, non-symlink file: {path}")
    return path.read_bytes()


def verified(path: Path, expected: object) -> bytes:
    data = file_bytes(path)
    if sha256(data) != str_value(expected, f"checksum of {path.name}"):
        raise ValueError(f"Build artifact checksum differs: {path}")
    return data


def check_sources(record: dict[str, object], key: str) -> None:
    for relative, digest in object_value(record[key], "source checksums").items():
        source = ROOT / member_name(relative)
        if not source.resolve().is_relative_to(ROOT):
            raise ValueError("A release source must belong to this checkout")
        verified(source, digest)


def validate_target_newlib_report(data: bytes) -> None:
    report = decode_object(data, "target newlib report")
    if (
        report.get("status") != "PASS"
        or report.get("arm_newlib_execution") is not True
        or report.get("original_os_execution") is not False
    ):
        raise ValueError("The target-newlib report differs from its contract receipt")


def target_newlib_contracts(
    build_dir: Path, reproduction: dict[str, object]
) -> tuple[dict[str, object], bytes]:
    contract = object_value(reproduction["target_newlib_contracts"], "target newlib contracts")
    if (
        contract.get("result") != "pass"
        or contract.get("original_os_execution") is not False
        or contract.get("report") != "sdk-checks/newlib-modes.json"
    ):
        raise ValueError("The build has no passing target-newlib contract receipt")
    data = file_bytes(build_dir / "sdk-checks/newlib-modes.json")
    validate_target_newlib_report(data)
    return {
        **contract,
        "report": "receipts/target-newlib.json",
        "sha256": sha256(data),
    }, data


def portable(value: object, build_dir: Path) -> object:
    """Retain command arguments while replacing machine-local root prefixes."""
    if isinstance(value, dict):
        return {key: portable(item, build_dir) for key, item in object_value(value).items()}
    if isinstance(value, list):
        return [portable(item, build_dir) for item in value]
    if isinstance(value, str):
        # Builds may resolve a locally shared toolchain symlink before recording
        # include/library arguments. Normalize only this known external input;
        # unrelated absolute paths must remain visible to the release audit.
        sysroot = str((ROOT / "toolchain/sysroot").resolve())
        value = re.sub(re.escape(sysroot) + r"(?=/|$)", "$ASPEX_SOURCE/toolchain/sysroot", value)
        return value.replace(str(build_dir), "$ASPEX_BUILD").replace(str(ROOT), "$ASPEX_SOURCE")
    return value


def source_identity() -> dict[str, object]:
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    if re.fullmatch(r"[0-9a-f]{40,64}", revision) is None:
        raise ValueError("The checkout has no valid source revision")
    dirty = subprocess.check_output(
        ["git", "status", "--porcelain", "--untracked-files=normal"], cwd=ROOT, text=True
    )
    return {"revision": revision, "worktree_clean": not bool(dirty)}


def release_version() -> tuple[str, int]:
    versions = project_versions(ROOT)
    return versions.distribution, versions.runtime_module


def release_runtime(data: bytes, expected_module: int) -> RuntimeMetadata:
    parsed = parse_runtime(data)
    if parsed["module_version"] != expected_module:
        raise ValueError("Runtime version differs from the explicitly configured native version")
    return parsed


def check_published_application(data: bytes, history: dict[str, object] | None = None) -> None:
    """A rebuilt SDK must not silently change an already released app version."""
    if history is None:
        history = load_object(ROOT / "apps/published.json")
    if history.get("schema") != "aspex.published-applications.v1":
        raise ValueError("Invalid published application identity record")
    metadata = parse_application(data).metadata
    for value in list_value(history["applications"], "published applications"):
        record = object_value(value, "published application")
        if (
            int_value(record["app_id"]) == metadata["app_id"]
            and int_value(record["app_version"]) == metadata["app_version"]
            and str_value(record["sha256"]) != sha256(data)
        ):
            raise ValueError("Changed published application bytes require a newer app version")


def sdk_readme(version: str) -> bytes:
    return f"""# Aspex SDK {version}

This source kit uses the maintained application builder, API headers, newlib
adapter and linker scripts. It includes all bundled application sources.
The full platform, tests and development tasks live in the formal repository:
https://github.com/maxmixalex/aspex

## Build applications

Developer prerequisites: Python 3.12 or newer, Poetry 2.x, and the pinned Linux
x86-64 ARM GCC/newlib toolchain. The compiler requires glibc 2.38 or newer.
These are developer requirements; installing a prebuilt app with Aspex Files
does not require an ARM compiler.

From this SDK directory:

```sh
poetry sync --only main
poetry run python toolchain/install.py --download
export PATH="$PWD/toolchain/sysroot/usr/bin:$PATH"
poetry run python apps/build.py --out build/apps --dist dist/apps
poetry run python runtime/tools/axf.py verify dist/apps/hello-world-1.0.1.axf
```

The Poetry files are unchanged from the platform. `--only main` installs the
locked build dependencies; this focused kit does not contain the platform's
full test/CI tree. Use a full repository checkout for `poetry run poe check`.

`apps/src/hello.c` is a standalone graphical standard-C program. `tally.c`
uses both shared and workspace storage. `standard_c.c` exercises random access,
three file namespaces and allocation failure recovery. Copy the included
`apps/resources/sdk.txt` to the calculator exchange volume's `Inbox` for its
external-resource row; this file is read without modification by the example.
To build your own application, provide
an external manifest with a unique application ID and a source path relative
to that manifest:

```sh
poetry run python apps/build.py --manifest /path/to/manifest.json --out build/my-app --dist dist/my-app
```

GUI applications also produce a complete `.axapp` distribution containing the
unchanged AXF, initial workspace, original Note and linked Program. Copy it to
the Aspex exchange volume and import it with Files, then use the original Apps
Catalog START action. An AXF remains the independent executable/SDK artifact.
To package your own initial workspace, use `catalog/tools/hpapp.py`.

English tutorial: https://github.com/maxmixalex/aspex/blob/main/docs/development/hello-world.md
Chinese tutorial: https://github.com/maxmixalex/aspex/blob/main/docs/zh-CN/hello-world.md
Workspace API: https://github.com/maxmixalex/aspex/blob/main/docs/development/workspace-storage.md

The original newlib notices, GPLv3 text and GCC Runtime Library Exception are
in `sdk/licenses/`. Keep these notices when distributing linked examples.
No compiler, third-party library archive or HP firmware is included here.
""".encode()


def platform_readme(version: str, runtime_version: str) -> bytes:
    return f"""# Aspex {version} platform package

Independent native applications for the original HP 39gII operating system.

- `runtime/aspex-runtime.axrt`: independently installable Runtime {runtime_version}.
- `apps/`: independent AXF applications and complete `.axapp` distributions for
  GUI applications. GraphPad, Hello World, Tally, Files and the Standard C
  example use the original Apps Catalog. Numeric/graphics/storage
  function examples are SDK examples; the two Numeric versions demonstrate an
  update of the same application ID.
- `bootstrap/`: Aspex-owned Bootstrap binary, symbol ELF and build receipt.
  This is not a flashable firmware image or a hardware installation utility.
- `symbols/`: exact application ELFs for diagnostics. The Runtime ELF and its
  symbol list are beside the AXRT and receipt in `runtime/`.
- `SDK/`: standalone application source/build kit with locked dependencies.
- `examples/sdk.txt`: input resource for the Standard C files example; copy it
  to the exchange volume's `Inbox` without changing its LF newline.
- `licenses/`: notices for the linked FatFs filesystem and newlib/GCC runtime code.
- `SHA256SUMS`: hashes of every other file in this package.

The distribution and native Runtime have separate version numbers. Use the
Runtime version above when deciding whether the calculator needs a native
update. Updating Manager or the SDK on your computer does not update Runtime.

## Use the applications

Complete `.axapp` files can be imported on the calculator with Files from the
Aspex exchange volume. They contain the original App name, Note and Program,
an initial workspace and the independent AXF. Files confirms installation and
commits the code; the original Apps Catalog START action then runs the App.
An App received through the original USB App protocol installs on first START.
This operation does not require Connectivity Kit or a PC-side installer.

Aspex Manager is optional for package inspection, original USB object backup,
diagnostics, batch management and compatibility installation. A configured
Rev 19148 EmuGII environment runs the original operating system. No ARM compiler
is needed to use prebuilt applications. Consult the release's acceptance table
for the tested USB host and model/device combination.

Runtime 2.2 and complete App distribution require Bootstrap ABI 1.2. Older
external AXF applications remain compatible under their declared SDK ABI.
Runtime updates after the matching Bootstrap upgrade remain separate AXRT
installations.

Physical native deployment has a separate acceptance gate. A matching USB
identity does not prove that the required Bootstrap is installed. The Manager
provides original USB reading/backup separately from native installation.
Do not send the raw Bootstrap binary to a firmware updater.

English user guide: https://github.com/maxmixalex/aspex/tree/main/docs/user
Chinese user guide: https://github.com/maxmixalex/aspex/tree/main/docs/zh-CN
Emulator setup: https://github.com/maxmixalex/aspex/blob/main/docs/user/emulator.md
Source and release evidence: https://github.com/maxmixalex/aspex

This package contains no HP firmware, integrated image, NAND state, ARM
compiler or EmuGII/QEMU binary. Acquire those separately under their original
terms. A public emulator binary must have its matching GPL source companion;
this native-platform package is not that corresponding-source archive.

The build receipts identify source and binary hashes. Local command prefixes
are normalized to $ASPEX_SOURCE and $ASPEX_BUILD. Packaging checks integrity;
it does not itself execute the original OS or establish hardware acceptance.
""".encode()


def sdk_entries(version: str) -> dict[str, bytes]:
    sources = set(SDK_FILES)
    for directory, suffixes in (
        ("apps/src", {".c", ".h"}),
        ("services/examples", {".c"}),
        ("sdk/include", {".h"}),
    ):
        sources.update(
            str(path.relative_to(ROOT))
            for path in (ROOT / directory).iterdir()
            if path.suffix in suffixes
        )
    sources.update(LICENSE_FILES)
    entries = {member_name(relative): file_bytes(ROOT / relative) for relative in sorted(sources)}
    entries["README.md"] = sdk_readme(version)
    return entries


def collect(build_dir: Path, expected_runtime: str | None) -> tuple[str, dict[str, bytes]]:
    version, module_version = release_version()
    runtime_version = (
        f"{module_version >> 16}.{(module_version >> 8) & 0xFF}.{module_version & 0xFF}"
    )
    reproduction = load_object(build_dir / "reproduce.json")
    if (
        reproduction.get("schema") != "aspex.reproducible-build.v1"
        or reproduction.get("status") != "built-and-host-contracts-passed"
    ):
        raise ValueError("Use one completed, successful reproduce.py output")
    hashes = object_value(reproduction["deliverable_sha256"], "built artifact checksums")
    bootstrap = load_object(build_dir / "bootstrap/build.json")
    runtime = load_object(build_dir / "runtime-build/build.json")
    applications = load_object(build_dir / "app-build/build-report.json")
    check_sources(bootstrap, "sources")
    check_sources(runtime, "sources")
    check_sources(applications, "source_sha256")
    if (
        bootstrap.get("runtime_linked") is not False
        or bootstrap.get("applications_linked") != []
        or runtime.get("applications_linked") != []
        or applications.get("core_link_inputs") != []
    ):
        raise ValueError("The Bootstrap, Runtime and applications must be independently linked")
    abi = object_value(bootstrap["abi"], "Bootstrap ABI")
    if abi.get("major") != 1 or int_value(abi["minor"]) < 2:
        raise ValueError("Runtime 2.2 App distribution requires Bootstrap ABI 1.2")
    entries: dict[str, bytes] = {}

    def artifact(relative: str, destination: str, component_hash: object) -> bytes:
        relative = member_name(relative)
        destination = member_name(destination)
        if destination in entries:
            raise ValueError("Duplicate platform output member")
        if hashes.get(relative) != component_hash:
            raise ValueError(f"Reproduction/component checksum differs: {relative}")
        data = verified(build_dir / relative, component_hash)
        entries[destination] = data
        return data

    artifact("bootstrap/addon.bin", "bootstrap/addon.bin", bootstrap["binary_sha256"])
    artifact("bootstrap/addon.elf", "bootstrap/addon.elf", bootstrap["elf_sha256"])
    module = artifact("runtime/aspex-runtime.axrt", "runtime/aspex-runtime.axrt", runtime["sha256"])
    parsed_runtime = release_runtime(module, module_version)
    if expected_runtime is not None and sha256(module) != expected_runtime:
        raise ValueError("Runtime differs from the explicitly selected release binary")
    artifact(
        "runtime-build/aspex-runtime.elf",
        "runtime/aspex-runtime.elf",
        runtime["elf_sha256"],
    )
    entries["bootstrap/symbols.txt"] = file_bytes(build_dir / "bootstrap/symbols.txt")
    entries["runtime/symbols.txt"] = file_bytes(build_dir / "runtime-build/symbols.txt")
    package_records = []
    for raw in list_value(applications["applications"], "application build records"):
        record = object_value(raw, "application build record")
        name = str_value(record["artifact"])
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", name) is None:
            raise ValueError("Invalid application artifact name")
        data = artifact(f"apps/{name}.axf", f"apps/{name}.axf", record["sha256"])
        check_published_application(data)
        metadata = parse_application(data).metadata
        if (
            metadata["app_id"] != record["app_id"]
            or metadata["app_version"] != record["app_version"]
            or record.get("core_link_inputs") != []
        ):
            raise ValueError("Application identity/link independence differs from its receipt")
        entries[f"symbols/{name}.elf"] = verified(
            build_dir / "app-build" / f"{name}.elf", record["elf_sha256"]
        )
        if metadata["entry_kind"] == 1:
            distribution = object_value(record.get("distribution"), "complete App distribution")
            if distribution.get("file") != f"{name}.axapp":
                raise ValueError("GUI application receipt has no complete .axapp distribution")
            complete = artifact(f"apps/{name}.axapp", f"apps/{name}.axapp", distribution["sha256"])
            workspace = NativeWorkspace.parse(complete)
            if workspace.embedded_axf != data:
                raise ValueError("App distribution differs from its independent AXF")
        package_records.append(metadata)
    if len(package_records) != len(list_value(reproduction["applications"])):
        raise ValueError("Reproduction/application receipt counts differ")
    entries["apps/manifest.json"] = json_bytes(package_records)
    for relative, destination in (
        ("bootstrap/build.json", "bootstrap/build.json"),
        ("runtime-build/build.json", "runtime/build.json"),
        ("app-build/build-report.json", "receipts/applications.json"),
    ):
        entries[destination] = json_bytes(portable(load_object(build_dir / relative), build_dir))
    entries.update({"SDK/" + name: data for name, data in sdk_entries(version).items()})
    entries["examples/sdk.txt"] = file_bytes(ROOT / "apps/resources/sdk.txt")
    for relative in LICENSE_FILES:
        entries["licenses/" + Path(relative).name] = file_bytes(ROOT / relative)
    entries["LICENSE"] = file_bytes(ROOT / "LICENSE")
    entries["THIRD-PARTY.md"] = file_bytes(ROOT / "THIRD-PARTY.md")
    entries["README.md"] = platform_readme(version, runtime_version)
    newlib_contracts, entries["receipts/target-newlib.json"] = target_newlib_contracts(
        build_dir, reproduction
    )
    entries["build.json"] = json_bytes(
        {
            "schema": "aspex.platform-distribution.v1",
            "version": version,
            "runtime_version": runtime_version,
            "source": source_identity(),
            "runtime": parsed_runtime,
            "bootstrap_abi": abi,
            "applications": len(package_records),
            "independent_build_check": reproduction["independent_build_check"],
            "host_loader_contracts": reproduction["host_loader_contracts"],
            "host_sdk_contracts": {"result": "pass"},
            "target_newlib_contracts": newlib_contracts,
            "packaging_executes_original_os": False,
            "includes_firmware": False,
            "includes_arm_toolchain": False,
            "includes_emulator": False,
            "source_reproduce_sha256": sha256(file_bytes(build_dir / "reproduce.json")),
        }
    )
    entries["SHA256SUMS"] = "".join(
        f"{sha256(data)}  {name}\n" for name, data in sorted(entries.items())
    ).encode("ascii")
    for name in entries:
        public_member(name)
    return version, entries


def verify_archived_newlib(archive: zipfile.ZipFile, prefix: str, expected: dict[str, str]) -> None:
    report_name = "receipts/target-newlib.json"
    record = (
        decode_object(archive.read(prefix + "build.json"), "platform build receipt")
        if "build.json" in expected
        else {}
    )
    versions = (record.get("version"), prefix.removeprefix("Aspex-").removesuffix("/"))
    required = any(
        isinstance(version, str)
        and re.fullmatch(VERSION_PATTERN, version) is not None
        and tuple(int(part) for part in version.split(".")) >= (2, 2, 5)
        for version in versions
    )
    if not (required or report_name in expected or "target_newlib_contracts" in record):
        return
    if report_name not in expected or "target_newlib_contracts" not in record:
        raise ValueError("The platform is missing its target-newlib evidence or receipt")
    contract = object_value(record["target_newlib_contracts"], "target newlib contracts")
    if (
        contract.get("result") != "pass"
        or contract.get("original_os_execution") is not False
        or contract.get("report") != report_name
        or contract.get("sha256") != expected[report_name]
    ):
        raise ValueError("The archived target-newlib report differs from its build receipt")
    validate_target_newlib_report(archive.read(prefix + report_name))


def verify_archive(path: Path) -> dict[str, object]:
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if not names or len(names) != len(set(names)):
            raise ValueError("Empty or duplicate platform archive members")
        roots = {PurePosixPath(member_name(name)).parts[0] for name in names}
        if len(roots) != 1:
            raise ValueError("The platform archive must have one enclosing directory")
        prefix = roots.pop() + "/"
        checksum_text = archive.read(prefix + "SHA256SUMS").decode("ascii")
        expected: dict[str, str] = {}
        for line in checksum_text.splitlines():
            digest, separator, relative = line.partition("  ")
            if not separator or re.fullmatch(r"[0-9a-f]{64}", digest) is None:
                raise ValueError("Invalid platform checksum record")
            member_name(relative)
            if relative in expected:
                raise ValueError("Duplicate platform checksum record")
            expected[relative] = digest
        if set(names) != {prefix + name for name in expected} | {prefix + "SHA256SUMS"}:
            raise ValueError("Platform members differ from the checksum manifest")
        for relative, digest in expected.items():
            public_member(relative)
            if sha256(archive.read(prefix + relative)) != digest:
                raise ValueError(f"Distributed platform member checksum differs: {relative}")
            if relative.endswith(".axf"):
                parse_application(archive.read(prefix + relative))
            elif relative.endswith(".axrt"):
                parse_runtime(archive.read(prefix + relative))
            elif relative.endswith(".axapp"):
                workspace = NativeWorkspace.parse(archive.read(prefix + relative))
                if workspace.embedded_axf is None:
                    raise ValueError("Complete App distribution is missing its executable")
                companion = str(PurePosixPath(relative).with_suffix(".axf"))
                if companion not in expected or workspace.embedded_axf != archive.read(
                    prefix + companion
                ):
                    raise ValueError("App distribution differs from its independent AXF")
        verify_archived_newlib(archive, prefix, expected)
        for relative in (
            "LICENSE",
            "licenses/LICENSE.FatFs",
            "licenses/newlib.txt",
            "licenses/gcc-runtime-exception.txt",
        ):
            if relative not in expected:
                raise ValueError(f"A required platform license notice is missing: {relative}")
            if not archive.read(prefix + relative):
                raise ValueError("A required platform license notice is empty")
    return {"members": len(names), "sha256": sha256(file_bytes(path)), "bytes": path.stat().st_size}


def build(build_dir: Path, output: Path, expected_runtime: str | None = None) -> Path:
    build_dir, output = build_dir.resolve(), output.resolve()
    version, entries = collect(build_dir, expected_runtime)
    output.mkdir(parents=True, exist_ok=True)
    destination = output / f"aspex-platform-{version}.zip"
    descriptor, temporary_name = tempfile.mkstemp(prefix=".aspex-platform-", dir=output)
    os.close(descriptor)
    temporary = Path(temporary_name)
    try:
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in sorted(entries.items()):
                info = zipfile.ZipInfo(
                    f"Aspex-{version}/{member_name(name)}", (1980, 1, 1, 0, 0, 0)
                )
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data)
        verification = verify_archive(temporary)
        with temporary.open("r+b") as stream:
            os.fsync(stream.fileno())
        # Atomic no-clobber publication. Unsupported filesystems fail closed.
        os.link(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    with (output / (destination.name + ".sha256")).open("x", encoding="ascii") as checksum:
        checksum.write(f"{verification['sha256']}  {destination.name}\n")
    print(json.dumps({"archive": str(destination), **verification}, indent=2))
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--build-dir", type=Path, required=True, help="completed reproduce.py output"
    )
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--runtime-sha256", help="require the exact accepted AXRT binary")
    args = parser.parse_args()
    build(args.build_dir, args.out, args.runtime_sha256)


if __name__ == "__main__":
    main()
