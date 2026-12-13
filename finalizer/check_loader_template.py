"""Build both real ARM loaders and exercise data-boundary rejection before I/O.

The transaction fixtures use the actual compiled component and wire codecs but
do not run a native purge. This is a compiler/loader contract, never original-OS
or physical-device acceptance. No HP firmware is needed or included.
"""

from __future__ import annotations

import argparse
import json
import struct
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from catalog.tests.check_alias_sync import ArmMachine, create_arm_machine
from finalizer import loader_template as loader
from finalizer.admission import MAX_PACKAGE, pack, parse
from finalizer.build_transaction_core import build as build_core
from firmware.layout import image_layout
from migration.removal_protocol import Binding
from tests.test_finalizer_template import transaction


def admission(revision: int, marker: int, code: bytes) -> bytes:
    before = parse(transaction(revision, marker))
    segments = {**before.segments, Binding.FINALIZER_IMAGE: code}
    hashes = list(before.ready_record.hashes)
    hashes[Binding.FINALIZER_IMAGE] = bytes.fromhex(loader.sha(code))
    ready = replace(before.ready_record, hashes=tuple(hashes))
    return pack(
        ready,
        segments,
        original_bytes=before.original_bytes,
        installed_bytes=before.installed_bytes,
        installed_sha256=before.installed_sha256,
        source_nand_sha256=before.source_nand_sha256,
    )


def reject_before_services(binary: bytes, record: dict[str, Any]) -> int:
    revision = record["firmware_revision"]
    entry = image_layout(revision).addon_address
    start = entry & ~4095
    extent = (entry + len(binary) + 4095 - start) & ~4095
    dimension = record["symbols"][loader.DIMENSIONS]
    function = record["symbols"]["ax_finalizer_load"]
    returned = 0x4000000
    cases = (
        (0, 0),
        (1023, 1024),
        (MAX_PACKAGE + 4, 1024),
        (MAX_PACKAGE, 1025),
        (MAX_PACKAGE, MAX_PACKAGE - 64),
        (MAX_PACKAGE - 1, 1024),
    )
    for size, offset in cases:
        machine = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        machine.mem_map(start, extent)
        machine.mem_write(entry, binary)
        machine.mem_write(dimension, struct.pack("<2I", size, offset))
        machine.mem_map(0x60000, 0x20000)
        machine.mem_map(returned, 4096)
        machine.reg_write(UC_ARM_REG_SP, 0x70000)
        machine.reg_write(UC_ARM_REG_R0, 0)
        machine.reg_write(UC_ARM_REG_R1, 0x70000)
        machine.reg_write(UC_ARM_REG_LR, returned)
        completed = False

        def boundary(uc: ArmMachine, address: int, _size: int, _user: object) -> None:
            nonlocal completed
            if address == returned:
                completed = True
                uc.emu_stop()
            elif not entry <= address < entry + len(binary):
                raise AssertionError("Invalid template reached an original service")

        machine.hook_add(UC_HOOK_CODE, boundary)
        machine.emu_start(function, returned + 4, count=10000)
        assert completed and machine.reg_read(UC_ARM_REG_R0) == 0xFFFFFFF7
    return len(cases)


def run(output: Path, compiler: str) -> dict[str, object]:
    output.mkdir(parents=True, exist_ok=False)
    results = []
    for revision in (17818, 19148):
        core, template = output / f"core-{revision}", output / f"template-{revision}"
        build_core(
            core,
            compiler,
            native_finalizer=True,
            native_members=256,
            native_output=True,
            revision=revision,
            model_only_finalizer=revision == 17818,
        )
        record = loader.build(core, template, compiler, revision=revision)
        code = (core / "purge-core.axrt").read_bytes()
        first, second = (admission(revision, marker, code) for marker in (1, 2))
        with patch(
            "finalizer.loader_template.subprocess.run",
            side_effect=AssertionError("compiler invoked"),
        ):
            one, _, _ = loader.instantiate(template, core, first)
            two, _, _ = loader.instantiate(template, core, second)
        assert one != two
        assert loader.verify_instantiated_addon(one, first, record)["immutable_program_unchanged"]
        assert loader.verify_instantiated_addon(two, second, record)["immutable_program_unchanged"]
        rejected = reject_before_services((template / "addon.bin").read_bytes(), record)
        results.append(
            {
                "revision": revision,
                "entry": record["symbols"]["ax_fence_entry"],
                "template_sha256": record["binary_sha256"],
                "binary_bytes": record["binary_bytes"],
                "component_sha256": record["component"]["sha256"],
                "compiler_free_instances": 2,
                "arm_pre_service_rejections": rejected,
            }
        )
    report = {
        "schema": "aspex.finalizer.loader-contract.v1",
        "revisions": results,
        "original_os_execution": False,
        "physical_device_acceptance": False,
    }
    (output / "contract.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--cc",
        default=str(
            Path(__file__).resolve().parents[1] / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
        ),
    )
    args = parser.parse_args()
    print(json.dumps(run(args.out, args.cc)))


if __name__ == "__main__":
    main()
