"""Explicit ARM926 mixed-code reader: relocated execution and rejection boundaries."""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar, Protocol, cast

from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection
from elftools.elf.sections import SymbolTableSection
from unicorn import UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R4,
    UC_ARM_REG_SP,
    UC_CPU_ARM_926,
)

from catalog.tests.check_alias_sync import create_arm_machine
from runtime.tools.axf import pack_elf, parse
from tools.arm_image import ArmImage, ArmImageError, read_arm_image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = r"""
.syntax unified
.cpu arm926ej-s
.section .text.axf_app_entry,"ax",%progbits
.arm
.global axf_app_entry
.type axf_app_entry,%function
axf_app_entry:
  push {r4,lr}
  mov r0,#7
  bl thumb_target
  add r0,r0,#1
  pop {r4,pc}
.size axf_app_entry,.-axf_app_entry
.section .text.thumb_target,"ax",%progbits
.thumb
.thumb_func
.global thumb_target
.type thumb_target,%function
thumb_target:
  push {r4,lr}
  ldr r1,data_pointer
  ldr r1,[r1]
  adds r0,r0,r1
  bl arm_target
  ldr r3,callback_pointer
  blx r3
  pop {r4,pc}
.p2align 2
data_pointer: .word global_value
callback_pointer: .word thumb_callback
.size thumb_target,.-thumb_target
.section .text.thumb_callback,"ax",%progbits
.thumb
.thumb_func
.global thumb_callback
.type thumb_callback,%function
thumb_callback:
  adds r0,r0,#2
  bx lr
.size thumb_callback,.-thumb_callback
.section .text.arm_target,"ax",%progbits
.arm
.global arm_target
.type arm_target,%function
arm_target:
  add r0,r0,#3
  bx lr
.size arm_target,.-arm_target
.section .data,"aw",%progbits
.p2align 3
global_value: .word 5
.section .bss,"aw",%nobits
.p2align 3
.space 8
"""


class Machine(Protocol):
    def ctl_set_cpu_model(self, model: int) -> None: ...
    def mem_map(self, address: int, size: int) -> None: ...
    def mem_write(self, address: int, data: bytes) -> None: ...
    def reg_read(self, register: int) -> int: ...
    def reg_write(self, register: int, value: int) -> None: ...
    def emu_start(self, begin: int, until: int, *, count: int) -> None: ...


def execute(image: ArmImage, base: int) -> int:
    machine = cast(Machine, create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM))
    machine.ctl_set_cpu_model(UC_CPU_ARM_926)
    data = bytearray(image["payload"])
    for offset in image["relocations"]:
        value = struct.unpack_from("<I", data, offset)[0]
        struct.pack_into("<I", data, offset, value + base)
    machine.mem_map(base, (len(data) + image["bss"] + 4095) & ~4095)
    machine.mem_write(base, bytes(data))
    machine.mem_map(0x3000000, 4096)
    machine.mem_map(0x4000000, 4096)
    machine.reg_write(UC_ARM_REG_CPSR, 0x10)
    machine.reg_write(UC_ARM_REG_SP, 0x3001000)
    machine.reg_write(UC_ARM_REG_LR, 0x4000000)
    machine.reg_write(UC_ARM_REG_R4, 0xBEEFCACE)
    machine.emu_start(base + image["entry"], 0x4000000, count=10000)
    if machine.reg_read(UC_ARM_REG_PC) != 0x4000000:
        raise AssertionError("Mixed entry did not return within the instruction budget")
    if (
        machine.reg_read(UC_ARM_REG_SP) != 0x3001000
        or machine.reg_read(UC_ARM_REG_R4) != 0xBEEFCACE
    ):
        raise AssertionError("Mixed entry violated the AAPCS stack/register boundary")
    return machine.reg_read(UC_ARM_REG_R0)


class MixedArmImageTest(unittest.TestCase):
    temporary: ClassVar[tempfile.TemporaryDirectory[str]]
    folder: ClassVar[Path]
    legacy_veneer: ClassVar[Path]
    direct_blx: ClassVar[Path]
    pure_arm: ClassVar[Path]
    thumb2_tag: ClassVar[Path]

    @classmethod
    def setUpClass(cls) -> None:
        compiler = os.environ.get("ASPEX_ARM_CC") or shutil.which("arm-none-eabi-gcc")
        local = ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
        if compiler is None and local.is_file():
            compiler = str(local)
        if compiler is None:
            raise unittest.SkipTest("ARM GCC is required; run this test in the native ARM gate")
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-mixed-arm-")
        cls.folder = Path(cls.temporary.name)
        source = cls.folder / "fixture.S"
        source.write_text(SOURCE)
        for name, options in (
            ("legacy-veneer", []),
            ("direct-blx", ["-Wl,--use-blx"]),
            ("pure-arm", []),
            ("thumb2-tag", []),
        ):
            if name == "pure-arm":
                source.write_text(
                    SOURCE.replace(".thumb_func\n", "").replace("\n.thumb\n", "\n.arm\n")
                )
            elif name == "thumb2-tag":
                source.write_text(SOURCE + "\n.eabi_attribute 9, 2\n")
            output = cls.folder / (name + ".elf")
            subprocess.run(
                [
                    compiler,
                    "-mcpu=arm926ej-s",
                    "-marm",
                    "-mfloat-abi=soft",
                    "-nostdlib",
                    "-Wl,--build-id=none,--emit-relocs,--target1-abs,--gc-sections",
                    *options,
                    "-Wl,-T," + str(ROOT / "sdk/app.ld"),
                    str(source),
                    "-o",
                    str(output),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
        cls.legacy_veneer = cls.folder / "legacy-veneer.elf"
        cls.direct_blx = cls.folder / "direct-blx.elf"
        cls.pure_arm = cls.folder / "pure-arm.elf"
        cls.thumb2_tag = cls.folder / "thumb2-tag.elf"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def symbol(self, name: str, path: Path | None = None) -> tuple[int, int, int]:
        with (path or self.legacy_veneer).open("rb") as stream:
            elf = ELFFile(stream)
            table = elf.get_section_by_name(".symtab")
            assert isinstance(table, SymbolTableSection)
            for index, symbol in enumerate(table.iter_symbols()):
                if symbol.name == name:
                    strings = elf.get_section(table["sh_link"])
                    return (
                        int(symbol["st_value"]),
                        int(table["sh_offset"]) + index * int(table["sh_entsize"]),
                        int(strings["sh_offset"]) + int(symbol["st_name"]),
                    )
        raise AssertionError(name)

    def modified(self, offset: int, data: bytes, path: Path | None = None) -> Path:
        payload = bytearray((path or self.legacy_veneer).read_bytes())
        payload[offset : offset + len(data)] = data
        target = self.folder / "mutated.elf"
        target.write_bytes(payload)
        return target

    def text_offset(self, address: int) -> int:
        with self.legacy_veneer.open("rb") as stream:
            section = ELFFile(stream).get_section_by_name(".text")
            assert section is not None
            return int(section["sh_offset"]) + address

    def test_explicit_profile_executes_both_directions_at_two_bases(self) -> None:
        for path in (self.legacy_veneer, self.direct_blx):
            with self.subTest(profile=path.name):
                image = read_arm_image(path, instruction_set="arm-thumb-v5tej")
                self.assertEqual(image["instruction_set"], "arm-thumb-v5tej")
                self.assertEqual(bool(image["veneer_relocations"]), path == self.legacy_veneer)
                for base in (0x1000000, 0x2340000):
                    self.assertEqual(execute(image, base), 18)

    def test_arm_default_stays_identical_and_packer_stays_opt_out(self) -> None:
        image = read_arm_image(self.pure_arm)
        mixed = read_arm_image(self.pure_arm, instruction_set="arm-thumb-v5tej")
        del mixed["instruction_set"]
        del mixed["veneer_relocations"]
        self.assertEqual(image, mixed)
        self.assertEqual(execute(image, 0x1000000), 18)
        with self.assertRaisesRegex(ArmImageError, "Thumb mapping"):
            pack_elf(self.legacy_veneer, self.folder / "never.axf", {})
        self.assertFalse((self.folder / "never.axf").exists())

    def test_unknown_relocation_and_broken_thumb_call_reject(self) -> None:
        with self.legacy_veneer.open("rb") as stream:
            elf = ELFFile(stream)
            section = elf.get_section_by_name(".rel.text")
            assert isinstance(section, RelocationSection)
            index, record = next(
                (i, r) for i, r in enumerate(section.iter_relocations()) if r["r_info_type"] == 10
            )
            info_offset = int(section["sh_offset"]) + index * int(section["sh_entsize"]) + 4
            new_info = (int(record["r_info"]) & ~255) | 30
            site = int(record["r_offset"])
        path = self.modified(info_offset, struct.pack("<I", new_info))
        with self.assertRaisesRegex(ArmImageError, "unsupported ARM relocation"):
            read_arm_image(path, instruction_set="arm-thumb-v5tej")
        path = self.modified(self.text_offset(site), b"\x00\x00")
        with self.assertRaisesRegex(ArmImageError, "Thumb call"):
            read_arm_image(path, instruction_set="arm-thumb-v5tej")

    def test_packer_requires_explicit_profile_and_roundtrips_veneer_sites(self) -> None:
        manifest = {
            "name": "MIXED_TEST",
            "app_id": 1,
            "app_version": 1,
            "capabilities": 0,
            "stack_bytes": 4096,
        }
        destination = self.folder / "explicit-mixed.axf"
        record = pack_elf(
            self.legacy_veneer, destination, manifest, instruction_set="arm-thumb-v5tej"
        )
        app = parse(destination.read_bytes())
        image = read_arm_image(self.legacy_veneer, instruction_set="arm-thumb-v5tej")
        self.assertEqual(app.payload, image["payload"])
        self.assertEqual(app.relocations, image["relocations"])
        self.assertEqual(record["veneer_literal_relocations"], image["veneer_relocations"])
        self.assertTrue(set(image["veneer_relocations"]).issubset(app.relocations))
        for base in (0x1000000, 0x2340000):
            packaged = {**image, "payload": app.payload, "relocations": app.relocations}
            self.assertEqual(execute(cast(ArmImage, packaged), base), 18)
        with self.assertRaisesRegex(ArmImageError, "unknown instruction-set"):
            pack_elf(
                self.legacy_veneer,
                self.folder / "unknown.axf",
                manifest,
                instruction_set="unreviewed",
            )
        self.assertFalse((self.folder / "unknown.axf").exists())

    def test_default_and_unknown_profiles_reject(self) -> None:
        with self.assertRaisesRegex(ArmImageError, "Thumb mapping"):
            read_arm_image(self.legacy_veneer)
        with self.assertRaisesRegex(ArmImageError, "unknown instruction-set"):
            read_arm_image(self.legacy_veneer, instruction_set="thumb2")

    def test_thumb2_attribute_rejects(self) -> None:
        with self.assertRaisesRegex(ArmImageError, "Thumb-1 attributes"):
            read_arm_image(self.thumb2_tag, instruction_set="arm-thumb-v5tej")

    def test_unknown_or_inconsistent_mapping_rejects(self) -> None:
        _, _, name_offset = self.symbol("$t")
        path = self.modified(name_offset, b"$x")
        with self.assertRaisesRegex(ArmImageError, "unknown mapping"):
            read_arm_image(path, instruction_set="arm-thumb-v5tej")
        value, symbol_offset, _ = self.symbol("thumb_target")
        path = self.modified(symbol_offset + 4, struct.pack("<I", value & ~1))
        with self.assertRaisesRegex(ArmImageError, "mapping mismatch"):
            read_arm_image(path, instruction_set="arm-thumb-v5tej")

    def test_unknown_veneer_and_missing_identity_reject(self) -> None:
        value, symbol_offset, name_offset = self.symbol("__thumb_target_from_arm")
        literal = self.text_offset(value)
        cases = (
            (literal, struct.pack("<I", 0xE59FC004)),
            (literal + 8, struct.pack("<I", 0xDEAD0001)),
            (symbol_offset + 8, struct.pack("<I", 16)),
            (name_offset, b"X"),
        )
        for offset, data in cases:
            with self.subTest(offset=offset, data=data):
                path = self.modified(offset, data)
                with self.assertRaises(ArmImageError):
                    read_arm_image(path, instruction_set="arm-thumb-v5tej")

    def test_thumb_to_arm_veneer_padding_and_target_reject(self) -> None:
        value, _, _ = self.symbol("__arm_target_from_thumb")
        offset = self.text_offset(value & ~1)
        for at, data in ((offset + 2, b"\x00\x00"), (offset + 4, struct.pack("<I", 0xEAFFFFFF))):
            path = self.modified(at, data)
            with self.assertRaises(ArmImageError):
                read_arm_image(path, instruction_set="arm-thumb-v5tej")


if __name__ == "__main__":
    unittest.main()
