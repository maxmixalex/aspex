"""Review an exact Rev17818 model build for separately authorized device trials.

Build records stay model-only. A separate, independently selected review binds
the actual ordinary run and complete native uninstall/recovery evidence to the
unchanged image. Qualification neither grants device writes nor records a
physical acceptance result.
"""

from __future__ import annotations

import hashlib
import os
import struct
import tempfile
from pathlib import Path
from typing import cast

from finalizer.qualification import canonical, digest, read, sha
from tools.json_data import decode_object, int_value, list_value, object_value, str_value

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "aspex.runtime.qualified-image.v1"
REVIEW_SCHEMA = "aspex.runtime.predeployment-review.v1"
EVIDENCE = {
    "terminal_model_receipt_sha256",
    "ordinary_observation_sha256",
    "ordinary_core_sha256",
    "ordinary_source_sha256",
    "ordinary_observer_sha256",
    "ordinary_wire_sha256",
    "ordinary_nand_sha256",
    "terminal_nand_sha256",
    "backup_receipt_sha256",
}


def file_digest(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Qualification evidence must be a regular file")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _sources(directory: Path, receipt: dict[str, object], required: set[str]) -> None:
    sources = object_value(receipt.get("sources"))
    if not required <= sources.keys():
        raise ValueError("Incomplete Runtime qualification source closure")
    for name, expected in sources.items():
        relative = Path(name)
        if relative.is_absolute() or ".." in relative.parts or "\\" in name or ":" in name:
            raise ValueError("Invalid qualification source member")
        frozen = read(directory / "source-snapshot" / relative, 8 * 1024 * 1024)
        if sha(frozen) != digest(expected) or read(ROOT / relative, 8 * 1024 * 1024) != frozen:
            raise ValueError("Maintained Runtime source differs: " + name)


def _facts(
    model_raw: bytes, bootstrap_raw: bytes, runtime_raw: bytes, evidence: dict[str, object]
) -> dict[str, object]:
    from firmware.compatibility import load_profile, profile_path

    model, bootstrap, runtime = map(decode_object, (model_raw, bootstrap_raw, runtime_raw))
    revision = int_value(model.get("stock_revision"))
    if revision != 17818:
        raise ValueError("This additional model-to-device review is confined to Rev17818")
    profile_hash = file_digest(profile_path(revision))
    original_hash = load_profile(revision)["original_sb_sha256"]
    if (
        model.get("schema") != "aspex.runtime.stock-image.v1"
        or model.get("status") != "built-and-verified"
        or model.get("native_admission") != "ordinary-model-only"
        or model.get("physical_device_admission") is not False
        or model.get("original_sha256") != original_hash
        or model.get("build_receipt_sha256") != sha(bootstrap_raw)
        or model.get("recovery_runtime_build_sha256") != sha(runtime_raw)
        or model.get("compatibility_profile_sha256") != profile_hash
        or bootstrap.get("schema") != "aspex.bootstrap.build.v1"
        or bootstrap.get("stock_revision") != revision
        or bootstrap.get("native_admission") != "ordinary-model-only"
        or bootstrap.get("physical_device_admission") is not False
        or bootstrap.get("compatibility_profile_sha256") != profile_hash
        or runtime.get("firmware_revision") != revision
        or runtime.get("firmware_profile_sha256") != profile_hash
        or runtime.get("native_admission") != "ordinary-model-only"
        or runtime.get("physical_device_admission") is not False
        or set(evidence) != EVIDENCE
    ):
        raise ValueError("Runtime qualification does not bind the complete original model build")
    for value in evidence.values():
        digest(value)
    return {
        "revision": revision,
        "candidate_sha256": digest(model.get("candidate_sha256")),
        "model_candidate_sha256": sha(model_raw),
        "bootstrap_receipt_sha256": sha(bootstrap_raw),
        "runtime_receipt_sha256": sha(runtime_raw),
        "runtime_sha256": digest(runtime.get("sha256")),
        "runtime_module_version": int_value(runtime.get("module_version")),
        "original_sha256": original_hash,
        "physical_profile_sha256": profile_hash,
        "source_closure_sha256": sha(
            canonical(
                {
                    "bootstrap": object_value(bootstrap.get("sources")),
                    "runtime": object_value(runtime.get("sources")),
                }
            )
        ),
        **evidence,
    }


def _review(raw: bytes, expected: str, facts: dict[str, object]) -> None:
    review = decode_object(raw)
    if sha(raw) != digest(expected) or review != {
        "schema": REVIEW_SCHEMA,
        "operation": "qualify-runtime",
        "physical_device_acceptance": False,
        "firmware_writes_permitted": False,
        "bindings": facts,
    }:
        raise ValueError("Independent Runtime review does not select these exact verified inputs")


def _candidate(model: dict[str, object], proof: dict[str, object]) -> dict[str, object]:
    return {**model, "schema": SCHEMA, "qualification": proof}


def preserved_model(candidate: dict[str, object]) -> bytes:
    proof = object_value(candidate.get("qualification"))
    raw = bytes.fromhex(str_value(proof.get("model_candidate_hex")))
    if not 0 < len(raw) <= 1024 * 1024:
        raise ValueError("Invalid preserved ordinary model receipt")
    return raw


def validate_candidate(
    target: bytes, candidate: dict[str, object], bootstrap_raw: bytes, expected_review_sha256: str
) -> dict[str, object]:
    """Called after ordinary target validation; expected review comes from its kit."""
    from firmware.layout import image_layout
    from firmware.sb_gate import inspect
    from tools.axrt import parse

    proof = object_value(candidate.get("qualification"))
    if candidate.get("schema") != SCHEMA or set(proof) != {
        "model_candidate_hex",
        "runtime_build_hex",
        "review_hex",
        "evidence",
    }:
        raise ValueError("Unsupported Runtime qualification envelope")
    model_raw = preserved_model(candidate)
    runtime_raw = bytes.fromhex(str_value(proof["runtime_build_hex"]))
    review_raw = bytes.fromhex(str_value(proof["review_hex"]))
    if not 0 < len(runtime_raw) <= 1024 * 1024 or not 0 < len(review_raw) <= 65536:
        raise ValueError("Oversized Runtime qualification inputs")
    model = decode_object(model_raw)
    facts = _facts(model_raw, bootstrap_raw, runtime_raw, object_value(proof["evidence"]))
    _review(review_raw, expected_review_sha256, facts)
    if candidate != _candidate(model, proof) or sha(target) != facts["candidate_sha256"]:
        raise ValueError("Qualified Runtime image differs from its preserved model candidate")
    bootstrap, runtime = decode_object(bootstrap_raw), decode_object(runtime_raw)
    binding = image_layout(int_value(facts["revision"]))
    hvmi = inspect(target, {})["hvmi"]
    symbols = object_value(bootstrap.get("symbols"))
    start = int_value(symbols.get("ax_boot_recovery_start")) - binding.hvmi_base
    end = int_value(symbols.get("ax_boot_recovery_end")) - binding.hvmi_base
    if not binding.addon_address - binding.hvmi_base <= start < end <= len(hvmi):
        raise ValueError("Qualified Runtime embedding has an invalid range")
    package = hvmi[start:end]
    embedded = object_value(bootstrap.get("recovery_runtime"))
    if embedded.get("sha256") != sha(package) or embedded.get("bytes") != len(package):
        raise ValueError("Qualified Runtime differs from the actual embedded recovery package")
    # Deployment reopens the exact reviewed bytes without importing compilers,
    # ELF tooling or the model observer. Full recipe/evidence checks take place
    # before the independently selected review can qualify this image.
    header = parse(package)
    for key in ("sha256", "image_bytes", "bss_bytes", "module_version", "firmware_revision"):
        if runtime.get(key) != header[key]:
            raise ValueError("Reviewed Runtime build differs from its embedded executable")
    return facts


def _ordinary(
    directory: Path, runtime: dict[str, object], package: bytes, image_hash: str, nand: Path
) -> dict[str, object]:
    from emulator.contracts import PersistenceStatus
    from emulator.save_profile import assess
    from tools.axrt import parse

    observed_raw = read(directory / "observation.json", 4 * 1024 * 1024)
    core_raw = read(directory / "core-observations.json", 4 * 1024 * 1024)
    observed, core = decode_object(observed_raw), decode_object(core_raw)
    panel = object_value(observed.get("panel"))
    save = object_value(observed.get("original_save"))
    assessed = assess(cast(PersistenceStatus, save), revision=17818)
    header = parse(package)
    if (
        observed.get("schema") != "aspex.private.ordinary17818-front-panel.v1"
        or observed.get("status") != "closed-observation"
        or observed.get("firmware_revision") != 17818
        or observed.get("module_version") != runtime.get("module_version")
        or observed.get("physical_device_admission") is not False
        or panel.get("candidate_sha256") != image_hash
        or panel.get("physical_device_test") is not False
        or panel.get("ready") is not True
        or panel.get("closed") is not True
        or panel.get("exit_code") != 0
        or panel.get("seed_unchanged") is not True
        or panel.get("post_boot_guest_write_guard") is not True
        or core.get("pending") != []
        or observed.get("original_save_assessment") != assessed
        or panel.get("original_save") != save
        or panel.get("original_save_assessment") != assessed
        or assessed["successful"] is not True
        or file_digest(directory / "observer-source.py") != observed.get("script_sha256")
        or header["sha256"] != runtime.get("sha256")
        or nand.stat().st_size != 138412032
        or file_digest(nand) != panel.get("final_nand_sha256")
    ):
        raise ValueError("Ordinary native execution or its original shutdown is incomplete")
    calls = [object_value(value) for value in list_value(core.get("calls"))]
    runs = [call for call in calls if call.get("name") == "ax_boot_call"]
    scopes = [call for call in calls if call.get("name") == "finish_scope"]
    unloaded = [call for call in calls if call.get("verified_shell_unload") is not None]
    if not runs or not scopes or not unloaded:
        raise ValueError("Ordinary evidence lacks actual Core/Shell execution and cleanup")
    for call in runs:
        module = object_value(call.get("module"))
        base = int_value(module.get("base"))
        if base & 3 or not 0 < base <= 0xFFFFFFFF - header["image_bytes"] - header["bss_bytes"]:
            raise ValueError("Observed ordinary Core allocation lies outside its ABI")
        expected = bytearray(package[64 : 64 + header["image_bytes"]])
        sites = struct.unpack_from(
            f"<{header['reloc_count']}I", package, 64 + header["image_bytes"]
        )
        for offset in sites:
            value = struct.unpack_from("<I", expected, offset)[0]
            struct.pack_into("<I", expected, offset, (value + base) & 0xFFFFFFFF)
        if (
            call.get("return_signed") != 0
            or module.get("file_sha256") != runtime.get("sha256")
            or module.get("version") != runtime.get("module_version")
            or module.get("relocation_matches") is not True
            or module.get("fresh_bss_zero") is not True
            or module.get("image_sha256") != module.get("expected_relocated_sha256")
            or module.get("image_sha256") != sha(bytes(expected))
        ):
            raise ValueError("Ordinary Core execution differs from the qualified module")
    if any(call.get("return_signed") != 0 for call in scopes):
        raise ValueError("An ordinary native invocation failed to release its scope")
    for call in scopes:
        raw_scope = bytes.fromhex(str_value(call.get("scope_after96_hex")))
        if len(raw_scope) != 96:
            raise ValueError("Observed service scope differs from the full-feature ARM ABI")
        words = struct.unpack("<24I", raw_scope)
        # stock_services.h: magic, owned bytes/files/blocks, child scopes,
        # directories, cleanup error, threads and mutexes must all be closed.
        if any(words[index] for index in (0, 2, 5, 6, 14, 15, 17, 21, 22)):
            raise ValueError("Ordinary native scope retained an owned resource or cleanup error")
    for call in unloaded:
        shell = object_value(call["verified_shell_unload"])
        released = object_value(shell.get("erased_release"))
        size = int_value(released.get("bytes"))
        if (
            call.get("module_after_hex") != "00" * 20
            or not 0 < size <= 512 * 1024
            or size != shell.get("bytes")
            or released.get("sha256") != sha(bytes(size))
            or size != object_value(runtime.get("shell_resource")).get("resident_allocation_bytes")
        ):
            raise ValueError("Ordinary Shell allocation was not cleared and released")
    return {
        "ordinary_observation_sha256": sha(observed_raw),
        "ordinary_core_sha256": sha(core_raw),
        "ordinary_source_sha256": file_digest(directory / "observer-source.py"),
        "ordinary_observer_sha256": file_digest(directory / "ordinary_observer.py"),
        "ordinary_wire_sha256": file_digest(directory / "rsp-wire.jsonl.gz"),
        "ordinary_nand_sha256": panel["final_nand_sha256"],
    }


def inspect_evidence(
    image_directory: Path,
    bootstrap_directory: Path,
    runtime_directory: Path,
    original: Path,
    ordinary_directory: Path,
    ordinary_nand: Path,
    terminal_receipt: Path,
    terminal_nand: Path,
    terminal_image: Path,
) -> tuple[dict[str, object], dict[str, bytes]]:
    """Verify existing native evidence; return facts for a separate review."""
    from bootstrap.build import verify_embedded_scope
    from firmware.build_image import build
    from firmware.compatibility import check
    from migration.terminal_receipt import validate_model_receipt
    from reproduce import native_profile_budget
    from tools.model_deploy_journal import TargetProof, validate_target_proof

    model_raw = read(image_directory / "candidate.json")
    bootstrap_raw = read(bootstrap_directory / "build.json")
    runtime_raw = read(bootstrap_directory / "recovery-runtime-build.json")
    _model, bootstrap, runtime = map(decode_object, (model_raw, bootstrap_raw, runtime_raw))
    image = read(image_directory / "aspex-runtime-rev17818.sb", 16 * 1024 * 1024)
    validate_target_proof(
        image, check(image), TargetProof(model_raw, bootstrap_raw), context="model"
    )
    if read(runtime_directory / "build.json") != runtime_raw:
        raise ValueError("The complete Runtime build differs from Bootstrap's preserved input")
    verify_embedded_scope(
        bootstrap_directory, bootstrap, read(bootstrap_directory / "addon.bin"), 17818
    )
    native_profile_budget(
        runtime,
        read(bootstrap_directory / "recovery-runtime.axrt"),
        int_value(runtime.get("module_version")),
        revision=17818,
    )
    _sources(
        bootstrap_directory,
        bootstrap,
        {
            "bootstrap/build.py",
            "bootstrap/src/runtime.c",
            "catalog/src/shim_ui.c",
            "catalog/src/shortcut.c",
        },
    )
    _sources(
        runtime_directory,
        runtime,
        {
            "integration/build_runtime.py",
            "integration/module.c",
            "services/src/archive_v2.c",
            "migration/src/archive_binding.c",
            "services/include/stock17818_profile.h",
        },
    )
    if file_digest(runtime_directory / "aspex-runtime.elf") != runtime.get("elf_sha256"):
        raise ValueError("Qualified Runtime ELF changed")
    with tempfile.TemporaryDirectory(prefix="runtime-review-", dir=image_directory.parent) as temp:
        rebuilt = build(original, bootstrap_directory, Path(temp) / "image")
        if rebuilt["candidate_sha256"] != sha(image):
            raise ValueError("Runtime image does not reconstruct from its exact original inputs")
    terminal_raw = read(terminal_receipt)
    terminal = validate_model_receipt(
        terminal_receipt,
        stopped_nand=terminal_nand,
        base_image=terminal_image,
        target_image=original,
    )
    if terminal != decode_object(terminal_raw) or terminal.get(
        "earlier_installed_image_sha256"
    ) != sha(image):
        raise ValueError("Native full uninstall/recovery evidence belongs to another Runtime image")
    evidence = {
        **_ordinary(
            ordinary_directory,
            runtime,
            read(bootstrap_directory / "recovery-runtime.axrt"),
            sha(image),
            ordinary_nand,
        ),
        "terminal_model_receipt_sha256": sha(terminal_raw),
        "terminal_nand_sha256": terminal["stopped_nand_sha256"],
        "backup_receipt_sha256": terminal["backup_receipt_sha256"],
    }
    facts = _facts(model_raw, bootstrap_raw, runtime_raw, evidence)
    return facts, {
        "model_candidate": model_raw,
        "bootstrap": bootstrap_raw,
        "runtime_build": runtime_raw,
        "image": image,
        "evidence": canonical(evidence),
    }


def qualify(
    image_directory: Path,
    bootstrap_directory: Path,
    runtime_directory: Path,
    original: Path,
    ordinary_directory: Path,
    ordinary_nand: Path,
    terminal_receipt: Path,
    terminal_nand: Path,
    terminal_image: Path,
    review: Path,
    expected_review_sha256: str,
    out: Path,
) -> dict[str, object]:
    facts, raw = inspect_evidence(
        image_directory,
        bootstrap_directory,
        runtime_directory,
        original,
        ordinary_directory,
        ordinary_nand,
        terminal_receipt,
        terminal_nand,
        terminal_image,
    )
    review_raw = read(review, 65536)
    _review(review_raw, expected_review_sha256, facts)
    proof: dict[str, object] = {
        "model_candidate_hex": raw["model_candidate"].hex(),
        "runtime_build_hex": raw["runtime_build"].hex(),
        "review_hex": review_raw.hex(),
        "evidence": decode_object(raw["evidence"]),
    }
    candidate = _candidate(decode_object(raw["model_candidate"]), proof)
    validate_candidate(raw["image"], candidate, raw["bootstrap"], expected_review_sha256)
    out.mkdir(parents=True, exist_ok=False)
    members = {
        "candidate.json": canonical(candidate),
        "build.json": raw["bootstrap"],
        "aspex-runtime-rev17818.sb": raw["image"],
        "model-candidate.json": raw["model_candidate"],
        "runtime-build.json": raw["runtime_build"],
        "predeployment-review.json": review_raw,
    }
    for name, data in members.items():
        with (out / name).open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    return {"facts": facts, "files": {name: sha(data) for name, data in members.items()}}
