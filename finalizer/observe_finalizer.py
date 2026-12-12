"""Observe the two immutable model finalizer stages without guest writes.

Only passive hardware stops, actual reads and ordinary resumes are used after
SB boot. A successful stage7 control proof is fsynced and reopened outside the
NAND before this process closes the model without SAVE. Stage9 is separately
admitted by the immutable continuation package and stock-restoration receipt.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import struct
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from unittest.mock import patch

from emulator import linux_usb, ui
from finalizer.admission import (
    RESIDENT_FORMAT,
    compact_package,
    original_layout,
    parse,
    reconstruct_package,
    relocated_image,
    resident_layout,
    validate_control_proof,
)
from finalizer.control_cut import validate_cut_source, verify_native_cut_wire
from finalizer.observe_journal_trial import seed_identity, step_past_stop
from migration.msc_archive import verify_backup
from migration.msc_format import sync_directory
from migration.removal_protocol import Binding
from migration.terminal_receipt import symbols_and_image, terminal_frame, verify_native_wire
from tools.model_checkpoint import digest
from tools.model_identity import check_model
from tools.model_protocol import QMP as PROTOCOL_QMP
from tools.model_protocol import RunStop, port
from tools.run_resources import atomic_json

USB_INPUTS = (
    "set_irq_in /machine/soc/pinctrl pin 60 1",
    "set_irq_in /machine/soc/usbphy host-connected 0 0",
    "set_irq_in /machine/soc/power vbus-present 0 0",
)


def require(value: bool, message: str) -> None:
    if not value:
        raise ValueError(message)


def run(args: argparse.Namespace) -> dict[str, Any]:
    image = json.loads((args.image / "candidate.json").read_text())
    package_bytes = (args.image / "admission.bin").read_bytes()
    admission = parse(package_bytes)
    storage = resident_layout(admission, len(package_bytes))
    layout = original_layout(admission)
    entry = layout.addon_address
    candidate = args.image / f"aspex-finalizer-model-only-rev{layout.revision}.sb"
    cut_controls = bool(getattr(args, "cut_before_second_control", False))
    usb_output = bool(getattr(args, "usb_output", False))
    resume_cut = getattr(args, "resume_cut_run", None)
    require(resume_cut is None or not cut_controls, "A resumed cut cannot request another cut")
    require(not usb_output or not cut_controls, "USB output and interruption are separate runs")
    require(not cut_controls or admission.control_proof is not None, "Control cut needs mode1")
    require(
        image["schema"] == "aspex.finalizer.native-model-image.v2"
        and image.get("firmware_revision", 19148) == layout.revision
        and image["original_sha256"] == layout.original_sha256
        and image["candidate_sha256"] == digest(candidate)
        and image["admission_sha256"] == admission.sha256
        and image.get("resident_package_format") == RESIDENT_FORMAT
        and image.get("stored_admission_bytes") == storage.stored_bytes
        and image.get("resident_bytes") == storage.resident_bytes,
        "Immutable candidate identity changed",
    )
    component = Path(image["component_directory"])
    build = json.loads((component / "build.json").read_text())
    require(
        not usb_output or build.get("native_terminal_output") is True,
        "USB observation requires the separately built terminal output profile",
    )
    require(
        digest(component / "build.json") == image["component_receipt_sha256"],
        "Resident build receipt changed",
    )
    for name, expected in build["sources"].items():
        require(
            digest(component / "source-snapshot" / name) == expected,
            "Frozen component source changed",
        )
    sy = symbols_and_image(component / "purge-core.elf", admission)
    model = check_model(args.binary, args.binary_receipt, require_usb_inputs=True)
    seed = (
        seed_identity(args.seed, args.installation_report, digest(candidate))
        if resume_cut is None
        else validate_cut_source(
            args.seed,
            args.installation_report,
            resume_cut,
            candidate=candidate,
            admission=admission,
            elf_path=component / "purge-core.elf",
            binary=args.binary,
            binary_receipt=args.binary_receipt,
            model_identity=model,
        )
    )
    backup = verify_backup(args.backup)
    require(
        digest(args.backup / "receipt.json")
        == admission.ready_record.hashes[Binding.BACKUP_RECEIPT].hex(),
        "Actual reopened external backup receipt differs",
    )
    report: dict[str, Any] = {
        "schema": "aspex.finalizer.native-terminal.v2",
        "candidate_sha256": digest(candidate),
        "seed_sha256": seed["raw_sha256"],
        "qemu_sha256": digest(args.binary),
        "admission_sha256": admission.sha256,
        "model_identity": model,
        "installation_report_sha256": digest(args.installation_report),
        "backup_verification": backup,
        "preflight_only": not args.execute,
        "cut_before_second_control": cut_controls,
    }
    if resume_cut is not None:
        report["resume_cut"] = seed
    if not args.execute:
        return report

    class CompleteError(Exception):
        pass

    class ControlCutError(Exception):
        pass

    inputs: list[str] = []
    output_active = False

    class RSP(ui.BootRSP):
        def __init__(self, p: int, out: Path) -> None:
            super().__init__(p, out)
            self.base = 0
            self.ready = image["symbols"]["ax_finalizer_loaded"] & ~1
            self.loader_park = image["symbols"]["ax_finalizer_loader_park"] & ~1
            self.park = 0
            self.unlink = 0
            self.control_calls = 0
            self.bp(entry)
            self.bp(self.ready)
            self.bp(self.loader_park)

        def pool(self) -> dict[str, Any]:
            pointer = self.word(0x57D8)
            require(0x1000 <= pointer <= 0x80000 - 28 and pointer % 4 == 0, "Pool pointer")
            raw = self.read(pointer, 28)
            bits = self.read(0x1D1C4, 16)
            highest, free, unlocked = struct.unpack_from("<3H", raw, 16)
            require(
                struct.unpack_from("<2I", raw) == (0x1D1B4, 0x1D1C4)
                and highest == 74
                and max(free, unlocked) <= 75
                and sum(bool(int.from_bytes(bits, "little") & (1 << i)) for i in range(75))
                + unlocked
                == 75,
                "Original physical pool identity/count changed",
            )
            return {
                "pointer": pointer,
                "descriptor_hex": raw.hex(),
                "locked_bitmap_hex": bits.hex(),
                "not_locked": unlocked,
                "free": free,
                "wire_seq": self.seq,
            }

        def command(self, body: str) -> str:
            if self.sealed:
                allowed = (
                    body in {"?", "g", "c", "s"}
                    or re.fullmatch(r"p[0-9a-f]+|[Zz]1,[0-9a-f]+,2", body) is not None
                )
                match = re.fullmatch(r"m([0-9a-f]+),([0-9a-f]+)", body)
                if match:
                    address, count = (int(v, 16) for v in match.groups())
                    allowed = 0 < count <= 1024 and address + count <= 0x80000000
                    if output_active and 0 < count <= 1024:
                        allowed |= 0x80080000 <= address < address + count <= 0x80080900 or (
                            count == 4
                            and address
                            in (
                                0x80044000,
                                0x800440B0,
                                0x800440E0,
                                0x80000020,
                                0x80000170,
                                0x80000030,
                                0x80000040,
                                0x80000050,
                            )
                        )
                if output_active and body in {"Z2,800801b0,4", "z2,800801b0,4"}:
                    allowed = True
                require(allowed, "Unreviewed sealed RSP operation")
            return super().command(body)

        def run(self, seconds: float) -> RunStop:
            nonlocal output_active
            while True:
                stop = super().run(seconds)
                pc = self.reg(15)
                if pc == entry:
                    require("entry" not in report, "Native entry was reached twice")
                    self.sealed = True
                    report["entry"] = self.regs()
                    report["entry_seq"] = self.seq
                    require(report["entry"]["cpsr"] & 255 == 0x13, "Entry is not unmasked Main")
                    report["early_pool"] = self.pool()
                    self.bp(entry, False)
                    continue
                if pc == self.ready:
                    require("entry" in report and not self.base, "Unexpected loader boundary")
                    registers = self.regs()
                    self.base = registers["r0"]
                    report["resident_pool"] = self.pool()
                    require(report["resident_pool"]["not_locked"] >= 7, "Original reserve lost")
                    expected = relocated_image(admission, self.base)
                    require(
                        registers["r1"] == image["resident_bytes"]
                        and registers["r2"]
                        == self.base + admission.code["image_bytes"] + admission.code["bss_bytes"]
                        and registers["r3"] == len(package_bytes),
                        "Actual resident owner extent differs",
                    )
                    actual_image = self.read(self.base, len(expected))
                    require(actual_image == expected, "Relocated code differs")
                    report["resident"] = {"base": self.base, "wire_seq": self.seq}
                    actual = self.read(registers["r2"], storage.stored_bytes)
                    report["package_memory"] = {
                        "address": registers["r2"],
                        "wire_seq": self.seq,
                        "raw_hex": actual.hex(),
                        "format": RESIDENT_FORMAT,
                        "canonical_bytes": len(package_bytes),
                        "stored_bytes": len(actual),
                        "canonical_sha256": admission.sha256,
                    }
                    require(actual == compact_package(package_bytes), "Stored evidence differs")
                    require(
                        reconstruct_package(actual, actual_image, self.base) == package_bytes,
                        "Actual code and stored evidence do not reconstruct the canonical package",
                    )
                    self.park = self.base + sy["ax_finalizer_terminal_park"]
                    self.bp(self.park)
                    if cut_controls:
                        self.unlink = self.base + sy["ax_sp_unlink"]
                        self.bp(self.unlink)
                    self.bp(self.ready, False)
                    continue
                if self.unlink and pc == self.unlink:
                    registers = self.regs()
                    event: dict[str, Any] = {"registers": registers, "registers_seq": self.seq}
                    name = self.read(registers["r0"], 20)
                    event.update(name_hex=name.hex(), name_seq=self.seq)
                    require(
                        name == f"AXUR{self.control_calls}.DAT\0".encode("utf-16le"),
                        "Actual control unlink order/name changed",
                    )
                    report.setdefault("control_unlink_entries", []).append(event)
                    if self.control_calls == 1:
                        # The fixed native loop reaches this call only after
                        # control0 unlink, sync and complete terminal proof.
                        # Leave the second original call wholly unexecuted.
                        guards = {}
                        for side in ("low", "high"):
                            value = self.read(self.base + sy["ax_purge_stack_guard_" + side], 16)
                            guards[side] = self.seq
                            require(
                                value == bytes.fromhex("53505841") * 4,
                                "Resident stack guard changed at control cut",
                            )
                        report["cut_stack_guard_sequences"] = guards
                        raise ControlCutError
                    self.control_calls += 1
                    stalls: list[dict[str, Any]] = []
                    step_past_stop(self, pc, stalls)
                    report["control_boundary_step_stalls"] = stalls
                    self.bp(self.unlink)
                    continue
                if self.park and pc == self.park:
                    report["park"] = self.regs()
                    report["park_seq"] = self.seq
                    address = self.base + sy["ax_finalizer_terminal_report"]
                    raw = self.read(address, 1024)
                    report["terminal"] = {
                        "address": address,
                        "wire_seq": self.seq,
                        "raw_hex": raw.hex(),
                    }
                    terminal_frame(raw, admission, precontrol=admission.control_proof is None)
                    guards = {}
                    for side in ("low", "high"):
                        value = self.read(self.base + sy["ax_purge_stack_guard_" + side], 16)
                        guards[side] = self.seq
                        require(
                            value == bytes.fromhex("53505841") * 4, "Resident stack guard changed"
                        )
                    report["stack_guard_sequences"] = guards
                    if admission.control_proof is None:
                        address = self.base + sy["ax_finalizer_control_proof"]
                        proof = self.read(address, 1024)
                        report["control_proof_memory"] = {
                            "address": address,
                            "wire_seq": self.seq,
                            "raw_hex": proof.hex(),
                        }
                        validate_control_proof(proof, admission.ready_record)
                        target = args.out / "control-proof.bin"
                        with target.open("xb") as stream:
                            require(
                                stream.write(proof) == len(proof),
                                "Short external control-proof write",
                            )
                            stream.flush()
                            os.fsync(stream.fileno())
                        sync_directory(args.out)
                        with target.open("rb") as stream:
                            require(
                                stream.read() == proof, "Reopened external control proof differs"
                            )
                        report["external_control_proof"] = {
                            "path": str(target),
                            "sha256": digest(target),
                            "fsynced_and_reopened": True,
                        }
                    require(tuple(inputs) == USB_INPUTS, "Initial disconnected USB inputs differ")
                    if usb_output:
                        from finalizer.model_output import collect

                        output_active = True
                        self.bp(self.park, False)
                        self.park = 0
                        require(panel is not None, "USB output lost its model owner")
                        assert panel is not None
                        report["usb_output"] = {}
                        collect(
                            self,
                            panel.args.qtest_port,
                            args.out,
                            admission,
                            self.base,
                            sy,
                            report["usb_output"],
                        )
                    raise CompleteError
                if pc == self.loader_park:
                    report["loader_failure"] = self.regs()
                    raise ValueError("Immutable loader rejected the resident allocation")
                return stop

    old_qtest = linux_usb.PhysicalUSB.qtest

    class QMP(PROTOCOL_QMP):
        def command(self, name: str, **arguments: object) -> object:
            require(
                name in {"qmp_capabilities", "cont", "query-status", "screendump", "quit"},
                "Unreviewed QMP input",
            )
            require(
                not arguments or (name == "screendump" and set(arguments) == {"filename"}),
                "Unreviewed QMP arguments",
            )
            return super().command(name, **arguments)

    def qtest(physical: linux_usb.PhysicalUSB, command: str) -> str:
        if output_active:
            if command.startswith("set_irq_in "):
                require(
                    command
                    in {
                        "set_irq_in /machine/soc/pinctrl pin 60 1",
                        "set_irq_in /machine/soc/power vbus-present 0 1",
                        "set_irq_in /machine/soc/usbphy host-connected 0 1",
                    },
                    "Unreviewed output cable input",
                )
            else:
                match = re.fullmatch(
                    r"(read|write) (0x[0-9a-f]+) (0x[0-9a-f]+)(?: 0x([0-9a-f]+))?", command
                )
                require(match is not None, "Unreviewed output physical transfer")
                assert match is not None
                operation, address_text, count_text, raw = match.groups()
                address, count = int(address_text, 16), int(count_text, 16)
                require(0 < count <= 32768, "Physical USB transfer extent")
                if operation == "read":
                    require(raw is None and address + count <= 0x80000, "Physical SRAM read only")
                else:
                    require(
                        raw is not None
                        and len(raw) == count * 2
                        and (
                            0x78000 <= address < address + count <= 0x80000
                            or 0x80080800 <= address < address + count <= 0x8008081C
                        ),
                        "Write outside existing physical host staging interface",
                    )
            return old_qtest(physical, command)
        require(
            not physical.rsp.sealed and len(inputs) < 3 and command == USB_INPUTS[len(inputs)],
            "Unreviewed physical input after startup",
        )
        inputs.append(command)
        return old_qtest(physical, command)

    changes = ExitStack()
    changes.enter_context(patch.object(ui, "BootRSP", RSP))
    changes.enter_context(patch.object(ui, "QMP", QMP))
    changes.enter_context(patch.object(linux_usb.PhysicalUSB, "qtest", qtest))
    panel = None
    try:
        panel = ui.Panel(
            ui.PanelArguments(
                binary=args.binary,
                candidate=candidate,
                seed=args.seed,
                out=args.out,
                library_path=args.libraries,
                port=0,
                boot_seconds=args.seconds,
                hold_ms=30,
                release_ms=30,
                qtest_port=port(),
            )
        )
        panel.boot()
        raise ValueError("Native finalizer did not reach its terminal park")
    except CompleteError:
        report["status"] = "native-stage-closed"
    except ControlCutError:
        report["status"] = "interrupted-before-second-control-unlink"
    except BaseException as error:
        report["status"] = "failed"
        report["error"] = repr(error)
        raise
    finally:
        if panel:
            panel.close()
            report["panel"] = panel.report
            report["closed"] = {
                "process_exit": panel.report.get("exit_code"),
                "normal_save": False,
                "nand_sha256": panel.report.get("final_nand_sha256"),
                "bytes": panel.report.get("nand_bytes"),
            }
        changes.close()
        if args.out.exists():
            wire = args.out / "rsp-wire.jsonl.gz"
            if wire.exists():
                h = hashlib.sha256()
                count = 0
                with gzip.open(wire, "rb") as stream:
                    for line in stream:
                        h.update(line)
                        count += 1
                report["wire_sha256"] = h.hexdigest()
                report["wire_records"] = count
            (args.out / "observer-source.py").write_bytes(Path(__file__).read_bytes())
            atomic_json(args.out / "report.json", report)
    require(
        panel is not None
        and panel.report["closed"] is True
        and panel.report["exit_code"] == 0
        and panel.report["seed_unchanged"] is True,
        "Model did not close with its seed intact",
    )
    if cut_controls:
        require(
            report["status"] == "interrupted-before-second-control-unlink",
            "Requested control interruption was not reached",
        )
        report["independent_cut"] = verify_native_cut_wire(
            report, admission, component / "purge-core.elf", args.out / "rsp-wire.jsonl.gz"
        )
        atomic_json(args.out / "report.json", report)
        return report
    report["independent_wire"] = verify_native_wire(
        report,
        admission,
        component / "purge-core.elf",
        args.out / "rsp-wire.jsonl.gz",
        precontrol=admission.control_proof is None,
    )
    atomic_json(args.out / "report.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "image",
        "seed",
        "installation-report",
        "binary",
        "binary-receipt",
        "libraries",
        "backup",
        "out",
    ):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=1200)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--cut-before-second-control", action="store_true")
    parser.add_argument("--usb-output", action="store_true")
    parser.add_argument("--resume-cut-run", type=Path)
    result = run(parser.parse_args())
    print(json.dumps({k: result.get(k) for k in ("status", "preflight_only", "error", "closed")}))


if __name__ == "__main__":
    main()
