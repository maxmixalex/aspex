"""Original App distribution format and real AXF transaction failure contracts."""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from aspex_manager.app_transfer import NativeWorkspace, prepare_restore
from aspex_manager.protocol import ProtocolError
from catalog.tools.hpapp import package, wire_message
from runtime.tools.axf import (
    ABI,
    ARCH,
    CORE,
    HEADER,
    MAGIC,
    PLATFORM,
    checksum,
    encode_metadata,
)
from tests.test_app_transfer import native_message, workspace_tlv
from tests.test_catalog_control import ROOT, compile_command


def executable(version: int = 0x10000, *, code: int = 0xE12FFF1E, name: str = "Example") -> bytes:
    metadata = encode_metadata({"name": name, "description": "Independent GUI application"})
    header = HEADER.pack(
        MAGIC,
        2,
        128,
        ARCH,
        ABI,
        PLATFORM,
        CORE,
        9,
        version,
        0,
        4,
        4,
        0,
        0,
        0,
        0,
        0,
        128,
        0,
        136,
        1,
        0,
        b"Example".ljust(32, b"\0"),
        struct.pack("<II", len(metadata), 1),
    )
    blob = bytearray(header + metadata + struct.pack("<I", code))
    struct.pack_into("<I", blob, 84, checksum(blob))
    return bytes(blob)


class AppDistributionTests(unittest.TestCase):
    def test_default_workspace_name_has_original_limits_without_changing_metadata(self) -> None:
        for title, expected in (
            ("A" * 40, "A" * 31),
            ("😀" * 16, "😀" * 15),
            ("&../title:", "A.._title_"),
        ):
            with self.subTest(title=title):
                axf = executable(name=title)
                distribution = package(axf)
                self.assertEqual(distribution.item.name, expected)
                self.assertEqual(distribution.embedded_axf, axf)

    def test_cli_emits_complete_axapp_or_explicit_typed_hpapp(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-app-package-") as temporary:
            directory = Path(temporary)
            axf = directory / "example.axf"
            axf.write_bytes(executable())
            complete, typed = directory / "Example.axapp", directory / "Example.hpapp"
            for destination in (complete, typed):
                subprocess.run(
                    [
                        sys.executable,
                        str(ROOT / "catalog/tools/hpapp.py"),
                        str(axf),
                        "--output",
                        str(destination),
                        "--name",
                        "My workspace",
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
            workspace = NativeWorkspace.parse(complete.read_bytes())
            self.assertEqual(workspace.item.name, "My workspace")
            self.assertEqual(workspace.embedded_axf, axf.read_bytes())
            self.assertEqual(workspace.sections.body, typed.read_bytes())
            with self.assertRaisesRegex(ValueError, "NUL"):
                package(executable(), program="LOCAL\0TRUNCATED")

    def test_independent_axf_is_preserved_inside_original_typed_app_and_f7(self) -> None:
        axf = executable()
        result = package(axf, name="Hello World")
        self.assertEqual(result.embedded_axf, axf)
        self.assertEqual(result.item.name, "Hello World")
        self.assertEqual(result.app_id, 9)
        self.assertEqual(result.entry_kind, 1)
        self.assertEqual(
            NativeWorkspace.parse(
                wire_message(
                    result.item.name,
                    result.sections.body,
                    result.sections.note,
                    result.sections.program,
                )
            ),
            result,
        )
        plan = prepare_restore(
            result.item.message, name="Imported", existing_names=(), available_app_ids=()
        )
        self.assertEqual(plan.target.embedded_axf, axf)
        self.assertEqual(plan.target.sections, result.sections)

    def test_initial_workspace_keeps_name_settings_note_program_and_private_data(self) -> None:
        source = NativeWorkspace.parse(native_message(workspace_tlv(b"count", b"42")))
        result = package(executable(0x10001), workspace=source)
        self.assertEqual(result.item.name, source.item.name)
        self.assertEqual(result.sections.note, source.sections.note)
        self.assertEqual(result.sections.program, source.sections.program)
        self.assertEqual(result.sections.body[8:24], source.sections.body[8:24])
        self.assertEqual(result.workspace_blobs, source.workspace_blobs)
        self.assertEqual(result.app_version, 0x10001)
        changed = bytearray(source.item.message)
        struct.pack_into("<I", changed, 10 + changed[7] + 4 + 28 + 12, 17)
        with self.assertRaisesRegex(ValueError, "different application ID"):
            package(executable(), workspace=NativeWorkspace.parse(bytes(changed)))

    def test_crc_identity_metadata_duplicates_and_truncation_fail_before_transport(self) -> None:
        result = package(executable())
        for count in range(len(result.item.message)):
            with self.subTest(count=count), self.assertRaises((ValueError, ProtocolError)):
                NativeWorkspace.parse(result.item.message[:count])
        changed = bytearray(result.sections.body)
        changed[-1] ^= 1
        with self.assertRaises(ValueError):
            NativeWorkspace.parse(wire_message(result.item.name, bytes(changed)))
        changed = bytearray(result.sections.body)
        changed[28 + 32 + 8] ^= 1
        with self.assertRaisesRegex(ProtocolError, "metadata differs"):
            NativeWorkspace.parse(wire_message(result.item.name, bytes(changed)))
        changed = bytearray(result.sections.body)
        struct.pack_into("<I", changed, 28 + 12, 100)
        with self.assertRaisesRegex(ProtocolError, "identity"):
            NativeWorkspace.parse(wire_message(result.item.name, bytes(changed)))
        marker = struct.pack("<HHI", 0xA502, 0, len(executable()))
        capsule = marker + executable() + bytes(-len(executable()) % 4)
        changed = bytearray(result.sections.body + capsule)
        for offset in (24, 28 + 8, 28 + 28):
            struct.pack_into(
                "<I", changed, offset, struct.unpack_from("<I", changed, offset)[0] + len(capsule)
            )
        with self.assertRaisesRegex(ProtocolError, "Duplicate"):
            NativeWorkspace.parse(wire_message(result.item.name, bytes(changed)))

    def test_real_loader_journal_and_export_with_faulting_catalog_boundaries(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aspex-distribution-") as temporary:
            directory = Path(temporary)
            binary = directory / "distribution"
            sources = [
                "runtime/src/loader.c",
                "runtime/src/manager.c",
                "catalog/src/distribution.c",
                "catalog/tests/distribution.c",
            ]
            command = compile_command(sources, (), binary)
            command[1:1] = ["-I", str(ROOT / "runtime/src")]
            subprocess.run(command, check=True, capture_output=True, text=True)
            first, update = directory / "first.axf", directory / "update.axf"
            first.write_bytes(executable())
            update.write_bytes(executable(0x10001))
            exported = directory / "export.f7"
            checked = subprocess.run(
                [str(binary), str(first), str(update), str(exported)],
                check=False,
                capture_output=True,
                text=True,
                env=dict(os.environ, ASAN_OPTIONS="detect_leaks=0"),
            )
            self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
            result = NativeWorkspace.parse(exported.read_bytes())
            self.assertEqual(result.embedded_axf, update.read_bytes())
            self.assertEqual(result.sections.note.decode("utf-16le"), "Note")
            self.assertEqual(result.sections.program.decode("utf-16le"), "PROGRAM")


if __name__ == "__main__":
    unittest.main()
