#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Explicit experimental AXF gate for the preserved lossless Thumb CAS profile."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
COMPANION = ROOT / "companions/eigen-cas"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from memory import compress_primes, primes

from runtime.tools.axf import pack_elf, parse
from tools.arm_image import ArmImageError, read_arm_image

BASES = (0x1000000, 0x1800000)
SCENARIOS = (
    "first_invocation",
    "restored_invocation",
    "natural_fraction",
    "natural_matrix",
    "cancel_on",
    "cancel_exit",
    "result_reuse",
    "history_restore",
    "matrix_edit",
    "allocation_failure",
    "abi17_periodic_refresh",
    "display_unavailable_periodic_refresh",
)
SOURCE_FILES = (
    "LICENSE",
    "tools/arm_image.py",
    "tools/json_data.py",
    "runtime/tools/axf.py",
    "runtime/tools/icons.py",
    "catalog/tests/check_alias_sync.py",
    "companions/eigen-cas/arm_fixture.py",
    "companions/eigen-cas/check_axf_app.py",
    "companions/eigen-cas/experiments/memory.py",
    "companions/eigen-cas/experiments/check_mixed_reader.py",
    "companions/eigen-cas/experiments/package_mixed.py",
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n")


def run(command: list[str], log: Path, project: Path | None = None) -> None:
    environment = dict(os.environ)
    if project is not None:
        environment["ASPEX_SOURCE"] = str(project)
    with log.open("w") as stream:
        subprocess.run(command, cwd=ROOT, env=environment, stdout=stream, stderr=stream, check=True)


def check_engine(evidence: Path, elf: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = json.loads(evidence.read_text())
    if len(rows) != 2 or {row["base"] for row in rows} != set(BASES):
        raise ValueError("Engine evidence must cover both required bases")
    for row in rows:
        fields = row["fixture_results"]
        if not (
            row["status"] == "passed"
            and row["cpu_model"] == "ARM926"
            and row["elf_sha256"] == digest(elf)
            and row["reader_sha256"] == digest(ROOT / "tools/arm_image.py")
            and fields["fixture_cases"] == 19
            and fields["fixture_typed_session_replay"] == 1
            and fields["fixture_live"] == fields["fixture_engine_live"] == 0
            and row["original_os_execution"] is False
        ):
            raise ValueError("Engine evidence does not match this ELF/reader or failed")
    return rows


def check_gui(evidence: Path, elf: Path, axf_sha: str, base: int, project: Path) -> dict[str, Any]:
    row: dict[str, Any] = json.loads(evidence.read_text())
    if not (
        row["status"] == "passed"
        and row["cpu_model"] == "ARM926"
        and row["axf_sha256"] == axf_sha
        and row["elf_sha256"] == digest(elf)
        and row["fixture_sha256"] == digest(COMPANION / "check_axf_app.py")
        and row["sdk_api_header_sha256"] == digest(project / "services/include/aspex.h")
        and row["relocated_base"] == base
        and row["actual_packaged_axf"] is True
        and row["original_os_execution"] is False
    ):
        raise ValueError("GUI evidence does not match this AXF/ELF/fixture or failed")
    for name in SCENARIOS:
        item = row[name]
        if item["live"] != 0 or item["engine_live_after_return"] != 0 or item["redraw"] != 1:
            raise ValueError(f"GUI cleanup failed: {name}")
    if row["allocation_failure"]["injected_allocation_failures"] != 1:
        raise ValueError("Missing GUI OOM injection")
    if any(row[name]["injected_interrupts"] != 1 for name in ("cancel_on", "cancel_exit")):
        raise ValueError("Missing GUI cancellation injection")
    return row


def runtime_budget(path: Path | None, cas_request: int) -> dict[str, Any] | None:
    if path is None:
        return None
    build = json.loads(path.read_text())
    elf = path.parent / "aspex-runtime.elf"
    image = read_arm_image(elf, entry_symbol="ax_runtime_dispatch")
    if not (
        digest(elf) == build["elf_sha256"]
        and len(image["payload"]) == build["image_bytes"]
        and image["bss"] == build["bss_bytes"]
    ):
        raise ValueError("Runtime build receipt does not match its actual ELF")
    request = max(64 + build["image_bytes"] + build["bss_bytes"], build["file_bytes"]) + 7
    pages = (request + 4095) // 4096
    cas_pages = (cas_request + 4095) // 4096
    return {
        "build_receipt_sha256": digest(path),
        "elf_sha256": digest(elf),
        "module_sha256": build["sha256"],
        "module_version": build["module_version"],
        "image_bytes": build["image_bytes"],
        "bss_bytes": build["bss_bytes"],
        "file_bytes": build["file_bytes"],
        "bootstrap_request_bytes": request,
        "bootstrap_request_formula": "max(64 + image + bss, file_bytes) + 7",
        "runtime_pages": pages,
        "cas_fixed_pages": cas_pages,
        "original_total_pool_pages": 75,
        "original_reserved_pages": 5,
        "optimistic_pages_after_runtime_and_reserve": 70 - pages,
        "fixed_page_shortfall_before_other_os_and_dynamic_heap": cas_pages + pages - 70,
        "current_free_pages_measured": False,
        "ordinary_heap_can_hold_current_fixed_images": cas_pages + pages <= 70,
    }


def bundle_source(source: Path, experiment: Path, out: Path) -> dict[str, Any]:
    # Keep the original full corresponding source, pinned upstream and all
    # notices together with the transformations and the exact packing tools.
    members = {name: ROOT / name for name in SOURCE_FILES}
    members["reference-source.tar.gz"] = source
    members["LICENSE-Eigenmath-GPL-2.txt"] = experiment / "eigenmath-port/LICENSE"
    for notice in (experiment / "aspex-sdk-snapshot/sdk/licenses").rglob("*"):
        if notice.is_file():
            members[
                "runtime-notices/"
                + str(notice.relative_to(experiment / "aspex-sdk-snapshot/sdk/licenses"))
            ] = notice
    with tempfile.TemporaryDirectory(prefix="cas-mixed-source-") as temporary:
        folder = Path(temporary)
        with tarfile.open(source) as archive:
            archive.extractall(folder, filter="data")
        restored = folder / "eigen-cas-source"
        subprocess.run(
            [sys.executable, str(restored / "prepare_port.py")], check=True, capture_output=True
        )
        table = restored / "eigenmath-port/src/primetab.cpp"
        compress_primes(table, primes(table))
        expected = {
            p.name: digest(p) for p in (experiment / "eigenmath-port/src").iterdir() if p.is_file()
        }
        actual = {p.name: digest(p) for p in table.parent.iterdir() if p.is_file()}
        if expected != actual:
            raise ValueError("Reference plus lossless transform did not regenerate this engine")
    readme = out / "SOURCE-README.md"
    readme.write_text(
        "# Experimental standalone GPL CAS corresponding source\n\n"
        "This is an ARM-entry/Thumb-1 body experiment, not a stock-OS accepted release. "
        "Keep this complete source archive and notices with the AXF. The reference-source.tar.gz "
        "contains the pinned Eigenmath upstream, maintained companion, MIT SDK sources and licenses. "
        "No CAS feature or capacity is removed. The only engine-source transform is the lossless "
        "prime table representation; mixed compilation and packaging are explicit experiments.\n\n"
        "Use Python with pyelftools and Unicorn 2.1.4, ARM GCC/newlib 14.2.1. From the extracted "
        "source root, run:\n\n```sh\n"
        "python companions/eigen-cas/experiments/memory.py --source reference-source.tar.gz "
        "--sysroot /path/to/arm-sysroot/usr --variant prime-gap-thumb --out generated\n"
        "python companions/eigen-cas/experiments/package_mixed.py --enable-mixed-armv5 "
        "--experiment-root generated/eigen-cas-source --source reference-source.tar.gz --out gate\n"
        "```\n\nThe first experiment intentionally observes the reference snapshot's default "
        "ARM-only packer rejecting the mixed ELF; it still completes its engine and 10,000-prime "
        "checks and writes result.json. The second command uses the explicit validated profile, "
        "packs the AXF, and runs both complete GUI/engine fixtures at two addresses. "
        "Without --engine-evidence/--gui-evidence, no prior execution receipt is reused. "
        "--runtime-build may additionally point to a separately verified Runtime build.json "
        "to reproduce the capacity calculation; it does not alter this AXF.\n"
    )
    members["README.md"] = readme
    archive_path = out / "eigen-cas-3.1-thumb-experimental-source.tar.gz"
    with (
        archive_path.open("wb") as raw,
        gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz,
        tarfile.open(fileobj=gz, mode="w") as archive,
    ):
        for name, path in sorted(members.items()):
            info = archive.gettarinfo(str(path), arcname="aspex-mixed-source/" + name)
            info.uid = info.gid = info.mtime = 0
            info.uname = info.gname = ""
            with path.open("rb") as stream:
                archive.addfile(info, stream)
    identities = {name: digest(path) for name, path in members.items()}
    with tarfile.open(archive_path) as archive:
        for name, expected_sha in identities.items():
            archived = archive.extractfile("aspex-mixed-source/" + name)
            assert archived is not None
            if hashlib.sha256(archived.read()).hexdigest() != expected_sha:
                raise ValueError("Source archive readback mismatch")
    return {
        "sha256": digest(archive_path),
        "bytes": archive_path.stat().st_size,
        "members": identities,
        "regenerated_engine_files": len(actual),
        "source_regeneration_verified": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable-mixed-armv5", action="store_true", required=True)
    parser.add_argument("--experiment-root", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--engine-evidence", type=Path)
    parser.add_argument("--gui-evidence", nargs=2, type=Path)
    parser.add_argument("--runtime-build", type=Path)
    args = parser.parse_args()
    experiment = args.experiment_root.resolve()
    previous = json.loads((experiment.parent / "result.json").read_text())
    app_elf = experiment / "eigenmath-port/build-arm/eigen-cas.elf"
    engine_elf = app_elf.with_name("cas-contract.elf")
    if not (
        previous["variant"] == "prime-gap-thumb"
        and previous["reference_source_sha256"] == digest(args.source)
        and previous["elf_sha256"] == digest(app_elf)
        and previous["engine_contract"]["elf_sha256"] == digest(engine_elf)
        and previous["prime_indices_compared"] == 10000
        and previous["engine_contract_exit_code"] == 0
    ):
        raise ValueError("Expected the completed exact lossless Thumb experiment")
    for name, expected in previous["modified_source_sha256"].items():
        if digest(experiment / name) != expected:
            raise ValueError(f"Experimental source changed: {name}")
    original = {name: digest(ROOT / name) for name in SOURCE_FILES}
    args.out.mkdir(parents=True, exist_ok=False)
    out = args.out.resolve()
    manifest = json.loads((experiment / "eigenmath-port/manifest.json").read_text())
    manifest.update(
        name="EIGEN_CAS_X3",
        display_name="Eigen CAS Thumb experiment",
        app_id=0x43415831,
        description="Independent GPL CAS experiment; ARM926/API fixtures only. Original OS launch not accepted.",
    )
    try:
        pack_elf(app_elf, out / "must-not-exist.axf", manifest)
    except ArmImageError as error:
        if "Thumb mapping" not in str(error):
            raise
    else:
        raise ValueError("Default packer unexpectedly accepted mixed code")
    axf = out / "eigen-cas-3.1-thumb-experimental.axf"
    package = pack_elf(app_elf, axf, manifest, instruction_set="arm-thumb-v5tej")
    packed = parse(axf.read_bytes())
    mixed = read_arm_image(app_elf, instruction_set="arm-thumb-v5tej")
    if packed.payload != mixed["payload"] or packed.relocations != mixed["relocations"]:
        raise ValueError("Packaged image differs from the validated ELF")
    save(out / "package.json", package)
    save(out / "manifest.json", manifest)
    if args.engine_evidence:
        engine_rows = check_engine(args.engine_evidence, engine_elf)
    else:
        engine_path = out / "engine-arm926.json"
        run(
            [
                sys.executable,
                str(Path(__file__).with_name("check_mixed_reader.py")),
                "--elf",
                str(engine_elf),
                "--out",
                str(engine_path),
            ],
            out / "engine.log",
        )
        engine_rows = check_engine(engine_path, engine_elf)
    save(out / "engine-arm926.json", engine_rows)
    gui_rows = []
    for index, base in enumerate(BASES):
        folder = out / f"gui-{base:08x}"
        if args.gui_evidence:
            evidence = args.gui_evidence[index]
        else:
            run(
                [
                    sys.executable,
                    str(COMPANION / "check_axf_app.py"),
                    "--axf",
                    str(axf),
                    "--elf",
                    str(app_elf),
                    "--base",
                    hex(base),
                    "--instruction-budget",
                    "600000000",
                    "--out",
                    str(folder),
                ],
                out / f"gui-{base:08x}.log",
                experiment / "aspex-sdk-snapshot",
            )
            evidence = folder / "cas-axf-ui-contract.json"
        row = check_gui(evidence, app_elf, packed.sha256, base, experiment / "aspex-sdk-snapshot")
        folder.mkdir(exist_ok=True)
        save(folder / "cas-axf-ui-contract.json", row)
        gui_rows.append(row)
    source_receipt = bundle_source(args.source, experiment, out)
    if original != {name: digest(ROOT / name) for name in SOURCE_FILES}:
        raise ValueError("Maintained packing/fixture sources changed during the gate")
    gui_peak = max(row[name]["peak"] for row in gui_rows for name in SCENARIOS)
    request = packed.metadata["memory_bytes"] + 31
    record = {
        "schema": "aspex.cas.experimental-mixed-axf-gate.v1",
        "status": "passed",
        "instruction_set": "arm-thumb-v5tej",
        "cpu_model": "ARM926",
        "default_arm_rejection": True,
        "axf_sha256": packed.sha256,
        "app_elf_sha256": digest(app_elf),
        "engine_elf_sha256": digest(engine_elf),
        "reference_source_sha256": digest(args.source),
        "previous_experiment_sha256": digest(experiment.parent / "result.json"),
        "source_bundle": source_receipt,
        "maintained_sources": original,
        "engine_evidence_reused": args.engine_evidence is not None,
        "gui_evidence_reused": args.gui_evidence is not None,
        "engine_fixture_bases": list(BASES),
        "engine_feature_cases_each": 19,
        "engine_oom_positions_each": 64,
        "gui_scenarios_each": list(SCENARIOS),
        "image_bytes": packed.metadata["image_bytes"],
        "bss_bytes": packed.metadata["bss_bytes"],
        "declared_stack_bytes": packed.metadata["stack_bytes"],
        "loader_request_bytes": request,
        "fixed_pages_4k": (request + 4095) // 4096,
        "engine_fixture_allocator_peak_bytes": max(
            row["fixture_results"]["fixture_peak"] for row in engine_rows
        ),
        "engine_fixture_stack_written_bytes": max(
            row["stack_written_bytes"] for row in engine_rows
        ),
        "gui_fixture_allocator_peak_bytes": gui_peak,
        "gui_fixture_stack_written_bytes": max(
            row[name]["stack_written_bytes"] for row in gui_rows for name in SCENARIOS
        ),
        "heap_requirement_limit": "Observed fixture peaks, not a bound for all expressions; engine budget remains 262144 B and OOM rollback is retained.",
        "runtime_budget": runtime_budget(args.runtime_build, request),
        "original_os_execution": False,
        "physical_hardware_execution": False,
        "lcd_completion_verified": False,
        "production_compiler_defaults_changed": False,
    }
    save(out / "gate.json", record)
    shutil.copyfile(experiment / "eigenmath-port/LICENSE", out / "LICENSE-GPL-2.txt")
    shutil.copyfile(ROOT / "LICENSE", out / "LICENSE-Aspex-MIT.txt")
    print(
        json.dumps(
            {
                "status": "passed",
                "axf_sha256": packed.sha256,
                "loader_request_bytes": request,
                "gui_cases": 2 * len(SCENARIOS),
                "source_regeneration_verified": True,
                "output": str(out),
            }
        )
    )


if __name__ == "__main__":
    main()
