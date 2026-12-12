#!/usr/bin/env python3
"""Run the optional pinned C++ SDK gate without adding dependencies to C builds."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.bundle_platform import sdk_entries
from tools.json_data import list_value, load_object, str_value
from tools.project import environment, optional_example_command, source_guard

ROOT = Path(__file__).resolve().parents[1]
PYTHON_SOURCES = [
    "apps/build.py",
    "sdk/cpp_profile.py",
    "sdk/tests/check_cpp_profile.py",
    "toolchain/install_cpp.py",
    "tools/bundle_platform.py",
    "tools/check_cpp_profile.py",
    "tools/project.py",
    "sdk/examples/optional-libraries/tests/check_optional_arm.py",
    "sdk/examples/natural-math/check_natural_arm.py",
    "sdk/tests/check_mathedit_arm.py",
    "tests/test_cpp_profile.py",
    "tests/test_cpp_sync.py",
    "tests/test_optional_example_gate.py",
    "tests/test_platform_bundle.py",
]
CPP_SOURCES = [
    "sdk/include/aspex_cpp.hpp",
    "sdk/include/aspex_sync.hpp",
    "sdk/src/cpp_port.cpp",
    "sdk/examples/cpp-hello/main.cpp",
    "sdk/examples/cpp-sync/main.cpp",
    "sdk/tests/cpp_contract.cpp",
    "sdk/tests/math_linkage.cpp",
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(output: Path, cpp: Path, prefix: str) -> None:
    output.mkdir(parents=True, exist_ok=False)
    env = environment()
    resolved = shutil.which(prefix + "gcc", path=env["PATH"])
    if resolved is None:
        raise FileNotFoundError("Install pinned ARM GCC/newlib with toolchain/install.py")
    prefix = str(Path(resolved).absolute()).removesuffix("gcc")
    commands: list[dict[str, object]] = []
    report: dict[str, object] = {
        "schema": "aspex.cpp-profile-gate.v1",
        "status": "FAIL",
        "commands": commands,
        "original_os_execution": False,
        "lcd_publication_validated": False,
        "physical_device_acceptance": False,
    }

    def run(argv: list[str], *, cwd: Path = ROOT, isolated: bool = False) -> None:
        command_env = dict(env)
        if isolated:
            command_env["PYTHONPATH"] = ""
        completed = subprocess.run(
            argv, cwd=cwd, env=command_env, capture_output=True, text=True, check=False
        )
        commands.append(
            {
                "argv": argv,
                "cwd": str(cwd),
                "returncode": completed.returncode,
                "stdout": completed.stdout,
                "stderr": completed.stderr,
            }
        )
        print(f"{'PASS' if completed.returncode == 0 else 'FAIL'} {' '.join(argv)}", flush=True)
        if completed.returncode:
            raise RuntimeError(completed.stdout + completed.stderr)

    def build(name: str, manifest: str) -> None:
        run(
            [
                sys.executable,
                "apps/build.py",
                "--toolchain-prefix",
                prefix,
                "--cpp-dir",
                str(cpp),
                "--manifest",
                manifest,
                "--out",
                str(output / name),
                "--dist",
                str(output / (name + "-dist")),
            ]
        )

    try:
        with source_guard(output):
            run(["ruff", "check", *PYTHON_SOURCES])
            run(["ruff", "format", "--check", *PYTHON_SOURCES])
            run(["mypy", *PYTHON_SOURCES])
            run(["clang-format", "--dry-run", "--Werror", *CPP_SOURCES])
            run(
                [
                    sys.executable,
                    "-m",
                    "unittest",
                    "tests.test_cpp_profile",
                    "tests.test_cpp_sync",
                    "tests.test_platform_bundle",
                    "tests.test_sdk_libraries",
                    "tests.test_project_identity",
                    "tests.test_optional_example_gate",
                    "-v",
                ]
            )
            build("sample", "sdk/examples/cpp-hello/manifest.json")
            build("sync", "sdk/examples/cpp-sync/manifest.json")
            build("contract", "sdk/tests/cpp-contract.json")
            checked: set[str] = set()
            for name in ("sample", "sync", "contract"):
                built = load_object(output / name / "build-report.json")
                for raw in list_value(built["commands"]):
                    command = [str_value(value) for value in list_value(raw)]
                    if "-c" not in command:
                        continue
                    at = command.index("-c")
                    source = command[at + 1]
                    if not source.endswith(".cpp") or source in checked:
                        continue
                    # Use the exact GCC target/include configuration, omitting only
                    # the GCC-only code-generation flag Clang does not recognize.
                    flags = [value for value in command[1:at] if value != "-fno-gnu-unique"]
                    run(["clang-tidy", source, "--", "--target=arm-none-eabi", *flags])
                    checked.add(source)
            expected_cpp = {
                str((ROOT / source).resolve()) for source in CPP_SOURCES if source.endswith(".cpp")
            }
            sample = output / "sample-dist/cpp-hello-0.1.0.axf"
            run(
                [
                    sys.executable,
                    "sdk/tests/check_cpp_profile.py",
                    "--sample",
                    str(sample),
                    "--contract",
                    str(output / "contract-dist/cpp-contract.axf"),
                    "--out",
                    str(output / "arm-contract.json"),
                ]
            )
            # Exercise the actual distribution allowlist, ZIP extraction and an
            # isolated Python import path, not another in-repository build.
            entries = sdk_entries("3.1.0")
            kit_archive, kit = output / "sdk.zip", output / "extracted-sdk"
            with zipfile.ZipFile(kit_archive, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for name, data in sorted(entries.items()):
                    archive.writestr(name, data)
            with zipfile.ZipFile(kit_archive) as archive:
                archive.extractall(kit)  # All names come from checked member_name().
            for script in ("toolchain/install.py", "toolchain/install_cpp.py"):
                run([sys.executable, "-I", str(kit / script), "--help"], cwd=kit, isolated=True)
            run(
                [
                    sys.executable,
                    "-I",
                    str(kit / "apps/build.py"),
                    "--toolchain-prefix",
                    prefix,
                    "--cpp-dir",
                    str(cpp),
                    "--manifest",
                    str(kit / "sdk/examples/cpp-hello/manifest.json"),
                    "--out",
                    str(output / "standalone"),
                    "--dist",
                    str(output / "standalone-dist"),
                ],
                cwd=kit,
                isolated=True,
            )
            standalone = output / "standalone-dist/cpp-hello-0.1.0.axf"
            if sample.read_bytes() != standalone.read_bytes():
                raise ValueError("Extracted SDK sample differs from repository build")
            run(
                [
                    sys.executable,
                    "-I",
                    str(kit / "apps/build.py"),
                    "--toolchain-prefix",
                    prefix,
                    "--cpp-dir",
                    str(cpp),
                    "--manifest",
                    str(kit / "sdk/examples/cpp-sync/manifest.json"),
                    "--out",
                    str(output / "standalone-sync"),
                    "--dist",
                    str(output / "standalone-sync-dist"),
                ],
                cwd=kit,
                isolated=True,
            )
            sync_sample = output / "sync-dist/cpp-sync-3.1.0.axf"
            standalone_sync = output / "standalone-sync-dist/cpp-sync-3.1.0.axf"
            if sync_sample.read_bytes() != standalone_sync.read_bytes():
                raise ValueError("Extracted SDK C++ synchronization example differs")
            run(
                [
                    sys.executable,
                    "-I",
                    str(kit / "apps/build.py"),
                    "--toolchain-prefix",
                    prefix,
                    "--cpp-dir",
                    str(output / "deliberately-absent-cpp-inputs"),
                    "--out",
                    str(output / "ordinary-c"),
                    "--dist",
                    str(output / "ordinary-c-dist"),
                ],
                cwd=kit,
                isolated=True,
            )
            run(
                [
                    sys.executable,
                    "-I",
                    str(kit / "sdk/build_libraries.py"),
                    "--toolchain-prefix",
                    prefix,
                    "--out",
                    str(output / "optional-libraries"),
                ],
                cwd=kit,
                isolated=True,
            )
            for example in ("optional-libraries", "memory-benchmark"):
                run(
                    [
                        sys.executable,
                        "-I",
                        str(kit / "apps/build.py"),
                        "--toolchain-prefix",
                        prefix,
                        "--cpp-dir",
                        str(output / "deliberately-absent-cpp-inputs"),
                        "--manifest",
                        str(kit / "sdk/examples" / example / "manifest.json"),
                        "--out",
                        str(output / (example + "-example")),
                        "--dist",
                        str(output / (example + "-dist")),
                    ],
                    cwd=kit,
                    isolated=True,
                )
            # Exercise the bundled verifier as well as the bundled builder.
            # Derive both images from the checked receipt, including the ELF
            # symbols the complete fourteen-scenario fixture requires.
            run(
                optional_example_command(
                    output / "optional-libraries-example",
                    output / "optional-libraries-dist",
                    output / "optional-example-arm",
                    source=kit,
                ),
                cwd=kit,
                isolated=True,
            )
            run(
                [
                    sys.executable,
                    "-I",
                    str(kit / "sdk/examples/natural-math/check_natural_arm.py"),
                    "--toolchain-prefix",
                    prefix,
                    "--out",
                    str(output / "natural-sdk"),
                ],
                cwd=kit,
                isolated=True,
            )
            natural = load_object(output / "natural-sdk/contract.json")
            for raw in list_value(natural["commands"]):
                command = [str_value(value) for value in list_value(raw)]
                if "-c" not in command:
                    continue
                at = command.index("-c")
                natural_source = Path(command[at + 1])
                relative = natural_source.relative_to(kit)
                if relative != Path("sdk/tests/math_linkage.cpp"):
                    raise ValueError("Unexpected standalone C++ math contract source")
                if natural_source.read_bytes() != (ROOT / relative).read_bytes():
                    raise ValueError("Standalone C++ contract differs from packaged source")
                run(
                    [
                        "clang-tidy",
                        str(natural_source),
                        "--config-file=" + str(ROOT / ".clang-tidy"),
                        "--",
                        "--target=arm-none-eabi",
                        *command[1:at],
                    ],
                    cwd=kit,
                    isolated=True,
                )
                checked.add(str((ROOT / relative).resolve()))
            if checked != expected_cpp:
                raise ValueError("C++ analysis coverage differs from the maintained sources")
            run(
                [
                    sys.executable,
                    "-I",
                    str(kit / "sdk/tests/check_mathedit_arm.py"),
                    "--toolchain-prefix",
                    prefix,
                    "--out",
                    str(output / "natural-editor-arm"),
                ],
                cwd=kit,
                isolated=True,
            )
            report.update(
                {
                    "arm_contract": load_object(output / "arm-contract.json"),
                    "cpp_translation_units_checked": len(checked),
                    "sdk_files": {
                        name: hashlib.sha256(data).hexdigest() for name, data in entries.items()
                    },
                    "sdk_zip_sha256": sha256(kit_archive),
                    "sample_axf_sha256": sha256(sample),
                    "sync_axf_sha256": sha256(sync_sample),
                    "standalone_byte_identical": True,
                    "standalone_sync_byte_identical": True,
                    "ordinary_c_without_cpp_inputs": True,
                    "optional_library_build": load_object(output / "optional-libraries/build.json"),
                    "optional_example_arm_contract": load_object(
                        output / "optional-example-arm/arm-contract.json"
                    ),
                    "natural_math_sdk_contract": natural,
                    "natural_editor_arm_contract": load_object(
                        output / "natural-editor-arm/contract.json"
                    ),
                    "optional_examples_without_cpp_inputs": [
                        "optional-libraries",
                        "memory-benchmark",
                        "natural-math",
                    ],
                }
            )
        report["status"] = "PASS"
    finally:
        (output / "check.json").write_text(json.dumps(report, indent=2) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "build/cpp-profile")
    parser.add_argument("--cpp-dir", type=Path, default=ROOT / ".cache/cpp-sysroot")
    parser.add_argument(
        "--toolchain-prefix", default=os.environ.get("CROSS_COMPILE", "arm-none-eabi-")
    )
    args = parser.parse_args()
    check(args.out.resolve(), args.cpp_dir.resolve(), args.toolchain_prefix)


if __name__ == "__main__":
    main()
