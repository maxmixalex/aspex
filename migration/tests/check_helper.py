"""Production standalone ARM helper boundaries; not original-OS acceptance."""

from __future__ import annotations

import argparse
import struct
import subprocess
import unittest
import zlib
from pathlib import Path
from typing import ClassVar

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR,
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_SP,
)

from aspex_manager.protocol import AppSections
from catalog.tests.check_alias_sync import REGS, create_arm_machine
from migration.build_helper import ROOT, compile_command
from migration.plan import make_plan
from migration.receipt import verify_transformed_inventory
from migration.snapshot import FileRecord
from migration.typed import migrate_app
from tests.test_app_transfer import native_message, workspace_tlv
from tests.test_migration import command, integer, profile, settings
from tests.test_migration_platform import original_stock_app, platform_app
from tools.arm_image import read_arm_image
from tools.json_data import int_value

CODE, OUTPUT, STACK, RETURN = 0x1000000, 0x2000000, 0x300FFF0, 0x4000000
API, CALL, RESULT, CONTEXT = OUTPUT + 0x8000, OUTPUT + 0x8100, OUTPUT + 0x8200, OUTPUT + 0x8300
SURFACE, LINE, REDRAW, KEY = 0x500100, 0x500104, 0x500108, 0x50010C
SINK_BEGIN, SINK_EMIT, SINK_FINISH, SINK_TRANSFER = 0x500110, 0x500114, 0x500118, 0x50011C


def words(*values: int) -> bytes:
    return struct.pack("<" + "I" * len(values), *(value & 0xFFFFFFFF for value in values))


class OriginalFiles:
    def __init__(self, payload: bytes, symbols: dict[str, int]) -> None:
        self.symbols = symbols
        self.uc = create_arm_machine(UC_ARCH_ARM, UC_MODE_ARM)
        for address, size in (
            (0, 0x600000),
            (CODE, 0x100000),
            (OUTPUT, 0x10000),
            (0x3000000, 0x10000),
            (RETURN, 0x1000),
        ):
            self.uc.mem_map(address, size)
        self.uc.mem_write(CODE, payload)
        self.files: dict[str, bytes] = {}
        self.attributes: dict[str, int] = {}
        self.handles: dict[int, tuple[str, int]] = {}
        self.events: list[tuple[str, object]] = []
        self.frames: list[bytes] = []
        self.native_frames: list[bytes] = []
        self.sink_begin_error = 0
        self.sink_emit_failure: int | None = None
        self.sink_finish_error = 0
        self.directory_index = 0
        self.read_limit = 4096
        self.read_fail_at: int | None = None
        self.write_limit = 4096
        self.write_fail_at: int | None = None
        self.unlink_status = 0
        self.reopen_error = 0xF030500C
        self.keys: list[int] = []
        self.stopped = False
        self.uc.hook_add(UC_HOOK_CODE, self.hook)
        table = []
        for byte in range(256):
            crc = byte
            for _ in range(8):
                crc = (crc >> 1) ^ (0xEDB88320 if crc & 1 else 0)
            table.append(crc)
        self.uc.mem_write(symbols["crc_table"], words(*table))

    def directory_entry(self, address: int) -> None:
        name = list(self.files)[self.directory_index]
        alias = name.encode("ascii")[:14] + b"\0"
        data = words(
            self.attributes.get(name, 0x20), len(self.files[name]), 0, self.directory_index + 1
        )
        self.uc.mem_write(address, data + alias.ljust(16, b"\0") + bytes(8))

    def name(self, at: int) -> str:
        data = bytearray()
        while unit := bytes(self.uc.mem_read(at, 2)):
            if unit == b"\0\0":
                break
            data.extend(unit)
            at += 2
        return data.decode("utf-16le", "surrogatepass")

    def hook(self, uc: object, address: int, size: int, user: object) -> None:
        del uc, size, user
        if address == RETURN:
            self.stopped = True
            self.uc.emu_stop()
            return
        if address == self.symbols["ax_uninstall_chunk"]:
            at = self.uc.reg_read(UC_ARM_REG_R0)
            count = struct.unpack("<I", self.uc.mem_read(at + 20, 4))[0]
            self.frames.append(bytes(self.uc.mem_read(at, 560 + count)))
        if CODE <= address < CODE + 0x100000:
            return
        a, b, c, _ = [self.uc.reg_read(register) for register in REGS]
        result = 0
        if address == SURFACE:
            result = OUTPUT + 0x9000
            self.events.append(("display.borrow", result))
        elif address == REDRAW:
            self.events.append(("display.redraw", a))
        elif address == LINE:
            pass
        elif address == KEY:
            if not self.keys:
                raise AssertionError("The helper did not return after the supplied ordinary keys")
            result = self.keys.pop(0)
            self.events.append(("key", result))
        elif address == SINK_BEGIN:
            self.events.append(("archive.begin", 0))
            self.uc.mem_write(b, words(OUTPUT + 0x8600))
            result = self.sink_begin_error
        elif address == SINK_EMIT:
            count = struct.unpack("<I", self.uc.mem_read(b + 20, 4))[0]
            frame = bytes(self.uc.mem_read(b, 560 + count))
            self.native_frames.append(frame)
            sequence = struct.unpack_from("<I", frame, 36)[0]
            self.events.append(("archive.emit", sequence))
            result = -18 if sequence == self.sink_emit_failure else 0
        elif address == SINK_FINISH:
            self.events.append(("archive.finish", b))
            assert not self.handles
            result = self.sink_finish_error or b
        elif address == SINK_TRANSFER:
            self.events.append(("archive.transfer", 0))
            assert not self.handles
        elif address == 0x3B0D58:
            self.directory_index = 0
            self.directory_entry(a)
            result = 90
        elif address == 0x3B0BA8:
            self.directory_index += 1
            if self.directory_index == len(self.files):
                result = 0xF030501F
            else:
                self.directory_entry(b)
        elif address == 0x3B0728:
            self.uc.mem_write(c, list(self.files)[b].encode("utf-16le") + b"\0\0")
        elif address == 0x29000:
            name, at = self.handles[a]
            if self.read_fail_at is not None and at >= self.read_fail_at:
                result = -7
            else:
                data = self.files[name][at : at + min(c, self.read_limit)]
                if data:
                    self.uc.mem_write(b, data)
                result = len(data)
                self.handles[a] = name, at + result
            self.events.append(("read", c))
        elif address == 0x1089D4:
            result = len(self.files[self.handles[a][0]])
        elif address == 0x3B0944:
            name = self.name(a)
            self.events.append(("open", name))
            if bytes(self.uc.mem_read(b, 2)) == b"w\0":
                self.files[name] = b""
                result = 1
                self.handles[result] = name, 0
                self.events.append(("truncate", name))
            elif name not in self.files:
                result = self.reopen_error
            else:
                result = 1
                self.handles[result] = name, 0
        elif address == 0x28F76:
            name, at = self.handles[a]
            if self.write_fail_at is not None and at >= self.write_fail_at:
                result = -7
            else:
                count = min(c, self.write_limit)
                data = bytes(self.uc.mem_read(b, count))
                self.files[name] = self.files[name][:at] + data + self.files[name][at + count :]
                result = len(data)
                self.handles[a] = name, at + result
            self.events.append(("write", name))
        elif address == 0x28F58:
            if a != 90:
                del self.handles[a]
            self.events.append(("close", a))
        elif address == 0x3B0828:
            name = self.name(a)
            self.events.append(("unlink", name))
            result = self.unlink_status
            if not result:
                del self.files[name]
        else:
            raise AssertionError(f"Unexpected original boundary {address:#x}")
        self.uc.reg_write(UC_ARM_REG_R0, result & 0xFFFFFFFF)
        self.uc.reg_write(UC_ARM_REG_PC, self.uc.reg_read(UC_ARM_REG_LR))

    def invoke(self, name: str, *arguments: int) -> int:
        self.uc.reg_write(UC_ARM_REG_CPSR, 0x13)
        for register, value in zip(REGS, (*arguments, 0, 0, 0, 0), strict=False):
            self.uc.reg_write(register, value)
        self.uc.reg_write(UC_ARM_REG_SP, STACK)
        self.uc.reg_write(UC_ARM_REG_LR, RETURN)
        self.stopped = False
        self.uc.emu_start(self.symbols[name], 0, count=30000000)
        assert self.stopped
        value = self.uc.reg_read(UC_ARM_REG_R0)
        return value - 0x100000000 if value & 0x80000000 else value

    def select(self, name: str, data: bytes, attributes: int = 0x20) -> None:
        self.files[name] = data
        self.attributes[name] = attributes
        index = list(self.files).index(name)
        record = words(index, len(data), attributes, zlib.crc32(data) ^ 0xFFFFFFFF)
        record += (name.encode("utf-16le") + b"\0\0").ljust(520, b"\0")
        self.uc.mem_write(self.symbols["purge"], record)
        for key in ("purge_count", "purge_found"):
            self.uc.mem_write(self.symbols[key], words(1))

    def global_value(self, name: str) -> int:
        return int_value(struct.unpack("<I", self.uc.mem_read(self.symbols[name], 4))[0])

    def quiet_export(self) -> int:
        self.uc.mem_write(self.symbols["quiet"], words(1))
        return self.invoke("export_files")

    def api(self, minor: int, context: bytes | None = None) -> None:
        api = bytearray(132)
        api[:20] = words(0x31505841, 1 | minor << 16, len(api), 19148, 1058)
        for offset, address in ((36, KEY), (60, LINE), (96, SURFACE), (100, REDRAW)):
            struct.pack_into("<I", api, offset, address)
        self.uc.mem_write(API, bytes(api))
        self.uc.mem_write(CALL, words(0, 0, CONTEXT if context is not None else 0))
        if context is not None:
            self.uc.mem_write(CONTEXT, context)

    def native_transport(self) -> None:
        diagnostic = words(0x314D4341, 96, 1, 1, 1, 7, 2, 1, 4000, 0x30000)
        diagnostic += bytes(range(16)) + bytes(range(32)) + words(3, 0)
        wrapper = words(
            0x31474441,
            40,
            1,
            0,
            OUTPUT + 0x8500,
            OUTPUT + 0x8700,
            SINK_BEGIN,
            SINK_EMIT,
            SINK_FINISH,
            SINK_TRANSFER,
        )
        self.api(7, wrapper)
        self.uc.mem_write(OUTPUT + 0x8500, diagnostic)
        begin = b"AXMSCAP1" + words(
            1, 256, 560, 4096, 1, 19148, 4096 + 8192 * 512, 8192, 1, 0, 0, 1, 24, 0
        )
        begin += diagnostic + "ASPEXUSB.DAT".encode("utf-16le").ljust(64, b"\0") + bytes(28)
        begin += words(zlib.crc32(begin))
        self.uc.mem_write(OUTPUT + 0x8600, begin)


class HelperContract(unittest.TestCase):
    payload: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]

    def fixture(self) -> OriginalFiles:
        return OriginalFiles(self.payload, self.symbols)

    def test_large_workspace_streams_to_exact_stock_placeholder(self) -> None:
        data = AppSections.parse(native_message(workspace_tlv(b"large", b"user" * 65536))).body
        machine = self.fixture()
        machine.files["source"] = data
        machine.handles[1] = "source", 0
        machine.read_limit = 127
        self.assertEqual(machine.invoke("ax_uninstall_prepare_app", 1, len(data), OUTPUT), 0)
        self.assertEqual(
            bytes(machine.uc.mem_read(OUTPUT, 472)),
            migrate_app("Tally", data, profile().function_template).data,
        )

    def test_production_export_crc_matches_host_frame_challenge(self) -> None:
        machine = self.fixture()
        machine.files = {"EMPTY.BIN": b"", "USER.BIN": b"user bytes" * 900}
        machine.read_limit = 23
        self.assertEqual(machine.invoke("export_files"), 0)
        checksum = 0
        for frame in machine.frames:
            kind = struct.unpack_from("<I", frame, 4)[0]
            if kind in (1, 4):
                name_bytes = struct.unpack_from("<I", frame, 28)[0]
                checksum = zlib.crc32(
                    frame[4:32] + frame[40 : 40 + name_bytes] + frame[560:], checksum
                )
        native = struct.unpack("<I", machine.uc.mem_read(machine.symbols["stream_crc"], 4))[0]
        self.assertEqual(native ^ 0xFFFFFFFF, checksum)
        self.assertEqual(struct.unpack_from("<I", machine.frames[-1], 8)[0], 2)
        self.assertFalse(machine.handles)
        self.assertLessEqual(
            max(int_value(count) for event, count in machine.events if event == "read"), 4096
        )

    def test_streamed_truncation_padding_and_io_failure_refuse_replacement(self) -> None:
        valid = AppSections.parse(native_message(workspace_tlv(b"x", b"ab"))).body
        bad_padding = valid[:-1] + b"\1"
        for source, declared, fail in (
            (valid[:-1], len(valid), None),
            (valid + b"extra", len(valid), None),
            (valid, len(valid), 60),
            (bad_padding, len(valid), None),
        ):
            machine = self.fixture()
            machine.files["source"] = source
            machine.handles[1] = "source", 0
            machine.read_fail_at = fail
            self.assertLess(machine.invoke("ax_uninstall_prepare_app", 1, declared, OUTPUT), 0)
            self.assertFalse(any(event == "unlink" for event, _ in machine.events))

    def test_purge_verifies_exact_bytes_and_exact_missing_status(self) -> None:
        for changed in (False, True):
            machine = self.fixture()
            machine.select("AXRT0.bin", b"archived original bytes")
            if changed:
                machine.files["AXRT0.bin"] = b"different original now"
            result = machine.invoke("ax_uninstall_purge_files")
            self.assertEqual(result == 0, not changed)
            self.assertEqual(any(event == "unlink" for event, _ in machine.events), not changed)
            self.assertFalse(machine.handles)
        machine = self.fixture()
        machine.select("AXRT0.bin", b"archive")
        machine.reopen_error = 0xF030500D
        self.assertLess(machine.invoke("ax_uninstall_purge_files"), 0)

    def test_typed_or_protected_files_and_unlink_failure_are_not_success(self) -> None:
        for name, attributes in (
            ("user.hpapp", 0x20),
            ("calc.settings", 0x20),
            ("AXRT0.bin", 0x21),
        ):
            machine = self.fixture()
            machine.select(name, b"preserve", attributes)
            self.assertLess(machine.invoke("ax_uninstall_purge_files"), 0)
            self.assertFalse(machine.events)
            self.assertIn(name, machine.files)
        machine = self.fixture()
        machine.select("AXRT0.bin", b"archive")
        machine.unlink_status = -7
        self.assertLess(machine.invoke("ax_uninstall_purge_files"), 0)
        self.assertIn("AXRT0.bin", machine.files)

    def platform_fixture(self) -> OriginalFiles:
        machine = self.fixture()
        machine.files = {
            "calc.settings": settings(("Aspex", "Function"), (command("ASPEX", integer(7)),)),
            "Aspex.hpapp": platform_app(),
            "Function.hpapp": original_stock_app(),
            "Aspex.hpappnote": b"preserved companion note",
            "AX3RET0.DAT": b"protected ledger identity 0",
            "AX3RET1.DAT": b"protected ledger identity 1",
        }
        machine.select("Aspex.hpapp", machine.files["Aspex.hpapp"])
        return machine

    def test_canonical_removal_requires_preflight_settings_and_exact_body(self) -> None:
        machine = self.platform_fixture()
        before = tuple(FileRecord(name, data) for name, data in machine.files.items())
        plan = make_plan(before, profile(), remove_platform=True)
        self.assertTrue(plan.transformable, plan.blockers)
        machine.read_limit, machine.write_limit = 7, 11
        self.assertLess(machine.invoke("ax_uninstall_purge_files"), 0)
        self.assertEqual(machine.quiet_export(), 0)
        self.assertEqual(machine.global_value("platform_purge"), 1)
        self.assertEqual(machine.global_value("platform_ready"), 0)
        self.assertLess(machine.invoke("ax_uninstall_purge_files"), 0)
        self.assertEqual(machine.invoke("migrate_files", 0), 0)
        self.assertFalse(any(event in ("write", "unlink") for event, _ in machine.events))
        self.assertEqual(machine.invoke("migrate_files", 1), 0)
        self.assertEqual(machine.global_value("platform_ready"), 1)
        self.assertEqual(machine.files["Aspex.hpapp"], platform_app())
        self.assertEqual(machine.invoke("ax_uninstall_purge_files"), 0)
        after = tuple(FileRecord(name, data) for name, data in machine.files.items())
        verify_transformed_inventory(plan, after, ("Aspex.hpapp".encode("utf-16le"),))
        self.assertFalse(machine.handles)
        self.assertEqual(machine.files["Aspex.hpappnote"], b"preserved companion note")
        self.assertEqual(machine.files["AX3RET0.DAT"], b"protected ledger identity 0")
        self.assertEqual(machine.files["AX3RET1.DAT"], b"protected ledger identity 1")

    def test_canonical_identity_and_settings_faults_do_not_start_writes(self) -> None:
        for fault in ("name", "body", "missing-settings", "last-app", "protected", "unselected"):
            machine = self.platform_fixture()
            if fault == "name":
                data = machine.files.pop("Aspex.hpapp")
                machine.select("aspex.hpapp", data)
            elif fault == "body":
                machine.select("Aspex.hpapp", platform_app()[:-1] + b"\1")
            elif fault == "missing-settings":
                del machine.files["calc.settings"]
                machine.select("Aspex.hpapp", platform_app())
            elif fault == "last-app":
                machine.files["calc.settings"] = settings(("Aspex",))
            elif fault == "protected":
                machine.select("Aspex.hpapp", platform_app(), 0x21)
            else:
                machine.uc.mem_write(machine.symbols["purge_count"], words(0))
            result = machine.quiet_export()
            if result == 0:
                result = machine.invoke("migrate_files", 0)
            with self.subTest(fault=fault):
                self.assertLess(result, 0)
                self.assertFalse(any(event in ("write", "unlink") for event, _ in machine.events))
                self.assertFalse(machine.handles)

    def test_canonical_purge_refuses_failed_replacement_or_changed_original(self) -> None:
        for fault in ("write", "changed-body"):
            machine = self.platform_fixture()
            self.assertEqual(machine.quiet_export(), 0)
            self.assertEqual(machine.invoke("migrate_files", 0), 0)
            if fault == "write":
                machine.write_fail_at = 0
                self.assertLess(machine.invoke("migrate_files", 1), 0)
            else:
                self.assertEqual(machine.invoke("migrate_files", 1), 0)
                changed = bytearray(machine.files["Aspex.hpapp"])
                changed[8] ^= 1  # Still a canonical body, but not the archived numeric setting.
                machine.files["Aspex.hpapp"] = bytes(changed)
            with self.subTest(fault=fault):
                self.assertLess(machine.invoke("ax_uninstall_purge_files"), 0)
                self.assertIn("Aspex.hpapp", machine.files)
                self.assertFalse(any(event == "unlink" for event, _ in machine.events))
                self.assertFalse(machine.handles)

    def test_aspex3_entry_never_accepts_mutation_keys(self) -> None:
        for minor in (7, 8):
            machine = self.platform_fixture()
            before = dict(machine.files)
            machine.api(minor)
            machine.keys = [1, 0, 2, 47, 42, 0, 5]  # Export, apply/select/digits, then return.
            self.assertEqual(machine.invoke("axf_app_entry", API, CALL, RESULT), -8)
            self.assertEqual(machine.files, before)
            self.assertFalse(
                any(event in ("truncate", "write", "unlink") for event, _ in machine.events)
            )
            self.assertFalse(machine.handles)
            self.assertEqual(struct.unpack_from("<I", machine.frames[0], 24)[0], 2)
        machine = self.fixture()
        machine.api(6)
        self.assertEqual(machine.invoke("ax_uninstall_archive_only", API), 0)


class ArchiveContract(unittest.TestCase):
    payload: ClassVar[bytes]
    symbols: ClassVar[dict[str, int]]

    def fixture(self) -> OriginalFiles:
        return OriginalFiles(self.payload, self.symbols)

    def test_archive_artifact_excludes_original_mutation_paths(self) -> None:
        for symbol in ("migrate_files", "ax_uninstall_purge_files", "replace_entry", "purge"):
            self.assertNotIn(symbol, self.symbols)
        for original in (0x3B0829, 0x28F77, 0x1658CD):
            self.assertNotIn(words(original), self.payload)

    def test_resident_owns_display_restore_but_standalone_keeps_its_restore(self) -> None:
        for resident in (False, True):
            for keys in ([5], [46], [1, 0, 5], [1, 0, 46]):
                with self.subTest(resident=resident, keys=keys):
                    machine = self.fixture()
                    machine.files = {"USER.BIN": b"preserved"}
                    if resident:
                        machine.files["ASPEXUSB.DAT"] = bytes(4096 + 8192 * 512)
                        machine.native_transport()
                    else:
                        machine.api(7)
                    machine.keys = list(keys)
                    self.assertEqual(machine.invoke("axf_app_entry", API, CALL, RESULT), -8)
                    self.assertEqual(
                        sum(event == "display.borrow" for event, _ in machine.events), 1
                    )
                    self.assertEqual(
                        sum(event == "display.redraw" for event, _ in machine.events),
                        0 if resident else 1,
                    )
                    self.assertFalse(machine.handles)

    def test_archive_entry_exports_then_ignores_apply_on_every_supported_api(self) -> None:
        for minor in (4, 6, 7):
            machine = self.fixture()
            machine.files = {"calc.settings": settings(), "Aspex.hpapp": platform_app()}
            before = dict(machine.files)
            machine.api(minor)
            machine.keys = [1, 0, 2, 47, 0, 5]
            self.assertEqual(machine.invoke("axf_app_entry", API, CALL, RESULT), -8)
            self.assertEqual(machine.files, before)
            self.assertFalse(
                any(event in ("truncate", "write", "unlink") for event, _ in machine.events)
            )
            self.assertFalse(machine.handles)
            self.assertEqual(struct.unpack_from("<I", machine.frames[0], 24)[0], 2)

    def test_startup_context_is_copied_only_as_read_only_provenance(self) -> None:
        diagnostic = words(0x314D4341, 96, 1, 1, 1, 7, 2, 1, 4000, 0x30000)
        diagnostic += bytes(range(16)) + bytes(range(32)) + words(3, 0)
        machine = self.fixture()
        machine.files = {"USER.BIN": b"preserved"}
        machine.api(7, diagnostic)
        machine.keys = [1, 0, 5]
        self.assertEqual(machine.invoke("axf_app_entry", API, CALL, RESULT), -8)
        frames = [frame for frame in machine.frames if struct.unpack_from("<I", frame, 4)[0] == 7]
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0][560:], diagnostic)
        self.assertEqual(bytes(machine.uc.mem_read(CONTEXT, 96)), diagnostic)
        self.assertEqual(machine.files, {"USER.BIN": b"preserved"})
        for offset in (0, 4, 8, 12, 16, 88, 92):
            malformed = bytearray(diagnostic)
            malformed[offset] ^= 1
            machine = self.fixture()
            machine.api(7, bytes(malformed))
            self.assertEqual(machine.invoke("axf_app_entry", API, CALL, RESULT), -1)
            self.assertFalse(machine.events)

        for start, end, value in (
            (24, 28, words(0)),
            (28, 32, words(2)),
            (32, 36, words(127)),
            (32, 36, words(0x80000000)),
            (36, 40, words(0x2FFFF)),
            (36, 40, words(0x80000000)),
            (40, 56, bytes(16)),
            (56, 88, bytes(32)),
        ):
            malformed = bytearray(diagnostic)
            malformed[start:end] = value
            machine = self.fixture()
            machine.api(7, bytes(malformed))
            self.assertEqual(machine.invoke("axf_app_entry", API, CALL, RESULT), -1)
            self.assertFalse(machine.events)

    def test_native_sink_excludes_only_active_container_and_closes_before_usb(self) -> None:
        machine = self.fixture()
        machine.files = {
            "ASPEXUSB.DAT": bytes(4096 + 8192 * 512),
            "ASPEXALT.DAT": b"inactive old volume is included",
            "USER.BIN": bytes(range(256)) * 17,
        }
        before = dict(machine.files)
        machine.native_transport()
        machine.keys = [1, 0, 5]  # Export, standard USB callback, return.
        self.assertEqual(machine.invoke("axf_app_entry", API, CALL, RESULT), -8)
        self.assertEqual(machine.files, before)
        self.assertFalse(machine.handles)
        self.assertNotIn(("open", "ASPEXUSB.DAT"), machine.events)
        self.assertIn(("open", "ASPEXALT.DAT"), machine.events)
        self.assertEqual(machine.frames, machine.native_frames)
        self.assertEqual(
            [struct.unpack_from("<I", p, 4)[0] for p in machine.frames], [6, 7, 8, 1, 1, 1, 2]
        )
        self.assertEqual(
            [struct.unpack_from("<I", p, 36)[0] for p in machine.frames], list(range(7))
        )
        self.assertEqual(struct.unpack_from("<I", machine.frames[-1], 8)[0], 3)
        self.assertEqual(
            [x for x in machine.events if x[0] in ("archive.finish", "archive.transfer")],
            [("archive.finish", 0), ("archive.transfer", 0)],
        )
        self.assertFalse(
            any(event in ("truncate", "write", "unlink") for event, _ in machine.events)
        )

    def test_native_sink_failure_stops_reads_and_closes_without_usb(self) -> None:
        for fault in ("begin", "template", "context", "chunk", "finish", "active-spelling"):
            machine = self.fixture()
            active = "aspexusb.dat" if fault == "active-spelling" else "ASPEXUSB.DAT"
            machine.files = {active: bytes(4096 + 8192 * 512), "USER.BIN": b"unchanged"}
            before = dict(machine.files)
            machine.native_transport()
            machine.sink_begin_error = -18 if fault == "begin" else 0
            machine.sink_emit_failure = {"template": 0, "context": 1, "chunk": 3}.get(fault)
            machine.sink_finish_error = -7 if fault == "finish" else 0
            machine.keys = [1, 0, 5]
            with self.subTest(fault=fault):
                self.assertLess(machine.invoke("axf_app_entry", API, CALL, RESULT), 0)
                self.assertEqual(machine.files, before)
                self.assertFalse(machine.handles)
                self.assertNotIn(("archive.transfer", 0), machine.events)
                self.assertNotIn(("open", active), machine.events)
                if fault in ("begin", "template", "context", "active-spelling"):
                    self.assertNotIn(("open", "USER.BIN"), machine.events)
                self.assertFalse(
                    any(e in ("truncate", "write", "unlink") for e, _ in machine.events)
                )

    def test_private_native_callback_header_is_required_before_use(self) -> None:
        for offset in (0, 4, 8, 12, 16, 20, 24, 28, 32, 36):
            machine = self.fixture()
            machine.native_transport()
            machine.uc.mem_write(CONTEXT + offset, words(1 if offset == 12 else 0))
            self.assertEqual(machine.invoke("axf_app_entry", API, CALL, RESULT), -1)
            self.assertFalse(machine.events)


def check(output: Path, compiler: str) -> None:
    output.mkdir(parents=True, exist_ok=True)
    suite = unittest.TestSuite()
    for mode, contract in (("uninstall", HelperContract), ("archive", ArchiveContract)):
        elf = output / (mode + "-helper.elf")
        subprocess.run(compile_command(elf, mode, compiler), cwd=ROOT, check=True)
        arm = read_arm_image(elf)
        payload = bytearray(arm["payload"])
        for relocation in arm["relocations"]:
            value = struct.unpack_from("<I", payload, relocation)[0]
            struct.pack_into("<I", payload, relocation, value + CODE)
        listing = subprocess.check_output(
            [compiler.removesuffix("gcc") + "nm", "-n", str(elf)], text=True
        )
        contract.symbols = {
            fields[2]: int(fields[0], 16) + CODE
            for line in listing.splitlines()
            if len(fields := line.split()) == 3
        }
        contract.payload = bytes(payload)
        suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(contract))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise RuntimeError("Standalone migration helper ARM boundaries failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cc", required=True)
    options = parser.parse_args()
    check(options.out, options.cc)
