"""Build the fixed resident purge core; this does not build a deployable SB.

The exact ARM artifact measures linked code/rodata, relocation closure and the
private stack. Original filesystem/chain/lease adapters remain required; this
artifact must never be described as a tested original-firmware transaction.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from firmware.layout import image_layout
from tools.arm_image import read_arm_image
from tools.axrt import pack

ROOT = Path(__file__).resolve().parents[1]
SOURCES = (
    "finalizer/transaction/entry.S",
    "migration/src/removal_codec.c",
    "migration/src/removal_journal.c",
    "migration/src/removal_owner.c",
    "migration/src/removal_purge.c",
    "bootstrap/src/sha256.c",
    "finalizer/transaction/memory.c",
    "finalizer/transaction/capsule_channel.c",
)
STOCK_JOURNAL_SOURCES = (
    "migration/src/archive_v2.c",
    "finalizer/transaction/stock_journal.c",
    "finalizer/transaction/stock_journal_native.c",
    "finalizer/transaction/stock_journal_trial.c",
)
STOCK_CHAIN_SOURCES = (
    "migration/src/archive_v2.c",
    "finalizer/transaction/stock_journal.c",
    "finalizer/transaction/stock_journal_native.c",
    "finalizer/transaction/stock_chain.c",
    "finalizer/transaction/stock_chain_native.c",
    "finalizer/transaction/stock_chain_trial.c",
)
STOCK_TREE_SOURCES = (
    "finalizer/transaction/stock_tree_trial.c",
    "migration/src/archive_directory.c",
    "migration/src/archive_directory_native.c",
    "migration/src/archive_fs_owner_native.c",
)
STOCK_BOOT_QUIET_SOURCES = (
    "finalizer/transaction/stock_boot_quiet.c",
    "finalizer/transaction/stock_boot_quiet_native.c",
)
STOCK_WORKER_LEASE_SOURCES = (
    "finalizer/transaction/stock_worker_lease.c",
    "finalizer/transaction/stock_worker_native.c",
)
STOCK_WORKER_CONTINUITY_SOURCES = (
    "finalizer/transaction/stock_worker_continuity.c",
    "finalizer/transaction/stock_continuity_native.c",
    "finalizer/transaction/stock_worker_native.c",
)
STOCK_PRODUCER_FENCE_SOURCES = (
    "finalizer/transaction/stock_producer_fence.c",
    "finalizer/transaction/stock_producer_native.c",
)
NATIVE_FINALIZER_SOURCES = (
    "migration/src/archive_v2.c",
    "finalizer/transaction/finalizer_admission.c",
    "finalizer/transaction/finalizer_entry.c",
    "finalizer/transaction/finalizer_recovery.c",
    "finalizer/transaction/stock_journal.c",
    "finalizer/transaction/stock_journal_native.c",
    "finalizer/transaction/stock_fs_borrow.c",
    "finalizer/transaction/stock_file_proof.c",
    "finalizer/transaction/stock_chain.c",
    "finalizer/transaction/stock_chain_native.c",
    "finalizer/transaction/stock_inventory.c",
    "finalizer/transaction/stock_inventory_tree.c",
    "finalizer/transaction/stock_tree.c",
    "finalizer/transaction/stock_tree_native.c",
    "finalizer/transaction/stock_empty.c",
    "migration/src/archive_directory.c",
    "migration/src/archive_directory_native.c",
    "migration/src/archive_fs_owner_native.c",
    "migration/src/archive_cache_read.c",
    "migration/src/archive_cache_read_native.c",
    "migration/src/archive_empty.c",
    "finalizer/transaction/stock_purge.c",
    "finalizer/transaction/stock_purge_native.c",
)
NATIVE_OUTPUT_SOURCES = (
    "finalizer/transaction/finalizer_output.c",
    "finalizer/transaction/finalizer_output_native.c",
    "hardware/reader/usb.c",
    "hardware/reader/gpmi.c",  # only anr_wait survives section GC; NAND symbols are forbidden
)
FLAGS = (
    "-mcpu=arm926ej-s",
    "-marm",
    "-mthumb-interwork",
    "-mfloat-abi=soft",
    "-Os",
    "-g0",
    "-ffreestanding",
    "-fno-builtin",
    "-fno-tree-loop-distribute-patterns",
    "-fno-pic",
    "-fno-pie",
    "-fno-ident",
    "-fno-common",
    "-fno-stack-protector",
    "-fno-jump-tables",
    "-fno-unwind-tables",
    "-fno-asynchronous-unwind-tables",
    "-ffunction-sections",
    "-fdata-sections",
    "-fstack-usage",
    "-Wa,--noexecstack",
    "-Wall",
    "-Wextra",
    "-Werror",
)
INCLUDES = (
    "-Imigration/include",
    "-Ifinalizer/include",
    "-Ibootstrap/include",
    "-Iruntime/include",
    "-Iruntime/src",
    "-Isdk/include",
    "-Iservices/include",
)
READONLY_MODEL_FLAGS = (
    "-DASPEX_STOCK_REVISION=17818",
    "-DASPEX_STOCK_READONLY_MODEL=1",
    "-DASPEX_STOCK_CHAIN_TRIAL=1",
    "-DASPEX_STOCK_BOOT_QUIET=1",
    "-DASPEX_STOCK_WORKER_CONTINUITY=1",
    "-DASPEX_STOCK_PRODUCER_FENCE=1",
    "-DASPEX_STOCK_POWER_LIVE=1",
)


FINALIZER_MODEL_FLAGS = (
    "-DASPEX_STOCK_REVISION=17818",
    "-DASPEX_STOCK_FINALIZER_MODEL=1",
    "-DASPEX_NATIVE_FINALIZER=1",
    "-DASPEX_STOCK_BOOT_QUIET=1",
    "-DASPEX_STOCK_WORKER_CONTINUITY=1",
    "-DASPEX_STOCK_PRODUCER_FENCE=1",
    "-DASPEX_STOCK_POWER_LIVE=1",
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(
    output: Path,
    compiler: str = "arm-none-eabi-gcc",
    *,
    stock_journal: bool = False,
    stock_chain: bool = False,
    stock_tree: bool = False,
    stock_boot_quiet: bool = False,
    stock_worker_lease: bool = False,
    stock_worker_continuity: bool = False,
    stock_producer_fence: bool = False,
    stock_power_live: bool = False,
    native_finalizer: bool = False,
    native_members: int = 256,
    native_tree_members: int = 0,
    native_output: bool = False,
    revision: int = 19148,
    model_only_finalizer: bool = False,
) -> dict[str, Any]:
    image_layout(revision)
    if stock_tree and not (
        revision == 17818
        and stock_chain
        and stock_boot_quiet
        and stock_worker_continuity
        and stock_producer_fence
        and stock_power_live
        and not any(
            (
                stock_journal,
                stock_worker_lease,
                native_finalizer,
                native_output,
                model_only_finalizer,
            )
        )
    ):
        raise ValueError(
            "Directory observations require the complete Rev17818 read-only model scope"
        )

    if model_only_finalizer and (revision != 17818 or not native_finalizer):
        raise ValueError("Model-only finalizer requires the explicit Rev17818 native entry")
    if (
        revision != 19148
        and not model_only_finalizer
        and not (
            stock_chain
            and stock_boot_quiet
            and stock_worker_continuity
            and stock_producer_fence
            and stock_power_live
            and not any((stock_journal, stock_worker_lease, native_finalizer, native_output))
        )
    ):
        raise ValueError("Rev17818 is confined to the explicit read-only power-live model trial")
    if native_output and not native_finalizer:
        raise ValueError("Read-only output requires the native terminal entry")
    if not 1 <= native_members <= 256 or (native_members != 256 and not native_finalizer):
        raise ValueError("Native member capacity requires a native finalizer and range 1..256")
    if not 0 <= native_tree_members <= 256 or (native_tree_members and not native_finalizer):
        raise ValueError("Tree capacity requires a native finalizer and range 0..256")
    if native_finalizer:
        if any((stock_journal, stock_chain, stock_worker_lease)):
            raise ValueError("Native finalizer is a separate immutable entry")
        stock_boot_quiet = stock_worker_continuity = stock_producer_fence = stock_power_live = True
    if stock_journal and stock_chain:
        raise ValueError("Select exactly one immutable trial entry")
    if stock_boot_quiet and not (stock_chain or native_finalizer):
        raise ValueError("Boot-quiet prerequisite is confined to the read-only chain trial")
    if stock_worker_lease and not stock_boot_quiet:
        raise ValueError("Original worker lease requires the boot-quiet chain prerequisite")
    if stock_worker_continuity and (not stock_boot_quiet or stock_worker_lease):
        raise ValueError("Select the separate continuity candidate with the boot-quiet chain")
    if stock_producer_fence and not stock_worker_continuity:
        raise ValueError("Producer fence requires the separate worker-continuity chain candidate")
    if stock_power_live and not stock_producer_fence:
        raise ValueError("Original live power handling requires the bound producer-fence trial")
    resolved = shutil.which(compiler)
    if resolved is None:
        raise ValueError("Select the pinned ARM compiler")
    compiler = str(Path(resolved).resolve())
    prefix = compiler.removesuffix("gcc")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    report: dict[str, Any] = {
        "schema": "aspex.finalizer.resident-purge-core-build.v1",
        "firmware_revision": revision,
        "status": "started",
        "firmware_adapter_linked": stock_journal or stock_chain or native_finalizer,
        "stock_journal_adapter_linked": stock_journal or stock_chain or native_finalizer,
        "stock_chain_adapter_linked": stock_chain or native_finalizer,
        "stock_boot_quiet_prerequisite_linked": stock_boot_quiet,
        "stock_worker_lease_linked": stock_worker_lease,
        "stock_worker_continuity_linked": stock_worker_continuity,
        "stock_producer_fence_linked": stock_producer_fence,
        "stock_power_live_linked": stock_power_live,
        "stock_purge_adapter_linked": native_finalizer,
        "native_member_capacity": native_members if native_finalizer else None,
        "native_tree_capacity": native_tree_members if native_finalizer else None,
        "native_terminal_output": native_output,
        "deployable_sb": False,
        "guest_executed": False,
        "physical_device_test": False,
    }
    if model_only_finalizer:
        report.update(
            native_admission="finalizer-model-only",
            physical_device_admission=False,
            required_model_hardware={"chip_id": 0x37B00002, "nand_profile": "h27u1g8f2b-cs0"},
        )
    elif revision != 19148:
        report.update(
            native_admission="readonly-model-only",
            physical_identity_status="pending",
            required_experimental_model={"chip_id": 0x37B00001, "nand_profile": "h27u1g8f2b-cs0"},
        )

    if stock_tree:
        report.pop("required_experimental_model", None)
        report.update(
            stock_tree_readonly_trial=True,
            physical_device_admission=False,
            physical_identity_status="model-parameters-required",
            required_model_hardware={"chip_id": 0x37B00002, "nand_profile": "h27u1g8f2b-cs0"},
        )

    def save() -> None:
        (output / "build.json").write_text(json.dumps(report, indent=2) + "\n")

    save()
    commands: list[list[str]] = []
    try:
        with (output / "build.log").open("w") as log:

            def run(command: list[str]) -> str:
                commands.append(command)
                log.write(repr(command) + "\n")
                log.flush()
                result = subprocess.run(
                    command, cwd=ROOT, capture_output=True, text=True, check=False
                )
                log.write(result.stdout + result.stderr)
                log.flush()
                if result.returncode:
                    raise RuntimeError(f"Build command exited {result.returncode}")
                return result.stdout

            report["compiler"] = run([compiler, "--version"])
            objects = []
            selected_sources = (
                SOURCES
                + (NATIVE_FINALIZER_SOURCES if native_finalizer else ())
                + (NATIVE_OUTPUT_SOURCES if native_output else ())
                + (
                    STOCK_CHAIN_SOURCES
                    if stock_chain
                    else STOCK_JOURNAL_SOURCES
                    if stock_journal
                    else ()
                )
                + (STOCK_TREE_SOURCES if stock_tree else ())
                + (STOCK_BOOT_QUIET_SOURCES if stock_boot_quiet else ())
                + (STOCK_WORKER_LEASE_SOURCES if stock_worker_lease else ())
                + (STOCK_WORKER_CONTINUITY_SOURCES if stock_worker_continuity else ())
                + (STOCK_PRODUCER_FENCE_SOURCES if stock_producer_fence else ())
            )
            dependencies = set(selected_sources) | {
                "integration/module.ld",
                "finalizer/build_transaction_core.py",
                "tools/arm_image.py",
                "tools/axrt.py",
                "firmware/layout.py",
            }
            variant = (
                ["-DASPEX_STOCK_CHAIN_TRIAL=1"]
                if stock_chain
                else ["-DASPEX_STOCK_JOURNAL_TRIAL=1"]
                if stock_journal
                else []
            )
            if native_finalizer:
                variant.append("-DASPEX_NATIVE_FINALIZER=1")
                variant.append(f"-DAX_FINALIZER_MEMBER_CAPACITY={native_members}")
                variant.append(f"-DAX_FINALIZER_TREE_CAPACITY={native_tree_members}")
            if stock_boot_quiet:
                variant.append("-DASPEX_STOCK_BOOT_QUIET=1")
            if stock_worker_lease:
                variant.append("-DASPEX_STOCK_WORKER_LEASE=1")
            if stock_worker_continuity:
                variant.append("-DASPEX_STOCK_WORKER_CONTINUITY=1")
            if stock_producer_fence:
                variant.append("-DASPEX_STOCK_PRODUCER_FENCE=1")
            if stock_power_live:
                variant.append("-DASPEX_STOCK_POWER_LIVE=1")
            if native_output:
                variant.extend(
                    [
                        "-DASPEX_FINALIZER_OUTPUT=1",
                        "-DANR_WINDOWS_FEATURE_V2=1",
                        "-Ihardware/reader",
                    ]
                )
            if model_only_finalizer:
                variant.extend(FINALIZER_MODEL_FLAGS[:2])
            elif revision != 19148:
                variant = list(READONLY_MODEL_FLAGS)
            if stock_tree:
                variant.append("-DASPEX_STOCK_TREE_TRIAL=1")
            source_isa = {
                source: "thumb"
                if native_output and source.endswith(".c") and not source.endswith("_native.c")
                else "arm"
                for source in selected_sources
            }
            for index, source in enumerate(selected_sources):
                obj = output / f"part-{index}.o"
                dep = obj.with_suffix(".d")
                run([compiler, *FLAGS, *variant, *INCLUDES, "-MM", "-MF", str(dep), source])
                for item in dep.read_text().replace("\\\n", " ").split(":", 1)[1].split():
                    path = (ROOT / item).resolve()
                    dependencies.add(str(path.relative_to(ROOT)))
            sources = {name: digest(ROOT / name) for name in sorted(dependencies)}
            for index, source in enumerate(selected_sources):
                obj = output / f"part-{index}.o"
                run(
                    [
                        compiler,
                        *FLAGS,
                        "-m" + source_isa[source],
                        *variant,
                        *INCLUDES,
                        "-c",
                        source,
                        "-o",
                        str(obj),
                    ]
                )
                objects.append(str(obj))
            elf = output / "purge-core.elf"
            run(
                [
                    compiler,
                    *FLAGS,
                    *objects,
                    "-nostdlib",
                    "-Wl,--emit-relocs,--build-id=none,--no-undefined,--gc-sections",
                    *(["-Wl,-z,noexecstack"] if native_output else []),
                    *(
                        [
                            "-Wl,--undefined=ax_removal_owner_init,--undefined=ax_removal_owner_backend",
                            "-Wl,--undefined=ax_removal_owner_quiescent,--undefined=ax_removal_start",
                            "-Wl,--undefined=ax_removal_mirror_terminal",
                        ]
                        if not native_finalizer and revision == 19148
                        else []
                    ),
                    *(
                        [
                            "-Wl,--undefined=ax_stock_journal_" + name
                            for name in ("acquire", "release", "quiescent")
                        ]
                        if stock_journal or stock_chain
                        else []
                    ),
                    *(
                        [
                            "-Wl,--undefined=ax_capsule_channel_" + name
                            for name in (
                                "init",
                                "begin",
                                "read",
                                "write",
                                "sync",
                                "eject",
                                "detached",
                                "accept",
                            )
                        ]
                        if not native_finalizer and revision == 19148
                        else []
                    ),
                    *(["-lgcc"] if native_finalizer else []),
                    "-Wl,-T,integration/module.ld",
                    "-Wl,-Map," + str(output / "purge-core.map"),
                    "-o",
                    str(elf),
                ]
            )
            symbols_text = run([prefix + "nm", "-n", str(elf)])
            (output / "symbols.txt").write_text(symbols_text)
            disassembly = run([prefix + "objdump", "-dr", str(elf)])
            (output / "disassembly.txt").write_text(disassembly)
            symbols = {
                columns[2]: int(columns[0], 16)
                for row in symbols_text.splitlines()
                if len(columns := row.split()) == 3
            }
            if symbols["ax_purge_stack_top"] - symbols["ax_purge_stack_bottom"] != 16384:
                raise ValueError("Private transaction stack extent changed")
            if symbols["ax_purge_stack_top"] % 8 or symbols["ax_runtime_dispatch"]:
                raise ValueError("Private stack/entry alignment changed")
            if native_output and any(name.startswith("anr_nand_") for name in symbols):
                raise ValueError("NAND reader code cannot enter the terminal output image")
            if (
                revision != 19148
                and not model_only_finalizer
                and any(
                    name.startswith(("ax_capsule_channel_", "ax_stock_purge_", "ax_finalizer_"))
                    or name
                    in (
                        "ax_removal_start",
                        "ax_removal_finish_initial",
                        "ax_removal_publish",
                        "ax_removal_mirror_terminal",
                        "ax_removal_purge_step",
                    )
                    for name in symbols
                )
            ):
                raise ValueError("A mutating entry cannot enter the read-only model component")
            instruction_set = "arm-thumb-v5tej" if native_output else "arm"
            image = read_arm_image(
                elf, entry_symbol="ax_runtime_dispatch", instruction_set=instruction_set
            )
            if native_finalizer and image["data"]:
                raise ValueError("Resident code witness requires zero initialized writable data")
            metadata = pack(
                elf,
                output / "purge-core.axrt",
                0xF1000001,
                instruction_set=instruction_set,
                revision=revision,
            )
            if sources != {name: digest(ROOT / name) for name in sources}:
                raise ValueError("Source changed while compiling the core")
            for name in sources:
                target = output / "source-snapshot" / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            if sources != {name: digest(ROOT / name) for name in sources}:
                raise ValueError("Source changed while freezing the build")
            usage = {p.name: p.read_text() for p in sorted(output.glob("*.su"))}
            report.update(
                status="built-native-finalizer-component"
                if native_finalizer
                else "built-stock-chain-component"
                if stock_chain
                else "built-stock-journal-component"
                if stock_journal
                else "built-core-only",
                axrt=metadata,
                code_bytes=image["text"],
                rodata_bytes=image["rodata"],
                data_bytes=image["data"],
                bss_bytes=image["bss"],
                relocation_kinds=image["relocation_kinds"],
                instruction_set=instruction_set,
                source_instruction_sets=source_isa,
                sources=sources,
                private_stack_bytes=16384,
                stack_guards_bytes=32,
                individual_function_stack_usage=usage,
                original_fs_stack_bound_verified=False,
                all_callback_residency_verified=False,
                capsule_and_adapter_memory_included=False,
                ram_channel_code_linked=not native_finalizer,
                ram_channel_owner_storage_included=False,
                entry_target="ax_finalizer_entry"
                if native_finalizer
                else "ax_stock_chain_trial"
                if stock_chain
                else "ax_stock_journal_trial"
                if stock_journal
                else "ax_removal_purge_step",
                trial_bindings="MODEL-ONLY read-only original FAT chain census"
                if stock_chain
                else "MODEL-ONLY synthetic PREPARING records"
                if stock_journal
                else None,
                elf_sha256=digest(elf),
                symbols_sha256=digest(output / "symbols.txt"),
                disassembly_sha256=digest(output / "disassembly.txt"),
            )
    except Exception as error:
        report.update(status="failed", error=repr(error))
        raise
    finally:
        report["commands"] = commands
        save()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cc", default="arm-none-eabi-gcc")
    parser.add_argument(
        "--stock-journal",
        action="store_true",
        help="Link the fixed Rev19148 original journal I/O adapter for model integration",
    )
    parser.add_argument(
        "--stock-chain",
        action="store_true",
        help="Link the fixed read-only original allocation-chain census for model integration",
    )
    parser.add_argument(
        "--stock-boot-quiet",
        action="store_true",
        help="Add the bounded original boot-work retirement prerequisite to the chain trial",
    )
    parser.add_argument(
        "--stock-worker-lease",
        action="store_true",
        help="Link original DPC/PMI delayed-suspension ownership for model review",
    )
    parser.add_argument(
        "--stock-worker-continuity",
        action="store_true",
        help="Link the separate anchored worker/collector lifecycle for model review",
    )
    parser.add_argument(
        "--stock-producer-fence",
        action="store_true",
        help="Add the original IRQ/controller producer fence to the read-only continuity trial",
    )
    parser.add_argument(
        "--stock-power-live",
        action="store_true",
        help="Bind original FIQ power handling and leave PMI runnable in the read-only trial",
    )
    parser.add_argument(
        "--stock-tree",
        action="store_true",
        help="Read-only bounded original subtree observation under the full model lease",
    )
    parser.add_argument("--native-finalizer", action="store_true")
    parser.add_argument("--model-only-finalizer", action="store_true")
    parser.add_argument("--native-members", type=int, default=256)
    parser.add_argument("--native-tree-members", type=int, default=0)
    parser.add_argument("--native-output", action="store_true")
    parser.add_argument("--revision", type=int, choices=(19148, 17818), default=19148)
    args = parser.parse_args()
    result = build(
        args.output,
        args.cc,
        stock_journal=args.stock_journal,
        stock_chain=args.stock_chain,
        stock_tree=args.stock_tree,
        stock_boot_quiet=args.stock_boot_quiet,
        stock_worker_lease=args.stock_worker_lease,
        stock_worker_continuity=args.stock_worker_continuity,
        stock_producer_fence=args.stock_producer_fence,
        stock_power_live=args.stock_power_live,
        native_finalizer=args.native_finalizer,
        model_only_finalizer=args.model_only_finalizer,
        native_members=args.native_members,
        native_tree_members=args.native_tree_members,
        native_output=args.native_output,
        revision=args.revision,
    )
    print(json.dumps({key: result[key] for key in ("status", "axrt", "private_stack_bytes")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
