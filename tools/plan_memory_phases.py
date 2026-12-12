#!/usr/bin/env python3
"""Emit the reviewed Core30121 observation plan from its exact paired ELF files.

This prepares metadata only. It does not start an emulator, set a breakpoint,
patch a guest, select a UI view, or claim that a planned checkpoint was observed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.axrt import parse
from tools.json_data import load_object

RUNTIME_SHA256 = "5ca7abd45fa5d32f0298cd106bd08b014bb2778f8d7c9bfec96a2db7353fa1be"
CORE_ELF_SHA256 = "b7aca27ad6e73294e1a9ab79449e180af8013c8eb993a51aabb2964ac99cf8f1"
SHELL_ELF_SHA256 = "24cb06914f41a915023901bd3e236416e16ddc1c4dfb2a8537af49faa370e32c"

# Signatures were checked in this exact linked ELF, including callers and
# prologues. No similarly named LTO clone inherits these signatures.
CORE_POINTS = {
    "ax_runtime_dispatch": (
        "r0=boot",
        "entry/return; full Core request owned until Bootstrap release",
    ),
    "ax_module_load": (
        "r0=io,r1=source,r2=image",
        "success return: read the 20-byte module descriptor",
    ),
    "ax_module_unload": (
        "r0=io,r1=image",
        "entry records owner; return requires the 20-byte descriptor zero",
    ),
    "axl_invoke": (
        "r0=image,r1=api,r2=call,r3=result,entry_sp[0]=trace",
        "entry: supervisor loaded, Shell already released; return: app frames retired",
    ),
    "finish_scope": (
        "r0=scope,r1=restore_ticket",
        "return: scope owners zero; restoration ticket can still own a display",
    ),
    "finish_image": (
        "r0=image",
        "entry: app allocation still owned; return: allocation erased/released and 108-byte descriptor zero",
    ),
    "launch": (
        "r0=environment,r1=path,r2=app_result",
        "return: cleanup, image release and original redraw completed",
    ),
    "ax_stock_allocate": (
        "r0=request_bytes; r0 return=pointer_or_zero",
        "journal returned ownership; first failure and bounded new high-water samples",
    ),
    "ax_stock_release": (
        "r0=pointer; void return",
        "journal ownership release; do not interpret returned r0 as status",
    ),
    "ax_app_mem_alloc": (
        "r0=scope,r1=payload_bytes; r0 return=pointer_or_zero",
        "separate API payload ledger, nested inside stock backing requests",
    ),
    "ax_app_mem_free": ("r0=scope,r1=pointer; status return", "release API owner only on AX_OK"),
    "ax_usb_msc_start": (
        "r0=volume; status return",
        "successful return: callback/stack/quiet lease live",
    ),
    "ax_usb_msc_stop": (
        "no arguments; status return",
        "BUSY retains owner; successful return still verify original callback detach and stack release",
    ),
    "graphics_redraw": (
        "r0=original_surface",
        "ARM adapter invokes original Thumb callback; ticket consumption is checked separately",
    ),
}
SHELL_POINTS = {
    "ax_runtime_dispatch": (
        "r0=api,r1=operations",
        "private Shell entry/return with no surviving module frame",
    ),
    "ax_shell_run": ("r0=api,r1=operations", "UI scope within the temporary Shell lifetime"),
    "draw": (
        "r0=shell_state,r1=tree",
        "rendered Shell checkpoint; label also requires verified state/frame",
    ),
    "invalidate_pages": ("r0=shell_state", "page-cache owner at shell_state+0x1b90 is released"),
}


def _image(
    path: Path, expected: str, definitions: dict[str, tuple[str, str]]
) -> list[dict[str, object]]:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("ELF differs from its exact build receipt")
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        table = elf.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise TypeError("ELF symbol table required")
        points = []
        for name, (arguments, boundary) in definitions.items():
            entries = table.get_symbol_by_name(name) or []
            if len(entries) != 1:
                raise ValueError("Missing or ambiguous reviewed boundary: " + name)
            symbol = entries[0]
            if symbol["st_info"]["type"] != "STT_FUNC" or int(symbol["st_size"]) < 8:
                raise ValueError("Boundary is not a complete function: " + name)
            address = int(symbol["st_value"])
            section = elf.get_section(symbol["st_shndx"])
            offset = (address & ~1) - int(section["sh_addr"])
            code = section.data()[offset : offset + 8]
            if len(code) != 8:
                raise ValueError("Short boundary fingerprint")
            points.append(
                {
                    "symbol": name,
                    "offset": address & ~1,
                    "thumb": bool(address & 1),
                    "first_instruction_span_bytes": 8,
                    "span_sha256": hashlib.sha256(code).hexdigest(),
                    "audited_arguments": arguments,
                    "capture_boundary": boundary,
                }
            )
    return points


def plan(folder: Path) -> dict[str, object]:
    receipt = load_object(folder / "build.json")
    raw = (folder / "dist/aspex-runtime.axrt").read_bytes()
    parsed = parse(raw)
    if (
        parsed["sha256"] != RUNTIME_SHA256
        or receipt["sha256"] != RUNTIME_SHA256
        or parsed["module_version"] != 0x30121
        or receipt["elf_sha256"] != CORE_ELF_SHA256
        or receipt["shell_elf_sha256"] != SHELL_ELF_SHA256
    ):
        raise ValueError("Only the independently reviewed exact Core30121 has this ABI plan")
    core = _image(folder / "aspex-runtime.elf", str(receipt["elf_sha256"]), CORE_POINTS)
    shell = _image(folder / "aspex-shell.elf", str(receipt["shell_elf_sha256"]), SHELL_POINTS)
    return {
        "schema": "aspex.private.phase-memory-plan.v1",
        "observed": False,
        "runtime_sha256": RUNTIME_SHA256,
        "module_version": 0x30121,
        "core_elf_sha256": receipt["elf_sha256"],
        "shell_elf_sha256": receipt["shell_elf_sha256"],
        "image_points": {"core": core, "shell": shell},
        "module_descriptor": {
            "bytes": 20,
            "allocation": 0,
            "base": 4,
            "entry": 8,
            "allocation_bytes": 12,
            "image_bytes": 16,
        },
        "capture": {
            "adapter": "emulator.memory_snapshot.capture",
            "stopped": True,
            "max_read_bytes_each": 1984,
            "max_captures": 64,
            "max_new_high_water_captures_per_phase": 4,
            "max_first_failure_captures_per_phase": 1,
            "unobserved_physical_extrema_remain_unknown": True,
        },
        "required_phases": [
            {
                "name": "original-ui",
                "evidence": "Original UI object/vtable and coherent frame; a Home key or filename alone does not prove Home",
            },
            {
                "name": "bootstrap-core-load",
                "evidence": "Existing verified Bootstrap allocator return and runtime entry; preserve exact allocation generation and request",
            },
            {
                "name": "shell",
                "evidence": "Module load return, rendered Shell, and unload return; migration peak is a separate Shell maintenance interval",
            },
            {
                "name": "application-load",
                "evidence": "axl_invoke entry after Shell release; independently match AXF header, allocation, guards and relocated image",
            },
            {
                "name": "cas-ui",
                "evidence": "Exact CAS UI ELF entry/return; scope contains only this module at phase boundaries",
            },
            {
                "name": "cas-engine",
                "evidence": "Exact engine ELF entry/return, bounded allocation high-water/failure snapshots, reported evaluator peak and actual API/stock requests",
            },
            {
                "name": "cas-paged-backing",
                "evidence": "Library logical/cache/metadata counters, file owner and successful flush; close store before engine entry",
            },
            {
                "name": "application-release",
                "evidence": "finish_scope return, finish_image return, original redraw, launch return; the pre-release snapshot is kept distinct",
            },
            {
                "name": "usb",
                "evidence": "Start/active/QUIET or BUSY/confirmed-detached/stack-release; keep cold-archive USB separate from Shell USB",
            },
            {
                "name": "core-release",
                "evidence": "Existing verified Bootstrap release-return boundary after Core returned; code/image owner no longer present",
            },
        ],
        "cas_32_48_acceptance": [
            "The chosen 32768/49152 cap is a ceiling, not an allocation or a verified available quota.",
            "Run the same intended calculations at both caps and record expression, exact modules, result/error, evaluator peak, API payload peak and stock backing peak.",
            "Include normal math-module loading and file reads while evaluator memory is live; sample actual first failures without forcing allocator/page flags.",
            "After cancellation or memory exhaustion, prove engine return with zero transient owners, erased/released module, UI reload, another successful calculation and saved session.",
            "Keep original storage flush/close, redraw, Shell return and normal OFF gates after the workload; the original five-page reserve alone is not a service guarantee.",
            "Do not infer unobserved 30121 counts by subtracting three Core pages from an older run.",
        ],
        "remaining_bindings": [
            "Exact current SB/Bootstrap ELF and installed callback identity from the run manifest.",
            "Exact CAS application/UI/engine/math module identities and dynamic ownership generations.",
            "Existing USB layout profile and original save-profile live-entry verification.",
        ],
        "execution_constraints": [
            "Coordinate the model slot before running; this plan performs no run.",
            "Read bounded existing state only; no allocator probes, page invalidation, MMU changes or substituted return/PC.",
            "Remove dynamic observations before releasing their code owner and retain normal OFF.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    arguments = parser.parse_args()
    result = plan(arguments.build_dir.resolve())
    arguments.out.parent.mkdir(parents=True, exist_ok=True)
    arguments.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"observed": False, "output": str(arguments.out)}))


if __name__ == "__main__":
    main()
