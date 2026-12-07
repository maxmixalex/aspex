"""Opt-in AXRT interworking keeps the ARM entry and executes relocated bytes."""

from __future__ import annotations

import os
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from tests.test_arm_mixed import SOURCE, execute
from tools.arm_image import ArmImageError, read_arm_image
from tools.axrt import pack, parse

ROOT = Path(__file__).resolve().parents[1]


class RuntimeMixedImage(unittest.TestCase):
    temporary: ClassVar[tempfile.TemporaryDirectory[str]]
    folder: ClassVar[Path]
    elf: ClassVar[Path]

    @classmethod
    def setUpClass(cls) -> None:
        compiler = os.environ.get("ASPEX_ARM_CC") or shutil.which("arm-none-eabi-gcc")
        local = ROOT / "toolchain/sysroot/usr/bin/arm-none-eabi-gcc"
        if compiler is None and local.is_file():
            compiler = str(local)
        if compiler is None:
            raise unittest.SkipTest("ARM GCC is required for the AXRT execution contract")
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-runtime-mixed-")
        cls.folder = Path(cls.temporary.name)
        source = cls.folder / "runtime.S"
        source.write_text(SOURCE.replace("axf_app_entry", "ax_runtime_dispatch"))
        cls.elf = cls.folder / "runtime.elf"
        subprocess.run(
            [
                compiler,
                "-mcpu=arm926ej-s",
                "-marm",
                "-mfloat-abi=soft",
                "-nostdlib",
                "-Wl,--build-id=none,--emit-relocs,--gc-sections",
                "-Wl,-T," + str(ROOT / "integration/module.ld"),
                str(source),
                "-o",
                str(cls.elf),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def test_default_profile_rejects_mixed_code_without_writing_a_package(self) -> None:
        output = self.folder / "default.axrt"
        with self.assertRaises(ArmImageError):
            pack(self.elf, output, 0x30107)
        self.assertFalse(output.exists())

    def test_opt_in_container_executes_arm_thumb_callbacks_at_two_bases(self) -> None:
        output = self.folder / "mixed.axrt"
        report = pack(self.elf, output, 0x30107, instruction_set="arm-thumb-v5tej")
        raw = output.read_bytes()
        self.assertEqual(parse(raw), report)
        self.assertEqual(report["entry_offset"] % 4, 0)
        image = read_arm_image(
            self.elf, entry_symbol="ax_runtime_dispatch", instruction_set="arm-thumb-v5tej"
        )
        # Execute the container payload and relocation table, not only its ELF.
        image["payload"] = raw[64 : 64 + report["image_bytes"]]
        image["bss"] = report["bss_bytes"]
        image["entry"] = report["entry_offset"]
        image["relocations"] = struct.unpack_from(
            f"<{report['reloc_count']}I", raw, 64 + report["image_bytes"]
        )
        for base in (0x100000, 0x680000):
            with self.subTest(base=base):
                self.assertEqual(execute(image, base), 18)


if __name__ == "__main__":
    unittest.main()
