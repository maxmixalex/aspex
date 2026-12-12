#!/usr/bin/env python3
"""Build the permanent Bootstrap and optional immutable recovery AXRT."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from catalog.tools.build_hooks import catalog_build_hooks
from firmware.compatibility import load_profile, profile_path
from firmware.layout import image_layout
from tools.json_data import int_value, list_value, load_object, object_value, str_value

ROOT = Path(__file__).resolve().parents[1]


def digest(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def verify_recovery_scope(
    data: bytes, receipt: dict[str, object], revision: int, model_only_native: bool
) -> None:
    """Bind the actual embedded module to its exact build scope and target."""
    from tools.axrt import parse

    header: dict[str, object] = dict(parse(data))
    if header["firmware_revision"] != revision:
        raise ValueError("Recovery Runtime and Bootstrap revisions differ")
    for key in ("sha256", "image_bytes", "bss_bytes", "module_version", "firmware_revision"):
        if receipt.get(key) != header[key]:
            raise ValueError("Recovery Runtime build identity differs: " + key)
    if model_only_native:
        if (
            revision != 17818
            or receipt.get("native_admission") != "ordinary-model-only"
            or receipt.get("physical_device_admission") is not False
        ):
            raise ValueError("Recovery Runtime must have the same ordinary-model-only scope")
        commands = list_value(receipt.get("commands"), "Runtime commands")
        compiled = []
        for value in commands:
            command = [str_value(item, "Runtime argument") for item in list_value(value)]
            if "-c" in command:
                compiled.append(command)
        required = {
            "-DASPEX_STOCK_REVISION=17818",
            "-DASPEX_STOCK_MODEL_NATIVE=1",
            "-DASPEX_STOCK_MODEL_ROLE=2",
        }
        if not compiled or any(not required.issubset(command) for command in compiled):
            raise ValueError("Recovery Runtime compile scope is not bound")
    elif "native_admission" in receipt or "physical_device_admission" in receipt:
        raise ValueError("Recovery Runtime and Bootstrap build scopes differ")


def verify_embedded_scope(
    build_dir: Path, manifest: dict[str, object], addon: bytes, revision: int
) -> dict[str, object]:
    """Reopen the portable Runtime receipt and verify the bytes embedded in Bootstrap."""
    scope = manifest.get("native_admission")
    if revision == 19148 and scope is None:
        if "physical_device_admission" in manifest:
            raise ValueError("Unexpected Bootstrap admission field")
        return {}
    if (
        revision != 17818
        or scope != "ordinary-model-only"
        or manifest.get("physical_device_admission") is not False
    ):
        raise ValueError("Unsupported Bootstrap native scope")
    metadata = object_value(manifest.get("recovery_runtime"), "Recovery Runtime")
    raw = (build_dir / "recovery-runtime-build.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != metadata.get("build_receipt_sha256"):
        raise ValueError("Recovery Runtime receipt changed")
    receipt = load_object(build_dir / "recovery-runtime-build.json")
    data = (build_dir / "recovery-runtime.axrt").read_bytes()
    verify_recovery_scope(data, receipt, revision, True)
    if (
        metadata.get("bytes") != len(data)
        or metadata.get("sha256") != hashlib.sha256(data).hexdigest()
    ):
        raise ValueError("Recovery Runtime embedding identity differs")
    symbols = object_value(manifest.get("symbols"), "Bootstrap symbols")
    base = image_layout(revision).addon_address
    start = int_value(symbols.get("ax_boot_recovery_start")) - base
    end = int_value(symbols.get("ax_boot_recovery_end")) - base
    if not 0 <= start <= end <= len(addon) or addon[start:end] != data:
        raise ValueError("Bootstrap does not contain the bound Recovery Runtime")
    return {
        "native_admission": scope,
        "physical_device_admission": False,
        "recovery_runtime_build_sha256": hashlib.sha256(raw).hexdigest(),
    }


def build(
    out: Path,
    recovery_runtime: Path | None = None,
    *,
    experimental_home_input: bool = False,
    revision: int = 19148,
    model_only_native: bool = False,
    recovery_runtime_build: Path | None = None,
) -> None:
    if model_only_native and revision != 17818:
        raise ValueError("--model-only-native is confined to Rev17818")
    recovery_bytes = b""
    runtime_receipt_bytes: bytes | None = None
    if model_only_native and (recovery_runtime is None or recovery_runtime_build is None):
        raise ValueError("Ordinary model Bootstrap requires its Runtime and build receipt")
    if recovery_runtime_build is not None and recovery_runtime is None:
        raise ValueError("Recovery Runtime build receipt has no module")
    if recovery_runtime is not None:
        from tools.axrt import parse

        recovery_bytes = recovery_runtime.read_bytes()
        recovery_header = parse(recovery_bytes)
        if int(recovery_header["module_version"]) < 0x30000:
            raise ValueError("Recovery Runtime must support the 3.0 environment")
        if recovery_header["firmware_revision"] != revision:
            raise ValueError("Recovery Runtime and Bootstrap revisions differ")
    if recovery_runtime_build is not None:
        runtime_receipt_bytes = recovery_runtime_build.read_bytes()
        verify_recovery_scope(
            recovery_bytes, load_object(recovery_runtime_build), revision, model_only_native
        )
    binding = image_layout(revision)
    profile = load_profile(revision)
    out.mkdir(parents=True, exist_ok=False)
    sources = [
        "integration/entry.S",
        "bootstrap/src/call.S",
        "bootstrap/src/gateway.c",
        "bootstrap/src/runtime.c",
        "bootstrap/src/recovery.c",
        "bootstrap/src/maintenance.c",
        "bootstrap/src/sha256.c",
        "bootstrap/src/startup.S",
        "catalog/src/platform_entry.c",
        "catalog/src/shortcut.c",
        "integration/stock_memory.c",
        "integration/stock_storage.c",
        "integration/stock_value.c",
        "integration/support.c",
        "catalog/src/shim_class.c",
        "catalog/src/shim_ui.c",
        "catalog/src/shim_transfer.S",
    ]
    if experimental_home_input:
        sources += ["bootstrap/src/home_input.c", "bootstrap/src/home_input19148.c"]
    tracked = [
        *sources,
        "bootstrap/include/aspex_boot.h",
        "bootstrap/include/ax_sha256.h",
        "bootstrap/src/internal.h",
        "bootstrap/build.py",
        "integration/layout.ld",
        "integration/stock_memory.h",
        "integration/stock_storage.h",
        "integration/stock_value.h",
        "services/include/aspex.h",
        "services/include/stock19148_profile.h",
        "services/include/stock_profile.h",
        "firmware/layout.py",
        "firmware/compatibility.py",
        f"firmware/profiles/rev{revision}.json",
        "catalog/include/ax_catalog.h",
        "catalog/tools/build_hooks.py",
        "sdk/include/aspex_text.h",
    ]
    if revision == 17818:
        tracked.append("services/include/stock17818_profile.h")
    if experimental_home_input:
        tracked.append("bootstrap/src/home_input.h")
    for rel in tracked:
        dest = out / "source-snapshot" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest)
    commands: list[list[str]] = []

    def run(args: list[str]) -> str:
        commands.append(args)
        p = subprocess.run(
            args, cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False
        )
        with (out / "build.log").open("a") as f:
            f.write("$ " + " ".join(args) + "\n" + p.stdout)
        if p.returncode:
            raise RuntimeError(p.stdout)
        return p.stdout

    flags = [
        "-mcpu=arm926ej-s",
        "-mthumb",
        "-mthumb-interwork",
        "-mfloat-abi=soft",
        "-Os",
        "-ffreestanding",
        "-fno-builtin",
        "-fno-pic",
        "-fno-stack-protector",
        "-fno-common",
        "-fno-unwind-tables",
        "-fno-asynchronous-unwind-tables",
        "-fno-jump-tables",
        "-ffunction-sections",
        "-fdata-sections",
        "-Wall",
        "-Wextra",
        "-Werror",
        f"-DASPEX_STOCK_REVISION={revision}",
        "-include",
        "stock_profile.h",
    ]
    if model_only_native:
        flags += ["-DASPEX_STOCK_MODEL_NATIVE=1", "-DASPEX_STOCK_MODEL_ROLE=1"]
    if experimental_home_input:
        flags.append("-DASPEX_EXPERIMENTAL_HOME_INPUT=1")
    includes = [
        "bootstrap/include",
        "bootstrap/src",
        "catalog/include",
        "services/include",
        "integration",
        "sdk/include",
    ]
    objects = []
    for i, source in enumerate(sources):
        obj = out / (str(i) + "-" + Path(source).stem + ".o")
        objects.append(str(obj))
        run(
            [
                "arm-none-eabi-gcc",
                *flags,
                *(
                    ["-marm", "-fno-optimize-sibling-calls"]
                    if source == "bootstrap/src/home_input19148.c"
                    else []
                ),
                *(["-std=c11"] if source.endswith(".c") else []),
                *["-I" + x for x in includes],
                "-c",
                source,
                "-o",
                str(obj),
            ]
        )
    if runtime_receipt_bytes is not None:
        (out / "recovery-runtime-build.json").write_bytes(runtime_receipt_bytes)
    recovery_copy = out / "recovery-runtime.axrt"
    recovery_copy.write_bytes(recovery_bytes)
    assembly = out / "recovery-runtime.S"
    assembly.write_text(
        '.section .rodata.ax_boot_recovery,"a",%progbits\n.balign 4\n'
        ".global ax_boot_recovery_start, ax_boot_recovery_end\nax_boot_recovery_start:\n"
        + (".incbin " + json.dumps(str(recovery_copy)) + "\n" if recovery_bytes else "")
        + 'ax_boot_recovery_end:\n.section .note.GNU-stack,"",%progbits\n'
    )
    recovery_object = out / "recovery-runtime.o"
    run(
        [
            "arm-none-eabi-gcc",
            *flags,
            "-Iservices/include",
            "-c",
            str(assembly),
            "-o",
            str(recovery_object),
        ]
    )
    objects.append(str(recovery_object))
    elf, binary = out / "addon.elf", out / "addon.bin"
    run(
        [
            "arm-none-eabi-gcc",
            *flags,
            "-nostdlib",
            "-Wl,--build-id=none",
            "-Wl,-T,integration/layout.ld",
            f"-Wl,--defsym,ASPEX_ADDON_ADDRESS={binding.addon_address:#x}",
            "-Wl,-Map," + str(out / "addon.map"),
            *objects,
            "-o",
            str(elf),
        ]
    )
    run(["arm-none-eabi-objcopy", "-O", "binary", str(elf), str(binary)])
    nm = run(["arm-none-eabi-nm", "-n", str(elf)])
    (out / "symbols.txt").write_text(nm)
    symbols = {}
    for line in nm.splitlines():
        fields = line.split()
        if len(fields) == 3:
            symbols[fields[2]] = int(fields[0], 16)
    with elf.open("rb") as f:
        image = ELFFile(f)
        assert image.header["e_entry"] == binding.addon_address
        for section in image.iter_sections():
            assert not (section["sh_flags"] & 2 and section["sh_flags"] & 1 and section["sh_size"])
            assert section["sh_type"] not in ("SHT_REL", "SHT_RELA") or not section["sh_size"]
    receipt = {
        "schema": "aspex.bootstrap.build.v1",
        "sources": {p: digest(ROOT / p) for p in tracked},
        "commands": commands,
        "symbols": symbols,
        "entry_points": {
            p: symbols[p]
            for p in ("aspex_identifier_entry", "aspex_rebind_entry", "aspex_command_entry")
        },
        "stock_patches": catalog_build_hooks(symbols, revision=revision),
        "binary_bytes": binary.stat().st_size,
        "binary_sha256": digest(binary),
        "elf_sha256": digest(elf),
        "applications_linked": [],
        "runtime_linked": False,
        "recovery_runtime": {
            "bytes": len(recovery_bytes),
            "sha256": hashlib.sha256(recovery_bytes).hexdigest(),
            "immutable": True,
        },
        "abi": {
            "major": 1,
            "minor": 6 if experimental_home_input else 5,
            "bytes": 48 if experimental_home_input else 44,
        },
        "experimental_home_input": experimental_home_input,
        "minimum_runtime": 0x30000,
        "mutable_storage": "caller stack and original owned heap",
        "original_firmware_sha256": profile["original_sb_sha256"],
        "stock_revision": revision,
        "compatibility_profile_sha256": digest(profile_path(revision)),
    }
    if runtime_receipt_bytes is not None:
        object_value(receipt["recovery_runtime"])["build_receipt_sha256"] = hashlib.sha256(
            runtime_receipt_bytes
        ).hexdigest()
    if model_only_native:
        receipt["native_admission"] = "ordinary-model-only"
        receipt["physical_device_admission"] = False
    (out / "build.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(
        json.dumps(
            {
                k: receipt[k]
                for k in ("binary_bytes", "binary_sha256", "elf_sha256", "runtime_linked")
            }
        )
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--recovery-runtime", type=Path)
    p.add_argument("--recovery-runtime-build", type=Path)
    p.add_argument("--experimental-home-input", action="store_true")
    p.add_argument("--model-only-native", action="store_true")
    p.add_argument("--revision", type=int, choices=(19148, 17818), default=19148)
    args = p.parse_args()
    build(
        args.out.resolve(),
        args.recovery_runtime,
        experimental_home_input=args.experimental_home_input,
        revision=args.revision,
        model_only_native=args.model_only_native,
        recovery_runtime_build=args.recovery_runtime_build,
    )
