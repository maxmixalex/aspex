"""Synthetic cut wire and real admission codec tests; no Guest or device I/O."""

from __future__ import annotations

import argparse
import copy
import gzip
import hashlib
import json
import shutil
import struct
import tempfile
import unittest
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any, ClassVar
from unittest.mock import patch

from finalizer import control_cut as cut
from finalizer import observe_finalizer as observe
from finalizer.admission import (
    RESIDENT_FORMAT,
    compact_package,
    pack,
    parse,
    relocated_image,
    resident_layout,
)
from firmware.layout import image_layout
from migration import terminal_receipt as terminal
from migration.removal_protocol import Binding
from tests.test_finalizer_output import export_fixture
from tools import model_checkpoint
from tools.model_checkpoint import digest

BASE = 0x3000000
SYMBOLS = {
    "ax_sp_unlink": 0x100,
    "ax_finalizer_terminal_park": 0x200,
    "ax_finalizer_terminal_report": 0x18000,
    "ax_purge_stack_bottom": 0x10000,
    "ax_purge_stack_top": 0x14000,
    "ax_purge_stack_guard_low": 0xFFF0,
    "ax_purge_stack_guard_high": 0x14000,
}


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@unittest.skipUnless(shutil.which("cc"), "Actual C admission fixture requires host C")
class ControlCutTests(unittest.TestCase):
    temporary: ClassVar[tempfile.TemporaryDirectory[str]]
    package: ClassVar[bytes]
    first_package: ClassVar[bytes]
    terminal_frame: ClassVar[bytes]

    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-cut-codec-")
        initial, terminal_raw, proof, _ = export_fixture(Path(cls.temporary.name))
        cls.first_package = initial
        cls.terminal_frame = terminal_raw
        first = parse(initial)
        cls.package = pack(
            first.ready_record,
            first.segments,
            original_bytes=first.original_bytes,
            installed_bytes=first.installed_bytes,
            installed_sha256=first.installed_sha256,
            source_nand_sha256=first.source_nand_sha256,
            control_proof=proof,
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="aspex-cut-source-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cut_run = self.root / "cut"
        self.cut_run.mkdir()
        self.image = self.root / "image"
        self.image.mkdir()
        self.admission = parse(self.package)
        self.layout = replace(image_layout(19148), addon_address=0x6B0000)
        self.elf = self.root / "component.elf"
        self.elf.write_bytes(b"synthetic ELF acquisition seam")
        self.binary = self.root / "model.elf"
        self.binary.write_bytes(b"synthetic host model")
        self.binary_receipt = self.root / "model.json"
        self.binary_receipt.write_text('{"synthetic": true}')
        self.model: dict[str, object] = {
            "binary_sha256": digest(self.binary),
            "receipt": {"path": str(self.binary_receipt), "sha256": digest(self.binary_receipt)},
            "vendor_manifest_sha256": "11" * 32,
            "source_lock_sha256": "22" * 32,
            "model_revision": "synthetic-model",
            "physical_inputs_required": True,
        }
        self.candidate = self.image / "candidate.sb"
        self.candidate.write_bytes(b"synthetic installed SB")
        (self.image / "admission.bin").write_bytes(self.package)
        (self.image / "candidate.json").write_text(
            json.dumps(
                {
                    "candidate_sha256": digest(self.candidate),
                    "admission_sha256": self.admission.sha256,
                }
            )
        )
        self.seed = self.root / "selected.bin"
        raw = bytes(range(256)) * 16
        self.seed.write_bytes(raw)
        (self.cut_run / "nand-working.bin").write_bytes(raw)
        self.ancestor = self.root / "installation.json"
        ancestor = {
            "schema": "aspex.runtime.model-install.v1",
            "status": "installed-and-readback-verified",
            "error": None,
            "exit_code": 0,
            "seed_unchanged": True,
            "physical_device_test": False,
            "candidate_sha256": digest(self.candidate),
            "qemu_sha256": digest(self.binary),
            "qemu_identity": {**self.model, "physical_inputs_required": False},
            "nand": {"after_sha256": "33" * 32},
            "usb_session": {
                "firmware_transfers": [
                    {
                        "tag": tag,
                        "matches_input": True,
                        "original_bytes_sha256": digest(self.candidate),
                    }
                    for tag in ("0x50", "0x60", "0x70")
                ]
            },
        }
        self.ancestor.write_text(json.dumps(ancestor))
        self.bulk = True
        self.rows: list[dict[str, object]] = []
        self.report: dict[str, Any] = {
            "schema": terminal.REPORT_SCHEMA,
            "status": cut.CUT_STATUS,
            "cut_before_second_control": True,
            "preflight_only": False,
            "admission_sha256": self.admission.sha256,
            "candidate_sha256": digest(self.candidate),
            "qemu_sha256": digest(self.binary),
            "model_identity": self.model,
            "installation_report_sha256": digest(self.ancestor),
            "seed_sha256": "33" * 32,
            "closed": {
                "process_exit": 0,
                "normal_save": False,
                "nand_sha256": sha(raw),
                "bytes": len(raw),
            },
            "panel": {
                "closed": True,
                "exit_code": 0,
                "seed_unchanged": True,
                "physical_device_test": False,
                "actions": [],
                "candidate_sha256": digest(self.candidate),
                "binary_sha256": digest(self.binary),
                "initial_nand_sha256": "33" * 32,
                "nand_bytes": len(raw),
                "final_nand_sha256": sha(raw),
            },
        }
        self.make_wire()
        self.write_wire()
        with self.acquisition():
            self.report["independent_cut"] = self.verify()
        self.save_report()

    @contextmanager
    def acquisition(self) -> Iterator[None]:
        def symbols(path: Path, _admission: object) -> dict[str, int]:
            if path.read_bytes() != b"synthetic ELF acquisition seam":
                raise ValueError("Terminal ELF differs")
            return SYMBOLS

        with ExitStack() as stack:
            stack.enter_context(patch.object(cut, "symbols_and_image", side_effect=symbols))
            stack.enter_context(patch.object(cut, "original_layout", return_value=self.layout))
            stack.enter_context(patch.object(cut, "NAND_BYTES", 4096))
            stack.enter_context(patch.object(model_checkpoint, "NAND_BYTES", 4096))
            yield

    def pair(self, command: str, reply: str) -> int:
        for direction, body in (("tx", command), ("rx", reply)):
            self.rows.append({"seq": len(self.rows) + 1, "direction": direction, "body": body})
        return len(self.rows)

    def memory(self, address: int, raw: bytes) -> int:
        for offset in range(0, len(raw), 1024):
            block = raw[offset : offset + 1024]
            self.pair(f"m{address + offset:x},{len(block):x}", block.hex())
        return len(self.rows)

    def registers(self, values: dict[str, int]) -> int:
        if self.bulk:
            raw = struct.pack("<16I", *(values[f"r{i}"] for i in range(16)))
            self.pair("g", raw.hex() + "deadbeef")
            return self.pair("p19", struct.pack("<I", values["cpsr"]).hex())
        for index in range(17):
            name = f"r{index}" if index < 16 else "cpsr"
            command = f"p{index:x}" if index < 16 else "p19"
            self.pair(command, struct.pack("<I", values[name]).hex())
        return len(self.rows)

    def make_wire(self) -> None:
        entry = {**{f"r{i}": 0 for i in range(16)}, "r15": self.layout.addon_address, "cpsr": 0x13}
        self.report["entry"] = entry
        self.report["entry_seq"] = self.registers(entry)
        image = relocated_image(self.admission, BASE)
        self.report["resident"] = {"base": BASE, "wire_seq": self.memory(BASE, image)}
        stored = compact_package(self.package)
        address = BASE + self.admission.code["image_bytes"] + self.admission.code["bss_bytes"]
        layout = resident_layout(self.admission, len(self.package))
        self.report["package_memory"] = {
            "address": address,
            "wire_seq": self.memory(address, stored),
            "raw_hex": stored.hex(),
            "format": RESIDENT_FORMAT,
            "canonical_bytes": len(self.package),
            "stored_bytes": layout.stored_bytes,
            "canonical_sha256": self.admission.sha256,
        }
        events = []
        for index in range(2):
            self.pair("c", "T05")
            registers = {
                **entry,
                "r15": BASE + SYMBOLS["ax_sp_unlink"],
                "r13": BASE + SYMBOLS["ax_purge_stack_top"] - 8,
                "r0": BASE + 0x200 + index * 20,
            }
            event: dict[str, object] = {
                "registers": registers,
                "registers_seq": self.registers(registers),
            }
            name = f"AXUR{index}.DAT\0".encode("utf-16le")
            event.update(name_hex=name.hex(), name_seq=self.memory(registers["r0"], name))
            events.append(event)
        self.report["control_unlink_entries"] = events
        self.report["cut_stack_guard_sequences"] = {
            side: self.memory(BASE + SYMBOLS["ax_purge_stack_guard_" + side], terminal.GUARD)
            for side in ("low", "high")
        }

    def write_wire(self) -> None:
        raw = b"".join((json.dumps(row) + "\n").encode() for row in self.rows)
        with gzip.open(self.cut_run / "rsp-wire.jsonl.gz", "wb") as stream:
            stream.write(raw)
        self.report.update(wire_sha256=sha(raw), wire_records=len(self.rows))

    def save_report(self) -> None:
        (self.cut_run / "report.json").write_text(json.dumps(self.report))

    def verify(self) -> dict[str, object]:
        return cut.verify_native_cut_wire(
            self.report, self.admission, self.elf, self.cut_run / "rsp-wire.jsonl.gz"
        )

    def validate(self) -> dict[str, object]:
        return cut.validate_cut_source(
            self.seed,
            self.ancestor,
            self.cut_run,
            candidate=self.candidate,
            admission=self.admission,
            elf_path=self.elf,
            binary=self.binary,
            binary_receipt=self.binary_receipt,
            model_identity=self.model,
        )

    def test_complete_cut_and_independent_cold_source(self) -> None:
        with self.acquisition():
            result = self.validate()
        self.assertEqual(result["raw_sha256"], digest(self.seed))
        self.assertEqual(result["receipt_sha256"], digest(self.ancestor))
        self.assertEqual(result["cut_report_sha256"], digest(self.cut_run / "report.json"))
        self.assertTrue(self.report["independent_cut"]["second_control_unexecuted"])

    def test_terminal_mode0_failure_and_unreplayed_cut_are_rejected(self) -> None:
        original = copy.deepcopy(self.report)
        for field, value in (
            ("status", "native-stage-closed"),
            ("error", "failed"),
            ("preflight_only", True),
            ("cut_before_second_control", False),
            ("terminal", {}),
            ("park", {}),
            ("usb_output", {}),
            ("resume_cut", {}),
            ("admission_sha256", "00" * 32),
            ("independent_cut", {"verified": True}),
        ):
            with self.subTest(field=field), self.acquisition():
                self.report = {**copy.deepcopy(original), field: value}
                self.save_report()
                with self.assertRaises(ValueError):
                    self.validate()
        self.report = original
        with self.acquisition(), self.assertRaises(ValueError):
            cut.verify_native_cut_wire(
                self.report, parse(self.first_package), self.elf, self.cut_run / "rsp-wire.jsonl.gz"
            )

    def test_call_order_name_pc_stack_sequence_and_guards_are_bound(self) -> None:
        original = copy.deepcopy(self.report)
        mutations: list[Callable[[dict[str, Any]], object]] = [
            lambda r: r["control_unlink_entries"].pop(),
            lambda r: r["control_unlink_entries"].append(r["control_unlink_entries"][1]),
            lambda r: r["control_unlink_entries"].reverse(),
            lambda r: r["control_unlink_entries"][1].update(name_hex="00" * 20),
            lambda r: r["control_unlink_entries"][1]["registers"].update(r15=0),
            lambda r: r["control_unlink_entries"][1]["registers"].update(r13=BASE),
            lambda r: r["control_unlink_entries"][1]["registers"].update(cpsr=0x33),
            lambda r: r["control_unlink_entries"][1].update(registers_seq=100000),
            lambda r: r["cut_stack_guard_sequences"].update(low=2),
            lambda r: r.pop("cut_stack_guard_sequences"),
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation), self.acquisition():
                self.report = copy.deepcopy(original)
                mutation(self.report)
                with self.assertRaises((ValueError, KeyError)):
                    self.verify()

    def test_second_entry_never_resumes_even_if_later_registers_still_match(self) -> None:
        original = copy.deepcopy(self.rows)
        report = copy.deepcopy(self.report)
        for command in (
            "c",
            "s",
            "c1234",
            "vCont;c",
            "M3000000,1:00",
            "P0=00000000",
            "G00",
            "X3000000,1:x",
            "Z0,3000000,2",
            "qRcmd,00",
            "Qqemu.PhyMemMode:1",
            "Z1,3000000,2",
        ):
            with self.subTest(command=command), self.acquisition():
                self.rows = copy.deepcopy(original)
                self.report = copy.deepcopy(report)
                self.pair(command, "OK")
                self.write_wire()
                with self.assertRaises(ValueError):
                    self.verify()

    def test_physical_or_guest_mutation_before_first_unlink_is_rejected(self) -> None:
        original = copy.deepcopy(self.rows)
        report = copy.deepcopy(self.report)
        resume = next(i for i, row in enumerate(original) if row["body"] == "c")
        for command in ("M1,1:00", "Qqemu.PhyMemMode:1", "vCont;c"):
            with self.subTest(command=command), self.acquisition():
                self.rows = copy.deepcopy(original)
                self.report = copy.deepcopy(report)
                self.rows[resume]["body"] = command
                self.write_wire()
                with self.assertRaises(ValueError):
                    self.verify()

    def test_wire_data_guard_hash_sequence_and_truncation_are_rejected(self) -> None:
        original = copy.deepcopy(self.rows)
        report = copy.deepcopy(self.report)
        for mode in ("code", "package", "guard", "sequence", "hash", "truncated"):
            with self.subTest(mode=mode), self.acquisition():
                self.rows = copy.deepcopy(original)
                self.report = copy.deepcopy(report)
                if mode in ("code", "package", "guard"):
                    seq = (
                        self.report["resident"]["wire_seq"]
                        if mode == "code"
                        else self.report["package_memory"]["wire_seq"]
                        if mode == "package"
                        else self.report["cut_stack_guard_sequences"]["high"]
                    )
                    self.rows[seq - 1]["body"] = "00" * 16
                elif mode == "sequence":
                    self.rows[-1]["seq"] = 1
                elif mode == "truncated":
                    self.rows.pop()
                self.write_wire()
                if mode == "hash":
                    self.report["wire_sha256"] = "ff" * 32
                with self.assertRaises(ValueError):
                    self.verify()

    def test_closed_source_save_exit_nand_ancestor_and_model_mismatches(self) -> None:
        original = copy.deepcopy(self.report)
        mutations: list[Callable[[dict[str, Any]], object]] = [
            lambda r: r["closed"].update(normal_save=True),
            lambda r: r["closed"].update(process_exit=-9),
            lambda r: r["closed"].update(process_exit=False),
            lambda r: r["closed"].update(bytes=True),
            lambda r: r["closed"].update(nand_sha256="00" * 32),
            lambda r: r["panel"].update(closed=False),
            lambda r: r["panel"].update(seed_unchanged=False),
            lambda r: r["panel"].update(shutdown_errors=["timeout"]),
            lambda r: r["panel"].update(actions=[{"action": "save"}]),
            lambda r: r["panel"].update(initial_nand_sha256="44" * 32),
            lambda r: r.update(installation_report_sha256="44" * 32),
            lambda r: r.update(candidate_sha256="44" * 32),
            lambda r: r.update(qemu_sha256="44" * 32),
            lambda r: r["model_identity"].update(model_revision="other"),
        ]
        for mutation in mutations:
            with self.subTest(mutation=mutation), self.acquisition():
                self.report = copy.deepcopy(original)
                mutation(self.report)
                self.save_report()
                with self.assertRaises((ValueError, TypeError)):
                    self.validate()

    def test_foreign_installation_and_missing_replica_cannot_be_relabelled(self) -> None:
        original = json.loads(self.ancestor.read_text())
        for field, value in (
            ("schema", terminal.REPORT_SCHEMA),
            ("status", "failed"),
            ("candidate_sha256", "44" * 32),
            ("qemu_sha256", "44" * 32),
            ("exit_code", -1),
            ("seed_unchanged", False),
        ):
            with self.subTest(field=field), self.acquisition():
                ancestor = {**original, field: value}
                self.ancestor.write_text(json.dumps(ancestor))
                self.report["installation_report_sha256"] = digest(self.ancestor)
                self.save_report()
                with self.assertRaises(ValueError):
                    self.validate()
        original["usb_session"]["firmware_transfers"].pop()
        self.ancestor.write_text(json.dumps(original))
        self.report["installation_report_sha256"] = digest(self.ancestor)
        self.save_report()
        with self.acquisition(), self.assertRaises(ValueError):
            self.validate()

    def test_foreign_selected_nand_elf_and_mid_validation_file_mutation(self) -> None:
        raw = self.seed.read_bytes()
        self.seed.write_bytes(bytes(len(raw)))
        with self.acquisition(), self.assertRaises(ValueError):
            self.validate()
        self.seed.write_bytes(raw)
        self.elf.write_bytes(b"other ELF")
        with self.acquisition(), self.assertRaises(ValueError):
            self.validate()
        self.elf.write_bytes(b"synthetic ELF acquisition seam")
        real_verify = cut.verify_native_cut_wire

        def mutate(*args: Any, **kwargs: Any) -> dict[str, object]:
            result = real_verify(*args, **kwargs)
            self.ancestor.write_text(self.ancestor.read_text() + "\n")
            return result

        with self.acquisition(), patch.object(cut, "verify_native_cut_wire", side_effect=mutate):
            with self.assertRaisesRegex(ValueError, "input changed"):
                self.validate()

    def test_old_individual_register_wire_remains_valid(self) -> None:
        self.bulk = False
        self.rows.clear()
        self.make_wire()
        self.write_wire()
        with self.acquisition():
            self.report["independent_cut"] = self.verify()
            self.save_report()
            self.validate()

    def test_bulk_checks_every_core_register_and_explicit_cpsr(self) -> None:
        original = copy.deepcopy(self.rows)
        report = copy.deepcopy(self.report)
        sequence = self.report["control_unlink_entries"][1]["registers_seq"]
        for index in range(17):
            with self.subTest(register=index), self.acquisition():
                self.rows = copy.deepcopy(original)
                self.report = copy.deepcopy(report)
                at = sequence - 3 if index < 16 else sequence - 1
                raw = bytearray.fromhex(str(self.rows[at]["body"]))
                raw[index * 4 if index < 16 else 0] ^= 1
                self.rows[at]["body"] = raw.hex()
                self.write_wire()
                with self.assertRaises(ValueError):
                    self.verify()
        self.rows = copy.deepcopy(original)
        self.report = copy.deepcopy(report)
        self.rows[sequence - 3]["body"] = "00"
        self.write_wire()
        with self.acquisition(), self.assertRaises(ValueError):
            self.verify()

    def test_successful_terminal_replays_both_actual_register_forms(self) -> None:
        for bulk in (True, False):
            with self.subTest(bulk=bulk):
                self.bulk = bulk
                self.rows.clear()
                self.make_wire()
                self.rows = self.rows[: self.report["package_memory"]["wire_seq"]]
                self.pair("c", "T05")
                address = BASE + SYMBOLS["ax_finalizer_terminal_report"]
                park = {
                    **self.report["entry"],
                    "r15": BASE + SYMBOLS["ax_finalizer_terminal_park"],
                    "r0": address,
                    "r13": BASE + SYMBOLS["ax_purge_stack_top"] - 8,
                }
                self.report["park"] = park
                self.report["park_seq"] = self.registers(park)
                raw = bytearray(self.terminal_frame)
                struct.pack_into("<I", raw, 16, 9)
                raw[24:56] = bytes.fromhex(self.admission.sha256)
                struct.pack_into("<3I", raw, 184, 2, 2, 2)
                self.report["terminal"] = {
                    "address": address,
                    "wire_seq": self.memory(address, bytes(raw)),
                    "raw_hex": raw.hex(),
                }
                self.report["stack_guard_sequences"] = {
                    side: self.memory(
                        BASE + SYMBOLS["ax_purge_stack_guard_" + side], terminal.GUARD
                    )
                    for side in ("low", "high")
                }
                self.write_wire()
                with (
                    patch.object(terminal, "symbols_and_image", return_value=SYMBOLS),
                    patch.object(terminal, "original_layout", return_value=self.layout),
                ):
                    result = terminal.verify_native_wire(
                        self.report, self.admission, self.elf, self.cut_run / "rsp-wire.jsonl.gz"
                    )
                    self.assertEqual(result["removed_controls"], 2)
                    self.assertEqual(result["wire_sha256"], self.report["wire_sha256"])

    def test_observer_explicit_resume_branch_and_old_namespace(self) -> None:
        component = self.root / "component"
        component.mkdir()
        (component / "build.json").write_text('{"sources": {}}')
        storage = resident_layout(self.admission, len(self.package))
        proper = self.image / "aspex-finalizer-model-only-rev19148.sb"
        proper.write_bytes(self.candidate.read_bytes())
        image = {
            "schema": "aspex.finalizer.native-model-image.v2",
            "firmware_revision": 19148,
            "original_sha256": self.layout.original_sha256,
            "candidate_sha256": digest(proper),
            "admission_sha256": self.admission.sha256,
            "resident_package_format": RESIDENT_FORMAT,
            "stored_admission_bytes": storage.stored_bytes,
            "resident_bytes": storage.resident_bytes,
            "component_directory": str(component),
            "component_receipt_sha256": digest(component / "build.json"),
        }
        (self.image / "candidate.json").write_text(json.dumps(image))
        backup = self.root / "backup"
        backup.mkdir()
        receipt = backup / "receipt.json"
        receipt.write_text("{}")
        args = argparse.Namespace(
            image=self.image,
            binary=self.binary,
            binary_receipt=self.binary_receipt,
            seed=self.seed,
            installation_report=self.ancestor,
            backup=backup,
            execute=False,
        )
        seed = {"raw_sha256": digest(self.seed)}
        real_digest = digest
        with (
            patch.object(observe, "original_layout", return_value=self.layout),
            patch.object(observe, "symbols_and_image", return_value=SYMBOLS),
            patch.object(observe, "check_model", return_value=self.model),
            patch.object(observe, "verify_backup", return_value={}),
            patch.object(
                observe,
                "digest",
                side_effect=lambda p: (
                    self.admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
                    if p == receipt
                    else real_digest(p)
                ),
            ),
            patch.object(observe, "seed_identity", return_value=seed) as ordinary,
            patch.object(observe, "validate_cut_source", return_value=seed) as resumed,
        ):
            observe.run(args)
            ordinary.assert_called_once()
            resumed.assert_not_called()
            args.resume_cut_run = self.cut_run
            observe.run(args)
            resumed.assert_called_once()
            self.assertEqual(ordinary.call_count, 1)
            args.cut_before_second_control = True
            with self.assertRaisesRegex(ValueError, "another cut"):
                observe.run(args)


if __name__ == "__main__":
    unittest.main()
