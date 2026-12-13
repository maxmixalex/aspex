"""Terminal restore contracts using a synthetic C protocol fixture, never a device.

Only original-firmware decoding/assembly is substituted. Admission, both USB
reads, terminal semantics, journal extents and interruption recovery are real.
"""

from __future__ import annotations

import json
import shutil
import struct
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import ClassVar, TypedDict, cast
from unittest.mock import ANY, patch

from finalizer.admission import RESIDENT_FORMAT, pack, parse, resident_layout
from finalizer.output_host import read_output, verify_output
from firmware.delta_image import DeltaPlan
from firmware.layout import image_layout
from migration.removal_protocol import Binding
from migration.terminal_receipt import terminal_frame
from tests.test_finalizer_output import export_fixture
from tests.test_finalizer_output_host import FixtureFeatures
from tests.test_model_deploy_journal import BINDINGS, SEED, Media
from tools import model_deploy_journal as journal
from tools import stock_restore as restore
from tools.json_data import decode_object, object_value


class ModelSourcePaths(TypedDict):
    base: Path
    target: Path
    proof: Path
    evidence: Path
    run: Path
    backup: Path
    seed: Path
    model: Path


@unittest.skipUnless(shutil.which("cc"), "Synthetic native protocol fixture requires host C")
class StockRestoreTests(unittest.TestCase):
    temporary: ClassVar[tempfile.TemporaryDirectory[str]]
    package: ClassVar[bytes]
    base: ClassVar[bytes]
    target: ClassVar[bytes]
    candidate: ClassVar[dict[str, object]]
    usb: ClassVar[dict[str, bytes]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.temporary = tempfile.TemporaryDirectory(prefix="aspex-stock-restore-fixture-")
        root = Path(cls.temporary.name)
        initial, report, proof, info = export_fixture(root)
        first = parse(initial)
        cls.package = pack(
            first.ready_record,
            first.segments,
            original_bytes=2048,
            installed_bytes=8192,
            installed_sha256=first.installed_sha256,
            source_nand_sha256=first.source_nand_sha256,
            control_proof=proof,
        )
        admission = parse(cls.package)
        terminal = bytearray(report)
        struct.pack_into("<I", terminal, 16, 9)
        terminal[24:56] = bytes.fromhex(admission.sha256)
        struct.pack_into("<3I", terminal, 184, 2, 2, 2)
        selected = bytearray(info)
        struct.pack_into("<I", selected, 20, 9)
        selected[48:80] = bytes.fromhex(admission.sha256)
        selected[112:144] = bytes.fromhex(restore.sha(bytes(terminal)))
        cls.base, cls.target = bytes(4096), bytes(2048)
        cls.candidate = {
            "schema": "aspex.finalizer.native-model-image.v2",
            "status": "built-and-verified",
            "stage": "terminal-controls",
            "model_only": True,
            "candidate_sha256": restore.sha(cls.base),
            "admission_sha256": admission.sha256,
            "admission_bytes": len(cls.package),
            "resident_package_format": RESIDENT_FORMAT,
            "stored_admission_bytes": resident_layout(admission, len(cls.package)).stored_bytes,
            "resident_bytes": resident_layout(admission, len(cls.package)).resident_bytes,
            "addon_bytes": len(cls.package),
            "addon_sha256": restore.sha(cls.package),
            "symbols": {"ax_finalizer_package": 0x1000},
        }
        output = root / "output"
        read_output(FixtureFeatures(bytes(selected), bytes(terminal), proof), admission, output)
        cls.usb = {path.name: path.read_bytes() for path in output.iterdir()}

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temporary.cleanup()

    @contextmanager
    def firmware(self) -> Iterator[None]:
        layout = replace(
            image_layout(19148),
            original_sha256=restore.sha(self.target),
            addon_address=0x1000,
            hvmi_base=0x1000,
        )
        with (
            patch.object(restore, "original_layout", return_value=layout),
            patch.object(restore, "inspect", return_value={"hvmi": self.package}),
            patch.object(restore, "assemble", return_value=(self.base, {})),
        ):
            yield

    def proof(self) -> journal.TargetProof:
        receipt, evidence = restore.create(
            self.base,
            self.target,
            restore.canonical(self.candidate),
            self.package,
            self.usb,
            maximum_image_bytes=16384,
            context="model",
        )
        return journal.TargetProof(receipt, evidence)

    def test_terminal_usb_exact_original_and_full_historical_extent(self) -> None:
        with self.firmware():
            proof = self.proof()
            result = restore.validate(
                self.base,
                self.target,
                proof.image_receipt,
                proof.bootstrap_receipt,
                context="model",
            )
        self.assertEqual(result["span_bytes"], 16384)
        self.assertEqual(
            result["terminal_usb_receipt_sha256"], restore.sha(self.usb["receipt.json"])
        )
        self.assertFalse(result["user_data_drive_writes"])
        self.assertFalse(result["requires_independent_physical_admission"])

    def test_model_receipt_never_admits_physical_restore(self) -> None:
        with self.firmware():
            proof = self.proof()
            with self.assertRaisesRegex(ValueError, "this context"):
                restore.validate(
                    self.base,
                    self.target,
                    proof.image_receipt,
                    proof.bootstrap_receipt,
                    context="windows",
                )

    def test_physical_restore_requires_preserved_qualification_and_external_review(self) -> None:
        candidate = {
            **self.candidate,
            "schema": "aspex.finalizer.native-image.v1",
            "model_only": False,
        }
        with self.firmware():
            with self.assertRaisesRegex(ValueError, "Independent predeployment review"):
                restore.create(
                    self.base,
                    self.target,
                    restore.canonical(candidate),
                    self.package,
                    self.usb,
                    maximum_image_bytes=16384,
                    context="windows",
                )
            with self.assertRaises((ValueError, TypeError)):
                restore.create(
                    self.base,
                    self.target,
                    restore.canonical(candidate),
                    self.package,
                    self.usb,
                    maximum_image_bytes=16384,
                    context="windows",
                    predeployment_review_sha256="a" * 64,
                )
            # This seam isolates restoration from the independently tested
            # legacy qualifier. Preserve its real output schema so dispatch
            # does not pretend an unqualified candidate passed validation.
            candidate["qualification"] = {
                "schema": "aspex.finalizer.predeployment-qualification.v1"
            }
            with patch("finalizer.qualification.validate_candidate") as qualification:
                receipt, evidence = restore.create(
                    self.base,
                    self.target,
                    restore.canonical(candidate),
                    self.package,
                    self.usb,
                    maximum_image_bytes=16384,
                    context="windows",
                    predeployment_review_sha256="a" * 64,
                )
                qualification.assert_called_once_with(candidate, parse(self.package), "a" * 64)
                self.assertEqual(decode_object(receipt)["predeployment_review_sha256"], "a" * 64)
                with self.assertRaisesRegex(ValueError, "Independent predeployment review"):
                    restore.validate(self.base, self.target, receipt, evidence, context="windows")
                self.assertEqual(
                    restore.validate(
                        self.base,
                        self.target,
                        receipt,
                        evidence,
                        context="windows",
                        predeployment_review_sha256="a" * 64,
                    )["span_bytes"],
                    16384,
                )

    def test_incomplete_or_changed_terminal_evidence_rejected(self) -> None:
        with self.firmware():
            proof = self.proof()
            for change in (
                "short-history",
                "first-stage",
                "second-read",
                "false-receipt",
                "foreign-base",
                "wrong-original",
            ):
                evidence = decode_object(proof.bootstrap_receipt)
                base, target = self.base, self.target
                if change == "short-history":
                    evidence["maximum_image_bytes"] = 4096
                elif change == "first-stage":
                    admission = parse(self.package)
                    evidence["admission_hex"] = pack(
                        admission.ready_record,
                        admission.segments,
                        original_bytes=admission.original_bytes,
                        installed_bytes=admission.installed_bytes,
                        installed_sha256=admission.installed_sha256,
                        source_nand_sha256=admission.source_nand_sha256,
                    ).hex()
                elif change in ("second-read", "false-receipt"):
                    usb = cast(dict[str, str], evidence["usb_output"])
                    if change == "second-read":
                        rows = json.loads(bytes.fromhex(usb["feature-wire.json"]))
                        rows[3]["response_hex"] = rows[0]["response_hex"]
                        usb["feature-wire.json"] = restore.canonical(rows).hex()
                    else:
                        usb["receipt.json"] = b"{}".hex()
                elif change == "foreign-base":
                    base = b"other" + base[5:]
                else:
                    target = b"other" + target[5:]
                with self.subTest(change=change), self.assertRaises(ValueError):
                    restore.validate(
                        base,
                        target,
                        proof.image_receipt,
                        restore.canonical(evidence),
                        context="model",
                    )

    def test_reconstructed_sb_and_proof_cannot_be_substituted(self) -> None:
        with self.firmware():
            proof = self.proof()
            with patch.object(restore, "assemble", return_value=(b"foreign", {})):
                with self.assertRaisesRegex(ValueError, "reconstruct"):
                    restore.validate(
                        self.base,
                        self.target,
                        proof.image_receipt,
                        proof.bootstrap_receipt,
                        context="model",
                    )
            with self.assertRaisesRegex(ValueError, "differs"):
                restore.validate(
                    self.base, self.target, b"{}", proof.bootstrap_receipt, context="model"
                )

    def test_terminal_job_retains_historical_tail_through_torn_write_resume(self) -> None:
        with ExitStack() as owners:
            owners.enter_context(self.firmware())
            proof = self.proof()
            metadata = decode_object(proof.image_receipt)
            proposed = cast(
                DeltaPlan,
                {
                    "base": {"exact_original_image": False},
                    "target": {
                        "exact_original_image": True,
                        "revision": 19148,
                        "profile_sha256": metadata["profile_sha256"],
                    },
                },
            )
            owners.enter_context(patch.object(journal, "plan", return_value=proposed))
            temporary = owners.enter_context(tempfile.TemporaryDirectory())
            directory = owners.enter_context(
                journal.Directory(Path(temporary) / "journal", create=True)
            )
            table = b"\0\3" + b"".join(
                struct.pack(">BBBQ", index, 1, tag, 16384) for index, tag in enumerate(journal.TAGS)
            )
            before = {tag: self.base + b"\xa5" * (16384 - len(self.base)) for tag in journal.TAGS}
            record = journal.Journal.create(
                directory, self.base, self.target, table, before, BINDINGS, SEED, proof
            )
            self.assertEqual(len(record.job.desired), 16384)
            media = Media(record.job)
            media.fail_write, media.cut = 0, 117
            with self.assertRaises(OSError):
                journal.execute(media, record)
            self.assertTrue(record.state.pending)
            resumed = journal.Journal.load(
                directory, self.base, self.target, BINDINGS, record.job.digest
            )
            media.fail_write = -1
            journal.execute(media, resumed)
            self.assertTrue(resumed.state.complete)
            expected = self.target.ljust(16384, b"\xff")
            self.assertTrue(all(bytes(value) == expected for value in media.media.values()))

    @contextmanager
    def model_source(self) -> Iterator[ModelSourcePaths]:
        """Bind real USB frames; substitute only trace and full-archive acquisition."""
        with tempfile.TemporaryDirectory() as temporary, self.firmware():
            root = Path(temporary)
            run, backup, component = root / "run", root / "backup", root / "component"
            for directory in (run, backup, component, run / "usb-output"):
                directory.mkdir()
            admission = parse(self.package)
            candidate = {**self.candidate, "component_directory": str(component)}
            receipt, evidence = restore.create(
                self.base,
                self.target,
                restore.canonical(candidate),
                self.package,
                self.usb,
                maximum_image_bytes=16384,
                context="model",
            )
            paths: ModelSourcePaths = {
                "base": root / "base.sb",
                "target": root / "original.sb",
                "proof": root / "proof.json",
                "evidence": root / "evidence.json",
                "run": run,
                "backup": backup,
                "seed": root / "seed.bin",
                "model": root / "model.fixture",
            }
            paths["base"].write_bytes(self.base)
            paths["target"].write_bytes(self.target)
            paths["proof"].write_bytes(receipt)
            paths["evidence"].write_bytes(evidence)
            paths["seed"].write_bytes(bytes(range(64)))
            paths["model"].write_bytes(b"synthetic model identity")
            (run / "nand-working.bin").write_bytes(paths["seed"].read_bytes())
            (component / "purge-core.elf").write_bytes(b"synthetic trace seam")
            (run / "rsp-wire.jsonl.gz").write_bytes(b"synthetic trace seam")
            (backup / "receipt.json").write_bytes(admission.segments[Binding.BACKUP_RECEIPT])
            for name, data in self.usb.items():
                (run / "usb-output" / name).write_bytes(data)
            report = {
                "status": "native-stage-closed",
                "error": None,
                "candidate_sha256": restore.sha(self.base),
                "admission_sha256": admission.sha256,
                "qemu_sha256": restore.sha(paths["model"].read_bytes()),
                "closed": {
                    "process_exit": 0,
                    "normal_save": False,
                    "bytes": 64,
                    "nand_sha256": restore.sha(paths["seed"].read_bytes()),
                },
                "usb_output": {"usb_receipt": verify_output(run / "usb-output", admission)},
            }
            (run / "report.json").write_bytes(restore.canonical(report))
            # No private NAND, firmware, real model trace or user archive is
            # included. Their validators have independent acquisition tests.
            with (
                patch("tools.model_checkpoint.NAND_BYTES", 64),
                patch("migration.msc_archive.verify_backup") as backup_check,
                patch("migration.terminal_receipt.verify_native_wire") as wire_check,
            ):
                wire_check.return_value = terminal_frame(self.usb["terminal.bin"], admission)[1]
                yield paths
                if wire_check.called:
                    wire_check.assert_called_with(
                        ANY,
                        admission,
                        component / "purge-core.elf",
                        run / "rsp-wire.jsonl.gz",
                    )
                if backup_check.called:
                    backup_check.assert_called_with(
                        backup, admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex()
                    )

    def test_model_source_binds_usb_closed_medium_and_historical_span(self) -> None:
        with self.model_source() as paths:
            result = restore.validate_model_source(**paths)
            self.assertEqual(result["stopped_nand_sha256"], restore.sha(paths["seed"].read_bytes()))
            self.assertEqual(result["terminal_span_sectors"], 8)
            self.assertEqual(result["span_bytes"], 16384)
            self.assertTrue(result["actual_terminal_wire_and_usb_verified"])
            self.assertFalse(result["physical_device_test"])
            self.assertFalse(result["normal_save_after_migration"])

    def test_model_source_refuses_wrong_exit_save_image_model_and_medium(self) -> None:
        with self.model_source() as paths:
            report_path = paths["run"] / "report.json"
            original = report_path.read_bytes()
            for change in (
                "status",
                "error",
                "candidate",
                "admission",
                "model",
                "exit",
                "save",
                "size",
                "hash",
            ):
                record = decode_object(original)
                closed = object_value(record["closed"])
                if change == "status":
                    record["status"] = "failed"
                elif change == "error":
                    record["error"] = "read failure"
                elif change in ("candidate", "admission", "model"):
                    key = {
                        "candidate": "candidate_sha256",
                        "admission": "admission_sha256",
                        "model": "qemu_sha256",
                    }[change]
                    record[key] = "0" * 64
                elif change == "exit":
                    closed["process_exit"] = -9
                elif change == "save":
                    closed["normal_save"] = True
                elif change == "size":
                    closed["bytes"] = 63
                else:
                    closed["nand_sha256"] = "0" * 64
                report_path.write_bytes(restore.canonical(record))
                with self.subTest(change=change), self.assertRaises(ValueError):
                    restore.validate_model_source(**paths)
            report_path.write_bytes(original)
            for path in (paths["seed"], paths["run"] / "nand-working.bin", paths["model"]):
                data = path.read_bytes()
                path.write_bytes(bytes([data[0] ^ 1]) + data[1:])
                with self.subTest(path=path), self.assertRaises(ValueError):
                    restore.validate_model_source(**paths)
                path.write_bytes(data)

    def test_model_source_rejects_foreign_valid_usb_directory_and_report(self) -> None:
        with self.model_source() as paths:
            admission = parse(self.package)
            foreign_terminal = bytearray(self.usb["terminal.bin"])
            struct.pack_into("<I", foreign_terminal, 192, 3)
            foreign_info = bytearray(self.usb["info.bin"])
            foreign_info[112:144] = bytes.fromhex(restore.sha(bytes(foreign_terminal)))
            foreign_output = paths["run"].parent / "another-run-usb"
            foreign_receipt = read_output(
                FixtureFeatures(
                    bytes(foreign_info), bytes(foreign_terminal), self.usb["control-proof.bin"]
                ),
                admission,
                foreign_output,
            )
            self.assertEqual(foreign_receipt, verify_output(foreign_output, admission))
            report_path = paths["run"] / "report.json"
            original_report = report_path.read_bytes()
            record = decode_object(original_report)
            record["usb_output"] = {"usb_receipt": foreign_receipt}
            report_path.write_bytes(restore.canonical(record))
            with self.assertRaises(ValueError):
                restore.validate_model_source(**paths)
            report_path.write_bytes(original_report)
            for file in foreign_output.iterdir():
                (paths["run"] / "usb-output" / file.name).write_bytes(file.read_bytes())
            with self.assertRaises(ValueError):
                restore.validate_model_source(**paths)
            # Even making the local report agree with the foreign directory
            # cannot replace the independently selected portable USB evidence.
            report_path.write_bytes(restore.canonical(record))
            with self.assertRaises(ValueError):
                restore.validate_model_source(**paths)

    def test_model_source_requires_recorded_usb_trace_and_external_backup(self) -> None:
        with self.model_source() as paths:
            report_path = paths["run"] / "report.json"
            original_report = report_path.read_bytes()
            invalid_outputs: tuple[dict[str, object], ...] = ({}, {"usb_receipt": {}})
            for value in invalid_outputs:
                record = decode_object(original_report)
                record["usb_output"] = value
                report_path.write_bytes(restore.canonical(record))
                with self.subTest(usb_output=value), self.assertRaises((ValueError, TypeError)):
                    restore.validate_model_source(**paths)
            report_path.write_bytes(original_report)
            for path in (
                paths["run"] / "usb-output/feature-wire.json",
                paths["backup"] / "receipt.json",
            ):
                original = path.read_bytes()
                path.write_bytes(b'{"different":true}')
                with self.subTest(path=path), self.assertRaises((ValueError, TypeError)):
                    restore.validate_model_source(**paths)
                path.write_bytes(original)
            with patch(
                "migration.terminal_receipt.verify_native_wire", side_effect=ValueError("wire")
            ):
                with self.assertRaisesRegex(ValueError, "wire"):
                    restore.validate_model_source(**paths)
            with patch("migration.msc_archive.verify_backup", side_effect=ValueError("archive")):
                with self.assertRaisesRegex(ValueError, "archive"):
                    restore.validate_model_source(**paths)

    def test_stock_usb_names_and_numeric_historical_extent_are_strict(self) -> None:
        with self.firmware():
            for maximum in (True, False, -1, 0):
                with self.subTest(maximum=maximum), self.assertRaises((ValueError, TypeError)):
                    restore.create(
                        self.base,
                        self.target,
                        restore.canonical(self.candidate),
                        self.package,
                        self.usb,
                        maximum_image_bytes=maximum,
                        context="model",
                    )
            proof = self.proof()
            for span in (True, False, -2048):
                changed = decode_object(proof.image_receipt)
                changed["span_bytes"] = span
                with self.subTest(span=span), self.assertRaises(ValueError):
                    restore.validate(
                        self.base,
                        self.target,
                        restore.canonical(changed),
                        proof.bootstrap_receipt,
                        context="model",
                    )
            for change in ("missing", "extra", "renamed"):
                usb = dict(self.usb)
                if change == "missing":
                    del usb["control-proof.bin"]
                elif change == "extra":
                    usb["unrelated.bin"] = b""
                else:
                    usb["other-proof.bin"] = usb.pop("control-proof.bin")
                with self.subTest(change=change), self.assertRaises(ValueError):
                    restore.create(
                        self.base,
                        self.target,
                        restore.canonical(self.candidate),
                        self.package,
                        usb,
                        maximum_image_bytes=16384,
                        context="model",
                    )


if __name__ == "__main__":
    unittest.main()
