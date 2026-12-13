"""Build a model-only resident finalizer from separately bound code and evidence.

This builder validates bytes, source closure and the immutable loader. It does
not invent backup durability, user authorization or a successful model run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from finalizer.admission import RESIDENT_FORMAT, original_layout, resident_layout
from finalizer.admission import parse as parse_admission
from finalizer.build_transaction_core import FINALIZER_MODEL_FLAGS, FLAGS, ROOT
from finalizer.immutable_image import assemble
from migration.removal_protocol import Binding
from tools.arm_image import read_arm_image
from tools.axrt import RuntimeMetadata, parse

SOURCES = (
    "finalizer/transaction/finalizer_boot.S",
    "finalizer/transaction/finalizer_boot.c",
    "finalizer/journal_layout.ld",
    "finalizer/build_finalizer.py",
    "finalizer/admission.py",
    "finalizer/immutable_image.py",
    "finalizer/profile.py",
    "services/include/stock_profile.h",
    "services/include/stock19148_profile.h",
    "firmware/build_image.py",
    "firmware/compatibility.py",
    "firmware/host_load.py",
    "firmware/layout.py",
    "firmware/sb_gate.py",
    "firmware/profiles/rev19148.json",
    "tools/arm_image.py",
    "tools/axrt.py",
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def package_header(meta: RuntimeMetadata, package_bytes: int, code_offset: int) -> str:
    return (
        f"#define AX_FINALIZER_IMAGE_BYTES {meta['image_bytes']}u\n"
        f"#define AX_FINALIZER_BSS_BYTES {meta['bss_bytes']}u\n"
        f"#define AX_FINALIZER_RELOCATIONS {meta['reloc_count']}u\n"
        "#define AX_FINALIZER_INITIALIZED_DATA_BYTES 0u\n"
        f"#define AX_FINALIZER_PACKAGE_BYTES {package_bytes}u\n"
        f"#define AX_FINALIZER_CODE_OFFSET {code_offset}u\n"
    )


def validate_immutable_component(
    directory: Path, receipt: dict[str, Any], metadata: RuntimeMetadata
) -> None:
    """Derive immutability from the actual ELF, not an AXRT/header assertion."""
    instruction_set = receipt.get("instruction_set")
    if instruction_set not in ("arm", "arm-thumb-v5tej"):
        raise ValueError("Unknown finalizer component instruction set")
    image = read_arm_image(
        directory / "purge-core.elf",
        entry_symbol="ax_runtime_dispatch",
        instruction_set=instruction_set,
    )
    code = (directory / "purge-core.axrt").read_bytes()
    if (
        receipt.get("data_bytes") != 0
        or image["data"]
        or metadata["format"] != 1
        or image["entry"]
        or image["bss"] != metadata["bss_bytes"]
        or len(image["payload"]) != metadata["image_bytes"]
        or image["payload"] != code[64 : 64 + metadata["image_bytes"]]
        or image["relocations"]
        != struct.unpack_from(f"<{metadata['reloc_count']}I", code, 64 + metadata["image_bytes"])
    ):
        raise ValueError("Finalizer witness is not the exact immutable ELF image")


def validate_component_scope(
    receipt: dict[str, Any], revision: int, model_only_finalizer: bool
) -> None:
    if revision == 19148:
        if model_only_finalizer or receipt.get("native_admission") == "finalizer-model-only":
            raise ValueError("Model-only finalizer scope is confined to Rev17818")
        return
    if (
        revision != 17818
        or not model_only_finalizer
        or receipt.get("native_admission") != "finalizer-model-only"
        or receipt.get("physical_device_admission") is not False
    ):
        raise ValueError("Rev17818 requires the separate model-only finalizer scope")
    compiled = [cmd for cmd in receipt.get("commands", []) if isinstance(cmd, list) and "-c" in cmd]
    forbidden = (
        "-DASPEX_STOCK_MODEL_NATIVE=",
        "-DASPEX_STOCK_MODEL_ROLE=",
        "-DASPEX_STOCK_READONLY_MODEL=",
        "-DASPEX_STOCK_CHAIN_TRIAL=",
        "-DASPEX_STOCK_JOURNAL_TRIAL=",
        "-DASPEX_STOCK_WORKER_LEASE=",
    )
    if not compiled or any(
        not all(flag in cmd for flag in FINALIZER_MODEL_FLAGS)
        or any(isinstance(arg, str) and arg.startswith(forbidden) for arg in cmd)
        for cmd in compiled
    ):
        raise ValueError("Component compiler commands do not bind the finalizer model scope")


def loader_flags(
    header_directory: Path, revision: int = 19148, *, model_only_finalizer: bool = False
) -> list[str]:
    if model_only_finalizer and revision != 17818:
        raise ValueError("Model-only finalizer scope is confined to Rev17818")
    if revision != 19148 and not model_only_finalizer:
        raise ValueError("Rev17818 loader requires the separate model-only finalizer scope")
    return [
        *FLAGS,
        "-I" + str(header_directory),
        "-Iservices/include",
        "-Ifinalizer/include",
        "-Imigration/include",
        *(FINALIZER_MODEL_FLAGS if model_only_finalizer else []),
    ]


def build(
    original: Path,
    component: Path,
    admission: Path,
    output: Path,
    compiler: str,
    *,
    revision: int = 19148,
    model_only_finalizer: bool = False,
) -> dict[str, Any]:
    compiler = str(Path(shutil.which(compiler) or compiler).resolve(strict=True))
    prefix = compiler.removesuffix("gcc")
    component = component.resolve(strict=True)
    receipt = json.loads((component / "build.json").read_text())
    validate_component_scope(receipt, revision, model_only_finalizer)
    if (
        receipt["status"] != "built-native-finalizer-component"
        or receipt["entry_target"] != "ax_finalizer_entry"
        or not receipt["stock_purge_adapter_linked"]
        or not receipt["stock_power_live_linked"]
        or receipt["deployable_sb"]
    ):
        raise ValueError("Expected the fixed resident native finalizer component")
    for name, expected in receipt["sources"].items():
        if sha(component / "source-snapshot" / name) != expected or sha(ROOT / name) != expected:
            raise ValueError("Component source changed: " + name)
    if sha(component / "purge-core.elf") != receipt["elf_sha256"]:
        raise ValueError("Component ELF changed")
    blob = component / "purge-core.axrt"
    meta = parse(blob.read_bytes())
    if (
        meta != receipt["axrt"]
        or meta["entry_offset"]
        or meta["firmware_revision"] != revision
        or receipt.get("firmware_revision", 19148) != revision
    ):
        raise ValueError("Component bytes changed")
    validate_immutable_component(component, receipt, meta)
    package_bytes = admission.resolve(strict=True).read_bytes()
    package = parse_admission(package_bytes)
    resident = resident_layout(package, len(package_bytes))
    layout = original_layout(package)
    entry = layout.addon_address
    if package.segments[Binding.FINALIZER_IMAGE] != blob.read_bytes():
        raise ValueError("Admission executable differs from this component")
    capacity = receipt["native_member_capacity"]
    member_count = struct.unpack_from("<I", package.segments[Binding.PLAN], 16)[0]
    if not isinstance(capacity, int) or not 1 <= member_count <= capacity <= 256:
        raise ValueError("Complete manifest exceeds the compiled native member capacity")
    code_offset = struct.unpack_from("<I", package_bytes, 640 + 8 * 5)[0]
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    source_names = tuple(
        name.replace("stock19148_profile.h", f"stock{revision}_profile.h").replace(
            "profiles/rev19148.json", f"profiles/rev{revision}.json"
        )
        for name in SOURCES
    )
    frozen = {name: sha(ROOT / name) for name in source_names}
    for name in frozen:
        target = output / "source-snapshot" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
    package_path = output / "admission.bin"
    package_path.write_bytes(package_bytes)
    (output / "finalizer_package.h").write_text(
        package_header(meta, len(package_bytes), code_offset)
    )
    embedded = output / "embedded.S"
    embedded.write_text(
        '.section .rodata.ax_finalizer_package,"a",%progbits\n.balign 8\n'
        ".global ax_finalizer_package\nax_finalizer_package:\n.incbin "
        + json.dumps(str(package_path))
        + '\n.section .note.GNU-stack,"",%progbits\n'
    )
    elf = output / "addon.elf"
    binary = output / "addon.bin"
    commands = [
        [
            compiler,
            *loader_flags(output, revision, model_only_finalizer=model_only_finalizer),
            *SOURCES[:2],
            str(embedded),
            "-nostdlib",
            "-Wl,--fatal-warnings,--build-id=none,--no-undefined,--gc-sections",
            *([f"-Wl,--defsym,AX_JOURNAL_ENTRY={entry}"] if revision != 19148 else []),
            "-Wl,-T,finalizer/journal_layout.ld",
            "-Wl,-Map," + str(output / "addon.map"),
            "-o",
            str(elf),
        ],
        [prefix + "objcopy", "-O", "binary", str(elf), str(binary)],
        [prefix + "nm", "-n", str(elf)],
    ]
    outputs = []
    for command in commands:
        result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, check=False)
        outputs.append(result.stdout + result.stderr)
        (output / "build.log").write_text("\n".join(outputs))
        if result.returncode:
            raise RuntimeError("Journal loader build failed: " + result.stderr)
    (output / "symbols.txt").write_text(outputs[-1])
    symbols = {
        parts[2]: int(parts[0], 16)
        for line in outputs[-1].splitlines()
        if len(parts := line.split()) == 3
    }
    addon = binary.read_bytes()
    with elf.open("rb") as stream:
        linked = ELFFile(stream)
        if linked.header["e_entry"] != entry or symbols["ax_fence_entry"] != entry:
            raise ValueError("Journal boot entry changed")
        for section in linked.iter_sections():
            if section["sh_flags"] & 2 and section["sh_size"]:
                start, size = section["sh_addr"], section["sh_size"]
                if (
                    section["sh_flags"] & 1
                    or section["sh_type"] == "SHT_NOBITS"
                    or not entry <= start < start + size <= entry + len(addon)
                    or addon[start - entry : start - entry + size] != section.data()
                ):
                    raise ValueError("Mutable or noncontiguous immutable loader")
    if frozen != {name: sha(ROOT / name) for name in frozen}:
        raise ValueError("Image source changed during build")
    report = {
        **({"firmware_revision": revision} if revision != 19148 else {}),
        "schema": "aspex.finalizer.native-model-image.v2",
        "status": "built-and-verified",
        "stage": "terminal-controls" if package.control_proof else "resource-purge-and-seal",
        "model_only": True,
        "normal_restore_reachable": False,
        "deployable_sb": True,
        "admission_sha256": package.sha256,
        "admission_bytes": len(package_bytes),
        "resident_package_format": RESIDENT_FORMAT,
        "stored_admission_bytes": resident.stored_bytes,
        "native_member_capacity": capacity,
        "member_count": member_count,
        "resident_bytes": resident.resident_bytes,
        "component_directory": str(component),
        "component_receipt_sha256": sha(component / "build.json"),
        "component": meta,
        "sources": frozen,
        "symbols": symbols,
        "elf_sha256": sha(elf),
        "commands": commands,
    }
    if model_only_finalizer:
        report.update(native_admission="finalizer-model-only", physical_device_admission=False)
    candidate, packed = assemble(original.read_bytes(), addon, revision=revision)
    target = output / f"aspex-finalizer-model-only-rev{revision}.sb"
    target.write_bytes(candidate)
    report.update(candidate_path=str(target), **packed)
    (output / "candidate.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, required=True)
    parser.add_argument("--admission", type=Path, required=True)
    parser.add_argument("--component", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cc", default="arm-none-eabi-gcc")
    parser.add_argument("--revision", type=int, choices=(19148, 17818), default=19148)
    parser.add_argument("--model-only-finalizer", action="store_true")
    args = parser.parse_args()
    report = build(
        args.original,
        args.component,
        args.admission,
        args.output,
        args.cc,
        revision=args.revision,
        model_only_finalizer=args.model_only_finalizer,
    )
    print(
        json.dumps({key: report.get(key) for key in ("status", "candidate_sha256", "model_only")})
    )


if __name__ == "__main__":
    main()
