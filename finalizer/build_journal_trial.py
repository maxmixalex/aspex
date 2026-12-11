"""Build a separate, model-only original-journal I/O image from pinned inputs.

Only synthetic PREPARING records can be published. This candidate is not an
uninstall image and is never admitted by the F5/F6 diagnostic verifiers.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from finalizer.build_transaction_core import FLAGS, READONLY_MODEL_FLAGS, ROOT
from finalizer.immutable_image import assemble
from finalizer.profile import immutable_profile
from tools.axrt import parse

SOURCES = (
    "finalizer/transaction/journal_boot.S",
    "finalizer/transaction/journal_boot.c",
    "finalizer/journal_layout.ld",
    "finalizer/build_journal_trial.py",
    "finalizer/immutable_image.py",
    "finalizer/profile.py",
    "services/include/stock_profile.h",
    "services/include/stock19148_profile.h",
    "firmware/build_image.py",
    "firmware/compatibility.py",
    "firmware/host_load.py",
    "firmware/sb_gate.py",
    "firmware/profiles/rev19148.json",
    "firmware/layout.py",
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(
    original: Path | None,
    component: Path,
    output: Path,
    compiler: str,
    *,
    stock_chain: bool = False,
    revision: int = 19148,
) -> dict[str, Any]:
    profile = immutable_profile(revision)
    entry = profile.layout.addon_address
    if revision != 19148 and not stock_chain:
        raise ValueError("Rev17818 supports only the explicitly bound read-only model trial")
    compiler = str(Path(shutil.which(compiler) or compiler).resolve(strict=True))
    prefix = compiler.removesuffix("gcc")
    component = component.resolve(strict=True)
    receipt = json.loads((component / "build.json").read_text())
    if (
        receipt["status"]
        != ("built-stock-chain-component" if stock_chain else "built-stock-journal-component")
        or receipt["entry_target"]
        != ("ax_stock_chain_trial" if stock_chain else "ax_stock_journal_trial")
        or bool(receipt.get("stock_chain_adapter_linked")) != stock_chain
        or not receipt["stock_journal_adapter_linked"]
        or receipt["stock_purge_adapter_linked"]
        or receipt["deployable_sb"]
    ):
        raise ValueError("Expected the fixed resident model journal component")
    for name, expected in receipt["sources"].items():
        if sha(component / "source-snapshot" / name) != expected or sha(ROOT / name) != expected:
            raise ValueError("Component source changed: " + name)
    if sha(component / "purge-core.elf") != receipt["elf_sha256"]:
        raise ValueError("Component ELF changed")
    blob = component / "purge-core.axrt"
    meta = parse(blob.read_bytes())
    if meta != receipt["axrt"] or meta["entry_offset"]:
        raise ValueError("Component bytes changed")
    if meta["firmware_revision"] != revision or receipt.get("firmware_revision", 19148) != revision:
        raise ValueError("Component and immutable loader firmware revisions differ")
    if revision != 19148 and not all(
        receipt.get(key)
        for key in (
            "stock_boot_quiet_prerequisite_linked",
            "stock_worker_continuity_linked",
            "stock_producer_fence_linked",
            "stock_power_live_linked",
        )
    ):
        raise ValueError("Rev17818 requires the complete read-only power-live model trial")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    selected_sources = tuple(
        name.replace("stock19148_profile.h", f"stock{revision}_profile.h").replace(
            "profiles/rev19148.json", f"profiles/rev{revision}.json"
        )
        for name in SOURCES
    )
    frozen = {name: sha(ROOT / name) for name in selected_sources}
    for name in frozen:
        target = output / "source-snapshot" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / name).read_bytes())
    (output / "journal_module.h").write_text(
        f"#define AX_JOURNAL_IMAGE_BYTES {meta['image_bytes']}u\n"
        f"#define AX_JOURNAL_BSS_BYTES {meta['bss_bytes']}u\n"
        f"#define AX_JOURNAL_RELOCATIONS {meta['reloc_count']}u\n"
    )
    embedded = output / "embedded.S"
    embedded.write_text(
        '.section .rodata.ax_journal_module,"a",%progbits\n.balign 8\n'
        ".global ax_journal_module\nax_journal_module:\n.incbin "
        + json.dumps(str(blob))
        + '\n.section .note.GNU-stack,"",%progbits\n'
    )
    elf = output / "journal-boot.elf"
    binary = output / "journal-boot.bin"
    commands = [
        [
            compiler,
            *FLAGS,
            "-I" + str(output),
            "-Iservices/include",
            *(READONLY_MODEL_FLAGS if revision != 19148 else []),
            *SOURCES[:2],
            str(embedded),
            "-nostdlib",
            "-Wl,--fatal-warnings,--build-id=none,--no-undefined,--gc-sections",
            *([f"-Wl,--defsym,AX_JOURNAL_ENTRY={entry}"] if revision != 19148 else []),
            "-Wl,-T,finalizer/journal_layout.ld",
            "-Wl,-Map," + str(output / "journal-boot.map"),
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
        "schema": "aspex.finalizer.chain-model-image.v1"
        if stock_chain
        else "aspex.finalizer.journal-model-image.v1",
        "status": "built-loader-component" if original is None else "built-and-verified",
        "firmware_revision": revision,
        "stage": "readonly-original-allocation-chain-v1"
        if stock_chain
        else "synthetic-preparing-journal-original-io-v1",
        "model_only": True,
        "physical_device_test": False,
        "uninstall_available": False,
        "normal_restore_reachable": False,
        "deployable_sb": original is not None,
        "component_directory": str(component),
        "component_receipt_sha256": sha(component / "build.json"),
        "component": meta,
        "sources": frozen,
        "symbols": symbols,
        "elf_sha256": sha(elf),
        "commands": commands,
    }
    if original is not None:
        candidate, packed = assemble(original.read_bytes(), addon, revision=revision)
        target = output / (
            f"aspex-chain-model-only-rev{revision}.sb"
            if stock_chain
            else f"aspex-journal-model-only-rev{revision}.sb"
        )
        target.write_bytes(candidate)
        report.update(candidate_path=str(target), **packed)
    (output / "candidate.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    input_kind = parser.add_mutually_exclusive_group(required=True)
    input_kind.add_argument("--original", type=Path)
    input_kind.add_argument(
        "--component-only",
        action="store_true",
        help="Build the same immutable loader ELF without firmware assembly or a deployable SB",
    )
    parser.add_argument("--component", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cc", default="arm-none-eabi-gcc")
    parser.add_argument("--stock-chain", action="store_true")
    parser.add_argument("--revision", type=int, choices=(19148, 17818), default=19148)
    args = parser.parse_args()
    report = build(
        args.original,
        args.component,
        args.output,
        args.cc,
        stock_chain=args.stock_chain,
        revision=args.revision,
    )
    print(
        json.dumps({key: report.get(key) for key in ("status", "candidate_sha256", "model_only")})
    )


if __name__ == "__main__":
    main()
