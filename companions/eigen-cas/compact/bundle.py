#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Bundle exact compact CAS binaries with verified, independently rebuilt source."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from typing import Literal

HERE = Path(__file__).resolve().parent
COMPANION = HERE.parent
PROJECT = Path(
    os.environ.get(
        "ASPEX_SOURCE",
        COMPANION / "aspex-sdk-snapshot"
        if (COMPANION / "aspex-sdk-snapshot").is_dir()
        else COMPANION.parents[1],
    )
).resolve()
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(HERE))

from check_capacity import CASES as CAPACITY_CASES
from check_capacity import LIMIT_CASES, SPECIAL_CASES
from check_paged_arm import CASES as PAGED_CASES
from check_phase import CASE_COUNT as PHASE_CASE_COUNT

from runtime.tools.axf import parse as parse_application
from tools.axrt import parse as parse_module
from tools.json_data import int_value, list_value, load_object, object_value, str_value

SDK_SUPPORT = (
    "pyproject.toml",
    "poetry.lock",
    "toolchain/install.py",
    "toolchain/packages.json",
    "toolchain/README.md",
    "sdk/overlays.md",
)
SOURCE_SUFFIXES = {
    ".c",
    ".cpp",
    ".h",
    ".hpp",
    ".inc",
    ".py",
    ".ld",
    ".md",
    ".json",
    ".txt",
    ".toml",
    ".lock",
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encoded(value: object) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def relative_name(value: object) -> str:
    name = str_value(value)
    path = PurePosixPath(name)
    if (
        not name
        or path.is_absolute()
        or path.as_posix() != name
        or ".." in path.parts
        or "\\" in name
        or ":" in name
    ):
        raise ValueError(f"Unsafe package path: {name}")
    return name


def pinned_files(root: Path, identities: object) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    for key, expected in object_value(identities).items():
        name = relative_name(key)
        path = (root / name).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError(f"Source escapes its declared root: {name}")
        data = path.read_bytes()
        if digest(data) != str_value(expected):
            raise ValueError(f"File changed since its build receipt: {name}")
        result[name] = data
    if not result:
        raise ValueError("Empty corresponding-source identity set")
    return result


def source_member(members: dict[str, bytes], name: str, data: bytes) -> None:
    name = relative_name(name)
    path = PurePosixPath(name)
    if path.suffix not in SOURCE_SUFFIXES and path.name not in {
        "LICENSE",
        "Makefile",
        ".gitignore",
    }:
        raise ValueError(f"Not an allowed public source file: {name}")
    if name in members and members[name] != data:
        raise ValueError(f"Conflicting source member: {name}")
    members[name] = data


def tar_bytes(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with gzip.GzipFile(fileobj=buffer, mode="wb", filename="", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name, data in sorted(members.items()):
                info = tarfile.TarInfo("eigen-cas-source/" + relative_name(name))
                info.mode = 0o644
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def zip_bytes(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, data in sorted(members.items()):
            info = zipfile.ZipInfo(relative_name(name), date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data, compresslevel=9)
    return buffer.getvalue()


def phase_evidence(build: Path, receipt: dict[str, object]) -> list[dict[str, object]]:
    elf = (build / "contract/phase-contract.elf").read_bytes()
    expected = str_value(receipt["contract_elf_sha256"])
    if digest(elf) != expected:
        raise ValueError("Contract ELF differs from the built source")
    results = []
    for offset in (0, 4096):
        evidence = load_object(build / f"phase-contract-{offset}.json")
        if (
            evidence.get("status") != "PASS"
            or evidence.get("return") != 0
            or evidence.get("error") is not None
            or evidence.get("elf_sha256") != expected
            or evidence.get("arena_offset") != offset
            or evidence.get("arm926_instructions") is not True
            or evidence.get("actual_axrt_loader") is not True
            or evidence.get("stack_reserved_bytes") != 16384
            or evidence.get("stack_balanced_at_return") is not True
            or evidence.get("engine_heap_budget_bytes") != 32768
            or evidence.get("app_allocator_live_at_return") != 0
            or evidence.get("file_handles_live_at_return") != 0
            or evidence.get("original_os_execution") is not False
            or evidence.get("physical_hardware_execution") is not False
            or len(list_value(evidence.get("cases"))) != PHASE_CASE_COUNT
            or evidence.get("io_failure_checks") != 9
            or len(list_value(evidence.get("io_cases"))) != PHASE_CASE_COUNT
            or len(list_value(evidence.get("phase_execution"))) != PHASE_CASE_COUNT + 12
        ):
            raise ValueError(f"Missing or mismatched successful ARM phase evidence: {offset}")
        # Publish only this fixture's structured facts, never incidental paths,
        # failure buffers or other private observer fields. Host timing varies.
        keys = (
            "status",
            "return",
            "error",
            "pc",
            "arena_offset",
            "elf_sha256",
            "arm926_instructions",
            "actual_axrt_loader",
            "original_os_execution",
            "physical_hardware_execution",
            "cache_publication",
            "stack_reserved_bytes",
            "stack_observed_bytes",
            "stack_balanced_at_return",
            "app_allocator_peak_bytes",
            "app_allocator_calls",
            "engine_heap_budget_bytes",
            "engine_allocator_peak_bytes",
            "app_allocator_live_at_return",
            "file_handles_live_at_return",
            "file_handles_peak",
            "publications",
            "cases",
            "io_cases",
            "io_failure_checks",
            "phase_execution",
            "basic_blocks",
        )
        results.append({key: evidence[key] for key in keys})
    return results


def capacity_evidence(
    build: Path,
    receipt: dict[str, object],
    kind: Literal["capacity", "limits", "special"] = "capacity",
) -> dict[str, object]:
    directory, contract_kind, cases = {
        "capacity": ("capacity-contract", "general-capacity", CAPACITY_CASES),
        "limits": ("limit-contract", "proved-limits", LIMIT_CASES),
        "special": ("special-contract", "optional-special-functions", SPECIAL_CASES),
    }[kind]
    evidence = load_object(build / directory / "contract.json")
    rows = [object_value(row) for row in list_value(evidence.get("cases"))]
    engine = object_value(object_value(receipt["modules"])["engine"])
    sources = object_value(receipt["companion_sources"])
    for name in ("check_capacity.py", "capacity_contract.c", "phase_contract.c"):
        if digest((HERE / name).read_bytes()) != sources["compact/" + name]:
            raise ValueError("Capacity contract source differs from the built source: " + name)
    if (
        evidence.get("status") != "PASS"
        or evidence.get("contract_kind") != contract_kind
        or evidence.get("source_build_sha256") != digest((build / "build.json").read_bytes())
        or evidence.get("elf_sha256") != digest((build / directory / "capacity.elf").read_bytes())
        or evidence.get("engine_sha256") != engine["sha256"]
        or evidence.get("resource_hashes") != receipt["resources"]
        or evidence.get("completed_cases") != len(cases)
        or len(rows) != len(cases)
        or evidence.get("return_value") != 0
        or evidence.get("error") is not None
        or evidence.get("stack_reserved_bytes") != 16384
        or evidence.get("callee_saved_preserved") is not True
        or evidence.get("original_os_execution") is not False
        or evidence.get("physical_hardware_execution") is not False
        or evidence.get("actual_production_engine_modules") is not True
        or tuple(
            (row.get("expression"), row.get("heap_budget"), row.get("status"), row.get("answer"))
            for row in rows
        )
        != cases
        or (kind == "capacity" and int_value(rows[7]["engine_peak"]) <= 32768)
        or any(row.get("live_bytes") != 0 or row.get("live_files") != 0 for row in rows)
        or any(int_value(row["engine_peak"]) > int_value(row["heap_budget"]) for row in rows)
    ):
        raise ValueError("Missing or mismatched successful 32/48 KiB ARM capacity evidence")
    return {key: value for key, value in evidence.items() if key != "host_seconds"}


def paged_evidence(build: Path, receipt: dict[str, object]) -> dict[str, object]:
    evidence = load_object(build / "paged-arm-contract/contract.json")
    rows = [object_value(row) for row in list_value(evidence.get("cases"))]
    engine = object_value(object_value(receipt["modules"])["engine"])
    sources = object_value(receipt["companion_sources"])
    if (
        evidence.get("status") != "PASS"
        or evidence.get("completed_cases") != len(PAGED_CASES)
        or len(rows) != len(PAGED_CASES)
        or evidence.get("matrix_comparison") is not False
        or evidence.get("allocation_failure_injections") != 2
        or evidence.get("matrix_policy") != object_value(receipt["profile"])["matrix_policy"]
        or evidence.get("return_value") != 0
        or evidence.get("error") is not None
        or evidence.get("source_build_sha256") != digest((build / "build.json").read_bytes())
        or evidence.get("elf_sha256")
        != digest((build / "paged-arm-contract/paged.elf").read_bytes())
        or evidence.get("engine_sha256") != engine["sha256"]
        or evidence.get("resource_hashes") != receipt["resources"]
        or evidence.get("runner_sha256") != sources["compact/check_paged_arm.py"]
        or evidence.get("original_os_execution") is not False
        or evidence.get("physical_hardware_execution") is not False
        or evidence.get("actual_production_engine_module") is not True
        or evidence.get("stack_reserved_bytes") != 16384
        or evidence.get("stack_balanced_at_return") is not True
        or evidence.get("callee_saved_preserved") is not True
        or evidence.get("app_allocator_live_at_return") != 0
        or evidence.get("file_handles_live_at_return") != 0
        or tuple((row.get("status"), row.get("answer"), row.get("budget")) for row in rows)
        != tuple(case[:3] for case in PAGED_CASES)
        or any(int_value(row["engine_peak"]) > int_value(row["budget"]) for row in rows)
        or any(
            not int_value(rows[index]["reads"]) or not int_value(rows[index]["writes"])
            for index, case in enumerate(PAGED_CASES)
            if case[3]
        )
        or any(
            int_value(row["retained_ram"])
            or int_value(row["retained_file"])
            or int_value(row["entry_result"])
            for index, row in enumerate(rows)
            if index not in (17, 18, 23)
        )
        or any(
            not int_value(rows[index]["retained_ram"]) or rows[index].get("entry_result") != -9
            for index in (17, 18, 23)
        )
        or any(
            int_value(rows[index][key])
            for index in (19, 20, 21, 23, 24)
            for key in ("reads", "writes", "closes")
        )
        or rows[17].get("retained_file") != 1
        or rows[18].get("retained_file") != 0
        or rows[23].get("retained_file") != 0
    ):
        raise ValueError("Missing or mismatched production ARM paged mathematics evidence")
    return {key: value for key, value in evidence.items() if key != "host_seconds"}


def build_options(receipt: dict[str, object]) -> list[str]:
    revision = int_value(receipt.get("firmware_revision"))
    jobs = int_value(receipt.get("jobs"))
    policy = str_value(object_value(receipt.get("profile")).get("matrix_policy"))
    if revision not in (17818, 19148):
        raise ValueError("Unsupported CAS firmware revision")
    if not 1 <= jobs <= 4:
        raise ValueError("Unsupported CAS build job count")
    if policy not in ("auto", "paged", "legacy-paged"):
        raise ValueError("Unsupported CAS matrix policy")
    return ["--revision", str(revision), "--jobs", str(jobs), "--matrix-policy", policy]


def validate_binaries(build: Path, receipt: dict[str, object]) -> dict[str, bytes]:
    revision = int_value(receipt.get("firmware_revision"))
    if revision not in (17818, 19148):
        raise ValueError("Unsupported CAS firmware revision")
    application = object_value(receipt["application"])
    axf = (build / "eigen-cas.axf").read_bytes()
    parsed = parse_application(axf)
    if parsed.sha256 != application.get("sha256") or any(
        application.get(key) != value for key, value in parsed.metadata.items()
    ):
        raise ValueError("AXF differs from its build identity")
    if digest((build / "app/eigen-cas.elf").read_bytes()) != application.get("elf_sha256"):
        raise ValueError("Application ELF differs from its build identity")
    resources = pinned_files(build / "resources", receipt["resources"])
    modules = object_value(receipt["modules"])
    # The checked operation ABI defines the entire required numeric leaf set.
    # A mutually edited receipt and file directory cannot silently omit a leaf.
    header = (HERE / "math_ops.h").read_bytes()
    if digest(header) != object_value(receipt["companion_sources"]).get("compact/math_ops.h"):
        raise ValueError("Math operation ABI differs from the built source")
    match = re.search(r"enum cas_math_operation\s*\{([^}]+)\};", header.decode())
    if match is None:
        raise ValueError("Missing numeric operation ABI")
    items = [item.strip() for item in match[1].split(",")]
    if not items or items[-1] != "CAS_MATH_COUNT" or len(set(items)) != len(items):
        raise ValueError("Numeric operation ABI is not a unique ordered list")
    leaves = []
    for item in items[:-1]:
        operation = re.fullmatch(r"CAS_MATH_([A-Z0-9]+)", item)
        if operation is None:
            raise ValueError("Unsupported numeric operation ABI entry")
        leaves.append("math-" + operation[1].lower())
    for name in ("phase.h", "eigensym_api.h", "nroots_api.h", "persistence.h", "bessel.h"):
        if digest((HERE / name).read_bytes()) != object_value(receipt["companion_sources"]).get(
            "compact/" + name
        ):
            raise ValueError("Numeric matrix host ABI differs from the built source")
    # The sequential Bessel parents request these four pinned scalar bases.
    # Keep them mandatory even if a forged receipt and directory both omit one.
    required_modules = {
        "engine",
        "ui",
        "eigensym",
        "nroots",
        "persistence",
        *leaves,
        "math-j0",
        "math-j1",
        "math-y0",
        "math-y1",
    }
    expected = {name + ".axrt" for name in required_modules} | {"integral-rules.bin"}
    if not leaves or set(resources) != expected or set(modules) != required_modules:
        raise ValueError("The complete matched CAS resource set is required")
    if {p.name for p in (build / "resources").iterdir()} != expected:
        raise ValueError("Unexpected or missing build resource")
    for name, value in modules.items():
        metadata = object_value(value)
        parsed_module = parse_module(resources[name + ".axrt"])
        if parsed_module.get("firmware_revision") != revision:
            raise ValueError(f"Module firmware revision differs from the CAS build: {name}")
        if any(metadata.get(key) != item for key, item in parsed_module.items()):
            raise ValueError(f"Module differs from its build identity: {name}")
        if digest((build / name / (name + ".elf")).read_bytes()) != metadata.get("elf_sha256"):
            raise ValueError(f"Module ELF differs from its build identity: {name}")
    if resources["integral-rules.bin"] != (build / "source/integral-rules.bin").read_bytes():
        raise ValueError("Integral rules differ from the generated source")
    return {"Apps/eigen-cas.axf": axf, **{"Resources/CAS/" + n: b for n, b in resources.items()}}


SOURCE_README = """# Compact Eigen CAS corresponding source

This independent GPL-2.0-or-later companion uses the public Aspex ABI. The
snapshot under aspex-sdk-snapshot contains the MIT build inputs used for these
binaries. See compact/README.md for supported mathematics and explicit limits,
compact/UI.md for controls, and SOURCE.json for the pinned upstream files.
The original port and license remain under eigenmath-port/.

Rebuild on Linux x86-64 with Python 3.12 or later and the pinned GCC 14.2.1/newlib:

    cd aspex-sdk-snapshot
    python -m pip install poetry==2.5.2
    poetry sync
    poetry run python toolchain/install.py --download
    cd ..
    aspex-sdk-snapshot/.venv/bin/python compact/build.py --output build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_phase.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_phase.py build/rebuilt --offset 4096
    aspex-sdk-snapshot/.venv/bin/python compact/check_capacity.py build/rebuilt --out build/rebuilt/capacity-contract
    aspex-sdk-snapshot/.venv/bin/python compact/check_capacity.py build/rebuilt --limits --out build/rebuilt/limit-contract
    aspex-sdk-snapshot/.venv/bin/python compact/check_capacity.py build/rebuilt --special --out build/rebuilt/special-contract
    aspex-sdk-snapshot/.venv/bin/python compact/check_paged_arm.py build/rebuilt --out build/rebuilt/paged-arm-contract
    aspex-sdk-snapshot/.venv/bin/python compact/check_paged_math.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_format.py
    aspex-sdk-snapshot/.venv/bin/python compact/check_runtime.py
    aspex-sdk-snapshot/.venv/bin/python compact/check_session.py
    aspex-sdk-snapshot/.venv/bin/python compact/check_notebook.py
    aspex-sdk-snapshot/.venv/bin/python compact/check_notebook_arm.py --out build/notebook-arm
    aspex-sdk-snapshot/.venv/bin/python compact/check_ui.py
    aspex-sdk-snapshot/.venv/bin/python compact/check_engine.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_product_phase.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_display.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_display.py build/rebuilt --bindings
    aspex-sdk-snapshot/.venv/bin/python compact/check_decimal.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_values.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_eigensym.py --output build/eigensym-leaf
    aspex-sdk-snapshot/.venv/bin/python compact/check_eigensym_engine.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_inverse.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_eigensym_phase.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_binding_phase.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_inverse_phase.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_limits.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_special.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_bigint.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_rule_io.py build/rebuilt
    aspex-sdk-snapshot/.venv/bin/python compact/check_supervisor.py build/rebuilt

Set POETRY_VIRTUALENVS_IN_PROJECT=true before poetry sync to use the paths above.
The compiler packages need glibc 2.38 or later and host libisl23, libmpc3,
libmpfr6, libgmp10, zlib and libzstd. The host contracts also need C and C++ compilers.
ARM_SYSROOT may point at another verified toolchain/sysroot/usr. No firmware,
NAND image or original-OS model is needed for this rebuild or these contracts.

generated/ contains the exact transformed engine, integral rule input and
profile from the accepted build. They are comparison copies: compact/build.py
regenerates them from the pinned upstream source and preparation scripts.
receipts/ records the matched build and the two modeled ARM contracts.
SOURCE-MANIFEST.json binds every source member. The binary bundle additionally
includes GPL, MIT, newlib and GCC runtime notices; keep those with redistribution.
Original-OS execution and physical-device acceptance are separate evidence.
"""


def source_members(build: Path, receipt: dict[str, object]) -> dict[str, bytes]:
    members: dict[str, bytes] = {}
    for root, identities, prefix in (
        (COMPANION, receipt["companion_sources"], ""),
        (PROJECT, receipt["sdk_sources"], "aspex-sdk-snapshot/"),
        (build / "source/eigenmath-upstream", receipt["upstream_sources"], "eigenmath-upstream/"),
        (
            build / "source/eigenmath-port/src",
            receipt["generated_engine_sources"],
            "generated/eigenmath-port/src/",
        ),
        (
            build / "source/eigenmath-port",
            receipt["generated_port_files"],
            "generated/eigenmath-port/",
        ),
    ):
        for name, data in pinned_files(root, identities).items():
            source_member(members, prefix + name, data)
    for name in (
        "UPSTREAM.json",
        "eigenmath-port/LICENSE",
        "compact/README.md",
        "compact/UI.md",
        "compact/IO.md",
        "compact/NOTEBOOK.md",
        "compact/PAGED-MATH.md",
        "compact/DECIMAL.md",
        "compact/VALUES.md",
        "compact/EIGENSYM.md",
        "compact/INVERSE.md",
        "compact/REMAINING-CAPABILITIES.md",
        "compact/EXCLUDED-OPERATIONS.md",
    ):
        source_member(members, name, (COMPANION / name).read_bytes())
    for name in SDK_SUPPORT:
        source_member(members, "aspex-sdk-snapshot/" + name, (PROJECT / name).read_bytes())
    for path in sorted((PROJECT / "sdk/licenses").rglob("*")):
        if path.is_file():
            source_member(
                members, "aspex-sdk-snapshot/" + str(path.relative_to(PROJECT)), path.read_bytes()
            )
    members["generated/integral-rules.bin"] = (build / "source/integral-rules.bin").read_bytes()
    members["generated/integral-rules.json"] = (build / "source/integral-rules.json").read_bytes()
    members["generated/profile.json"] = encoded(receipt["profile"])
    public_receipt = {
        **receipt,
        "runtime_libraries": {
            Path(name).name: value
            for name, value in object_value(receipt["runtime_libraries"]).items()
        },
    }
    members["receipts/build.json"] = encoded(public_receipt)
    for evidence in phase_evidence(build, receipt):
        members[f"receipts/phase-contract-{evidence['arena_offset']}.json"] = encoded(evidence)
    members["receipts/paged-arm-contract.json"] = encoded(paged_evidence(build, receipt))
    members["receipts/capacity-contract.json"] = encoded(capacity_evidence(build, receipt))
    members["receipts/limit-contract.json"] = encoded(capacity_evidence(build, receipt, "limits"))
    members["receipts/special-contract.json"] = encoded(
        capacity_evidence(build, receipt, "special")
    )
    members["README.md"] = SOURCE_README.replace(
        "compact/build.py --output build/rebuilt",
        "compact/build.py --output build/rebuilt " + " ".join(build_options(receipt)),
    ).encode()
    members["SOURCE-MANIFEST.json"] = encoded(
        {name: digest(data) for name, data in sorted(members.items())}
    )
    return members


def rebuild_source(archive: bytes, receipt: dict[str, object], sysroot: Path) -> dict[str, str]:
    environment = {key: value for key, value in os.environ.items() if key != "ASPEX_SOURCE"}
    environment.update(
        ARM_SYSROOT=str(sysroot.resolve()), PYTHONPATH="", PYTHONDONTWRITEBYTECODE="1"
    )
    outputs: dict[str, str] = {}
    with tempfile.TemporaryDirectory(prefix="aspex-cas-source-") as temporary:
        folder = Path(temporary)
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            tar.extractall(folder, filter="data")
        restored = folder / "eigen-cas-source"
        build = folder / "rebuilt"
        commands = [
            (
                "build",
                [
                    str(restored / "compact/build.py"),
                    "--output",
                    str(build),
                    *build_options(receipt),
                ],
            ),
            *[
                (name, [str(restored / "compact" / (name + ".py"))])
                for name in (
                    "check_format",
                    "check_runtime",
                    "check_session",
                    "check_notebook",
                    "check_ui",
                )
            ],
            ("check_engine", [str(restored / "compact/check_engine.py"), str(build)]),
            ("check_product_phase", [str(restored / "compact/check_product_phase.py"), str(build)]),
            ("check_display", [str(restored / "compact/check_display.py"), str(build)]),
            (
                "check_binding_display",
                [str(restored / "compact/check_display.py"), str(build), "--bindings"],
            ),
            ("check_values", [str(restored / "compact/check_values.py"), str(build)]),
            ("check_decimal", [str(restored / "compact/check_decimal.py"), str(build)]),
            (
                "check_eigensym",
                [
                    str(restored / "compact/check_eigensym.py"),
                    "--output",
                    str(folder / "eigensym-leaf"),
                ],
            ),
            (
                "check_eigensym_engine",
                [str(restored / "compact/check_eigensym_engine.py"), str(build)],
            ),
            ("check_inverse", [str(restored / "compact/check_inverse.py"), str(build)]),
            (
                "check_eigensym_phase",
                [str(restored / "compact/check_eigensym_phase.py"), str(build)],
            ),
            (
                "check_binding_phase",
                [str(restored / "compact/check_binding_phase.py"), str(build)],
            ),
            (
                "check_inverse_phase",
                [str(restored / "compact/check_inverse_phase.py"), str(build)],
            ),
            ("check_limits", [str(restored / "compact/check_limits.py"), str(build)]),
            ("check_special", [str(restored / "compact/check_special.py"), str(build)]),
            ("check_paged_math", [str(restored / "compact/check_paged_math.py"), str(build)]),
            ("check_bigint", [str(restored / "compact/check_bigint.py"), str(build)]),
            ("check_rule_io", [str(restored / "compact/check_rule_io.py"), str(build)]),
            ("check_supervisor", [str(restored / "compact/check_supervisor.py"), str(build)]),
        ]
        for name, command in commands:
            result = subprocess.run(
                [sys.executable, *command],
                cwd=folder,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode:
                raise RuntimeError(
                    f"Isolated corresponding-source {name} failed:\n{result.stdout}\n{result.stderr}"
                )
            outputs[name] = result.stdout.strip() if name != "build" else "passed"
        rebuilt = load_object(build / "build.json")
        for key in (
            "firmware_revision",
            "resources",
            "generated_engine_sources",
            "generated_port_files",
            "profile",
            "contract_elf_sha256",
        ):
            if rebuilt.get(key) != receipt.get(key):
                raise ValueError(f"Isolated source rebuild changed {key}")
        old_app, new_app = (
            object_value(receipt["application"]),
            object_value(rebuilt["application"]),
        )
        if old_app.get("sha256") != new_app.get("sha256") or old_app.get(
            "elf_sha256"
        ) != new_app.get("elf_sha256"):
            raise ValueError("Isolated source rebuild changed the AXF or application ELF")
        outputs["axf_sha256"] = str_value(new_app["sha256"])
        outputs["contract_elf_sha256"] = str_value(rebuilt["contract_elf_sha256"])
    return outputs


def bundle(build: Path, output: Path, sysroot: Path) -> dict[str, object]:
    build, output = build.resolve(), output.resolve()
    if output.exists():
        raise FileExistsError(output)
    receipt = load_object(build / "build.json")
    payload = validate_binaries(build, receipt)
    members = source_members(build, receipt)
    source = tar_bytes(members)
    print("Rebuilding the extracted corresponding source...", flush=True)
    rebuilt = rebuild_source(source, receipt, sysroot)
    application = object_value(receipt["application"])
    value = int_value(application["app_version"])
    version = f"{value >> 16}.{value >> 8 & 255}.{value & 255}"
    revision = int_value(receipt["firmware_revision"])
    stem = f"eigen-cas-compact-{version}-rev{revision}"
    source_name = stem + "-source.tar.gz"
    payload["source/" + source_name] = source
    payload["LICENSE-GPL-2.txt"] = (COMPANION / "eigenmath-port/LICENSE").read_bytes()
    payload["LICENSE-Aspex-MIT.txt"] = (PROJECT / "LICENSE").read_bytes()
    for path in sorted((PROJECT / "sdk/licenses").rglob("*")):
        if path.is_file():
            payload["runtime-notices/" + str(path.relative_to(PROJECT / "sdk/licenses"))] = (
                path.read_bytes()
            )
    payload["README.md"] = (
        b"# Independent compact Eigen CAS\n\n"
        b"Copy Apps/eigen-cas.axf to /Apps and every file under Resources/CAS to /Resources/CAS. "
        b"Keep this matched set together. The Runtime must provide executable-memory service v1 "
        b"(ID 8); absent support is reported as unavailable. See the included corresponding-source "
        b"compact/README.md and compact/UI.md for mathematics, controls and bounded capacities.\n\n"
        b"This GPL-2.0-or-later companion is independent of the MIT Runtime and is not the original "
        b"Prizm application. Keep the complete source archive and all GPL/MIT/runtime notices with "
        b"binary redistribution. Packaging verifies an isolated byte-identical source rebuild, "
        b"host contracts and matched modeled ARM926 contracts. Original-OS and physical-device "
        b"acceptance are separate evidence.\n"
    )
    manifest: dict[str, object] = {
        "schema": "aspex.eigen-cas.compact-distribution.v1",
        "version": version,
        "firmware_revision": revision,
        "license": "GPL-2.0-or-later",
        "source_regeneration_verified": True,
        "isolated_binary_rebuild_verified": True,
        "source_file_count": len(members),
        "source_archive_sha256": digest(source),
        "application": application,
        "resources": receipt["resources"],
        "modules": receipt["modules"],
        "profile": receipt["profile"],
        "isolated_checks": rebuilt,
        "arm_phase_contracts": phase_evidence(build, receipt),
        "arm_capacity_contract": capacity_evidence(build, receipt),
        "arm_limit_contract": capacity_evidence(build, receipt, "limits"),
        "arm_special_contract": capacity_evidence(build, receipt, "special"),
        "arm_paged_math_contract": paged_evidence(build, receipt),
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "files": {
            name: {"bytes": len(data), "sha256": digest(data)}
            for name, data in sorted(payload.items())
        },
    }
    payload["manifest.json"] = encoded(manifest)
    archive = zip_bytes(payload)
    output.mkdir(parents=True, exist_ok=False)
    (output / source_name).write_bytes(source)
    (output / (stem + ".zip")).write_bytes(archive)
    (output / "manifest.json").write_bytes(encoded(manifest))
    (output / "SHA256SUMS").write_text(
        f"{digest(source)}  {source_name}\n{digest(archive)}  {stem}.zip\n"
    )
    return {
        "status": "passed",
        "archive": str(output / (stem + ".zip")),
        "sha256": digest(archive),
        "source_sha256": digest(source),
        "axf_sha256": application["sha256"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument(
        "--sysroot",
        type=Path,
        default=Path(os.environ.get("ARM_SYSROOT", PROJECT / "toolchain/sysroot/usr")),
    )
    args = parser.parse_args()
    print(json.dumps(bundle(args.build, args.out, args.sysroot)), flush=True)


if __name__ == "__main__":
    main()
