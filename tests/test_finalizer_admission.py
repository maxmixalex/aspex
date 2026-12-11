"""Exercise the real bounded resident verifier; fixture bytes grant no deployment."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_catalog_control import ROOT


def compile_command(output: Path) -> list[str]:
    return [
        "cc",
        "-std=c11",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-g",
        "-fsanitize=address,undefined",
        "-fno-omit-frame-pointer",
        "-no-pie",
        "-Ifinalizer/include",
        "-Ifinalizer/tests",
        "-Imigration/include",
        "-Ibootstrap/include",
        "-Iruntime/src",
        "-Iruntime/include",
        "-Isdk/include",
        "-Iservices/include",
        "finalizer/tests/finalizer_admission_test.c",
        "finalizer/tests/finalizer_admission_fixture.c",
        "finalizer/transaction/finalizer_admission.c",
        "migration/src/removal_codec.c",
        "bootstrap/src/sha256.c",
        "-o",
        str(output),
    ]


class FinalizerAdmission(unittest.TestCase):
    def test_native_immutable_evidence_and_bss_boundary(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-finalizer-admission-") as directory:
            output = Path(directory) / "admission"
            result = subprocess.run(
                compile_command(output),
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run(
                [str(output)],
                capture_output=True,
                text=True,
                check=False,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("binds actual immutable evidence", result.stdout)


class FinalizerAdmissionArm(unittest.TestCase):
    def test_actual_arm_resident_witness_and_negative_boundaries(self) -> None:
        import shutil
        from collections.abc import Callable
        from typing import cast

        from elftools.elf.elffile import ELFFile
        from elftools.elf.sections import SymbolTableSection
        from unicorn import UC_ARCH_ARM, UC_HOOK_BLOCK, UC_MODE_ARM
        from unicorn.arm_const import (
            UC_ARM_REG_CPSR,
            UC_ARM_REG_LR,
            UC_ARM_REG_R0,
            UC_ARM_REG_SP,
            UC_CPU_ARM_926,
        )
        from unicorn.unicorn import Uc

        from tests.test_archive_binding_arm import ArmEngine

        compiler = os.environ.get("ASPEX_ARM_CC") or shutil.which("arm-none-eabi-gcc")
        if not compiler:
            self.skipTest("Pinned ARM compiler unavailable")
        with tempfile.TemporaryDirectory(prefix="aspex-admission-arm-") as directory:
            output = Path(directory) / "witness.elf"
            command = [
                compiler,
                "-mcpu=arm926ej-s",
                "-marm",
                "-Os",
                "-ffreestanding",
                "-fno-builtin",
                "-fno-pic",
                "-fno-pie",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-DASPEX_ADMISSION_ARM_TEST=1",
                "-DASPEX_STOCK_REVISION=17818",
                "-Ifinalizer/include",
                "-Ifinalizer/tests",
                "-Imigration/include",
                "-Ibootstrap/include",
                "-Iruntime/src",
                "-Iruntime/include",
                "-Iservices/include",
                "finalizer/tests/finalizer_admission_test.c",
                "finalizer/tests/finalizer_admission_fixture.c",
                "finalizer/transaction/finalizer_admission.c",
                "migration/src/removal_codec.c",
                "bootstrap/src/sha256.c",
                "integration/support.c",
                "-nostdlib",
                "-Wl,-Ttext=0x30000,-e,ax_finalizer_witness_test,--build-id=none",
                "-o",
                str(output),
            ]
            compiled = subprocess.run(
                command, cwd=ROOT, text=True, capture_output=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            create = cast(Callable[[int, int], ArmEngine], Uc)
            uc = create(UC_ARCH_ARM, UC_MODE_ARM)
            uc.ctl_set_cpu_model(UC_CPU_ARM_926)
            uc.mem_map(0x20000, 0x40000)
            # Only the original private 16-KiB stack is mapped.
            uc.mem_map(0x70000, 0x4000)
            symbols: dict[str, int] = {}
            with output.open("rb") as stream:
                elf = ELFFile(stream)
                for segment in elf.iter_segments():
                    if segment["p_type"] == "PT_LOAD":
                        address, size = int(segment["p_vaddr"]), int(segment["p_memsz"])
                        self.assertTrue(0x20000 <= address < address + size <= 0x60000)
                        uc.mem_write(address, segment.data())
                for section in elf.iter_sections():
                    if isinstance(section, SymbolTableSection):
                        for symbol in section.iter_symbols():
                            symbols[symbol.name] = int(symbol["st_value"])
            returned = False

            def observe(engine: ArmEngine, address: int, size: int, user: object) -> None:
                nonlocal returned
                del size, user
                if address == 0x2F000:
                    returned = True
                    engine.emu_stop()

            uc.hook_add(UC_HOOK_BLOCK, observe)
            uc.reg_write(UC_ARM_REG_CPSR, 0x13)
            uc.reg_write(UC_ARM_REG_SP, 0x74000)
            uc.reg_write(UC_ARM_REG_LR, 0x2F000)
            uc.emu_start(symbols["ax_finalizer_witness_test"], 0x2F004, count=20000000)
            self.assertTrue(returned)
            self.assertEqual(uc.reg_read(UC_ARM_REG_R0), 0, "C witness fixture failure line")
            self.assertEqual(uc.reg_read(UC_ARM_REG_SP), 0x74000)

    def test_actual_arm_loader_hole_copy_and_original_reserve(self) -> None:
        import json
        import shutil
        import struct
        from collections.abc import Callable
        from typing import cast

        from elftools.elf.elffile import ELFFile
        from elftools.elf.sections import SymbolTableSection
        from unicorn import UC_ARCH_ARM, UC_HOOK_BLOCK, UC_MODE_ARM
        from unicorn.arm_const import (
            UC_ARM_REG_CPSR,
            UC_ARM_REG_LR,
            UC_ARM_REG_PC,
            UC_ARM_REG_R0,
            UC_ARM_REG_R1,
            UC_ARM_REG_R2,
            UC_ARM_REG_R3,
            UC_ARM_REG_SP,
            UC_CPU_ARM_926,
        )
        from unicorn.unicorn import Uc

        from tests.test_archive_binding_arm import ArmEngine

        compiler = os.environ.get("ASPEX_ARM_CC") or shutil.which("arm-none-eabi-gcc")
        if not compiler:
            self.skipTest("Pinned ARM compiler unavailable")
        code_offset, image_bytes, bss_bytes, owner = 1024, 16, 64, 0x41000
        hole = code_offset + 64
        package = bytearray(i % 251 for i in range(hole + image_bytes + 8 + 32))
        struct.pack_into("<4I", package, hole, 0xE12FFF1E, 13, 76, 0x12345678)
        struct.pack_into("<2I", package, hole + image_bytes, 4, 8)
        stored = bytes(package[:hole] + package[hole + image_bytes :])
        live = image_bytes + bss_bytes
        total = live + ((len(stored) + 7) & ~7)
        required = (total + 16 + 4095) // 4096
        with tempfile.TemporaryDirectory(prefix="aspex-loader-arm-") as directory:
            temp = Path(directory)
            (temp / "package.bin").write_bytes(package)
            (temp / "finalizer_package.h").write_text(
                "#define AX_FINALIZER_INITIALIZED_DATA_BYTES 0u\n"
                "#define AX_FINALIZER_IMAGE_BYTES 16u\n"
                "#define AX_FINALIZER_BSS_BYTES 64u\n"
                "#define AX_FINALIZER_RELOCATIONS 2u\n"
                "extern const uint32_t ax_finalizer_dimensions[2];\n"
                "#define AX_FINALIZER_PACKAGE_BYTES ax_finalizer_dimensions[0]\n"
                "#define AX_FINALIZER_CODE_OFFSET ax_finalizer_dimensions[1]\n"
            )
            stubs = {
                "UNLOCKED_PAGE_COUNT": 0x2F100,
                "ALLOCATE_STATUS": 0x2F104,
                "ALLOCATION_GUARD": 0x2F108,
                "DCACHE_CLEAN_DRAIN": 0x2F10C,
                "ICACHE_INVALIDATE": 0x2F110,
            }
            (temp / "stock_profile.h").write_text(
                "/* Original ABI substitutes only; not firmware execution. */\n"
                "#define AX_STOCK(name) AX_TEST_##name\n"
                "#define AX_TEST_ORIGINAL_HEAP_RESERVE_PAGES 5u\n"
                "#define AX_TEST_OCRAM_PHYSICAL_PAGES 75u\n"
                + "".join(f"#define AX_TEST_{name} {address}u\n" for name, address in stubs.items())
            )
            embedded = temp / "embedded.S"
            embedded.write_text(
                '.section .rodata,"a",%progbits\n.balign 8\n'
                ".global ax_finalizer_dimensions\nax_finalizer_dimensions:\n"
                f".long {len(package)}, {code_offset}\n"
                ".global ax_finalizer_package\nax_finalizer_package:\n.incbin "
                + json.dumps(str(temp / "package.bin"))
                + '\n.section .note.GNU-stack,"",%progbits\n'
            )
            image = temp / "loader.elf"
            command = [
                compiler,
                "-mcpu=arm926ej-s",
                "-marm",
                "-Os",
                "-ffreestanding",
                "-fno-builtin",
                "-fno-pic",
                "-fno-pie",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-DASPEX_FINALIZER_PARAMETERIZED_LOADER=1",
                f"-I{temp}",
                "-Ifinalizer/include",
                "-Imigration/include",
                "finalizer/transaction/finalizer_boot.c",
                str(embedded),
                "-nostdlib",
                "-Wl,-Ttext=0x30000,-e,ax_finalizer_load,--build-id=none",
                "-o",
                str(image),
            ]
            header = temp / "finalizer_package.h"
            immutable_header = header.read_text()
            header.write_text(
                immutable_header.replace("INITIALIZED_DATA_BYTES 0u", "INITIALIZED_DATA_BYTES 4u")
            )
            refused = subprocess.run(command, cwd=ROOT, text=True, capture_output=True, check=False)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn("Resident witness requires an immutable image", refused.stderr)
            header.write_text(immutable_header)
            compiled = subprocess.run(
                command, cwd=ROOT, text=True, capture_output=True, check=False
            )
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            symbols: dict[str, int] = {}
            segments: list[tuple[int, bytes]] = []
            with image.open("rb") as stream:
                elf = ELFFile(stream)
                for section in elf.iter_sections():
                    if isinstance(section, SymbolTableSection):
                        for symbol in section.iter_symbols():
                            symbols[symbol.name] = int(symbol["st_value"])
                for segment in elf.iter_segments():
                    if segment["p_type"] == "PT_LOAD":
                        segments.append((int(segment["p_vaddr"]), segment.data()))
            cases = (
                "success",
                "fs",
                "dimensions",
                "reserve-before",
                "alloc",
                "guard",
                "reserve-after",
                "relocation-order",
                "relocation-target",
            )
            expected_status = (77, -1, -9, -7, -3, -4, -8, -5, -6)
            for fault, expected in zip(cases, expected_status, strict=True):
                with self.subTest(fault=fault):
                    create = cast(Callable[[int, int], ArmEngine], Uc)
                    uc = create(UC_ARCH_ARM, UC_MODE_ARM)
                    uc.ctl_set_cpu_model(UC_CPU_ARM_926)
                    uc.mem_map(0x20000, 0x40000)
                    uc.mem_map(0x70000, 0x4000)
                    for address, data in segments:
                        uc.mem_write(address, data)
                    if fault == "dimensions":
                        uc.mem_write(symbols["ax_finalizer_dimensions"], bytes(8))
                    if fault == "relocation-order":
                        uc.mem_write(
                            symbols["ax_finalizer_package"] + hole + image_bytes + 4,
                            struct.pack("<I", 4),
                        )
                    if fault == "relocation-target":
                        uc.mem_write(
                            symbols["ax_finalizer_package"] + hole + 4, struct.pack("<I", live)
                        )
                    page_calls = allocated = entered = 0
                    finished = loaded = False

                    def observe(
                        engine: ArmEngine, address: int, size: int, user: object, fault: str = fault
                    ) -> None:
                        nonlocal page_calls, allocated, entered, finished, loaded
                        del size, user
                        if address == 0x2F000:
                            finished = True
                            engine.emu_stop()
                            return
                        result = 0
                        if address == stubs["UNLOCKED_PAGE_COUNT"]:
                            page_calls += 1
                            result = (
                                (required + 6 if fault == "reserve-before" else 69)
                                if page_calls == 1
                                else (6 if fault == "reserve-after" else 68)
                            )
                        elif address == stubs["ALLOCATE_STATUS"]:
                            allocated += 1
                            self.assertEqual(engine.reg_read(UC_ARM_REG_R1), total)
                            self.assertEqual(engine.reg_read(UC_ARM_REG_R2), 1)
                            self.assertEqual(engine.reg_read(UC_ARM_REG_R3), 2)
                            engine.mem_write(
                                engine.reg_read(UC_ARM_REG_R0), struct.pack("<I", owner)
                            )
                            result = int(fault == "alloc")
                        elif address == stubs["ALLOCATION_GUARD"]:
                            self.assertEqual(engine.reg_read(UC_ARM_REG_R0), owner)
                            self.assertEqual(engine.reg_read(UC_ARM_REG_R1), total)
                            result = int(fault == "guard")
                        elif address == symbols["ax_finalizer_loaded"]:
                            loaded = True
                            self.assertEqual(
                                [
                                    engine.reg_read(reg)
                                    for reg in (
                                        UC_ARM_REG_R0,
                                        UC_ARM_REG_R1,
                                        UC_ARM_REG_R2,
                                        UC_ARM_REG_R3,
                                    )
                                ],
                                [owner, total, owner + live, len(package)],
                            )
                            self.assertEqual(
                                bytes(engine.mem_read(owner + live, len(stored))), stored
                            )
                            relocated = bytearray(package[hole : hole + image_bytes])
                            for site in (4, 8):
                                value = struct.unpack_from("<I", relocated, site)[0]
                                struct.pack_into("<I", relocated, site, value + owner)
                            self.assertEqual(bytes(engine.mem_read(owner, image_bytes)), relocated)
                            self.assertEqual(
                                bytes(engine.mem_read(owner + image_bytes, bss_bytes)),
                                bytes(bss_bytes),
                            )
                            return
                        elif address == owner:
                            entered += 1
                            descriptor = struct.unpack(
                                "<6I", bytes(engine.mem_read(engine.reg_read(UC_ARM_REG_R0), 24))
                            )
                            self.assertEqual(
                                descriptor,
                                (owner + live, len(package), owner, live, image_bytes, len(stored)),
                            )
                            result = 77
                        elif address not in stubs.values():
                            return
                        engine.reg_write(UC_ARM_REG_R0, result)
                        engine.reg_write(UC_ARM_REG_PC, engine.reg_read(UC_ARM_REG_LR))

                    uc.hook_add(UC_HOOK_BLOCK, observe)
                    uc.reg_write(UC_ARM_REG_CPSR, 0x13)
                    uc.reg_write(UC_ARM_REG_SP, 0x74000)
                    uc.reg_write(UC_ARM_REG_LR, 0x2F000)
                    uc.reg_write(UC_ARM_REG_R0, int(fault == "fs"))
                    uc.reg_write(UC_ARM_REG_R1, 0x74000)
                    uc.emu_start(symbols["ax_finalizer_load"], 0x2F004, count=200000)
                    self.assertTrue(finished)
                    status = uc.reg_read(UC_ARM_REG_R0)
                    self.assertEqual(
                        status if status < 0x80000000 else status - 0x100000000, expected
                    )
                    self.assertEqual(
                        allocated, int(fault not in ("fs", "dimensions", "reserve-before"))
                    )
                    self.assertEqual(entered, int(fault == "success"))
                    self.assertEqual(loaded, fault == "success")
                    self.assertEqual(uc.reg_read(UC_ARM_REG_SP), 0x74000)
                    self.assertEqual(
                        bytes(uc.mem_read(symbols["ax_finalizer_package"], hole)),
                        bytes(package[:hole]),
                    )


if __name__ == "__main__":
    unittest.main()
