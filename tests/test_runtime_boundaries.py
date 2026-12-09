"""An ARM adapter must link its own firmware return, not inherit a Thumb LR."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from integration.build_runtime import source_compiler_flags
from tests.test_arm_mixed import execute
from tools.arm_image import read_arm_image

ROOT = Path(__file__).resolve().parents[1]
FLAGS = ("-mcpu=arm926ej-s", "-marm", "-mfloat-abi=soft", "-Os", "-ffreestanding")


class RuntimeBoundaryCalls(unittest.TestCase):
    def test_native_migration_keeps_its_stock_adapters_opaque(self) -> None:
        flags = (*FLAGS, "-flto")
        for source in (
            "migration/src/native.c",
            "integration/runtime_session.c",
            "integration/io.c",
            "integration/stock_value.c",
            "integration/support.c",
            "storage/src/stock19148.c",
            "services/src/text19148.c",
        ):
            with self.subTest(portable=source):
                portable = source_compiler_flags(source, "arm-thumb-v5tej", flags, lto=True)
                self.assertIn("-mthumb", portable)
                self.assertNotIn("-marm", portable)
                self.assertNotIn("-fno-lto", portable)
        for source in (
            "integration/module.c",
            "integration/legacy.c",
            "services/src/stock19148.c",
            "storage/src/stock_space19148.c",
            "services/src/text19148_call.c",
        ):
            with self.subTest(source=source):
                adapter = source_compiler_flags(source, "arm-thumb-v5tej", flags, lto=True)
                self.assertIn("-marm", adapter)
                self.assertIn("-fno-lto", adapter)
                self.assertIn("-fno-optimize-sibling-calls", adapter)

    def test_default_flags_and_unknown_profiles(self) -> None:
        for source in ("integration/io.c", "runtime/src/shell.c", "runtime/src/call.S"):
            self.assertEqual(source_compiler_flags(source, "arm", FLAGS), list(FLAGS))
        with self.assertRaises(ValueError):
            source_compiler_flags("integration/io.c", "thumb2", FLAGS)

    def test_arm_adapter_links_firmware_return_after_a_thumb_caller(self) -> None:
        compiler = os.environ.get("ASPEX_ARM_CC") or shutil.which("arm-none-eabi-gcc")
        local = ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
        if compiler is None and local.is_file():
            compiler = str(local)
        if compiler is None:
            self.skipTest("ARM GCC is required for the adapter LR execution contract")
        with tempfile.TemporaryDirectory(prefix="aspex-runtime-boundary-") as temporary:
            folder = Path(temporary)
            source = folder / "entry.S"
            source.write_text(
                ".syntax unified\n.cpu arm926ej-s\n.arm\n"
                '.section .text.entry,"ax",%progbits\n'
                ".global ax_runtime_dispatch\n.type ax_runtime_dispatch,%function\n"
                "ax_runtime_dispatch:\n push {r4,lr}\n bl portable\n pop {r4,pc}\n"
                ".size ax_runtime_dispatch,.-ax_runtime_dispatch\n"
                '.section .text.stock,"ax",%progbits\n.thumb\n.thumb_func\n'
                ".global firmware_probe\n.type firmware_probe,%function\n"
                "firmware_probe:\n mov r0,lr\n movs r1,#1\n ands r0,r1\n"
                " adds r0,#18\n bx lr\n.size firmware_probe,.-firmware_probe\n"
            )
            boundary = folder / "boundary.c"
            boundary.write_text(
                "extern unsigned firmware_probe(void);\nunsigned boundary(void) { return firmware_probe(); }\n"
            )
            portable = folder / "portable.c"
            portable.write_text(
                "extern unsigned boundary(void);\n"
                "unsigned portable(void) {\n"
                " unsigned (*volatile stock_callback)(void) = boundary;\n"
                " return stock_callback();\n}\n"
            )
            common = [
                *FLAGS,
                "-nostdlib",
                "-Wl,--emit-relocs,--build-id=none,--gc-sections",
                "-Wl,-T," + str(ROOT / "integration/module.ld"),
            ]
            for preserve, lto in ((False, False), (True, False), (True, True)):
                compile_flags = (*FLAGS, *(["-flto"] if lto else []))
                flags = source_compiler_flags(
                    "integration/module.c", "arm-thumb-v5tej", compile_flags, lto=lto
                )
                if not preserve:
                    flags.remove("-fno-optimize-sibling-calls")
                for path, options in (
                    (boundary, flags),
                    (
                        portable,
                        source_compiler_flags(
                            "migration/src/native.c", "arm-thumb-v5tej", compile_flags, lto=lto
                        ),
                    ),
                ):
                    subprocess.run(
                        [compiler, *options, "-c", str(path), "-o", str(path.with_suffix(".o"))],
                        check=True,
                        capture_output=True,
                    )
                elf = folder / ("lto.elf" if lto else "linked.elf" if preserve else "inherited.elf")
                subprocess.run(
                    [
                        compiler,
                        *common,
                        *(["-flto"] if lto else []),
                        str(source),
                        str(boundary.with_suffix(".o")),
                        str(portable.with_suffix(".o")),
                        "-o",
                        str(elf),
                    ],
                    check=True,
                    capture_output=True,
                )
                image = read_arm_image(
                    elf, entry_symbol="ax_runtime_dispatch", instruction_set="arm-thumb-v5tej"
                )
                for base in (0x100000, 0x680000):
                    with self.subTest(linked_return=preserve, lto=lto, base=base):
                        # 18 = original function received ARM LR; 19 = inherited
                        # Thumb LR. Both return successfully through both states.
                        self.assertEqual(execute(image, base), 18 if preserve else 19)


if __name__ == "__main__":
    unittest.main()
